"""Server-side Web Application Google OAuth 2.0 (PKCE S256 + CSRF state + per-workspace isolation).

Supports:
- YouTube Data API v3 upload, update/scheduling (`youtube.force-ssl`), and readonly
- YouTube Analytics API v2 (`yt-analytics.readonly`)
- Never hardcodes @RedditEmo for customer workspaces
- Encrypted refresh-token storage in PostgreSQL/SQLAlchemy
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from backend.config import get_backend_settings
from backend.models import OAuthState, Workspace, YouTubeConnection
from backend.security import decrypt_secret, encrypt_secret, redact_text

WEB_YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def is_web_oauth_configured() -> bool:
    s = get_backend_settings()
    return bool(s.google_oauth_client_id and s.google_oauth_client_secret)


def build_authorization_url(
    db: Session,
    *,
    workspace_id: str,
    user_id: str,
    redirect_after: str = "/app/settings",
) -> Dict[str, str]:
    s = get_backend_settings()
    if not is_web_oauth_configured():
        raise RuntimeError(
            "Web OAuth client is not configured yet (set GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET)."
        )
    state = secrets.token_urlsafe(32)
    verifier, challenge = _pkce_pair()
    safe_after = redirect_after if redirect_after.startswith("/app") else "/app/settings"
    db.add(
        OAuthState(
            state=state,
            workspace_id=workspace_id,
            user_id=user_id,
            code_verifier=verifier,
            redirect_after=safe_after,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
    )
    db.commit()
    params = {
        "client_id": s.google_oauth_client_id,
        "redirect_uri": s.google_oauth_redirect_uri,
        "response_type": "code",
        "scope": " ".join(WEB_YOUTUBE_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return {"authorization_url": f"{GOOGLE_AUTH_URL}?{urlencode(params)}", "state": state}


def exchange_oauth_callback(
    db: Session,
    *,
    code: str,
    state: str,
) -> Dict[str, Any]:
    s = get_backend_settings()
    row = db.query(OAuthState).filter(OAuthState.state == state).first()
    if not row:
        raise ValueError("Invalid or expired OAuth state parameter.")
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if exp <= datetime.now(timezone.utc):
        db.delete(row)
        db.commit()
        raise ValueError("OAuth state expired. Please start connection again.")

    workspace_id = row.workspace_id
    verifier = row.code_verifier
    redirect_after = row.redirect_after
    db.delete(row)
    db.commit()

    # Exchange authorization code securely on backend
    with httpx.Client(timeout=20.0) as client:
        tok_resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": s.google_oauth_client_id,
                "client_secret": s.google_oauth_client_secret,
                "redirect_uri": s.google_oauth_redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        )
    if tok_resp.status_code != 200:
        raise RuntimeError(f"Google token exchange failed (HTTP {tok_resp.status_code}).")
    tok_data = tok_resp.json()
    access_token = tok_data.get("access_token", "")
    if not access_token:
        raise RuntimeError("Google token response omitted access_token.")

    # Verify authenticated YouTube channel identity
    with httpx.Client(timeout=20.0) as client:
        ch_resp = client.get(
            "https://www.googleapis.com/youtube/v3/channels",
            params={"part": "snippet", "mine": "true"},
            headers={"Authorization": f"Bearer {access_token}"},
        )
    if ch_resp.status_code != 200:
        raise RuntimeError("Could not read YouTube channel details.")
    items = ch_resp.json().get("items") or []
    if not items:
        raise ValueError("Connected Google account has no YouTube channel.")
    ch = items[0]
    cid = str(ch.get("id", ""))
    snippet = ch.get("snippet") or {}
    title = str(snippet.get("title", ""))
    handle = str(snippet.get("customUrl", "")).strip()

    # Protect owner workspace handle match if configured; never force @RedditEmo on customers!
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws and ws.mode == "owner" and s.owner_channel_handle:
        norm_exp = s.owner_channel_handle.lower().lstrip("@")
        if handle and handle.lower().lstrip("@") != norm_exp:
            raise ValueError(f"Owner workspace expects @{norm_exp}, got {handle}.")

    expires_in = int(tok_data.get("expires_in", 3600))
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    scopes = (tok_data.get("scope") or "").split() or list(WEB_YOUTUBE_SCOPES)
    stored_payload = {
        "token": access_token,
        "refresh_token": tok_data.get("refresh_token", ""),
        "scopes": scopes,
        "expiry": expires_at.isoformat(),
    }

    conn = db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == workspace_id).first()
    if not conn:
        conn = YouTubeConnection(workspace_id=workspace_id)
        db.add(conn)
    conn.channel_id = cid
    conn.channel_title = title
    conn.channel_handle = handle
    conn.encrypted_token_json = encrypt_secret(json.dumps(stored_payload))
    conn.scopes_json = scopes
    conn.token_expires_at = expires_at
    conn.status = "connected"
    conn.last_error_summary = ""
    conn.connected_at = datetime.now(timezone.utc)
    db.commit()

    return {
        "workspace_id": workspace_id,
        "channel_id": cid,
        "channel_title": title,
        "channel_handle": handle,
        "scopes": scopes,
        "redirect_after": redirect_after,
    }


def disconnect_and_revoke(db: Session, workspace_id: str) -> None:
    conn = db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == workspace_id).first()
    if not conn:
        return
    if conn.encrypted_token_json:
        raw = decrypt_secret(conn.encrypted_token_json)
        if raw:
            try:
                tok = json.loads(raw)
                rev_tok = tok.get("refresh_token") or tok.get("token")
                if rev_tok:
                    with httpx.Client(timeout=8.0) as client:
                        client.post(GOOGLE_REVOKE_URL, params={"token": rev_tok})
            except Exception:
                pass
    conn.encrypted_token_json = ""
    conn.scopes_json = []
    conn.token_expires_at = None
    conn.status = "disconnected"
    conn.last_error_summary = ""
    db.commit()


def refresh_workspace_access_token(db: Session, conn: YouTubeConnection) -> Optional[str]:
    """Refresh stored access token automatically; mark connection expired if revoked."""
    s = get_backend_settings()
    if not conn.encrypted_token_json:
        conn.status = "disconnected"
        db.commit()
        return None
    raw = decrypt_secret(conn.encrypted_token_json)
    if not raw:
        conn.status = "expired"
        conn.last_error_summary = "Stored token unreadable — please reconnect."
        db.commit()
        return None
    tok = json.loads(raw)
    exp_raw = tok.get("expiry")
    if exp_raw:
        try:
            exp_dt = datetime.fromisoformat(str(exp_raw).replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt > datetime.now(timezone.utc) + timedelta(minutes=2):
                return tok.get("token")
        except ValueError:
            pass
    refresh_tok = tok.get("refresh_token")
    if not refresh_tok or not is_web_oauth_configured():
        conn.status = "expired"
        conn.last_error_summary = "Authorization expired — please reconnect YouTube."
        db.commit()
        return None
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": s.google_oauth_client_id,
                    "client_secret": s.google_oauth_client_secret,
                    "refresh_token": refresh_tok,
                    "grant_type": "refresh_token",
                },
            )
        if resp.status_code != 200:
            conn.status = "expired"
            conn.last_error_summary = "YouTube authorization expired or revoked — please reconnect."
            db.commit()
            return None
        data = resp.json()
        new_exp = datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 3600)))
        tok["token"] = data["access_token"]
        tok["expiry"] = new_exp.isoformat()
        conn.encrypted_token_json = encrypt_secret(json.dumps(tok))
        conn.token_expires_at = new_exp
        conn.status = "connected"
        conn.last_error_summary = ""
        db.commit()
        return tok["token"]
    except Exception as exc:
        conn.status = "expired"
        conn.last_error_summary = redact_text(str(exc))[:200]
        db.commit()
        return None
