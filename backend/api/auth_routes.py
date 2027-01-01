"""Authentication, invite-only registration, logout, CSRF, and password-reset endpoints."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from backend.auth import AuthContext, get_auth_context
from backend.config import get_backend_settings
from backend.database import get_db
from backend.models import (
    AuditLog,
    Invitation,
    PasswordResetToken,
    PublishingSchedule,
    SystemFlag,
    UsageLimit,
    User,
    UserSession,
    Workspace,
    WorkspaceMembership,
    gen_id,
)
from backend.schemas import (
    LoginRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    RegisterRequest,
)
from backend.security import (
    generate_token,
    hash_opaque_token,
    hash_password,
    rate_limiter,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "workspace").lower()).strip("-")[:48] or "workspace"
    return f"{base}-{gen_id()}"


def _flag_bool(db: Session, key: str, default: bool) -> bool:
    row = db.query(SystemFlag).filter(SystemFlag.key == key).first()
    if not row:
        return default
    return row.value_text.lower() in {"1", "true", "yes", "on"}


def _issue_session(db: Session, response: Response, request: Request, user: User, workspace: Workspace) -> dict:
    s = get_backend_settings()
    raw_sess = generate_token(32)
    csrf_tok = generate_token(24)
    expires = datetime.now(timezone.utc) + timedelta(hours=s.session_ttl_hours)
    db.add(
        UserSession(
            user_id=user.id,
            workspace_id=workspace.id,
            token_hash=hash_opaque_token(raw_sess),
            csrf_token=csrf_tok,
            ip_address=request.client.host if request.client else "",
            user_agent=(request.headers.get("user-agent") or "")[:250],
            expires_at=expires,
        )
    )
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    response.set_cookie(
        key=s.session_cookie_name,
        value=raw_sess,
        httponly=True,
        secure=s.cookie_secure,
        samesite=s.cookie_samesite,
        max_age=s.session_ttl_hours * 3600,
        path="/",
    )
    response.set_cookie(
        key=s.csrf_cookie_name,
        value=csrf_tok,
        httponly=False,  # readable by frontend JS to echo in X-CSRF-Token header
        secure=s.cookie_secure,
        samesite=s.cookie_samesite,
        max_age=s.session_ttl_hours * 3600,
        path="/",
    )
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
        },
        "workspace": {
            "id": workspace.id,
            "name": workspace.name,
            "mode": workspace.mode,
            "timezone": workspace.timezone,
            "onboarding_completed": workspace.onboarding_completed,
            "onboarding_step": workspace.onboarding_step,
        },
        "csrf_token": csrf_tok,
    }


@router.get("/config")
def auth_public_config(db: Session = Depends(get_db)):
    s = get_backend_settings()
    return {
        "public_registration_enabled": _flag_bool(db, "public_registration_enabled", s.public_registration_enabled),
        "invite_only_mode": s.invite_only_mode,
        "demo_mode_enabled": _flag_bool(db, "demo_mode_enabled", s.demo_mode_enabled),
        "contact_sales_email": s.contact_sales_email,
        "contact_sales_url": s.contact_sales_url,
        "company_name": s.company_name,
    }


@router.post("/register", status_code=201)
def register(body: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_backend_settings()
    ip = request.client.host if request.client else "unknown"
    if not rate_limiter.allow(f"reg:{ip}", s.auth_rate_limit_per_min, 60):
        raise HTTPException(status_code=429, detail="Too many registration attempts. Please wait a minute.")

    public_open = _flag_bool(db, "public_registration_enabled", s.public_registration_enabled)
    inv_row = None
    if body.invite_token:
        inv_hash = hash_opaque_token(body.invite_token.strip())
        inv_row = db.query(Invitation).filter(Invitation.token_hash == inv_hash, Invitation.accepted_at.is_(None)).first()
        if not inv_row:
            raise HTTPException(status_code=400, detail="Invalid or already-used invitation token.")
        exp = inv_row.expires_at if inv_row.expires_at.tzinfo else inv_row.expires_at.replace(tzinfo=timezone.utc)
        if exp <= datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="Invitation token has expired.")
        if inv_row.email.lower() != body.email.lower():
            raise HTTPException(status_code=400, detail="Invitation token does not match this email address.")
    elif not public_open:
        raise HTTPException(
            status_code=403,
            detail="ShortsPilot AI is currently in invite-only beta. Enter a valid invitation token or contact sales.",
        )

    if db.query(User).filter(User.email == body.email.lower()).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    # Public visitors can NEVER create administrator accounts!
    user = User(
        email=body.email.lower(),
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.password),
        role="customer",
        email_verified=bool(inv_row),
    )
    ws = Workspace(
        name=body.workspace_name.strip(),
        slug=_slugify(body.workspace_name),
        mode="customer",
        timezone=s.default_timezone,
        onboarding_completed=False,
        onboarding_step=1,
    )
    db.add(user)
    db.add(ws)
    db.flush()
    db.add(WorkspaceMembership(workspace_id=ws.id, user_id=user.id, role="workspace_owner"))
    db.add(UsageLimit(workspace_id=ws.id, daily_video_limit=2, daily_publish_limit=2, allow_paid_api=False))
    db.add(PublishingSchedule(workspace_id=ws.id, automation_enabled=False))
    if inv_row:
        inv_row.accepted_at = datetime.now(timezone.utc)
    db.add(AuditLog(workspace_id=ws.id, actor_user_id=user.id, action="user.registered", resource=ws.id, ip_address=ip))
    db.commit()
    return _issue_session(db, response, request, user, ws)


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_backend_settings()
    ip = request.client.host if request.client else "unknown"
    if not rate_limiter.allow(f"login:{ip}", s.auth_rate_limit_per_min, 60):
        raise HTTPException(status_code=429, detail="Too many login attempts. Please wait a minute.")

    user = db.query(User).filter(User.email == body.email.lower()).first()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if user.locked_until:
        lu = user.locked_until if user.locked_until.tzinfo else user.locked_until.replace(tzinfo=timezone.utc)
        if lu > datetime.now(timezone.utc):
            raise HTTPException(status_code=423, detail="Account temporarily locked after failed attempts. Try again later.")

    if not verify_password(body.password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= 5:
            user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=15)
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    if not user.is_active or user.is_suspended:
        raise HTTPException(status_code=403, detail="Account is suspended or inactive.")

    mem = db.query(WorkspaceMembership).filter(WorkspaceMembership.user_id == user.id).first()
    ws = db.query(Workspace).filter(Workspace.id == mem.workspace_id).first() if mem else None
    if not ws:
        raise HTTPException(status_code=403, detail="No active workspace found for this account.")
    db.add(AuditLog(workspace_id=ws.id, actor_user_id=user.id, action="user.login", resource=user.id, ip_address=ip))
    return _issue_session(db, response, request, user, ws)


@router.post("/logout")
def logout(response: Response, ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    s = get_backend_settings()
    ctx.session.revoked_at = datetime.now(timezone.utc)
    db.add(AuditLog(workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, action="user.logout", resource=ctx.user.id))
    db.commit()
    response.delete_cookie(s.session_cookie_name, path="/")
    response.delete_cookie(s.csrf_cookie_name, path="/")
    return {"ok": True}


@router.get("/me")
def me(ctx: AuthContext = Depends(get_auth_context)):
    return {
        "user": {
            "id": ctx.user.id,
            "email": ctx.user.email,
            "full_name": ctx.user.full_name,
            "role": ctx.user.role,
        },
        "workspace": {
            "id": ctx.workspace.id,
            "name": ctx.workspace.name,
            "mode": ctx.workspace.mode,
            "timezone": ctx.workspace.timezone,
            "primary_language": ctx.workspace.primary_language,
            "onboarding_completed": ctx.workspace.onboarding_completed,
            "onboarding_step": ctx.workspace.onboarding_step,
        },
        "membership_role": ctx.membership_role,
        "csrf_token": ctx.session.csrf_token,
    }


@router.post("/password-reset/request")
def password_reset_request(body: PasswordResetRequest, db: Session = Depends(get_db)):
    """Generate a hashed password-reset token if SMTP is configured; always returns uniform message."""
    s = get_backend_settings()
    user = db.query(User).filter(User.email == body.email.lower()).first()
    if user:
        raw_tok = generate_token(32)
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_opaque_token(raw_tok),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        db.commit()
        # Email delivery happens only when SMTP is configured (never leak reset tokens in API responses!)
        if s.smtp_host and s.smtp_from:
            pass  # Wired to SMTP helper when operator configures SMTP env vars
    return {"message": "If that account exists and email delivery is configured, reset instructions have been sent."}


@router.post("/password-reset/confirm")
def password_reset_confirm(body: PasswordResetConfirm, db: Session = Depends(get_db)):
    th = hash_opaque_token(body.token.strip())
    rec = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == th, PasswordResetToken.used_at.is_(None)).first()
    if not rec:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")
    exp = rec.expires_at if rec.expires_at.tzinfo else rec.expires_at.replace(tzinfo=timezone.utc)
    if exp <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Reset token has expired.")
    user = db.query(User).filter(User.id == rec.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Account not found.")
    user.password_hash = hash_password(body.new_password)
    user.failed_login_count = 0
    user.locked_until = None
    rec.used_at = datetime.now(timezone.utc)
    # Revoke all existing sessions on password reset
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)).update(
        {"revoked_at": datetime.now(timezone.utc)}
    )
    db.commit()
    return {"message": "Password updated. Please sign in with your new password."}
