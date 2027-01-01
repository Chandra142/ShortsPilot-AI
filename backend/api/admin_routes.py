"""Protected Owner / Super-Administrator API (never exposes customer API keys or OAuth tokens)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import psutil
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import AuthContext, require_super_admin
from backend.config import get_backend_settings
from backend.database import get_db
from backend.models import (
    AuditLog,
    GenerationJob,
    Invitation,
    SystemFlag,
    UsageLimit,
    User,
    Video,
    WorkerHeartbeat,
    Workspace,
)
from backend.schemas import AdminFlagsRequest, AdminInviteRequest, AdminWorkspacePatchRequest
from backend.security import generate_token, hash_opaque_token

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _set_flag(db: Session, key: str, value: bool, actor_id: str) -> None:
    row = db.query(SystemFlag).filter(SystemFlag.key == key).first()
    if not row:
        row = SystemFlag(key=key, value_text="true" if value else "false", updated_by=actor_id)
        db.add(row)
    else:
        row.value_text = "true" if value else "false"
        row.updated_by = actor_id


def _get_flag(db: Session, key: str, default: bool) -> bool:
    row = db.query(SystemFlag).filter(SystemFlag.key == key).first()
    return (row.value_text.lower() in {"1", "true", "yes", "on"}) if row else default


@router.get("/overview")
def admin_overview(ctx: AuthContext = Depends(require_super_admin), db: Session = Depends(get_db)):
    s = get_backend_settings()
    workspaces = db.query(Workspace).order_by(Workspace.created_at.desc()).all()
    active_jobs = (
        db.query(GenerationJob)
        .filter(GenerationJob.status.in_(["QUEUED", "GENERATING_SCRIPT", "GENERATING_VOICE", "COLLECTING_VISUALS", "RENDERING", "CHECKING_QUALITY"]))
        .order_by(GenerationJob.updated_at.desc())
        .limit(20)
        .all()
    )
    heartbeats = db.query(WorkerHeartbeat).all()
    audits = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(50).all()
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(str(s.media_root) if s.media_root.exists() else str(s.data_root))

    ws_list = []
    for ws in workspaces:
        lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first()
        vcount = db.query(Video).filter(Video.workspace_id == ws.id).count()
        ws_list.append({
            "id": ws.id,
            "name": ws.name,
            "mode": ws.mode,
            "is_suspended": ws.is_suspended,
            "agent_active": ws.agent_active,
            "video_count": vcount,
            "entitlement_tier": lim.entitlement_tier if lim else "beta",
            "daily_video_limit": lim.daily_video_limit if lim else 2,
            "max_storage_mb": lim.max_storage_mb if lim else 5120,
            "created_at": ws.created_at.isoformat(),
        })

    return {
        "flags": {
            "public_registration_enabled": _get_flag(db, "public_registration_enabled", s.public_registration_enabled),
            "demo_mode_enabled": _get_flag(db, "demo_mode_enabled", s.demo_mode_enabled),
            "global_automation_paused": _get_flag(db, "global_automation_paused", False),
            "emergency_publishing_stop": _get_flag(db, "emergency_publishing_stop", False),
        },
        "resources": {
            "ram_total_mb": round(vm.total / (1024 * 1024), 1),
            "ram_available_mb": round(vm.available / (1024 * 1024), 1),
            "cpu_pct": psutil.cpu_percent(interval=None),
            "disk_free_gb": round(disk.free / (1024**3), 2),
        },
        "workspaces": ws_list,
        "active_jobs": [
            {"id": j.id, "workspace_id": j.workspace_id, "status": j.status, "stage": j.friendly_stage, "progress_pct": j.progress_pct}
            for j in active_jobs
        ],
        "workers": [
            {"worker_id": h.worker_id, "role": h.role, "status": h.status, "last_seen_at": h.last_seen_at.isoformat()}
            for h in heartbeats
        ],
        "audit_logs": [
            {"id": a.id, "action": a.action, "resource": a.resource, "detail": a.detail, "created_at": a.created_at.isoformat()}
            for a in audits
        ],
    }


@router.post("/invites", status_code=201)
def create_invite(body: AdminInviteRequest, ctx: AuthContext = Depends(require_super_admin), db: Session = Depends(get_db)):
    raw_tok = generate_token(24)
    inv = Invitation(
        email=body.email.lower(),
        token_hash=hash_opaque_token(raw_tok),
        role="customer",
        invited_by=ctx.user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=body.expires_days),
    )
    db.add(inv)
    db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="admin.invite_created", resource=body.email.lower()))
    db.commit()
    return {"email": body.email.lower(), "invite_token": raw_tok, "expires_at": inv.expires_at.isoformat()}


@router.patch("/workspaces/{workspace_id}")
def patch_workspace(
    workspace_id: str,
    body: AdminWorkspacePatchRequest,
    ctx: AuthContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    if ws.mode == "owner" and body.is_suspended:
        raise HTTPException(status_code=400, detail="Cannot suspend the owner workspace.")
    if body.is_suspended is not None:
        ws.is_suspended = body.is_suspended
    lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == workspace_id).first()
    if lim:
        if body.daily_video_limit is not None:
            lim.daily_video_limit = body.daily_video_limit
        if body.max_storage_mb is not None:
            lim.max_storage_mb = body.max_storage_mb
    db.add(AuditLog(workspace_id=workspace_id, actor_user_id=ctx.user.id, action="admin.workspace_updated", resource=workspace_id))
    db.commit()
    return {"ok": True}


@router.patch("/flags")
def update_flags(body: AdminFlagsRequest, ctx: AuthContext = Depends(require_super_admin), db: Session = Depends(get_db)):
    updates = body.model_dump(exclude_none=True)
    for k, v in updates.items():
        _set_flag(db, k, bool(v), ctx.user.id)
    db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="admin.flags_updated", resource=",".join(updates.keys())))
    db.commit()
    return {"ok": True, "updated": updates}
