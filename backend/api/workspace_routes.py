"""Workspace-isolated customer & owner API routes (strict IDOR prevention + zero secrets exposed)."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session

from backend.auth import AuthContext, get_auth_context, require_workspace_writer
from backend.config import get_backend_settings
from backend.database import get_db
from backend.models import (
    AIProviderConfig,
    AgentDecision,
    AudienceInsight,
    AuditLog,
    CategoryPerformance,
    ContentStrategyHistory,
    GenerationJob,
    PerformanceSnapshot,
    PublishingSchedule,
    Script,
    SeriesEpisode,
    UploadRecord,
    UsageLimit,
    User,
    UserSession,
    Video,
    VideoSeries,
    WorkerHeartbeat,
    Workspace,
    YouTubeConnection,
    gen_id,
)
from backend.schemas import (
    ContactSalesRequest,
    CreateVideoRequest,
    SaveAIProviderRequest,
    ScheduleVideoRequest,
    UpdateScheduleSettingsRequest,
    UpdateVideoMetadataRequest,
)
from backend.security import (
    encrypt_secret,
    mask_credential,
    rate_limiter,
    safe_resolve_under_root,
)
from backend.services.ai_bridge import friendly_stage_label, verify_gemini_api_key
from backend.services.sse import job_progress_sse
from backend.services.youtube_oauth import (
    build_authorization_url,
    disconnect_and_revoke,
    exchange_oauth_callback,
    is_web_oauth_configured,
)
from core.scheduler import (
    compute_next_managed_activity,
    next_available_publish_slot_from_list_utc,
    validate_future_publish_time,
)
from core.series_manager import FICTIONAL_CATEGORIES
from core.topic_generator import CATEGORIES, EXPLORATION_CATEGORIES

router = APIRouter(prefix="/api", tags=["workspace"])


def _ws_date_str(tz_name: str) -> str:
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    return datetime.now(tz).strftime("%Y-%m-%d")


def _allowed_media_roots(ws_id: str) -> list[Path]:
    s = get_backend_settings()
    return [s.media_root / ws_id, s.media_root]


def _serialize_video(db: Session, v: Video) -> dict:
    snap = (
        db.query(PerformanceSnapshot)
        .filter(PerformanceSnapshot.video_id == v.id, PerformanceSnapshot.workspace_id == v.workspace_id)
        .order_by(PerformanceSnapshot.id.desc())
        .first()
    )
    upl = (
        db.query(UploadRecord)
        .filter(UploadRecord.video_id == v.id, UploadRecord.workspace_id == v.workspace_id)
        .order_by(UploadRecord.updated_at.desc())
        .first()
    )
    views_val = snap.views if (snap and snap.privacy_status == "public") else None
    return {
        "id": v.id,
        "title": v.title,
        "description": v.description,
        "hashtags": v.hashtags_json or [],
        "category": v.category,
        "category_label": CATEGORIES.get(v.category, v.category),
        "duration_seconds": round(float(v.duration_seconds or 0.0), 1),
        "status": v.status,
        "quality_status": v.quality_status,
        "part_number": v.part_number,
        "total_parts": v.total_parts,
        "series_id": v.series_id,
        "views": views_val,
        "likes": snap.likes if (snap and snap.privacy_status == "public") else None,
        "privacy_status": snap.privacy_status if snap else None,
        "youtube_video_id": upl.youtube_video_id if upl else None,
        "youtube_url": f"https://www.youtube.com/shorts/{upl.youtube_video_id}" if (upl and upl.youtube_video_id) else None,
        "scheduled_publish_at_utc": upl.scheduled_publish_at_utc.isoformat() if (upl and upl.scheduled_publish_at_utc) else None,
        "has_video_file": bool(v.video_path and Path(v.video_path).exists()),
        "has_cover_file": bool(v.cover_path and Path(v.cover_path).exists()),
        "has_narration_file": bool(v.narration_path and Path(v.narration_path).exists()),
        "sources": v.sources_json or [],
        "quality_report": v.quality_report_json or {},
        "is_offline_demo": v.script_provider == "manual" and v.tts_provider == "espeak",
        "created_at": v.created_at.isoformat(),
    }


@router.post("/contact-sales")
def contact_sales(body: ContactSalesRequest, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    if not rate_limiter.allow(f"sales:{ip}", 5, 60):
        raise HTTPException(status_code=429, detail="Please wait before submitting another inquiry.")
    db.add(AuditLog(action="sales.inquiry", resource=body.email.lower(), detail=f"{body.name} ({body.company})"))
    db.commit()
    return {"ok": True, "message": "Thank you. Your inquiry has been recorded."}


@router.get("/dashboard")
def dashboard_home(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    ws = ctx.workspace
    lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first()
    sched = db.query(PublishingSchedule).filter(PublishingSchedule.workspace_id == ws.id).first()
    yt = db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == ws.id).first()

    daily_limit = lim.daily_video_limit if lim else 2
    today_str = _ws_date_str(ws.timezone)
    today_start_utc = datetime.now(timezone.utc) - timedelta(hours=24)
    gen_today = (
        db.query(GenerationJob)
        .filter(
            GenerationJob.workspace_id == ws.id,
            GenerationJob.status.in_(["READY_FOR_REVIEW", "QUEUED", "GENERATING_SCRIPT", "GENERATING_VOICE", "COLLECTING_VISUALS", "RENDERING", "CHECKING_QUALITY"]),
            GenerationJob.created_at >= today_start_utc,
        )
        .count()
    )
    active_job = (
        db.query(GenerationJob)
        .filter(
            GenerationJob.workspace_id == ws.id,
            GenerationJob.status.in_(["QUEUED", "GENERATING_SCRIPT", "PLANNING_SCENES", "GENERATING_VOICE", "COLLECTING_VISUALS", "RENDERING", "CHECKING_QUALITY"]),
        )
        .order_by(GenerationJob.updated_at.desc())
        .first()
    )
    paused_job = (
        db.query(GenerationJob)
        .filter(
            GenerationJob.workspace_id == ws.id,
            GenerationJob.status.in_(["PAUSED_WAITING_QUOTA", "PAUSED_WAITING_API", "PAUSED_RESOURCES"]),
        )
        .order_by(GenerationJob.updated_at.desc())
        .first()
    )
    if active_job:
        agent_status = "RUNNING"
    elif paused_job:
        agent_status = "PAUSED"
    elif ws.agent_active:
        agent_status = "ACTIVE"
    else:
        agent_status = "IDLE"

    published_count = db.query(Video).filter(Video.workspace_id == ws.id, Video.status == "PUBLISHED").count()
    cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)
    pub_videos = db.query(Video).filter(Video.workspace_id == ws.id, Video.status == "PUBLISHED").all()
    total_views = 0
    has_measured_views = False
    for pv in pub_videos:
        sn = (
            db.query(PerformanceSnapshot)
            .filter(
                PerformanceSnapshot.video_id == pv.id,
                PerformanceSnapshot.privacy_status == "public",
                PerformanceSnapshot.fetched_at >= cutoff_30d,
                PerformanceSnapshot.views.is_not(None),
            )
            .order_by(PerformanceSnapshot.id.desc())
            .first()
        )
        if sn and sn.views is not None:
            total_views += int(sn.views)
            has_measured_views = True

    latest_v = db.query(Video).filter(Video.workspace_id == ws.id).order_by(Video.created_at.desc()).first()
    cat_perfs = (
        db.query(CategoryPerformance)
        .filter(CategoryPerformance.workspace_id == ws.id)
        .order_by(CategoryPerformance.composite_score.desc().nullslast())
        .all()
    )
    mature_total = sum(c.mature_video_count for c in cat_perfs)
    has_signal = mature_total >= 2 and any(c.composite_score is not None for c in cat_perfs)
    best_cat_label = (
        CATEGORIES.get(ws.winning_category, ws.winning_category.replace("_", " ").title())
        if (has_signal and ws.winning_category)
        else "Learning audience interests"
    )
    latest_strat = (
        db.query(ContentStrategyHistory)
        .filter(ContentStrategyHistory.workspace_id == ws.id)
        .order_by(ContentStrategyHistory.id.desc())
        .first()
    )
    insights = (
        db.query(AudienceInsight)
        .filter(AudienceInsight.workspace_id == ws.id)
        .order_by(AudienceInsight.id.desc())
        .limit(4)
        .all()
    )
    nxt = compute_next_managed_activity(
        sched.generation_time_1 if sched else "08:00",
        sched.generation_time_2 if sched else "14:00",
        sched.publish_time_1 if sched else "12:30",
        sched.publish_time_2 if sched else "19:00",
        sched.analytics_sync_time if sched else "22:00",
        ws.timezone,
    )
    return {
        "workspace_name": ws.name,
        "workspace_mode": ws.mode,
        "today_date": today_str,
        "channel_connected": bool(yt and yt.status == "connected"),
        "channel_status": yt.status if yt else "disconnected",
        "channel_handle": (yt.channel_handle or yt.channel_title) if yt else "",
        "channel_error": yt.last_error_summary if (yt and yt.status in {"expired", "revoked"}) else "",
        "agent_status": agent_status,
        "today_generated": f"{min(gen_today, daily_limit)}/{daily_limit}",
        "published_videos": published_count,
        "channel_views_30d": total_views if has_measured_views else None,
        "learning_phase": ws.audience_phase,
        "best_category": best_cat_label,
        "has_learning_signal": has_signal,
        "latest_video": _serialize_video(db, latest_v) if latest_v else None,
        "next_activity": nxt,
        "paused_job": (
            {
                "id": paused_job.id,
                "stage": paused_job.friendly_stage,
                "reason": paused_job.retry_reason,
                "next_retry_at": paused_job.next_retry_at.isoformat() if paused_job.next_retry_at else None,
            }
            if paused_job
            else None
        ),
        "audience_insights": {
            "categories": [
                {
                    "category": c.category,
                    "label": CATEGORIES.get(c.category, c.category),
                    "video_count": c.video_count,
                    "mature_video_count": c.mature_video_count,
                    "median_views": c.median_views,
                    "median_retention_pct": c.median_retention_pct,
                    "composite_score": c.composite_score,
                }
                for c in cat_perfs[:8]
            ],
            "latest_decision_reason": latest_strat.reason if latest_strat else "Collecting baseline performance from diverse categories.",
            "insights": [{"summary": i.summary, "source": i.source} for i in insights],
        },
        "categories_available": [{"key": k, "label": CATEGORIES[k]} for k in EXPLORATION_CATEGORIES],
    }


@router.get("/videos")
def list_videos(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    q = db.query(Video).filter(Video.workspace_id == ctx.workspace.id)
    if status_filter and status_filter != "all":
        q = q.filter(Video.status == status_filter.upper())
    rows = q.order_by(Video.created_at.desc()).limit(100).all()
    return {"videos": [_serialize_video(db, v) for v in rows]}


@router.get("/videos/{video_id}")
def get_video(video_id: str, ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    v = db.query(Video).filter(Video.id == video_id, Video.workspace_id == ctx.workspace.id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Video not found.")
    data = _serialize_video(db, v)
    if v.script_id:
        sc = db.query(Script).filter(Script.id == v.script_id, Script.workspace_id == ctx.workspace.id).first()
        data["script_text"] = sc.body if sc else ""
    return data


@router.get("/videos/{video_id}/media/{kind}")
def stream_video_media(
    video_id: str,
    kind: str,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    """Authenticated media streaming with strict workspace ownership & path-traversal guard."""
    v = db.query(Video).filter(Video.id == video_id, Video.workspace_id == ctx.workspace.id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Video not found.")
    if kind == "video":
        raw_path, media_type, fname = v.video_path, "video/mp4", f"{v.id}.mp4"
    elif kind == "cover":
        raw_path, media_type, fname = v.cover_path, "image/png", f"{v.id}_cover.png"
    elif kind == "audio":
        raw_path, media_type, fname = v.narration_path, "audio/wav", f"{v.id}_narration.wav"
    else:
        raise HTTPException(status_code=400, detail="Unsupported media kind.")
    safe_path = safe_resolve_under_root(raw_path, _allowed_media_roots(ctx.workspace.id))
    if not safe_path:
        raise HTTPException(status_code=404, detail="Media file unavailable.")
    return FileResponse(path=str(safe_path), media_type=media_type, filename=fname)


@router.patch("/videos/{video_id}")
def update_video_metadata(
    video_id: str,
    body: UpdateVideoMetadataRequest,
    ctx: AuthContext = Depends(require_workspace_writer),
    db: Session = Depends(get_db),
):
    v = db.query(Video).filter(Video.id == video_id, Video.workspace_id == ctx.workspace.id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Video not found.")
    v.title = body.title.strip()
    v.description = body.description.strip()
    if body.hashtags:
        v.hashtags_json = [t if t.startswith("#") else f"#{t}" for t in body.hashtags if t.strip()]
    db.commit()
    return _serialize_video(db, v)


@router.post("/videos/{video_id}/approve")
def approve_video(
    video_id: str,
    ctx: AuthContext = Depends(require_workspace_writer),
    db: Session = Depends(get_db),
):
    v = db.query(Video).filter(Video.id == video_id, Video.workspace_id == ctx.workspace.id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Video not found.")
    if v.quality_status == "FAIL":
        raise HTTPException(status_code=400, detail="Cannot approve a video that failed quality verification.")
    v.status = "APPROVED"
    v.approved_at = datetime.now(timezone.utc)
    db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="video.approved", resource=v.id))
    db.commit()
    return _serialize_video(db, v)


@router.post("/videos/{video_id}/schedule")
def schedule_video(
    video_id: str,
    body: ScheduleVideoRequest,
    ctx: AuthContext = Depends(require_workspace_writer),
    db: Session = Depends(get_db),
):
    if not body.confirm_approval:
        raise HTTPException(status_code=400, detail="Explicit confirmation required before uploading or scheduling.")
    v = db.query(Video).filter(Video.id == video_id, Video.workspace_id == ctx.workspace.id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Video not found.")
    if v.status not in {"APPROVED", "UPLOADED_PRIVATE"}:
        raise HTTPException(status_code=400, detail="Approve the video before scheduling upload.")
    if v.quality_status == "FAIL":
        raise HTTPException(status_code=400, detail="Cannot publish a video with quality check failures.")
    if v.series_id and v.part_number and v.part_number > 1:
        prev = (
            db.query(SeriesEpisode)
            .filter(SeriesEpisode.series_id == v.series_id, SeriesEpisode.episode_number == v.part_number - 1)
            .first()
        )
        if prev and prev.status not in {"UPLOADED", "SCHEDULED", "PUBLISHED"}:
            raise HTTPException(status_code=400, detail=f"Schedule Part {v.part_number - 1} before Part {v.part_number}.")
    yt = db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == ctx.workspace.id).first()
    if not yt or yt.status != "connected":
        raise HTTPException(status_code=400, detail="Connect your YouTube channel in Settings first.")

    sched = db.query(PublishingSchedule).filter(PublishingSchedule.workspace_id == ctx.workspace.id).first()
    pub_times = [sched.publish_time_1, sched.publish_time_2] if sched else ["12:30", "19:00"]
    slot_utc_str = body.scheduled_publish_at_utc
    if not slot_utc_str and body.visibility == "scheduled":
        existing_sched = db.query(UploadRecord).filter(
            UploadRecord.workspace_id == ctx.workspace.id,
            UploadRecord.status == "SCHEDULED",
            UploadRecord.scheduled_publish_at_utc.is_not(None),
        ).all()
        occupied = {r.scheduled_publish_at_utc.strftime("%Y-%m-%dT%H:%M:%SZ") for r in existing_sched if r.scheduled_publish_at_utc}
        slot_utc_str = next_available_publish_slot_from_list_utc(pub_times, ctx.workspace.timezone, occupied_utc_isos=occupied)
    if slot_utc_str:
        ok, msg = validate_future_publish_time(slot_utc_str)
        if not ok:
            raise HTTPException(status_code=400, detail=msg)

    idem = f"yt_upload:{v.id}"
    upl = db.query(UploadRecord).filter(UploadRecord.idempotency_key == idem).first()
    if upl and upl.status in {"SCHEDULED", "PUBLISHED"}:
        return {"status": "SKIPPED_ALREADY_SCHEDULED", "youtube_video_id": upl.youtube_video_id}
    if not upl:
        upl = UploadRecord(
            workspace_id=ctx.workspace.id,
            video_id=v.id,
            idempotency_key=idem,
            visibility="private",
            status="UPLOAD_PENDING",
        )
        db.add(upl)
    upl.scheduled_publish_at_utc = datetime.fromisoformat(slot_utc_str.replace("Z", "+00:00")) if slot_utc_str else None
    upl.status = "UPLOAD_PENDING"
    upl.error_message = ""
    if upl.youtube_video_id and slot_utc_str:
        detail_msg = f"Queued videos.update publishAt={slot_utc_str}"
    elif slot_utc_str:
        detail_msg = f"Queued videos.insert publishAt={slot_utc_str}"
    else:
        detail_msg = "Queued private videos.insert"
    db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="video.queued_for_youtube", resource=v.id, detail=detail_msg))
    db.commit()
    return {
        "status": upl.status,
        "scheduled_publish_at_utc": slot_utc_str,
        "message": "Queued for YouTube upload/scheduling by background worker.",
    }


@router.delete("/videos/{video_id}")
def delete_video(
    video_id: str,
    confirm: bool = Query(default=False),
    ctx: AuthContext = Depends(require_workspace_writer),
    db: Session = Depends(get_db),
):
    if not confirm:
        raise HTTPException(status_code=400, detail="Confirmation flag required to delete a video.")
    v = db.query(Video).filter(Video.id == video_id, Video.workspace_id == ctx.workspace.id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Video not found.")
    if v.output_dir:
        s = get_backend_settings()
        target = Path(v.output_dir).resolve()
        ws_root = (s.media_root / ctx.workspace.id).resolve()
        if ws_root in target.parents and target.exists():
            shutil.rmtree(target, ignore_errors=True)
    db.delete(v)
    db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="video.deleted", resource=video_id))
    db.commit()
    return {"ok": True}


@router.post("/jobs", status_code=202)
def create_generation_job(
    body: CreateVideoRequest,
    ctx: AuthContext = Depends(require_workspace_writer),
    db: Session = Depends(get_db),
):
    ws = ctx.workspace
    lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first()
    daily_cap = lim.daily_video_limit if lim else 2
    recent_count = (
        db.query(GenerationJob)
        .filter(
            GenerationJob.workspace_id == ws.id,
            GenerationJob.created_at >= datetime.now(timezone.utc) - timedelta(hours=24),
            GenerationJob.status != "CANCELLED",
        )
        .count()
    )
    if recent_count >= daily_cap:
        raise HTTPException(status_code=429, detail=f"Daily generation limit ({daily_cap}) reached for this workspace.")

    series_id = None
    part_number = None
    total_parts = None
    if body.format_type in {"two_part", "three_part"}:
        total_parts = 3 if body.format_type == "three_part" else 2
        part_number = 1
        base_title = body.topic.strip() or CATEGORIES.get(body.category, "Motivational Series")
        ser = VideoSeries(
            workspace_id=ws.id,
            title=base_title,
            category=body.category if body.category != "auto" else "student_motivation",
            format_type=body.format_type,
            is_fictional=bool(body.is_fictional or body.category in FICTIONAL_CATEGORIES),
            planned_total_episodes=total_parts,
        )
        db.add(ser)
        db.flush()
        for ep_n in range(1, total_parts + 1):
            db.add(SeriesEpisode(workspace_id=ws.id, series_id=ser.id, episode_number=ep_n, topic_text=f"{base_title} — Part {ep_n}"))
        series_id = ser.id

    job = GenerationJob(
        workspace_id=ws.id,
        mode="semi_auto" if body.topic.strip() else "autonomous",
        status="QUEUED",
        stage="QUEUED",
        friendly_stage="Queued",
        progress_pct=0.0,
        topic_text=body.topic.strip(),
        category=body.category,
        language=body.language if body.language in {"hi", "en"} else "hi",
        format_type=body.format_type,
        params_json={"content_style": body.content_style, "series_id": series_id, "part_number": part_number, "total_parts": total_parts, "is_fictional": body.is_fictional},
    )
    db.add(job)
    db.add(AuditLog(workspace_id=ws.id, actor_user_id=ctx.user.id, action="job.queued", resource=job.id))
    db.commit()
    dispatched = _trigger_github_worker()
    return {
        "job_id": job.id,
        "status": job.status,
        "stage": job.friendly_stage,
        "cloud_worker_dispatched": dispatched,
    }


def _trigger_github_worker() -> bool:
    """Optionally trigger GitHub Actions render-worker.yml immediately when configured on Render."""
    s = get_backend_settings()
    if not s.cloud_worker_configured:
        return False
    url = f"https://api.github.com/repos/{s.github_repo}/actions/workflows/{s.github_worker_workflow}/dispatches"
    try:
        resp = httpx.post(
            url,
            headers={
                "Authorization": f"Bearer {s.github_dispatch_token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            json={"ref": s.github_worker_ref},
            timeout=6.0,
        )
        return resp.status_code in {200, 201, 204}
    except Exception:
        return False


@router.get("/jobs")
def list_jobs(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    s = get_backend_settings()
    rows = db.query(GenerationJob).filter(GenerationJob.workspace_id == ctx.workspace.id).order_by(GenerationJob.created_at.desc()).limit(25).all()
    window_minutes = 20 if s.cloud_worker_configured else 2
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    latest_worker = (
        db.query(WorkerHeartbeat)
        .filter(WorkerHeartbeat.role == "worker")
        .order_by(WorkerHeartbeat.last_seen_at.desc())
        .first()
    )
    last_seen = None
    worker_online = False
    if latest_worker and latest_worker.last_seen_at:
        ls = latest_worker.last_seen_at
        if ls.tzinfo is None:
            ls = ls.replace(tzinfo=timezone.utc)
        last_seen = ls.isoformat()
        worker_online = ls >= cutoff
    return {
        "worker_online": worker_online,
        "cloud_worker_configured": s.cloud_worker_configured,
        "worker_last_seen_at": last_seen,
        "jobs": [
            {
                "id": j.id,
                "status": j.status,
                "stage": j.friendly_stage,
                "progress_pct": j.progress_pct,
                "topic": j.topic_text,
                "category": j.category,
                "video_id": j.video_id,
                "retry_reason": j.retry_reason,
                "next_retry_at": j.next_retry_at.isoformat() if j.next_retry_at else None,
                "created_at": j.created_at.isoformat(),
            }
            for j in rows
        ]
    }


@router.get("/jobs/{job_id}/events")
async def stream_job_events(job_id: str, ctx: AuthContext = Depends(get_auth_context)):
    return StreamingResponse(
        job_progress_sse(job_id, ctx.workspace.id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    j = db.query(GenerationJob).filter(GenerationJob.id == job_id, GenerationJob.workspace_id == ctx.workspace.id).first()
    if not j:
        raise HTTPException(status_code=404, detail="Job not found.")
    j.cancel_requested = True
    if j.status == "QUEUED":
        j.status = "CANCELLED"
        j.friendly_stage = "Cancelled"
    db.commit()
    return {"ok": True, "status": j.status}


@router.get("/schedule")
def get_schedule(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    ws = ctx.workspace
    sched = db.query(PublishingSchedule).filter(PublishingSchedule.workspace_id == ws.id).first()
    lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first()
    upcoming_eps = (
        db.query(SeriesEpisode, VideoSeries)
        .join(VideoSeries, SeriesEpisode.series_id == VideoSeries.id)
        .filter(SeriesEpisode.workspace_id == ws.id, SeriesEpisode.status.in_(["PENDING", "GENERATED"]))
        .order_by(SeriesEpisode.episode_number.asc())
        .limit(10)
        .all()
    )
    upcoming_vids = db.query(Video).filter(Video.workspace_id == ws.id, Video.status.in_(["APPROVED", "SCHEDULED"])).order_by(Video.created_at.asc()).limit(10).all()
    nxt = compute_next_managed_activity(
        sched.generation_time_1 if sched else "08:00",
        sched.generation_time_2 if sched else "14:00",
        sched.publish_time_1 if sched else "12:30",
        sched.publish_time_2 if sched else "19:00",
        sched.analytics_sync_time if sched else "22:00",
        ws.timezone,
    )
    return {
        "automation_enabled": bool(sched and sched.automation_enabled),
        "generation_time_1": sched.generation_time_1 if sched else "08:00",
        "generation_time_2": sched.generation_time_2 if sched else "14:00",
        "publish_time_1": sched.publish_time_1 if sched else "12:30",
        "publish_time_2": sched.publish_time_2 if sched else "19:00",
        "analytics_sync_time": sched.analytics_sync_time if sched else "22:00",
        "daily_video_limit": lim.daily_video_limit if lim else 2,
        "daily_publish_limit": lim.daily_publish_limit if lim else 2,
        "review_required_before_publish": ws.review_required_before_publish,
        "audience_learning_enabled": ws.audience_learning_enabled,
        "allow_content_series": ws.allow_content_series,
        "locked_category": ws.locked_category or "auto",
        "timezone": ws.timezone,
        "next_activity": nxt,
        "upcoming_videos": [_serialize_video(db, v) for v in upcoming_vids],
        "upcoming_episodes": [
            {"series_title": s.title, "episode_number": e.episode_number, "total": s.planned_total_episodes, "topic": e.topic_text, "status": e.status, "is_fictional": s.is_fictional}
            for e, s in upcoming_eps
        ],
    }


@router.patch("/schedule")
def update_schedule(
    body: UpdateScheduleSettingsRequest,
    ctx: AuthContext = Depends(require_workspace_writer),
    db: Session = Depends(get_db),
):
    ws = ctx.workspace
    sched = db.query(PublishingSchedule).filter(PublishingSchedule.workspace_id == ws.id).first()
    if not sched:
        sched = PublishingSchedule(workspace_id=ws.id)
        db.add(sched)
    lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first()

    for field in ("automation_enabled", "generation_time_1", "generation_time_2", "publish_time_1", "publish_time_2", "analytics_sync_time"):
        val = getattr(body, field)
        if val is not None:
            setattr(sched, field, val)
    if body.daily_video_limit is not None and lim:
        lim.daily_video_limit = min(body.daily_video_limit, 4)
    if body.daily_publish_limit is not None and lim:
        lim.daily_publish_limit = min(body.daily_publish_limit, 4)
    if body.review_required_before_publish is not None:
        ws.review_required_before_publish = body.review_required_before_publish
    if body.audience_learning_enabled is not None:
        ws.audience_learning_enabled = body.audience_learning_enabled
    if body.allow_content_series is not None:
        ws.allow_content_series = body.allow_content_series
    if body.locked_category is not None:
        ws.locked_category = None if body.locked_category in {"", "auto"} else body.locked_category
    db.commit()
    return {"ok": True}


@router.get("/settings")
def get_settings_view(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    ws = ctx.workspace
    yt = db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == ws.id).first()
    ai = db.query(AIProviderConfig).filter(AIProviderConfig.workspace_id == ws.id, AIProviderConfig.provider == "gemini").first()
    lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first()
    return {
        "account": {"email": ctx.user.email, "full_name": ctx.user.full_name, "role": ctx.user.role},
        "workspace": {"id": ws.id, "name": ws.name, "mode": ws.mode, "timezone": ws.timezone, "language": ws.primary_language, "niche_preference": ws.niche_preference},
        "youtube": {
            "configured": is_web_oauth_configured(),
            "status": yt.status if yt else "disconnected",
            "channel_title": yt.channel_title if yt else "",
            "channel_handle": yt.channel_handle if yt else "",
            "scopes": yt.scopes_json if yt else [],
            "error": yt.last_error_summary if yt else "",
        },
        "ai_provider": {
            "provider": "gemini",
            "status": ai.status if ai else "unconfigured",
            "key_hint": ai.key_hint if ai else "",
            "free_tier_confirmed": bool(ai and ai.free_tier_confirmed),
            "allow_paid_usage": bool(ai and ai.allow_paid_usage),
            "tts_voice": ai.tts_voice if ai else "Kore",
            "last_error": ai.last_error_summary if ai else "",
        },
        "limits": {
            "entitlement_tier": lim.entitlement_tier if lim else "beta",
            "daily_video_limit": lim.daily_video_limit if lim else 2,
            "max_llm_requests_per_day": lim.max_llm_requests_per_day if lim else 15,
            "max_tts_requests_per_day": lim.max_tts_requests_per_day if lim else 10,
            "max_storage_mb": lim.max_storage_mb if lim else 5120,
            "allow_paid_api": bool(lim and lim.allow_paid_api),
        },
    }


@router.post("/settings/ai-provider")
def save_ai_provider(
    body: SaveAIProviderRequest,
    ctx: AuthContext = Depends(require_workspace_writer),
    db: Session = Depends(get_db),
):
    ok, msg = verify_gemini_api_key(body.api_key)
    cfg = (
        db.query(AIProviderConfig)
        .filter(AIProviderConfig.workspace_id == ctx.workspace.id, AIProviderConfig.provider == "gemini")
        .first()
    )
    if not cfg:
        cfg = AIProviderConfig(workspace_id=ctx.workspace.id, provider="gemini")
        db.add(cfg)
    cfg.encrypted_api_key = encrypt_secret(body.api_key.strip())
    cfg.key_hint = mask_credential(body.api_key.strip())
    cfg.free_tier_confirmed = body.free_tier_confirmed
    cfg.allow_paid_usage = bool(body.allow_paid_usage and ctx.workspace.mode != "owner")
    cfg.tts_voice = body.tts_voice
    cfg.status = "verified" if ok else "error"
    cfg.last_verified_at = datetime.now(timezone.utc) if ok else None
    cfg.last_error_summary = "" if ok else msg
    ctx.workspace.onboarding_step = max(ctx.workspace.onboarding_step, 4)
    db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="ai_provider.updated", resource="gemini", detail=cfg.status))
    db.commit()
    return {"verified": ok, "status": cfg.status, "key_hint": cfg.key_hint, "message": msg}


@router.delete("/settings/ai-provider")
def delete_ai_provider(ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    cfg = db.query(AIProviderConfig).filter(AIProviderConfig.workspace_id == ctx.workspace.id, AIProviderConfig.provider == "gemini").first()
    if cfg:
        db.delete(cfg)
        db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="ai_provider.deleted", resource="gemini"))
        db.commit()
    return {"ok": True}


@router.post("/settings/youtube/connect")
def youtube_connect_start(ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    try:
        return build_authorization_url(db, workspace_id=ctx.workspace.id, user_id=ctx.user.id, redirect_after="/app/settings")
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/settings/youtube/callback")
def youtube_connect_callback(code: str = "", state: str = "", db: Session = Depends(get_db)):
    s = get_backend_settings()
    if not code or not state:
        return RedirectResponse(f"{s.public_app_url}/app/settings?youtube=error")
    try:
        res = exchange_oauth_callback(db, code=code, state=state)
        return RedirectResponse(f"{s.public_app_url}{res['redirect_after']}?youtube=connected")
    except Exception:
        return RedirectResponse(f"{s.public_app_url}/app/settings?youtube=error")


@router.post("/settings/youtube/disconnect")
def youtube_disconnect(ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    disconnect_and_revoke(db, ctx.workspace.id)
    db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="youtube.disconnected", resource=ctx.workspace.id))
    db.commit()
    return {"ok": True}


@router.get("/settings/export")
def export_workspace_data(ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    """Export workspace records safely — never includes encrypted tokens or API keys."""
    ws = ctx.workspace
    videos = db.query(Video).filter(Video.workspace_id == ws.id).all()
    scripts = db.query(Script).filter(Script.workspace_id == ws.id).all()
    series = db.query(VideoSeries).filter(VideoSeries.workspace_id == ws.id).all()
    decisions = db.query(AgentDecision).filter(AgentDecision.workspace_id == ws.id).all()
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "workspace": {"id": ws.id, "name": ws.name, "timezone": ws.timezone, "audience_phase": ws.audience_phase},
        "videos": [{"id": v.id, "title": v.title, "category": v.category, "status": v.status, "created_at": v.created_at.isoformat()} for v in videos],
        "scripts": [{"id": sc.id, "topic": sc.topic_text, "body": sc.body} for sc in scripts],
        "series": [{"id": sr.id, "title": sr.title, "category": sr.category, "status": sr.status} for sr in series],
        "decisions": [{"type": d.decision_type, "value": d.chosen_value, "reason": d.reason} for d in decisions],
    }


@router.get("/settings/export/xlsx")
def export_workspace_xlsx(ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    """Export workspace records as a multi-sheet Microsoft Excel (.xlsx) workbook.

    Security: excludes all encrypted tokens/API keys and neutralizes spreadsheet formula injection.
    """
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    def _safe_cell(val: object) -> object:
        if val is None or isinstance(val, (int, float, bool)):
            return val
        txt = str(val)
        if txt and txt[0] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + txt
        return txt[:32000]

    def _add_sheet(wb: Workbook, title: str, headers: list[str], rows: list[list[object]], *, first: bool = False) -> None:
        ws_sheet = wb.active if first else wb.create_sheet(title=title)
        ws_sheet.title = title
        header_fill = PatternFill(start_color="7C5CFF", end_color="7C5CFF", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        ws_sheet.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws_sheet.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
        for row in rows:
            ws_sheet.append([_safe_cell(c) for c in row])
        for col in ws_sheet.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws_sheet.column_dimensions[col[0].column_letter].width = min(48, max(12, max_len + 2))
        ws_sheet.freeze_panes = "A2"

    ws = ctx.workspace
    lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first()
    videos = db.query(Video).filter(Video.workspace_id == ws.id).order_by(Video.created_at.desc()).all()
    scripts = db.query(Script).filter(Script.workspace_id == ws.id).order_by(Script.created_at.desc()).all()
    series = db.query(VideoSeries).filter(VideoSeries.workspace_id == ws.id).order_by(VideoSeries.created_at.desc()).all()
    decisions = db.query(AgentDecision).filter(AgentDecision.workspace_id == ws.id).order_by(AgentDecision.id.desc()).all()

    wb = Workbook()
    _add_sheet(
        wb, "Workspace",
        ["Field", "Value"],
        [
            ["Workspace Name", ws.name],
            ["Mode", ws.mode],
            ["Timezone", ws.timezone],
            ["Language", ws.primary_language],
            ["Learning Phase", ws.audience_phase],
            ["Plan Tier", lim.entitlement_tier if lim else "beta"],
            ["Daily Video Limit", lim.daily_video_limit if lim else 2],
            ["Exported At (UTC)", datetime.now(timezone.utc).isoformat()],
        ],
        first=True,
    )

    video_rows: list[list[object]] = []
    for v in videos:
        snap = (
            db.query(PerformanceSnapshot)
            .filter(PerformanceSnapshot.video_id == v.id, PerformanceSnapshot.workspace_id == ws.id)
            .order_by(PerformanceSnapshot.id.desc())
            .first()
        )
        upl = (
            db.query(UploadRecord)
            .filter(UploadRecord.video_id == v.id, UploadRecord.workspace_id == ws.id)
            .order_by(UploadRecord.updated_at.desc())
            .first()
        )
        pub_views = snap.views if (snap and snap.privacy_status == "public") else None
        pub_likes = snap.likes if (snap and snap.privacy_status == "public") else None
        video_rows.append([
            v.title,
            CATEGORIES.get(v.category, v.category),
            v.status,
            v.quality_status,
            round(float(v.duration_seconds or 0.0), 1),
            pub_views,
            pub_likes,
            f"{v.part_number}/{v.total_parts}" if v.part_number and v.total_parts else "",
            upl.youtube_video_id if upl else "",
            v.created_at.isoformat(),
        ])
    _add_sheet(
        wb, "Videos",
        ["Title", "Category", "Status", "Quality", "Duration (s)", "Views (Public)", "Likes (Public)", "Series Episode", "YouTube Video ID", "Created At (UTC)"],
        video_rows,
    )
    _add_sheet(
        wb, "Scripts",
        ["Topic", "Category", "Hook", "Script", "Takeaway", "Ending", "Provider", "Created At (UTC)"],
        [[s.topic_text, CATEGORIES.get(s.category, s.category), s.hook, s.body, s.practical_takeaway, s.ending, s.provider, s.created_at.isoformat()] for s in scripts],
    )
    _add_sheet(
        wb, "Series",
        ["Title", "Category", "Format", "Fictional", "Planned Episodes", "Status"],
        [[sr.title, CATEGORIES.get(sr.category, sr.category), sr.format_type, "Yes" if sr.is_fictional else "No", sr.planned_total_episodes, sr.status] for sr in series],
    )
    _add_sheet(
        wb, "Decisions",
        ["Decision Type", "Chosen Value", "Reason", "Created At (UTC)"],
        [[d.decision_type, d.chosen_value, d.reason, d.created_at.isoformat()] for d in decisions],
    )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"shortspilot_export_{_ws_date_str(ws.timezone)}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/settings/account")
def delete_own_account(response: Response, ctx: AuthContext = Depends(require_workspace_writer), db: Session = Depends(get_db)):
    if ctx.workspace.mode == "owner" or ctx.user.role == "super_admin":
        raise HTTPException(status_code=400, detail="Owner administrator account cannot be self-deleted.")
    s = get_backend_settings()
    disconnect_and_revoke(db, ctx.workspace.id)
    user = db.query(User).filter(User.id == ctx.user.id).first()
    ws = db.query(Workspace).filter(Workspace.id == ctx.workspace.id).first()
    if ws:
        db.delete(ws)
    if user:
        db.delete(user)
    db.commit()
    response.delete_cookie(s.session_cookie_name, path="/")
    response.delete_cookie(s.csrf_cookie_name, path="/")
    return {"ok": True}
