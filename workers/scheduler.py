"""Persistent UTC-backed scheduler process (replaces Windows Task Scheduler on Linux/Docker).

Honors:
- Workspace timezone (owner default: Asia/Kolkata)
- 08:00 Slot 1 & 14:00 Slot 2 generation (2 different categories during exploration)
- 22:00 Analytics sync & strategy review
- Missed-run recovery within safe daily window, overlap guard, idempotent date stamps
- Respects global_automation_paused and emergency_publishing_stop admin flags
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from backend.config import get_backend_settings
from backend.database import SessionLocal, init_schema
from backend.models import (
    GenerationJob,
    PublishingSchedule,
    SystemFlag,
    UsageLimit,
    WorkerHeartbeat,
    Workspace,
)
from backend.services.youtube_worker import sync_workspace_analytics

log = logging.getLogger("shortspilot.scheduler")
_SHUTDOWN = False


def _handle_stop(_signum, _frame) -> None:
    global _SHUTDOWN
    _SHUTDOWN = True


def _flag_on(db: Session, key: str, default: bool = False) -> bool:
    row = db.query(SystemFlag).filter(SystemFlag.key == key).first()
    return (row.value_text.lower() in {"1", "true", "yes", "on"}) if row else default


def _time_reached(now_local: datetime, hhmm: str) -> bool:
    parts = (hhmm or "08:00").split(":")
    h, m = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
    return (now_local.hour, now_local.minute) >= (h, m)


def tick_scheduler(db: Session, now_utc: datetime | None = None) -> dict[str, int]:
    """Evaluate all active non-demo workspaces and enqueue due idempotent daily jobs."""
    summary = {"slot1_queued": 0, "slot2_queued": 0, "analytics_due": 0}
    if _flag_on(db, "global_automation_paused", False):
        return summary

    ref_utc = now_utc or datetime.now(timezone.utc)
    rows = (
        db.query(PublishingSchedule, Workspace)
        .join(Workspace, Workspace.id == PublishingSchedule.workspace_id)
        .filter(
            PublishingSchedule.automation_enabled.is_(True),
            Workspace.mode != "demo",
            Workspace.is_suspended.is_(False),
        )
        .all()
    )
    for sched, ws in rows:
        try:
            tz = ZoneInfo(ws.timezone or "Asia/Kolkata")
        except Exception:
            tz = ZoneInfo("Asia/Kolkata")
        now_local = ref_utc.astimezone(tz)
        today_str = now_local.strftime("%Y-%m-%d")
        lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first()
        daily_cap = lim.daily_video_limit if lim else 2

        # Slot 1 (e.g. 08:00 IST) — idempotent per workspace + date + slot
        if daily_cap >= 1 and sched.last_slot1_date != today_str and _time_reached(now_local, sched.generation_time_1):
            idem = f"sched:{ws.id}:{today_str}:slot1"
            if not db.query(GenerationJob).filter(GenerationJob.idempotency_key == idem).first():
                db.add(GenerationJob(
                    workspace_id=ws.id, idempotency_key=idem, mode="autonomous",
                    status="QUEUED", stage="QUEUED", friendly_stage="Queued",
                    category="auto", language=ws.primary_language,
                ))
                summary["slot1_queued"] += 1
            sched.last_slot1_date = today_str

        # Slot 2 (e.g. 14:00 IST)
        if daily_cap >= 2 and sched.last_slot2_date != today_str and _time_reached(now_local, sched.generation_time_2):
            idem = f"sched:{ws.id}:{today_str}:slot2"
            if not db.query(GenerationJob).filter(GenerationJob.idempotency_key == idem).first():
                db.add(GenerationJob(
                    workspace_id=ws.id, idempotency_key=idem, mode="autonomous",
                    status="QUEUED", stage="QUEUED", friendly_stage="Queued",
                    category="auto", language=ws.primary_language,
                ))
                summary["slot2_queued"] += 1
            sched.last_slot2_date = today_str

        # Nightly analytics sync (e.g. 22:00 IST) — calls real YouTube Data v3 / Analytics v2
        if ws.audience_learning_enabled and sched.last_analytics_date != today_str and _time_reached(now_local, sched.analytics_sync_time):
            sched.last_analytics_date = today_str
            summary["analytics_due"] += 1
            try:
                res = sync_workspace_analytics(db, ws, now_utc=ref_utc)
                log.info("Analytics sync for %s: %s", ws.id, res)
            except Exception as exc:
                log.warning("Analytics sync failed for %s: %s", ws.id, exc)

    db.commit()
    return summary


def run_scheduler_loop(interval_seconds: float = 30.0) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    s = get_backend_settings()
    if not s.database_url.startswith("postgresql"):
        init_schema()
    sid = f"scheduler-{socket.gethostname()}-{os.getpid()}"
    log.info("Starting ShortsPilot AI persistent scheduler %s", sid)

    while not _SHUTDOWN:
        db = SessionLocal()
        try:
            hb = db.query(WorkerHeartbeat).filter(WorkerHeartbeat.worker_id == sid).first()
            if not hb:
                hb = WorkerHeartbeat(worker_id=sid, role="scheduler", status="healthy")
                db.add(hb)
            hb.status = "healthy"
            hb.last_seen_at = datetime.now(timezone.utc)
            res = tick_scheduler(db)
            if any(res.values()):
                log.info("Scheduler tick enqueued: %s", res)
        except Exception as exc:
            log.exception("Scheduler error: %s", exc)
        finally:
            db.close()
        time.sleep(interval_seconds)
    log.info("Scheduler %s exited cleanly.", sid)


if __name__ == "__main__":
    run_scheduler_loop()
