"""psutil-based RAM, CPU, and disk monitor with child-process peak tracking (no double counting)."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import psutil


@dataclass
class ResourceSnapshot:
    total_ram_mb: float
    available_ram_mb: float
    used_ram_pct: float
    cpu_pct: float
    free_disk_mb: float
    python_rss_mb: float
    child_rss_mb: float = 0.0
    warnings: List[str] = field(default_factory=list)


def directory_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = 0
    for root, _, files in os.walk(path):
        for fname in files:
            try:
                total += (Path(root) / fname).stat().st_size
            except OSError:
                pass
    return total / (1024 * 1024)


def get_resource_snapshot(target_dir: Optional[Path] = None) -> ResourceSnapshot:
    vm = psutil.virtual_memory()
    disk_path = str((target_dir or Path.cwd()).resolve())
    du = psutil.disk_usage(disk_path)
    proc = psutil.Process(os.getpid())
    seen_pids = {proc.pid}
    python_rss = proc.memory_info().rss / (1024 * 1024)
    child_rss = 0.0
    for child in proc.children(recursive=True):
        if child.pid in seen_pids:
            continue
        seen_pids.add(child.pid)
        try:
            child_rss += child.memory_info().rss / (1024 * 1024)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    return ResourceSnapshot(
        total_ram_mb=round(vm.total / (1024 * 1024), 1),
        available_ram_mb=round(vm.available / (1024 * 1024), 1),
        used_ram_pct=round(vm.percent, 1),
        cpu_pct=round(psutil.cpu_percent(interval=0.1), 1),
        free_disk_mb=round(du.free / (1024 * 1024), 1),
        python_rss_mb=round(python_rss, 1),
        child_rss_mb=round(child_rss, 1),
    )


def check_thresholds(
    *,
    min_available_ram_mb: int = 1024,
    critical_min_available_ram_mb: int = 400,
    min_free_disk_mb: int = 2048,
    target_dir: Optional[Path] = None,
) -> tuple[bool, List[str], ResourceSnapshot]:
    """Return (ok_above_warning, warnings, snapshot)."""
    snap = get_resource_snapshot(target_dir)
    warnings: List[str] = []
    ok = True
    if snap.available_ram_mb < critical_min_available_ram_mb:
        warnings.append(
            f"CRITICAL low RAM: {snap.available_ram_mb:.0f} MB < critical threshold {critical_min_available_ram_mb} MB."
        )
        ok = False
    elif snap.available_ram_mb < min_available_ram_mb:
        warnings.append(
            f"Low available RAM: {snap.available_ram_mb:.0f} MB < configured threshold {min_available_ram_mb} MB."
        )
        ok = False
    if snap.free_disk_mb < min_free_disk_mb:
        warnings.append(
            f"Low free disk space: {snap.free_disk_mb:.0f} MB < configured threshold {min_free_disk_mb} MB."
        )
        ok = False
    snap.warnings = warnings
    return ok, warnings, snap


def check_critical_thresholds(
    *,
    critical_min_available_ram_mb: int = 400,
    min_free_disk_mb: int = 2048,
    target_dir: Optional[Path] = None,
) -> tuple[bool, str, ResourceSnapshot]:
    """Hard mid-pipeline guard: returns (safe_to_continue, reason, snapshot)."""
    snap = get_resource_snapshot(target_dir)
    if snap.available_ram_mb < critical_min_available_ram_mb:
        return (
            False,
            f"Paused to protect system stability: available RAM ({snap.available_ram_mb:.0f} MB) dropped below critical threshold ({critical_min_available_ram_mb} MB).",
            snap,
        )
    if snap.free_disk_mb < min_free_disk_mb:
        return (
            False,
            f"Paused due to low disk space: free disk ({snap.free_disk_mb:.0f} MB) dropped below {min_free_disk_mb} MB.",
            snap,
        )
    return True, "", snap


class PeakResourceTracker:
    """Background sampler tracking peak process+child RSS and min available RAM."""

    def __init__(self, interval_seconds: float = 0.5, target_dir: Optional[Path] = None):
        self.interval_seconds = max(0.2, interval_seconds)
        self.target_dir = target_dir
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.samples: int = 0
        self.peak_python_rss_mb: float = 0.0
        self.peak_child_rss_mb: float = 0.0
        self.peak_combined_rss_mb: float = 0.0
        self.min_available_ram_mb: float = float("inf")
        self.max_cpu_pct: float = 0.0
        self.max_system_used_pct: float = 0.0

    def _sample_once(self) -> None:
        try:
            snap = get_resource_snapshot(self.target_dir)
            combined = snap.python_rss_mb + snap.child_rss_mb
            self.peak_python_rss_mb = max(self.peak_python_rss_mb, snap.python_rss_mb)
            self.peak_child_rss_mb = max(self.peak_child_rss_mb, snap.child_rss_mb)
            self.peak_combined_rss_mb = max(self.peak_combined_rss_mb, combined)
            self.min_available_ram_mb = min(self.min_available_ram_mb, snap.available_ram_mb)
            self.max_cpu_pct = max(self.max_cpu_pct, snap.cpu_pct)
            self.max_system_used_pct = max(self.max_system_used_pct, snap.used_ram_pct)
            self.samples += 1
        except Exception:
            pass

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._sample_once()
            self._stop.wait(self.interval_seconds)

    def __enter__(self) -> "PeakResourceTracker":
        self._sample_once()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        self._sample_once()

    def summary(self) -> Dict[str, float | int]:
        return {
            "samples": self.samples,
            "sampling_interval_seconds": self.interval_seconds,
            "peak_python_rss_mb": round(self.peak_python_rss_mb, 1),
            "peak_child_rss_mb": round(self.peak_child_rss_mb, 1),
            "peak_combined_rss_mb": round(self.peak_combined_rss_mb, 1),
            "min_available_ram_mb": round(self.min_available_ram_mb, 1)
            if self.min_available_ram_mb < float("inf")
            else 0.0,
            "max_cpu_pct": round(self.max_cpu_pct, 1),
            "max_system_used_pct": round(self.max_system_used_pct, 1),
        }
