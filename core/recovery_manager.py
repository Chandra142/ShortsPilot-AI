"""Recovery, exponential backoff, temp cleanup, and cache-size enforcement."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Dict

from config import Settings
from core.job_manager import JobManager
from core.resource_monitor import directory_size_mb
from database.db import Database


def compute_backoff_seconds(attempt: int, base: float = 2.0, cap: float = 30.0) -> float:
    return min(cap, base * (2 ** max(0, attempt - 1)))


def cleanup_temp_and_cache(settings: Settings, *, clear_temp_all: bool = True, max_temp_age_hours: int = 6) -> Dict[str, float | int]:
    """Safely prune temporary work directories and enforce MAX_CACHE_SIZE_MB."""
    removed_files = 0
    reclaimed_bytes = 0
    cutoff_ts = time.time() - (max_temp_age_hours * 3600)

    if settings.temp_dir.exists():
        for entry in list(settings.temp_dir.iterdir()):
            try:
                if clear_temp_all or entry.stat().st_mtime < cutoff_ts:
                    if entry.is_dir():
                        size = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
                        shutil.rmtree(entry, ignore_errors=True)
                        reclaimed_bytes += size
                        removed_files += 1
                    elif entry.is_file():
                        reclaimed_bytes += entry.stat().st_size
                        entry.unlink(missing_ok=True)
                        removed_files += 1
            except OSError:
                pass

    # Enforce MAX_CACHE_SIZE_MB oldest-first (never delete cached MSI/model unless over cap)
    cache_mb = directory_size_mb(settings.cache_dir)
    if cache_mb > settings.max_cache_size_mb and settings.cache_dir.exists():
        files = sorted(
            [f for f in settings.cache_dir.rglob("*") if f.is_file()],
            key=lambda p: p.stat().st_mtime,
        )
        for f in files:
            if directory_size_mb(settings.cache_dir) <= settings.max_cache_size_mb * 0.85:
                break
            try:
                sz = f.stat().st_size
                f.unlink(missing_ok=True)
                reclaimed_bytes += sz
                removed_files += 1
            except OSError:
                pass

    return {
        "removed_entries": removed_files,
        "reclaimed_mb": round(reclaimed_bytes / (1024 * 1024), 2),
        "remaining_cache_mb": round(directory_size_mb(settings.cache_dir), 2),
    }


def recover_system_state(db: Database, settings: Settings, stale_minutes: int = 30) -> Dict[str, object]:
    jm = JobManager(db)
    recovered_jobs = jm.recover_stale_jobs(stale_minutes=stale_minutes)
    cleanup_stats = cleanup_temp_and_cache(settings, clear_temp_all=False, max_temp_age_hours=12)
    return {
        "recovered_jobs": recovered_jobs,
        "cleanup": cleanup_stats,
    }
