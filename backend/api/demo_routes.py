"""Isolated read-only Demo Mode API — zero access to production data, secrets, FFmpeg, or APIs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.config import get_backend_settings
from backend.database import get_db
from backend.models import (
    AgentDecision,
    AudienceInsight,
    CategoryPerformance,
    PublishingSchedule,
    SystemFlag,
    Video,
    VideoSeries,
    Workspace,
)

router = APIRouter(prefix="/api/demo", tags=["demo"])


def _get_demo_workspace(db: Session) -> Workspace:
    s = get_backend_settings()
    flag = db.query(SystemFlag).filter(SystemFlag.key == "demo_mode_enabled").first()
    enabled = (flag.value_text.lower() in {"1", "true", "yes", "on"}) if flag else s.demo_mode_enabled
    if not enabled:
        raise HTTPException(status_code=403, detail="Demo mode is currently disabled by the administrator.")
    ws = db.query(Workspace).filter(Workspace.mode == "demo").first()
    if not ws:
        raise HTTPException(status_code=404, detail="Demo workspace has not been seeded yet.")
    return ws


@router.get("/overview")
def demo_overview(db: Session = Depends(get_db)):
    ws = _get_demo_workspace(db)
    videos = db.query(Video).filter(Video.workspace_id == ws.id, Video.is_demo.is_(True)).order_by(Video.created_at.desc()).all()
    cat_rows = (
        db.query(CategoryPerformance)
        .filter(CategoryPerformance.workspace_id == ws.id)
        .order_by(CategoryPerformance.composite_score.desc().nullslast())
        .all()
    )
    insights = db.query(AudienceInsight).filter(AudienceInsight.workspace_id == ws.id).order_by(AudienceInsight.id.desc()).limit(4).all()
    decisions = db.query(AgentDecision).filter(AgentDecision.workspace_id == ws.id).order_by(AgentDecision.id.desc()).limit(4).all()
    series_rows = db.query(VideoSeries).filter(VideoSeries.workspace_id == ws.id, VideoSeries.is_demo.is_(True)).all()
    sched = db.query(PublishingSchedule).filter(PublishingSchedule.workspace_id == ws.id).first()

    return {
        "is_demo": True,
        "demo_notice": "Simulated demonstration data — actions are sandboxed and never touch real channels or APIs.",
        "workspace_name": ws.name,
        "channel_handle": "@DemoCreatorStudio",
        "agent_status": "ACTIVE (SIMULATED)",
        "today_generated": "2/2",
        "published_count": sum(1 for v in videos if v.status == "PUBLISHED"),
        "channel_views_30d": 14820,
        "learning_phase": ws.audience_phase,
        "best_category": ws.winning_category or "Student Motivation",
        "videos": [
            {
                "id": v.id,
                "title": v.title,
                "category": v.category,
                "duration_seconds": v.duration_seconds,
                "status": v.status,
                "views": 4210 if idx == 0 else (3150 if idx == 1 else (2890 if idx == 2 else 4570)),
                "part_number": v.part_number,
                "total_parts": v.total_parts,
                "created_at": v.created_at.isoformat(),
                "is_demo": True,
            }
            for idx, v in enumerate(videos)
        ],
        "categories": [
            {
                "category": c.category,
                "video_count": c.video_count,
                "mature_video_count": c.mature_video_count,
                "median_views": c.median_views,
                "median_retention_pct": c.median_retention_pct,
                "composite_score": c.composite_score,
            }
            for c in cat_rows
        ],
        "insights": [{"summary": i.summary, "source": i.source} for i in insights],
        "decisions": [{"type": d.decision_type, "value": d.chosen_value, "reason": d.reason} for d in decisions],
        "series": [
            {
                "id": sr.id,
                "title": sr.title,
                "category": sr.category,
                "planned_total_episodes": sr.planned_total_episodes,
                "is_fictional": sr.is_fictional,
                "status": sr.status,
            }
            for sr in series_rows
        ],
        "schedule": {
            "automation_enabled": True,
            "generation_time_1": sched.generation_time_1 if sched else "08:00",
            "generation_time_2": sched.generation_time_2 if sched else "14:00",
            "publish_time_1": sched.publish_time_1 if sched else "12:30",
            "publish_time_2": sched.publish_time_2 if sched else "19:00",
            "analytics_sync_time": sched.analytics_sync_time if sched else "22:00",
        },
    }


@router.post("/simulate-create")
def demo_simulate_create():
    """Sandboxed simulation — never writes jobs, touches FFmpeg, or consumes real API quota."""
    return {
        "is_demo": True,
        "status": "SIMULATED",
        "message": "In Demo Mode, video generation is simulated. Sign in or request an invite to run your real AI studio.",
        "stages": [
            "Preparing script",
            "Creating narration",
            "Collecting visuals",
            "Editing video",
            "Checking quality",
            "Ready",
        ],
    }
