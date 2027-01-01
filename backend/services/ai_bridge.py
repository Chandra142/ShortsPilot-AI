"""Bridge invoking the existing core/ ShortsPilot AI engine per workspace safely.

Decrypts the workspace's BYOK Gemini key strictly in memory inside the backend/worker.
Never writes customer keys to disk, logs, or frontend responses.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Callable, Optional

import httpx
from sqlalchemy.orm import Session

from backend.config import get_backend_settings
from backend.models import AIProviderConfig, Workspace
from backend.security import decrypt_secret, redact_text
from config import Settings, load_settings


def verify_gemini_api_key(api_key: str) -> tuple[bool, str]:
    """Lightweight read-only Gemini model-list check (consumes zero generation tokens!)."""
    clean = (api_key or "").strip()
    if len(clean) < 15:
        return False, "API key format looks too short."
    try:
        with httpx.Client(timeout=12.0) as client:
            resp = client.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": clean, "pageSize": 5},
            )
        if resp.status_code == 200:
            return True, "Verified Gemini API connectivity."
        if resp.status_code in {400, 401, 403}:
            return False, "Gemini rejected this API key. Check that it is active in Google AI Studio."
        return False, f"Gemini returned HTTP {resp.status_code}. Please retry shortly."
    except Exception as exc:
        return False, f"Could not reach Gemini: {redact_text(str(exc))[:140]}"


def build_workspace_core_settings(db: Session, workspace: Workspace) -> Settings:
    """Build an isolated core `Settings` instance scoped to one workspace's storage & BYOK key."""
    bs = get_backend_settings()
    base = load_settings()
    ws_output = bs.media_root / workspace.id
    ws_temp = bs.temp_root / workspace.id
    ws_cache = bs.cache_root / workspace.id
    ws_db_path = bs.data_root / "workspaces" / f"{workspace.id}.db"
    for p in (ws_output, ws_temp, ws_cache, ws_db_path.parent):
        p.mkdir(parents=True, exist_ok=True)

    ai_cfg = (
        db.query(AIProviderConfig)
        .filter(AIProviderConfig.workspace_id == workspace.id, AIProviderConfig.provider == "gemini")
        .first()
    )
    api_key = decrypt_secret(ai_cfg.encrypted_api_key) if (ai_cfg and ai_cfg.encrypted_api_key) else ""
    if not api_key and workspace.mode == "owner":
        api_key = base.gemini_api_key

    free_confirmed = bool(ai_cfg.free_tier_confirmed) if ai_cfg else (workspace.mode == "owner" and base.gemini_free_tier_confirmed)
    allow_paid = bool(ai_cfg.allow_paid_usage) if ai_cfg else False
    if workspace.mode == "owner" and not bs.allow_paid_api:
        allow_paid = False

    return dataclasses.replace(
        base,
        operating_mode="cloud",
        output_dir=ws_output,
        temp_dir=ws_temp,
        cache_dir=ws_cache,
        database_path=ws_db_path,
        gemini_api_key=api_key,
        gemini_model=(ai_cfg.model_name if ai_cfg else base.gemini_model) or "gemini-3.5-flash-lite",
        gemini_tts_model=(ai_cfg.tts_model_name if ai_cfg else base.gemini_tts_model) or "gemini-3.8-flash-tts",
        tts_voice=(ai_cfg.tts_voice if ai_cfg else base.tts_voice) or "Kore",
        gemini_free_tier_confirmed=free_confirmed,
        allow_paid_api=allow_paid,
        offline_template_enabled=False,
        ollama_enabled=False,
        allow_procedural_fallback=False,
        ffmpeg_threads=bs.ffmpeg_threads,
        max_concurrent_jobs=1,
        timezone=workspace.timezone or bs.default_timezone,
        tts_language=workspace.primary_language or "hi",
    )


def friendly_stage_label(internal_stage: str) -> str:
    mapping = {
        "QUEUED": "Queued",
        "GENERATING_SCRIPT": "Preparing script",
        "PLANNING_SCENES": "Preparing script",
        "GENERATING_VOICE": "Creating narration",
        "COLLECTING_VISUALS": "Collecting visuals",
        "RENDERING": "Editing video",
        "CHECKING_QUALITY": "Checking quality",
        "READY_FOR_REVIEW": "Ready",
        "PAUSED_WAITING_QUOTA": "Paused — waiting for quota reset",
        "PAUSED_WAITING_API": "Paused — waiting for cloud provider",
        "PAUSED_RESOURCES": "Paused — waiting for free memory",
        "CANCELLED": "Cancelled",
        "FAILED": "Needs attention",
    }
    return mapping.get((internal_stage or "").upper(), "Processing")
