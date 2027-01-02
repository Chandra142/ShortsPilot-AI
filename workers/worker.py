"""Dedicated DB-backed generation worker process (global concurrency=1, fair FIFO, checkpoints).

Uses PostgreSQL SELECT ... FOR UPDATE SKIP LOCKED when running on Postgres, and safe
transactional claiming on SQLite. Invokes the existing `core/` ShortsPipeline per workspace
without exposing credentials or requiring Redis/Celery.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import socket
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.config import get_backend_settings
from backend.database import SessionLocal, init_schema
from backend.models import (
    GenerationJob,
    SystemFlag,
    Video,
    WorkerHeartbeat,
    Workspace,
)
from backend.security import redact_text
from backend.services.ai_bridge import build_workspace_core_settings, friendly_stage_label
from backend.services.youtube_worker import process_pending_youtube_uploads
from core.pipeline import JobPausedError, ShortsPipeline
from database.db import Database as LegacyCoreDB

log = logging.getLogger("shortspilot.worker")
_SHUTDOWN = False


def _handle_stop(_signum, _frame) -> None:
    global _SHUTDOWN
    _SHUTDOWN = True
    log.info("Graceful shutdown signal received; finishing current step.")


def _worker_id() -> str:
    return f"worker-{socket.gethostname()}-{os.getpid()}"


def _flag_on(db: Session, key: str, default: bool = False) -> bool:
    row = db.query(SystemFlag).filter(SystemFlag.key == key).first()
    return (row.value_text.lower() in {"1", "true", "yes", "on"}) if row else default


def recover_stale_jobs(db: Session, stale_minutes: int = 30) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)
    active_states = ["GENERATING_SCRIPT", "PLANNING_SCENES", "GENERATING_VOICE", "COLLECTING_VISUALS", "RENDERING", "CHECKING_QUALITY"]
    stale = (
        db.query(GenerationJob)
        .filter(GenerationJob.status.in_(active_states), GenerationJob.heartbeat_at < cutoff)
        .all()
    )
    count = 0
    for job in stale:
        if job.retry_count < job.max_retries:
            job.status = "QUEUED"
            job.friendly_stage = "Queued (recovered)"
            job.retry_count += 1
            job.worker_id = None
        else:
            job.status = "FAILED"
            job.friendly_stage = "Needs attention"
            job.error_message = "Worker heartbeat timed out after restart."
        count += 1
    if count:
        db.commit()
    return count


def claim_next_job(db: Session, worker_id: str) -> Optional[GenerationJob]:
    """Claim one eligible job fairly across workspaces (global concurrency = 1)."""
    if _flag_on(db, "global_automation_paused", False):
        return None
    now = datetime.now(timezone.utc)

    # Re-queue quota-paused jobs whose cooldown has expired
    paused_ready = (
        db.query(GenerationJob)
        .filter(
            GenerationJob.status.in_(["PAUSED_WAITING_QUOTA", "PAUSED_WAITING_API"]),
            GenerationJob.next_retry_at.is_not(None),
            GenerationJob.next_retry_at <= now,
        )
        .all()
    )
    for pj in paused_ready:
        pj.status = "QUEUED"
        pj.friendly_stage = "Queued (retry ready)"
    if paused_ready:
        db.commit()

    q = (
        db.query(GenerationJob)
        .filter(GenerationJob.status == "QUEUED", GenerationJob.is_demo.is_(False))
        .order_by(GenerationJob.created_at.asc())
    )
    if db.bind and db.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    job = q.first()
    if not job:
        return None
    job.status = "GENERATING_SCRIPT"
    job.stage = "GENERATING_SCRIPT"
    job.friendly_stage = friendly_stage_label("GENERATING_SCRIPT")
    job.worker_id = worker_id
    job.heartbeat_at = now
    db.commit()
    db.refresh(job)
    return job


def execute_claimed_job(db: Session, job: GenerationJob) -> None:
    ws = db.query(Workspace).filter(Workspace.id == job.workspace_id).first()
    if not ws or ws.mode == "demo" or ws.is_suspended:
        job.status = "CANCELLED"
        job.friendly_stage = "Cancelled"
        db.commit()
        return

    core_settings = build_workspace_core_settings(db, ws)
    core_settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    core_db = LegacyCoreDB(core_settings.database_path)
    params = job.params_json or {}

    def _on_progress(stage: str, pct: float, _msg: str) -> None:
        job.stage = stage
        job.friendly_stage = friendly_stage_label(stage)
        job.progress_pct = round(float(pct), 1)
        job.heartbeat_at = datetime.now(timezone.utc)
        db.commit()

    try:
        pipeline = ShortsPipeline(core_settings, core_db)
        res = pipeline.run(
            mode=job.mode,
            topic=job.topic_text,
            category=None if job.category == "auto" else job.category,
            series_id=params.get("series_id"),
            part_number=params.get("part_number"),
            total_parts=params.get("total_parts"),
            language=job.language or ws.primary_language or "hi",
            progress_cb=_on_progress,
        )
        # Mirror generated video record into SaaS PostgreSQL/SQLAlchemy table
        vid = Video(
            id=res.video_id,
            workspace_id=ws.id,
            job_id=job.id,
            topic_text=res.generation_report.get("topic", job.topic_text),
            category=res.generation_report.get("category", job.category),
            title=res.generation_report.get("topic", job.topic_text)[:100],
            description="",
            status="READY_FOR_REVIEW",
            quality_status=res.quality_report.overall_status,
            quality_report_json=res.quality_report.to_dict(),
            output_dir=str(res.output_dir),
            video_path=str(res.final_video_path),
            cover_path=str(res.cover_path),
            narration_path=str(res.output_dir / "narration.wav"),
            duration_seconds=float(res.generation_report.get("actual_duration_seconds") or 0.0),
            file_size_bytes=res.final_video_path.stat().st_size if res.final_video_path.exists() else 0,
            script_provider=res.generation_report.get("script_provider", "gemini"),
            tts_provider=res.generation_report.get("tts_provider", "gemini_tts"),
            series_id=params.get("series_id"),
            part_number=params.get("part_number"),
            total_parts=params.get("total_parts"),
        )
        db.add(vid)
        db.flush()
        job.video_id = vid.id
        job.status = "READY_FOR_REVIEW"
        job.stage = "READY_FOR_REVIEW"
        job.friendly_stage = "Ready"
        job.progress_pct = 100.0
        job.heartbeat_at = datetime.now(timezone.utc)
        db.commit()
    except JobPausedError as exc:
        job.status = exc.status
        job.friendly_stage = friendly_stage_label(exc.status)
        job.retry_reason = redact_text(exc.reason)[:380]
        if exc.status == "PAUSED_WAITING_QUOTA":
            job.next_retry_at = datetime.now(timezone.utc) + timedelta(hours=1)
        db.commit()
    except Exception as exc:
        job.status = "FAILED"
        job.friendly_stage = "Needs attention"
        job.error_message = redact_text(str(exc))[:500]
        db.commit()
    finally:
        core_db.close_thread_conn()


def update_heartbeat(db: Session, worker_id: str, status: str = "healthy") -> None:
    hb = db.query(WorkerHeartbeat).filter(WorkerHeartbeat.worker_id == worker_id).first()
    if not hb:
        hb = WorkerHeartbeat(worker_id=worker_id, role="worker", status=status)
        db.add(hb)
    hb.status = status
    hb.last_seen_at = datetime.now(timezone.utc)
    db.commit()


def run_worker_loop(poll_seconds: float = 4.0) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    s = get_backend_settings()
    if not s.database_url.startswith("postgresql"):
        init_schema()
    wid = _worker_id()
    log.info("Starting ShortsPilot AI worker %s (global_concurrency=1)", wid)

    db = SessionLocal()
    try:
        recover_stale_jobs(db)
    finally:
        db.close()

    while not _SHUTDOWN:
        db = SessionLocal()
        try:
            update_heartbeat(db, wid, "healthy")
            try:
                up_res = process_pending_youtube_uploads(db, max_per_tick=2)
                if up_res["uploaded"] or up_res["scheduled"] or up_res["failed"]:
                    log.info("YouTube upload queue processed: %s", up_res)
            except Exception as yt_exc:
                log.warning("YouTube upload queue error: %s", redact_text(str(yt_exc))[:200])
            job = claim_next_job(db, wid)
            if job:
                log.info("Claimed job %s (workspace=%s)", job.id, job.workspace_id)
                execute_claimed_job(db, job)
        except Exception as exc:
            log.exception("Worker loop error: %s", redact_text(str(exc)))
        finally:
            db.close()
        time.sleep(poll_seconds)
    log.info("Worker %s exited cleanly.", wid)


def run_worker_once(max_jobs: int = 1) -> dict:
    """Process pending uploads and up to max_jobs queued generation jobs, then exit (for GitHub Actions / cron)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = get_backend_settings()
    if not s.database_url.startswith("postgresql"):
        init_schema()
    wid = _worker_id()
    summary = {"worker_id": wid, "processed": 0, "uploads_processed": 0}
    db = SessionLocal()
    try:
        recover_stale_jobs(db)
        update_heartbeat(db, wid, "running")
        try:
            up_res = process_pending_youtube_uploads(db, max_per_tick=4)
            summary["uploads_processed"] = int(up_res.get("uploaded", 0)) + int(up_res.get("scheduled", 0))
        except Exception as yt_exc:
            log.warning("YouTube upload queue error: %s", redact_text(str(yt_exc))[:200])

        for _ in range(max(1, max_jobs)):
            job = claim_next_job(db, wid)
            if not job:
                break
            log.info("Claimed job %s (workspace=%s)", job.id, job.workspace_id)
            execute_claimed_job(db, job)
            summary["processed"] += 1
            update_heartbeat(db, wid, "healthy")
        update_heartbeat(db, wid, "idle")
    finally:
        db.close()
    log.info("Worker once finished: %s", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ShortsPilot AI persistent DB-backed worker")
    parser.add_argument("--once", action="store_true", help="Claim queued jobs, update heartbeat, and exit")
    parser.add_argument("--max-jobs", type=int, default=2, help="Maximum generation jobs to run in --once mode")
    args = parser.parse_args()
    if args.once:
        run_worker_once(max_jobs=args.max_jobs)
    else:
        run_worker_loop()
