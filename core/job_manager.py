"""Explicit job state machine with atomic claiming, heartbeat, and stale-job recovery."""

from __future__ import annotations

import json
import os
import socket
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

from core.security import redact_secrets
from database.db import Database, new_id, utc_now_iso

VALID_STATES = {
    "QUEUED",
    "GENERATING_SCRIPT",
    "PLANNING_SCENES",
    "GENERATING_VOICE",
    "COLLECTING_VISUALS",
    "RENDERING",
    "CHECKING_QUALITY",
    "PAUSED_WAITING_API",
    "PAUSED_WAITING_QUOTA",
    "PAUSED_RESOURCES",
    "READY_FOR_REVIEW",
    "APPROVED",
    "UPLOAD_PENDING",
    "UPLOADING",
    "UPLOADED_PRIVATE",
    "SCHEDULED",
    "PUBLISHED",
    "FAILED",
    "CANCELLED",
}

ACTIVE_PIPELINE_STATES = {
    "GENERATING_SCRIPT",
    "PLANNING_SCENES",
    "GENERATING_VOICE",
    "COLLECTING_VISUALS",
    "RENDERING",
    "CHECKING_QUALITY",
}

PAUSED_STATES = {"PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES"}

ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    "QUEUED": {"GENERATING_SCRIPT", "PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES", "CANCELLED", "FAILED"},
    "GENERATING_SCRIPT": {"PLANNING_SCENES", "PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES", "FAILED", "CANCELLED"},
    "PLANNING_SCENES": {"GENERATING_VOICE", "PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES", "FAILED", "CANCELLED"},
    "GENERATING_VOICE": {"COLLECTING_VISUALS", "PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES", "FAILED", "CANCELLED"},
    "COLLECTING_VISUALS": {"RENDERING", "PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES", "FAILED", "CANCELLED"},
    "RENDERING": {"CHECKING_QUALITY", "PAUSED_RESOURCES", "FAILED", "CANCELLED"},
    "CHECKING_QUALITY": {"READY_FOR_REVIEW", "PAUSED_RESOURCES", "FAILED", "CANCELLED"},
    "PAUSED_WAITING_API": {"QUEUED", "GENERATING_SCRIPT", "GENERATING_VOICE", "CANCELLED", "FAILED"},
    "PAUSED_WAITING_QUOTA": {"QUEUED", "GENERATING_SCRIPT", "GENERATING_VOICE", "CANCELLED", "FAILED"},
    "PAUSED_RESOURCES": {"QUEUED", "GENERATING_SCRIPT", "GENERATING_VOICE", "CANCELLED", "FAILED"},
    "READY_FOR_REVIEW": {"APPROVED", "FAILED", "CANCELLED"},
    "APPROVED": {"UPLOAD_PENDING", "CANCELLED", "READY_FOR_REVIEW"},
    "UPLOAD_PENDING": {"UPLOADING", "PAUSED_WAITING_API", "FAILED", "CANCELLED"},
    "UPLOADING": {"UPLOADED_PRIVATE", "SCHEDULED", "PUBLISHED", "FAILED"},
    "UPLOADED_PRIVATE": {"SCHEDULED", "PUBLISHED", "CANCELLED"},
    "SCHEDULED": {"PUBLISHED", "UPLOADED_PRIVATE", "CANCELLED"},
    "PUBLISHED": set(),
    "FAILED": {"QUEUED", "CANCELLED"},
    "CANCELLED": {"QUEUED"},
}


def worker_identity() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


class JobManager:
    """Persistent SQLite job manager preventing duplicate concurrent execution."""

    def __init__(self, db: Database):
        self.db = db

    def create_job(
        self,
        *,
        mode: str = "manual",
        topic_text: str = "",
        category: str = "student_motivation",
        params: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        max_retries: int = 2,
    ) -> Dict[str, Any]:
        if idempotency_key:
            existing = self.db.fetch_one(
                "SELECT * FROM generation_jobs WHERE idempotency_key = ?", (idempotency_key,)
            )
            if existing:
                return existing

        job_id = new_id("job")
        now_iso = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO generation_jobs (
                id, idempotency_key, mode, status, stage, progress_pct,
                topic_text, category, params_json, max_retries, created_at, updated_at
            ) VALUES (?, ?, ?, 'QUEUED', 'QUEUED', 0.0, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                idempotency_key,
                mode,
                topic_text,
                category,
                json.dumps(params or {}, ensure_ascii=False),
                max(0, min(5, max_retries)),
                now_iso,
                now_iso,
            ),
        )
        self.db.log_event(f"Queued {mode} job for '{topic_text or 'auto topic'}'", "INFO", "QUEUED", job_id)
        return self.get_job(job_id) or {}

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        return self.db.fetch_one("SELECT * FROM generation_jobs WHERE id = ?", (job_id,))

    def list_jobs(self, limit: int = 50, status: Optional[str] = None) -> List[Dict[str, Any]]:
        if status and status != "ALL":
            return self.db.fetch_all(
                "SELECT * FROM generation_jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            )
        return self.db.fetch_all(
            "SELECT * FROM generation_jobs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )

    def claim_next_job(self, worker_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Atomically claim one QUEUED job if no other job is actively running."""
        wid = worker_id or worker_identity()
        now_iso = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            active_count = conn.execute(
                f"SELECT COUNT(*) AS c FROM generation_jobs WHERE status IN ({','.join('?' for _ in ACTIVE_PIPELINE_STATES)})",
                tuple(ACTIVE_PIPELINE_STATES),
            ).fetchone()["c"]
            if active_count > 0:
                return None

            row = conn.execute(
                "SELECT * FROM generation_jobs WHERE status = 'QUEUED' AND cancel_requested = 0 ORDER BY created_at ASC, rowid ASC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            job_id = row["id"]
            conn.execute(
                """
                UPDATE generation_jobs
                SET status = 'GENERATING_SCRIPT', stage = 'GENERATING_SCRIPT',
                    progress_pct = 5.0, worker_id = ?, heartbeat_at = ?,
                    started_at = COALESCE(started_at, ?), updated_at = ?
                WHERE id = ? AND status = 'QUEUED'
                """,
                (wid, now_iso, now_iso, now_iso, job_id),
            )
        return self.get_job(job_id)

    def claim_specific_job(self, job_id: str, worker_id: Optional[str] = None) -> bool:
        wid = worker_id or worker_identity()
        now_iso = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute("SELECT status FROM generation_jobs WHERE id = ?", (job_id,)).fetchone()
            if not row or row["status"] != "QUEUED":
                return False
            conn.execute(
                """
                UPDATE generation_jobs
                SET status = 'GENERATING_SCRIPT', stage = 'GENERATING_SCRIPT',
                    progress_pct = 5.0, worker_id = ?, heartbeat_at = ?,
                    started_at = COALESCE(started_at, ?), updated_at = ?
                WHERE id = ? AND status = 'QUEUED'
                """,
                (wid, now_iso, now_iso, now_iso, job_id),
            )
            return True

    def transition(
        self,
        job_id: str,
        new_status: str,
        *,
        progress_pct: Optional[float] = None,
        error_message: Optional[str] = None,
        script_id: Optional[str] = None,
        video_id: Optional[str] = None,
        output_dir: Optional[str] = None,
        peak_ram_mb: Optional[float] = None,
        next_retry_at: Optional[str] = None,
        retry_reason: Optional[str] = None,
        checkpoint_stage: Optional[str] = None,
        timing_source: Optional[str] = None,
    ) -> None:
        if new_status not in VALID_STATES:
            raise ValueError(f"Invalid job state: {new_status}")
        job = self.get_job(job_id)
        if not job:
            raise ValueError(f"Job not found: {job_id}")
        cur_status = job["status"]
        if cur_status != new_status and new_status not in ALLOWED_TRANSITIONS.get(cur_status, set()):
            raise ValueError(f"Invalid transition {cur_status} -> {new_status} for job {job_id}")

        now_iso = utc_now_iso()
        sets = ["status = ?", "stage = ?", "heartbeat_at = ?", "updated_at = ?"]
        params: List[Any] = [new_status, new_status, now_iso, now_iso]
        if progress_pct is not None:
            sets.append("progress_pct = ?")
            params.append(round(max(0.0, min(100.0, progress_pct)), 1))
        if error_message is not None:
            sets.append("error_message = ?")
            params.append(redact_secrets(error_message)[:1000])
        if script_id is not None:
            sets.append("script_id = ?")
            params.append(script_id)
        if video_id is not None:
            sets.append("video_id = ?")
            params.append(video_id)
        if output_dir is not None:
            sets.append("output_dir = ?")
            params.append(output_dir)
        if peak_ram_mb is not None:
            sets.append("peak_ram_mb = ?")
            params.append(round(peak_ram_mb, 1))
        if next_retry_at is not None:
            sets.append("next_retry_at = ?")
            params.append(next_retry_at or None)
        if retry_reason is not None:
            sets.append("retry_reason = ?")
            params.append(redact_secrets(retry_reason)[:500])
        if checkpoint_stage is not None:
            sets.append("checkpoint_stage = ?")
            params.append(checkpoint_stage)
        if timing_source is not None:
            sets.append("timing_source = ?")
            params.append(timing_source)
        if new_status in {"READY_FOR_REVIEW", "FAILED", "CANCELLED", "PUBLISHED"}:
            sets.append("completed_at = ?")
            params.append(now_iso)
        params.append(job_id)
        self.db.execute(f"UPDATE generation_jobs SET {', '.join(sets)} WHERE id = ?", params)

    def heartbeat(self, job_id: str, progress_pct: Optional[float] = None) -> None:
        now_iso = utc_now_iso()
        if progress_pct is not None:
            self.db.execute(
                "UPDATE generation_jobs SET heartbeat_at = ?, progress_pct = ?, updated_at = ? WHERE id = ?",
                (now_iso, round(progress_pct, 1), now_iso, job_id),
            )
        else:
            self.db.execute(
                "UPDATE generation_jobs SET heartbeat_at = ?, updated_at = ? WHERE id = ?",
                (now_iso, now_iso, job_id),
            )

    def request_cancel(self, job_id: str) -> bool:
        job = self.get_job(job_id)
        if not job:
            return False
        if job["status"] == "QUEUED":
            self.transition(job_id, "CANCELLED", error_message="Cancelled by user before execution.")
            self.db.execute("UPDATE generation_jobs SET cancel_requested = 1 WHERE id = ?", (job_id,))
            return True
        if job["status"] in ACTIVE_PIPELINE_STATES:
            self.db.execute(
                "UPDATE generation_jobs SET cancel_requested = 1, updated_at = ? WHERE id = ?",
                (utc_now_iso(), job_id),
            )
            return True
        return False

    def is_cancel_requested(self, job_id: str) -> bool:
        row = self.db.fetch_one("SELECT cancel_requested FROM generation_jobs WHERE id = ?", (job_id,))
        return bool(row and row["cancel_requested"])

    def retry_job(self, job_id: str, *, force: bool = False) -> bool:
        job = self.get_job(job_id)
        if not job or job["status"] not in {"FAILED", "CANCELLED", "PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES"}:
            return False
        next_retry = job.get("next_retry_at")
        if next_retry and not force and job["status"] == "PAUSED_WAITING_QUOTA":
            if next_retry > utc_now_iso():
                return False  # Honor provider cooldown strictly!
        now_iso = utc_now_iso()
        # Preserve checkpoint progress & script_id when resuming paused jobs!
        keep_progress = float(job.get("progress_pct") or 0.0) if job["status"] in PAUSED_STATES else 0.0
        self.db.execute(
            """
            UPDATE generation_jobs
            SET status = 'QUEUED', stage = 'QUEUED', progress_pct = ?,
                retry_count = retry_count + 1, cancel_requested = 0,
                error_message = '', next_retry_at = NULL, retry_reason = '',
                worker_id = NULL, completed_at = NULL, updated_at = ?
            WHERE id = ?
            """,
            (keep_progress, now_iso, job_id),
        )
        self.db.log_event("Job re-queued for checkpoint resume.", "INFO", "QUEUED", job_id)
        return True

    def get_eligible_paused_jobs(self) -> List[Dict[str, Any]]:
        """Return PAUSED_WAITING_QUOTA / PAUSED_WAITING_API jobs whose cooldown has expired."""
        now_iso = utc_now_iso()
        return self.db.fetch_all(
            """
            SELECT * FROM generation_jobs
            WHERE status IN ('PAUSED_WAITING_QUOTA', 'PAUSED_WAITING_API')
              AND cancel_requested = 0
              AND (next_retry_at IS NULL OR next_retry_at = '' OR next_retry_at <= ?)
            ORDER BY created_at ASC, rowid ASC
            """,
            (now_iso,),
        )

    def recover_stale_jobs(self, stale_minutes: int = 30) -> List[str]:
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)).isoformat(timespec="seconds")
        placeholders = ",".join("?" for _ in ACTIVE_PIPELINE_STATES)
        rows = self.db.fetch_all(
            f"""
            SELECT id FROM generation_jobs
            WHERE status IN ({placeholders})
              AND COALESCE(heartbeat_at, started_at, updated_at) < ?
            """,
            (*ACTIVE_PIPELINE_STATES, cutoff),
        )
        recovered: List[str] = []
        for row in rows:
            jid = row["id"]
            self.transition(jid, "FAILED", error_message=f"Marked FAILED during stale-job recovery (no heartbeat > {stale_minutes}m).")
            self.db.log_event("Recovered stale active job.", "WARNING", "RECOVERY", jid)
            recovered.append(jid)
        return recovered
