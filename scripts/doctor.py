"""Cloud-first environment diagnostics script (`python main.py doctor`)."""

from __future__ import annotations

import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import load_settings
from core.resource_monitor import get_resource_snapshot
from core.voice_generator import VoiceGenerator
from database.db import Database
from providers.espeak_provider import EspeakNGProvider


def check_internet_connectivity(host: str = "generativelanguage.googleapis.com", port: int = 443, timeout: float = 3.0) -> Tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, f"Reachable ({host}:{port})"
    except OSError as exc:
        return False, f"Unreachable ({exc})"


def _check_ffmpeg(path: str) -> Tuple[str, str]:
    resolved = shutil.which(path) or (path if Path(path).exists() else None)
    if not resolved:
        return "FAIL", "ffmpeg not found on PATH"
    try:
        v = subprocess.run([resolved, "-version"], capture_output=True, text=True, timeout=10).stdout.splitlines()[0]
        filters = subprocess.run([resolved, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=10).stdout
        has_ass = " ass " in filters or "\tass " in filters or " ass\t" in filters
        enc = subprocess.run([resolved, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=10).stdout
        has_x264 = "libx264" in enc
        detail = f"{v} | libx264={'yes' if has_x264 else 'no'} | libass={'yes' if has_ass else 'no'}"
        return ("PASS" if (has_x264 and has_ass) else "FAIL"), detail
    except Exception as exc:
        return "FAIL", str(exc)


def _check_pkg(mod_name: str, optional: bool = False) -> Tuple[str, str]:
    try:
        mod = __import__(mod_name)
        return "PASS", f"{mod_name} {getattr(mod, '__version__', 'installed')}"
    except ImportError:
        return ("OPTIONAL" if optional else "FAIL"), f"{mod_name} not installed"


def run_diagnostics() -> tuple[List[Tuple[str, str, str]], bool]:
    settings = load_settings()
    settings.ensure_directories()
    results: List[Tuple[str, str, str]] = []

    results.append(("Operating Mode", "PASS", f"{settings.operating_mode} (Ollama removed; offline template disabled by default)"))
    py_ok = (3, 11) <= sys.version_info[:2] < (3, 13)
    results.append(("Python", "PASS" if py_ok else "FAIL", f"{platform.python_version()} ({sys.executable})"))

    snap = get_resource_snapshot(settings.output_dir)
    ram_status = "PASS" if snap.available_ram_mb >= settings.min_available_ram_mb else ("OPTIONAL" if snap.available_ram_mb >= settings.critical_min_available_ram_mb else "FAIL")
    results.append(("RAM", ram_status, f"Total {snap.total_ram_mb:.0f} MB | Available {snap.available_ram_mb:.0f} MB (warn<{settings.min_available_ram_mb}, crit<{settings.critical_min_available_ram_mb})"))
    results.append(("Disk", "PASS" if snap.free_disk_mb >= settings.min_free_disk_mb else "FAIL", f"Free {snap.free_disk_mb:.0f} MB"))

    net_ok, net_msg = check_internet_connectivity()
    results.append(("Internet", "PASS" if net_ok else "OPTIONAL", net_msg))

    ff_status, ff_detail = _check_ffmpeg(settings.ffmpeg_path)
    results.append(("FFmpeg", ff_status, ff_detail))
    fp_ok = shutil.which(settings.ffprobe_path) is not None or Path(settings.ffprobe_path).exists()
    results.append(("FFprobe", "PASS" if fp_ok else "FAIL", settings.ffprobe_path))

    noto = settings.assets_dir / "fonts" / "NotoSansDevanagari-Bold.ttf"
    results.append(("Hindi Font", "PASS" if noto.exists() else "FAIL", noto.name if noto.exists() else "Run scripts/download_assets.py"))

    for mod, label in [
        ("streamlit", "Streamlit"),
        ("google.genai", "google-genai SDK"),
        ("pydantic", "Pydantic"),
        ("PIL", "Pillow"),
        ("psutil", "psutil"),
        ("requests", "requests"),
        ("dotenv", "python-dotenv"),
        ("pytest", "pytest"),
    ]:
        st, dt = _check_pkg(mod, optional=False)
        results.append((label, st, dt))

    db = Database(settings.database_path)
    results.append(("SQLite DB", "PASS", str(settings.database_path)))
    results.append(("Gemini API Key", "PASS" if settings.gemini_api_key else "OPTIONAL", "Configured (masked)" if settings.gemini_api_key else "Missing — jobs pause as PAUSED_WAITING_API"))
    results.append(("Gemini Free Tier Confirm", "PASS" if settings.gemini_free_tier_confirmed else "OPTIONAL", "Confirmed non-billing" if settings.gemini_free_tier_confirmed else "Not confirmed — CostGuard blocks live calls"))
    results.append(("Groq API Key", "PASS" if settings.groq_api_key else "OPTIONAL", "Configured (masked)" if settings.groq_api_key else "Not set (optional cloud fallback)"))

    tts_statuses = VoiceGenerator(settings, db=db).get_cloud_status()
    for ts in tts_statuses:
        results.append((f"Cloud TTS ({ts['provider']})", "PASS" if ts["permitted"] else "OPTIONAL", f"{ts['model_or_voice']} — {ts['reason']}"))

    results.append((
        "Wikimedia Commons",
        "PASS" if settings.wikimedia_enabled else "OPTIONAL",
        f"Keyless primary API (max {settings.wikimedia_max_requests_per_minute} req/min app limit)" if settings.wikimedia_enabled else "Disabled",
    ))
    results.append(("Pexels (optional)", "OPTIONAL", f"Enabled={settings.pexels_enabled} (key={'set' if settings.pexels_api_key else 'not set'})"))
    results.append(("Pixabay (optional)", "OPTIONAL", f"Enabled={settings.pixabay_enabled} (disabled due to rate limits)"))

    espeak = EspeakNGProvider(settings.espeak_path, settings.tts_language)
    results.append(("Legacy eSpeak NG", "OPTIONAL", f"Opt-in only ({'found' if espeak.is_available() else 'not installed'})"))

    yt_st, yt_dt = _check_pkg("googleapiclient", optional=True)
    results.append(("YouTube API libs", yt_st, yt_dt))
    db.close_thread_conn()

    has_critical_fail = any(status == "FAIL" for _, status, _ in results)
    return results, not has_critical_fail


def print_report() -> int:
    rows, ok = run_diagnostics()
    print("=== ShortsPilot AI Cloud-First Diagnostics ===")
    for name, status, detail in rows:
        print(f"[{status:8s}] {name:28s} {detail}")
    print("==============================================")
    print("RESULT:", "PASS" if ok else "FAIL (see FAIL items above)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(print_report())
