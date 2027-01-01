"""Server-Sent Events (SSE) progress streamer reading persisted job checkpoints."""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from backend.database import SessionLocal
from backend.models import GenerationJob


async def job_progress_sse(job_id: str, workspace_id: str) -> AsyncIterator[str]:
    """Yield concise SSE progress events until the job reaches a terminal/paused state."""
    terminal = {"READY_FOR_REVIEW", "FAILED", "CANCELLED", "PAUSED_WAITING_QUOTA", "PAUSED_WAITING_API", "PAUSED_RESOURCES"}
    last_payload = ""
    for _ in range(240):  # ~4 min max stream before client auto-reconnects
        db = SessionLocal()
        try:
            job = (
                db.query(GenerationJob)
                .filter(GenerationJob.id == job_id, GenerationJob.workspace_id == workspace_id)
                .first()
            )
            if not job:
                yield "event: error\ndata: " + json.dumps({"message": "Job not found"}) + "\n\n"
                return
            payload_obj = {
                "job_id": job.id,
                "status": job.status,
                "stage": job.friendly_stage,
                "progress_pct": round(float(job.progress_pct or 0.0), 1),
                "video_id": job.video_id,
                "retry_reason": job.retry_reason or "",
                "next_retry_at": job.next_retry_at.isoformat() if job.next_retry_at else None,
            }
            payload = json.dumps(payload_obj)
            if payload != last_payload:
                yield f"data: {payload}\n\n"
                last_payload = payload
            if job.status in terminal:
                yield f"event: done\ndata: {payload}\n\n"
                return
        finally:
            db.close()
        await asyncio.sleep(1.5)
