"""Guided 6-step customer onboarding API."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.auth import AuthContext, require_workspace_writer
from backend.database import get_db
from backend.models import AIProviderConfig, AuditLog, PublishingSchedule, YouTubeConnection
from backend.schemas import OnboardingPreferencesRequest

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


@router.get("/status")
def onboarding_status(ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    ws = ctx.workspace
    yt = db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == ws.id).first()
    ai = db.query(AIProviderConfig).filter(AIProviderConfig.workspace_id == ws.id, AIProviderConfig.provider == "gemini").first()
    sched = db.query(PublishingSchedule).filter(PublishingSchedule.workspace_id == ws.id).first()
    return {
        "onboarding_completed": ws.onboarding_completed,
        "onboarding_step": ws.onboarding_step,
        "workspace_name": ws.name,
        "youtube_connected": bool(yt and yt.status == "connected"),
        "youtube_channel": yt.channel_handle or yt.channel_title if yt else "",
        "ai_connected": bool(ai and ai.status == "verified"),
        "ai_key_hint": ai.key_hint if ai else "",
        "language": ws.primary_language,
        "niche_preference": ws.niche_preference,
        "content_style": ws.content_style,
        "timezone": ws.timezone,
        "automation_enabled": bool(sched and sched.automation_enabled),
        "generation_times": [sched.generation_time_1, sched.generation_time_2] if sched else ["08:00", "14:00"],
        "publish_times": [sched.publish_time_1, sched.publish_time_2] if sched else ["12:30", "19:00"],
    }


@router.post("/preferences")
def save_preferences(
    body: OnboardingPreferencesRequest,
    ctx: AuthContext = Depends(require_workspace_writer),
    db: Session = Depends(get_db),
):
    ws = ctx.workspace
    ws.primary_language = body.language if body.language in {"hi", "en"} else "hi"
    ws.niche_preference = body.niche_preference
    ws.content_style = body.content_style
    ws.timezone = body.timezone
    ws.onboarding_step = max(ws.onboarding_step, 5)
    db.commit()
    return {"ok": True, "language": ws.primary_language, "niche_preference": ws.niche_preference, "timezone": ws.timezone}


@router.post("/activate")
def activate_agent(ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    ws = ctx.workspace
    ws.onboarding_completed = True
    ws.onboarding_step = 6
    ws.agent_active = True
    sched = db.query(PublishingSchedule).filter(PublishingSchedule.workspace_id == ws.id).first()
    if sched:
        sched.automation_enabled = True
    db.add(AuditLog(workspace_id=ws.id, actor_user_id=ctx.user.id, action="onboarding.activated", resource=ws.id))
    db.commit()
    return {"ok": True, "agent_active": True, "onboarding_completed": True}
