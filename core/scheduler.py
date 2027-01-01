"""Scheduling helpers: IST/UTC conversion, next-slot planning, and Windows Task Scheduler control."""

from __future__ import annotations

import json
import platform
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Set, Tuple
from zoneinfo import ZoneInfo

DEFAULT_TASK_NAME = "ShortsPilotAI_DailyGenerator"
SLOT1_TASK_NAME = "ShortsPilotAI_Generate_Slot1"
SLOT2_TASK_NAME = "ShortsPilotAI_Generate_Slot2"
ANALYTICS_TASK_NAME = "ShortsPilotAI_Analytics_Sync"
ALL_MANAGED_TASKS = (SLOT1_TASK_NAME, SLOT2_TASK_NAME, ANALYTICS_TASK_NAME)


def _get_tz(tz_name: str = "Asia/Kolkata"):
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return timezone(timedelta(hours=5, minutes=30))


def ist_to_utc_iso(local_dt_str: str, tz_name: str = "Asia/Kolkata") -> str:
    """Convert a naive local datetime string (YYYY-MM-DD HH:MM) to RFC3339 UTC string."""
    naive = datetime.strptime(local_dt_str.strip(), "%Y-%m-%d %H:%M")
    aware = naive.replace(tzinfo=_get_tz(tz_name))
    return aware.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_iso_to_ist_label(utc_iso: str, tz_name: str = "Asia/Kolkata") -> str:
    """Format an ISO UTC timestamp into a concise IST label (e.g. '31 Dec, 07:00 PM IST')."""
    if not utc_iso:
        return "—"
    try:
        txt = utc_iso.replace("Z", "+00:00")
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local_dt = dt.astimezone(_get_tz(tz_name))
        return local_dt.strftime("%d %b, %I:%M %p IST")
    except ValueError:
        return utc_iso


def compute_next_daily_run(
    time_hhmm: str,
    tz_name: str = "Asia/Kolkata",
    *,
    now_utc: Optional[datetime] = None,
    min_lead_minutes: int = 1,
) -> datetime:
    """Return the next future occurrence (UTC datetime) for a daily HH:MM time in tz_name."""
    parts = (time_hhmm or "08:00").strip().split(":")
    hour = max(0, min(23, int(parts[0])))
    minute = max(0, min(59, int(parts[1]) if len(parts) > 1 else 0))
    tz = _get_tz(tz_name)
    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    candidate = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now_local + timedelta(minutes=min_lead_minutes):
        candidate += timedelta(days=1)
    return candidate.astimezone(timezone.utc)


def next_available_publish_slot_utc(
    publish_hhmm: str = "19:00",
    tz_name: str = "Asia/Kolkata",
    *,
    occupied_utc_isos: Optional[Set[str]] = None,
    now_utc: Optional[datetime] = None,
    min_lead_minutes: int = 15,
) -> str:
    """Pick the next free daily publishing slot (converted cleanly to RFC3339 UTC).

    Never picks a slot in the past or collides with an already-scheduled video date.
    """
    tz = _get_tz(tz_name)
    taken_dates: Set[str] = set()
    for raw in occupied_utc_isos or set():
        if not raw:
            continue
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            taken_dates.add(dt.astimezone(tz).strftime("%Y-%m-%d"))
        except ValueError:
            continue

    slot_utc = compute_next_daily_run(
        publish_hhmm, tz_name, now_utc=now_utc, min_lead_minutes=min_lead_minutes
    )
    for _ in range(30):
        day_key = slot_utc.astimezone(tz).strftime("%Y-%m-%d")
        if day_key not in taken_dates:
            return slot_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        slot_utc += timedelta(days=1)
    return slot_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def next_available_publish_slot_from_list_utc(
    publish_times: list[str],
    tz_name: str = "Asia/Kolkata",
    *,
    occupied_utc_isos: Optional[Set[str]] = None,
    now_utc: Optional[datetime] = None,
    min_lead_minutes: int = 15,
) -> str:
    """Pick the earliest free daily slot across multiple IST times (e.g. ['12:30', '19:00']).

    Collides by exact local minute ('YYYY-MM-DD HH:MM') so two Shorts can schedule on the same day.
    """
    tz = _get_tz(tz_name)
    clean_times = sorted({(t or "").strip() for t in (publish_times or ["12:30", "19:00"]) if (t or "").strip()})
    if not clean_times:
        clean_times = ["12:30", "19:00"]

    taken_slots: Set[str] = set()
    for raw in occupied_utc_isos or set():
        if not raw:
            continue
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            taken_slots.add(dt.astimezone(tz).strftime("%Y-%m-%d %H:%M"))
        except ValueError:
            continue

    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    cutoff = now_local + timedelta(minutes=min_lead_minutes)
    for day_offset in range(30):
        day_date = (now_local + timedelta(days=day_offset)).date()
        for hhmm in clean_times:
            parts = hhmm.split(":")
            hour = max(0, min(23, int(parts[0])))
            minute = max(0, min(59, int(parts[1]) if len(parts) > 1 else 0))
            cand_local = datetime(day_date.year, day_date.month, day_date.day, hour, minute, tzinfo=tz)
            if cand_local <= cutoff:
                continue
            slot_key = cand_local.strftime("%Y-%m-%d %H:%M")
            if slot_key not in taken_slots:
                return cand_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return compute_next_daily_run(clean_times[0], tz_name, now_utc=now_utc, min_lead_minutes=min_lead_minutes).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_future_publish_time(utc_iso: str, min_lead_minutes: int = 10) -> Tuple[bool, str]:
    """Validate that a scheduled YouTube publish timestamp is in the future."""
    try:
        target = datetime.strptime(utc_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False, "Timestamp must use UTC ISO format YYYY-MM-DDTHH:MM:SSZ."
    now = datetime.now(timezone.utc)
    if target <= now + timedelta(minutes=min_lead_minutes):
        return False, f"Publish time must be at least {min_lead_minutes} minutes in the future."
    return True, "Valid future publish timestamp."


def get_windows_task_detail(task_name: str = DEFAULT_TASK_NAME) -> Dict[str, Any]:
    """Read-only inspection of the Windows Scheduled Task via PowerShell."""
    if platform.system() != "Windows":
        return {"registered": False, "enabled": False, "state": "Not Windows", "next_run_time": ""}
    ps_cmd = (
        f"$t = Get-ScheduledTask -TaskName '{task_name}' -ErrorAction SilentlyContinue; "
        "if (-not $t) { '{}' } else { "
        f"$i = Get-ScheduledTaskInfo -TaskName '{task_name}'; "
        "$a = $t.Actions | Select-Object -First 1; "
        "@{ registered=$true; task_name=$t.TaskName; state=$t.State.ToString(); "
        "enabled=($t.State.ToString() -ne 'Disabled'); "
        "next_run_time=if ($i.NextRunTime) { $i.NextRunTime.ToString('o') } else { '' }; "
        "last_run_time=if ($i.LastRunTime -and $i.LastRunTime.Year -gt 1999) { $i.LastRunTime.ToString('o') } else { '' }; "
        "last_result=$i.LastTaskResult; "
        "execute=$a.Execute; arguments=$a.Arguments; working_dir=$a.WorkingDirectory } | ConvertTo-Json -Compress }"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True, text=True, timeout=12, encoding="utf-8", errors="replace",
        )
        raw = (proc.stdout or "").strip()
        if proc.returncode != 0 or not raw or raw == "{}":
            return {"registered": False, "enabled": False, "state": "Not registered", "next_run_time": ""}
        data = json.loads(raw)
        data.setdefault("registered", True)
        return data
    except Exception as exc:
        return {"registered": False, "enabled": False, "state": f"Unavailable: {exc}", "next_run_time": ""}


def get_windows_task_status(task_name: str = DEFAULT_TASK_NAME) -> Dict[str, str]:
    """Backwards-compatible string status summary."""
    detail = get_windows_task_detail(task_name)
    return {
        "registered": "true" if detail.get("registered") else "false",
        "status": str(detail.get("state") or "Not registered"),
        "next_run_time": str(detail.get("next_run_time") or ""),
    }


def set_windows_task_enabled(enabled: bool, task_name: str = DEFAULT_TASK_NAME) -> Tuple[bool, str]:
    """Pause (Disable) or resume (Enable) the registered Windows Scheduled Task."""
    if platform.system() != "Windows":
        return False, "Windows Task Scheduler is only available on Windows."
    verb = "Enable-ScheduledTask" if enabled else "Disable-ScheduledTask"
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", f"{verb} -TaskName '{task_name}' -ErrorAction Stop | Out-Null; 'OK'"],
            capture_output=True, text=True, timeout=12, encoding="utf-8", errors="replace",
        )
        if proc.returncode == 0:
            return True, "Daily automation enabled." if enabled else "Daily automation paused."
        return False, (proc.stderr or proc.stdout or "Failed updating task state.").strip()[:200]
    except Exception as exc:
        return False, str(exc)


def get_all_managed_tasks_status() -> Dict[str, Dict[str, Any]]:
    """Inspect all 3 ShortsPilot AI scheduled tasks (Slot 1, Slot 2, Analytics Sync)."""
    return {name: get_windows_task_detail(name) for name in ALL_MANAGED_TASKS}


def set_all_managed_tasks_enabled(enabled: bool) -> Tuple[bool, str]:
    """Enable or pause all registered ShortsPilot AI managed scheduled tasks."""
    if platform.system() != "Windows":
        return False, "Windows Task Scheduler is only available on Windows."
    statuses = get_all_managed_tasks_status()
    registered = [name for name, info in statuses.items() if info.get("registered")]
    if not registered:
        return False, "No managed scheduled tasks are currently registered."
    errors = []
    for name in registered:
        ok, msg = set_windows_task_enabled(enabled, name)
        if not ok:
            errors.append(f"{name}: {msg}")
    if errors:
        return False, "; ".join(errors)
    return True, ("All 3 daily tasks enabled." if enabled else "All 3 daily tasks paused.")


def compute_next_managed_activity(
    gen_time_1: str = "08:00",
    gen_time_2: str = "14:00",
    publish_time_1: str = "12:30",
    publish_time_2: str = "19:00",
    analytics_time: str = "22:00",
    tz_name: str = "Asia/Kolkata",
) -> Dict[str, str]:
    """Return the soonest upcoming daily scheduled activity label & IST time."""
    events = [
        ("Generate Short 1", compute_next_daily_run(gen_time_1, tz_name)),
        ("Publish Slot 1", compute_next_daily_run(publish_time_1, tz_name)),
        ("Generate Short 2", compute_next_daily_run(gen_time_2, tz_name)),
        ("Publish Slot 2", compute_next_daily_run(publish_time_2, tz_name)),
        ("Analyze Performance", compute_next_daily_run(analytics_time, tz_name)),
    ]
    events.sort(key=lambda x: x[1])
    label, dt_utc = events[0]
    return {
        "label": label,
        "utc_iso": dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ist_label": utc_iso_to_ist_label(dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), tz_name),
    }
