"""Lightweight local notification helper (log + SQLite events; zero external telemetry)."""

from __future__ import annotations

from database.db import Database


def notify(db: Database, message: str, level: str = "INFO", stage: str = "NOTIFY", job_id: str | None = None) -> None:
    db.log_event(message=message, level=level, stage=stage, job_id=job_id)
