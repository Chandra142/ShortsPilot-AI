"""Floating Q&A assistant endpoint (zero quota risk on public pages; BYOK Gemini for authenticated users).

Security guarantees:
- Public/unauthenticated visitors NEVER consume the owner's Gemini API quota and NEVER access private data.
- Authenticated workspace users can ask open-ended questions using their own verified Gemini BYOK key
  only when free_tier_confirmed or allow_paid_usage is enabled (respecting zero-budget rules).
- Rate-limited, strict input bounds, no secrets/tokens sent to LLM, zero tracebacks returned.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.config import get_backend_settings
from backend.database import get_db
from backend.models import AIProviderConfig, User, UserSession, Workspace, WorkspaceMembership
from backend.security import (
    constant_time_equals,
    decrypt_secret,
    hash_opaque_token,
    rate_limiter,
    redact_text,
)

log = logging.getLogger("shortspilot.assistant")
router = APIRouter(prefix="/api/assistant", tags=["assistant"])

SYSTEM_GUIDE = (
    "You are the concise, helpful in-app assistant for ShortsPilot AI (an autonomous Hindi & English "
    "YouTube Shorts studio: Create. Publish. Learn. Grow.). Answer general questions clearly and accurately. "
    "For product questions: ShortsPilot supports Hindi and English, 4 minimal pages (Home, Create, Library, Schedule), "
    "Settings for YouTube OAuth and encrypted BYOK Gemini keys, default daily slots (08:00/14:00 generate, "
    "12:30/19:00 publish, 22:00 analytics in IST), manual review before publish by default, isolated Demo Mode, "
    "and Part 1/2/3 story series. Never invent revenue/growth guarantees or request passwords/API keys."
)

# Concise deterministic product-help knowledge base for unauthenticated / offline replies
FAQ_MATCHES = [
    (
        ("login", "log in", "password", "sign in", "locked", "forgot"),
        "To sign in, open /login with your account email and password. If you are setting up the owner account locally, run: "
        "`python -m backend.bootstrap_admin --email you@email.com` (or add `--reset-password` to update and unlock it). "
        "Never share your password in chat.",
    ),
    (
        ("youtube", "oauth", "connect", "channel", "token", "analytics"),
        "Connect your YouTube channel under Settings → YouTube connection (or during Onboarding). ShortsPilot uses official "
        "Google OAuth 2.0 with scopes for upload, scheduling existing videos (`youtube.force-ssl`), readonly stats, and "
        "YouTube Analytics API v2 (`yt-analytics.readonly`).",
    ),
    (
        ("gemini", "api key", "key", "byok", "quota", "429", "cost", "paid", "free"),
        "ShortsPilot uses a Bring Your Own Key model: add your Gemini API key in Settings → AI provider connection. "
        "Keys are encrypted on the backend and never shown in plain text. Zero-budget protection keeps paid usage blocked "
        "by default (`ALLOW_PAID_API=false`).",
    ),
    (
        ("english", "hindi", "language", "subtitle", "voice"),
        "ShortsPilot supports both **Hindi** (`hi`) and **English** (`en`). You can choose the language on the **Create** page "
        "or during **Onboarding**. Scripts, TTS narration style/punctuation, metadata, and subtitles adapt automatically.",
    ),
    (
        ("schedule", "slot", "time", "daily", "publish", "12:30", "19:00", "7:00", "08:00", "14:00"),
        "Default daily schedule (Asia/Kolkata IST): **08:00** Generate Short 1, **12:30** Publish Slot 1, "
        "**14:00** Generate Short 2, **19:00** Publish Slot 2, and **22:00** Analytics sync & strategy review. "
        "Manual review stays ON by default so nothing publishes without approval.",
    ),
    (
        ("series", "part 1", "part 2", "part 3", "episode", "story"),
        "You can create Standalone Shorts, Auto series, 2-part stories, or 3-part stories on the **Create** page. "
        "Episodes preserve continuity recaps, fictional story labeling, and enforce strict Part 1 → Part 2 → Part 3 publishing order.",
    ),
    (
        ("demo", "sandbox", "try", "preview"),
        "Open **/demo** to explore the sandboxed demonstration workspace with clearly labeled simulated analytics, "
        "sample videos, and schedules. Demo visitors cannot touch real channels, API keys, or background workers.",
    ),
    (
        ("security", "safe", "privacy", "data", "delete", "export"),
        "Passwords use Argon2id hashing, sessions use HttpOnly cookies with CSRF protection, credentials are encrypted at rest "
        "with Fernet, and every customer workspace is isolated. You can export JSON data or delete your account inside Settings.",
    ),
]


class ChatTurn(BaseModel):
    role: str = Field(pattern=r"^(user|assistant)$")
    content: str = Field(min_length=1, max_length=1000)


class AssistantChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    history: List[ChatTurn] = Field(default_factory=list, max_length=8)


def _match_builtin_answer(message: str, is_authenticated: bool, has_gemini: bool) -> str:
    low = message.lower()
    for keywords, reply in FAQ_MATCHES:
        if any(k in low for k in keywords):
            return reply
    if not is_authenticated:
        return (
            "I can help with ShortsPilot AI questions (login, YouTube OAuth, Gemini keys, Hindi & English, "
            "daily scheduling, series, demo mode, and security). Sign in and verify your Gemini API key in "
            "Settings for open-ended AI Q&A."
        )
    if not has_gemini:
        return (
            "I'm currently using the built-in product guide because no verified Gemini API key is active in this workspace. "
            "Ask me about YouTube connection, scheduling, Hindi/English videos, series, or security — or add your Gemini key "
            "in Settings → AI provider connection to unlock open-ended Q&A."
        )
    return (
        "I couldn't reach Gemini right now (it may be in a short quota cooldown). Ask me about ShortsPilot AI features, "
        "scheduling, YouTube connection, Hindi/English support, or retry in a moment."
    )


def _try_resolve_workspace(request: Request, db: Session) -> tuple[Optional[User], Optional[Workspace]]:
    settings = get_backend_settings()
    raw_tok = request.cookies.get(settings.session_cookie_name)
    if not raw_tok:
        return None, None
    tok_hash = hash_opaque_token(raw_tok)
    sess = db.query(UserSession).filter(UserSession.token_hash == tok_hash, UserSession.revoked_at.is_(None)).first()
    if not sess:
        return None, None
    exp = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)
    if exp <= datetime.now(timezone.utc):
        return None, None
    # Enforce CSRF when an authenticated browser session sends a POST
    csrf_hdr = request.headers.get("X-CSRF-Token", "")
    if not csrf_hdr or not constant_time_equals(csrf_hdr, sess.csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")
    user = db.query(User).filter(User.id == sess.user_id, User.is_active.is_(True), User.is_suspended.is_(False)).first()
    if not user:
        return None, None
    mem = db.query(WorkspaceMembership).filter(WorkspaceMembership.user_id == user.id).first()
    ws = db.query(Workspace).filter(Workspace.id == (sess.workspace_id or (mem.workspace_id if mem else ""))).first()
    if not ws or ws.mode == "demo" or ws.is_suspended:
        return user, None
    return user, ws


def _ask_gemini(api_key: str, model_name: str, message: str, history: List[ChatTurn]) -> Optional[str]:
    try:
        from google import genai

        # Flatten compactly for reliable stateless Interactions request
        hist_text = "\n".join(f"{h.role.upper()}: {h.content[:350]}" for h in history[-6:])
        full_prompt = (f"Conversation so far:\n{hist_text}\n\n" if hist_text else "") + f"USER: {message}"

        client = genai.Client(
            api_key=api_key,
            http_options={"timeout": 20000, "retry_options": {"attempts": 1}},
        )
        try:
            inter = client.interactions.create(
                model=model_name or "gemini-3.5-flash-lite",
                input=full_prompt,
                system_instruction=SYSTEM_GUIDE,
                generation_config={"temperature": 0.5, "max_output_tokens": 450},
                store=False,
            )
        finally:
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                close_fn()

        out_text = ""
        if getattr(inter, "outputs", None):
            parts = []
            for item in inter.outputs:
                txt = getattr(item, "text", None)
                if txt:
                    parts.append(str(txt))
            out_text = "\n".join(parts).strip()
        if not out_text and getattr(inter, "output_text", None):
            out_text = str(inter.output_text).strip()
        return redact_text(out_text)[:2000] if out_text else None
    except Exception as exc:
        log.info("Assistant Gemini fallback used: %s", redact_text(str(exc))[:160])
        return None


@router.post("/chat")
def assistant_chat(body: AssistantChatRequest, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    if not rate_limiter.allow(f"chat:{ip}", 15, 60):
        raise HTTPException(status_code=429, detail="Too many messages. Please wait a moment.")

    clean_msg = body.message.strip()
    if not clean_msg:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    user, ws = _try_resolve_workspace(request, db)
    is_auth = bool(user and ws)

    api_key = ""
    model_name = "gemini-3.5-flash-lite"
    has_gemini = False
    if is_auth and ws is not None:
        cfg = (
            db.query(AIProviderConfig)
            .filter(AIProviderConfig.workspace_id == ws.id, AIProviderConfig.provider == "gemini")
            .first()
        )
        if cfg and cfg.encrypted_api_key and (cfg.free_tier_confirmed or cfg.allow_paid_usage):
            api_key = decrypt_secret(cfg.encrypted_api_key)
            model_name = cfg.model_name or model_name
            has_gemini = bool(api_key)

    if has_gemini:
        ai_reply = _ask_gemini(api_key, model_name, clean_msg, body.history)
        if ai_reply:
            return {"reply": ai_reply, "source": "gemini"}

    return {
        "reply": _match_builtin_answer(clean_msg, is_auth, has_gemini),
        "source": "guide",
    }
