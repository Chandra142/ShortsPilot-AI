"""FastAPI authentication, CSRF protection, and strict workspace RBAC dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.config import get_backend_settings
from backend.database import get_db
from backend.models import User, UserSession, Workspace, WorkspaceMembership
from backend.security import constant_time_equals, hash_opaque_token


@dataclass
class AuthContext:
    user: User
    session: UserSession
    workspace: Workspace
    membership_role: str


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_auth_context(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthContext:
    settings = get_backend_settings()
    raw_tok = request.cookies.get(settings.session_cookie_name)
    if not raw_tok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")

    tok_hash = hash_opaque_token(raw_tok)
    sess = db.query(UserSession).filter(UserSession.token_hash == tok_hash, UserSession.revoked_at.is_(None)).first()
    if not sess or _ensure_utc(sess.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please sign in again.")

    user = db.query(User).filter(User.id == sess.user_id).first()
    if not user or not user.is_active or user.is_suspended:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive or suspended.")

    # Resolve authorized workspace membership strictly from DB (never trust client workspace_id alone!)
    ws = None
    mem = None
    if sess.workspace_id:
        mem = (
            db.query(WorkspaceMembership)
            .filter(WorkspaceMembership.user_id == user.id, WorkspaceMembership.workspace_id == sess.workspace_id)
            .first()
        )
        if mem:
            ws = db.query(Workspace).filter(Workspace.id == mem.workspace_id).first()
    if ws is None:
        mem = db.query(WorkspaceMembership).filter(WorkspaceMembership.user_id == user.id).first()
        if mem:
            ws = db.query(Workspace).filter(Workspace.id == mem.workspace_id).first()
    if not ws or not mem:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No active workspace membership.")
    if ws.is_suspended and user.role != "super_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace is suspended.")

    # Enforce CSRF header on all state-changing browser requests authenticated via cookie
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        csrf_hdr = request.headers.get("X-CSRF-Token", "")
        if not csrf_hdr or not constant_time_equals(csrf_hdr, sess.csrf_token):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")

    return AuthContext(user=user, session=sess, workspace=ws, membership_role=mem.role)


def require_super_admin(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if ctx.user.role != "super_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required.")
    return ctx


def require_workspace_writer(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if ctx.workspace.mode == "demo" or ctx.membership_role == "demo_visitor":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demo workspace is read-only.")
    if ctx.membership_role not in {"workspace_owner", "workspace_member"} and ctx.user.role != "super_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Write access denied.")
    return ctx
