"""Shared Streamlit helpers, cached singletons, and background worker runner."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, Optional

import streamlit as st

from config import Settings, load_settings
from core.llm_router import LLMRouter
from core.pipeline import ShortsPipeline
from core.security import register_secrets
from database.db import Database


def get_settings(force_reload: bool = False) -> Settings:
    if force_reload or "app_settings" not in st.session_state:
        s = load_settings(override=force_reload)
        s.ensure_directories()
        register_secrets(s.secret_values())
        st.session_state.app_settings = s
    return st.session_state.app_settings


@st.cache_resource
def _shared_db(db_path_str: str) -> Database:
    return Database(Path(db_path_str))


def get_db() -> Database:
    s = get_settings()
    return _shared_db(str(s.database_path))


def get_router() -> LLMRouter:
    return LLMRouter(get_settings(), get_db())


def launch_generation_thread(kwargs: Dict[str, Any]) -> str:
    """Create a queued job in SQLite and execute pipeline in a daemon thread (non-blocking UI)."""
    settings = get_settings()
    db = get_db()
    pipe = ShortsPipeline(settings, db)
    job = pipe.jobs.create_job(
        mode=str(kwargs.get("mode", "semi_auto")),
        topic_text=str(kwargs.get("topic", "")),
        category=str(kwargs.get("category", "student_motivation")),
        params={
            "visual_source": kwargs.get("visual_source") or settings.visual_provider,
            "tts_provider": kwargs.get("tts_provider") or settings.tts_provider,
            "preferred_provider": kwargs.get("preferred_provider") or "auto",
            "tts_speed": kwargs.get("tts_speed"),
            "use_music": kwargs.get("use_music"),
            "allow_procedural_fallback": kwargs.get("allow_procedural_fallback"),
            "series_id": kwargs.get("series_id"),
            "part_number": kwargs.get("part_number"),
            "total_parts": kwargs.get("total_parts"),
        },
    )
    job_id = job["id"]

    def _runner() -> None:
        bg_db = Database(settings.database_path)
        try:
            bg_pipe = ShortsPipeline(settings, bg_db)
            bg_pipe.run(existing_job_id=job_id, **kwargs)
        except Exception as exc:
            bg_db.log_event(f"Background generation stopped: {exc}", "WARNING", "WORKER", job_id)
        finally:
            bg_db.close_thread_conn()

    t = threading.Thread(target=_runner, name=f"sp-job-{job_id}", daemon=True)
    t.start()
    return job_id


def friendly_status_label(status: str) -> str:
    """Map internal workflow states to calm, minimal studio labels."""
    st_up = (status or "").upper()
    mapping = {
        "QUEUED": "Preparing",
        "GENERATING_SCRIPT": "Preparing script",
        "PLANNING_SCENES": "Preparing script",
        "GENERATING_VOICE": "Creating voiceover",
        "COLLECTING_VISUALS": "Collecting visuals",
        "RENDERING": "Editing video",
        "CHECKING_QUALITY": "Checking quality",
        "READY_FOR_REVIEW": "Ready",
        "APPROVED": "Approved",
        "UPLOAD_PENDING": "Scheduled",
        "UPLOADING": "Uploading",
        "UPLOADED_PRIVATE": "Uploaded",
        "SCHEDULED": "Scheduled",
        "PUBLISHED": "Published",
        "PAUSED_WAITING_API": "Paused",
        "PAUSED_WAITING_QUOTA": "Paused",
        "PAUSED_RESOURCES": "Paused",
        "PAUSED": "Paused",
        "REJECTED": "Draft",
        "FAILED": "Failed",
        "CANCELLED": "Draft",
        "COMPLETED": "Ready",
        "RUNNING": "Working",
        "IDLE": "Ready",
        "CONNECTED": "Connected",
        "DISCONNECTED": "Not connected",
        "EXPIRED": "Expired",
    }
    return mapping.get(st_up, st_up.replace("_", " ").title() if st_up else "Draft")


def friendly_status_badge(status: str) -> str:
    label = friendly_status_label(status)
    st_up = (status or "").upper()
    if label in {"Ready", "Approved", "Published", "Connected", "Completed"} or st_up in {"PASS", "HEALTHY"}:
        return f":green-badge[{label}]"
    if label in {"Uploaded", "Scheduled", "Paused", "Working", "Preparing"} or st_up in {"WARNING", "COOLDOWN"}:
        return f":violet-badge[{label}]" if label in {"Uploaded", "Scheduled", "Working"} else f":orange-badge[{label}]"
    if label in {"Failed", "Expired", "Not connected"} or st_up in {"FAIL", "ERROR", "BLOCKED"}:
        return f":red-badge[{label}]"
    return f":gray-badge[{label}]"


def format_status_badge(status: str) -> str:
    st_up = (status or "").upper()
    if st_up in {"PASS", "APPROVED", "PUBLISHED", "READY_FOR_REVIEW", "HEALTHY", "SUCCESS", "COMPLETED", "CONNECTED", "READY", "ONLINE", "ENABLED"}:
        return f":green-badge[{st_up}]"
    if st_up in {"WARNING", "DEGRADED", "COOLDOWN", "SCHEDULED", "UPLOADED_PRIVATE", "QUEUED", "PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES"}:
        return f":orange-badge[{st_up}]"
    if st_up in {"FAIL", "FAILED", "ERROR", "CANCELLED", "BLOCKED", "DISCONNECTED", "OFFLINE", "MISSING"}:
        return f":red-badge[{st_up}]"
    return f":gray-badge[{st_up or 'UNKNOWN'}]"


def safe_read_bytes(path_str: Optional[str]) -> Optional[bytes]:
    if not path_str:
        return None
    p = Path(path_str)
    if p.exists() and p.is_file():
        return p.read_bytes()
    return None
