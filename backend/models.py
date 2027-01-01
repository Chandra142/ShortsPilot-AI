"""Complete multi-workspace SQLAlchemy ORM models for ShortsPilot AI SaaS.

Every customer-scoped table enforces workspace_id FK + index for strict tenant isolation.
Compatible with PostgreSQL 16+ (production) and SQLite 3 (local dev / pytest).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def gen_id(prefix: str = "") -> str:
    tok = uuid.uuid4().hex[:12]
    return f"{prefix}_{tok}" if prefix else tok


class SystemFlag(Base):
    """Global platform toggles (registration, demo mode, global pause, emergency publish stop)."""

    __tablename__ = "system_flags"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("usr"))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="customer")  # super_admin | customer | demo_visitor
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_suspended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    memberships: Mapped[list["WorkspaceMembership"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ses"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    workspace_id: Mapped[str | None] = mapped_column(ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    csrf_token: Mapped[str] = mapped_column(String(128), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    user_agent: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("prt"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("inv"))
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="customer")
    invited_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ws"))
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="customer")  # owner | customer | demo
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    primary_language: Mapped[str] = mapped_column(String(16), nullable=False, default="hi")
    niche_preference: Mapped[str] = mapped_column(String(80), nullable=False, default="auto")
    content_style: Mapped[str] = mapped_column(String(80), nullable=False, default="motivational_storytelling")
    review_required_before_publish: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    audience_learning_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_content_series: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    agent_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    onboarding_step: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_suspended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    locked_category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    audience_phase: Mapped[str] = mapped_column(String(40), nullable=False, default="exploration")
    winning_category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    learning_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    memberships: Mapped[list["WorkspaceMembership"]] = relationship(back_populates="workspace", cascade="all, delete-orphan")


class WorkspaceMembership(Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", name="uq_ws_user"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mem"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="workspace_owner")  # workspace_owner | workspace_member | demo_visitor
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    workspace: Mapped["Workspace"] = relationship(back_populates="memberships")
    user: Mapped["User"] = relationship(back_populates="memberships")


class UsageLimit(Base):
    __tablename__ = "usage_limits"

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    daily_video_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    daily_publish_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    max_llm_requests_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    max_tts_requests_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    max_storage_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=5120)
    allow_paid_api: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    entitlement_tier: Mapped[str] = mapped_column(String(32), nullable=False, default="beta")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AIProviderConfig(Base):
    __tablename__ = "ai_provider_configs"
    __table_args__ = (UniqueConstraint("workspace_id", "provider", name="uq_ws_ai_provider"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("aip"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="gemini")
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False, default="")
    key_hint: Mapped[str] = mapped_column(String(24), nullable=False, default="")  # e.g. AIza...9x2Q
    model_name: Mapped[str] = mapped_column(String(80), nullable=False, default="gemini-3.5-flash-lite")
    tts_model_name: Mapped[str] = mapped_column(String(80), nullable=False, default="gemini-3.8-flash-tts")
    tts_voice: Mapped[str] = mapped_column(String(40), nullable=False, default="Kore")
    free_tier_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_paid_usage: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unconfigured")  # verified | unconfigured | error
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_summary: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class OAuthState(Base):
    """Server-side CSRF-safe OAuth 2.0 state + PKCE verifier storage."""

    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(128), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    code_verifier: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    redirect_after: Mapped[str] = mapped_column(String(255), nullable=False, default="/app/settings")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class YouTubeConnection(Base):
    __tablename__ = "youtube_connections"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ytc"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True, index=True, nullable=False)
    channel_id: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    channel_title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    channel_handle: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    encrypted_token_json: Mapped[str] = mapped_column(Text, nullable=False, default="")
    scopes_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="disconnected")  # connected | expired | revoked | disconnected
    last_error_summary: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Script(Base):
    __tablename__ = "scripts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("scr"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    topic_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(80), nullable=False, default="student_motivation")
    hook: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    practical_takeaway: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ending: Mapped[str] = mapped_column(Text, nullable=False, default="")
    script_hash: Mapped[str] = mapped_column(String(128), index=True, nullable=False, default="")
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="gemini")
    model: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    content_package_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    series_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    part_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_parts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("vid"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    script_id: Mapped[str | None] = mapped_column(ForeignKey("scripts.id", ondelete="SET NULL"), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    topic_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(80), nullable=False, index=True, default="student_motivation")
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    hashtags_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True, default="READY_FOR_REVIEW")
    quality_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PASS")
    quality_report_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    sources_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    output_dir: Mapped[str] = mapped_column(Text, nullable=False, default="")
    video_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cover_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    narration_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    script_provider: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    tts_provider: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    opening_hook: Mapped[str] = mapped_column(Text, nullable=False, default="")
    story_format: Mapped[str] = mapped_column(String(40), nullable=False, default="standalone")
    emotional_tone: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    series_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    part_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_parts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class VideoAsset(Base):
    __tablename__ = "video_assets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ast"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), nullable=True)
    asset_type: Mapped[str] = mapped_column(String(24), nullable=False, default="image")
    source_provider: Mapped[str] = mapped_column(String(40), nullable=False, default="wikimedia")
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    creator_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    source_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    license_name: Mapped[str] = mapped_column(String(80), nullable=False, default="unknown")
    license_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    local_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GenerationJob(Base):
    __tablename__ = "generation_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("job"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(160), unique=True, nullable=True)
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="autonomous")
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True, default="QUEUED")
    stage: Mapped[str] = mapped_column(String(60), nullable=False, default="QUEUED")
    friendly_stage: Mapped[str] = mapped_column(String(80), nullable=False, default="Queued")
    progress_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    topic_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(80), nullable=False, default="auto")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="hi")
    format_type: Mapped[str] = mapped_column(String(24), nullable=False, default="standalone")
    params_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id", ondelete="SET NULL"), nullable=True)
    checkpoint_stage: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    retry_reason: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UploadRecord(Base):
    __tablename__ = "upload_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("upl"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(180), unique=True, nullable=False)
    youtube_video_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    visibility: Mapped[str] = mapped_column(String(24), nullable=False, default="private")
    scheduled_publish_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    altered_content_disclosure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    made_for_kids: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="UPLOAD_PENDING")
    error_message: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PublishingSchedule(Base):
    __tablename__ = "publishing_schedules"

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    automation_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    generation_time_1: Mapped[str] = mapped_column(String(8), nullable=False, default="08:00")
    generation_time_2: Mapped[str] = mapped_column(String(8), nullable=False, default="14:00")
    publish_time_1: Mapped[str] = mapped_column(String(8), nullable=False, default="12:30")
    publish_time_2: Mapped[str] = mapped_column(String(8), nullable=False, default="19:00")
    analytics_sync_time: Mapped[str] = mapped_column(String(8), nullable=False, default="22:00")
    last_slot1_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_slot2_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_analytics_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PerformanceSnapshot(Base):
    __tablename__ = "performance_snapshots"
    __table_args__ = (Index("ix_perf_ws_vid", "workspace_id", "video_id", "fetched_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), nullable=False)
    youtube_video_id: Mapped[str] = mapped_column(String(80), nullable=False)
    snapshot_bucket: Mapped[str] = mapped_column(String(16), nullable=False, default="adhoc")
    age_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    privacy_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unknown")
    views: Mapped[int | None] = mapped_column(Integer, nullable=True)
    engaged_views: Mapped[int | None] = mapped_column(Integer, nullable=True)
    likes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comments: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shares: Mapped[int | None] = mapped_column(Integer, nullable=True)
    watch_time_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_view_duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_percentage_viewed: Mapped[float | None] = mapped_column(Float, nullable=True)
    subscribers_gained: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subscribers_lost: Mapped[int | None] = mapped_column(Integer, nullable=True)
    traffic_sources_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source_api: Mapped[str] = mapped_column(String(64), nullable=False, default="data_api_v3")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CategoryPerformance(Base):
    __tablename__ = "category_performance"
    __table_args__ = (UniqueConstraint("workspace_id", "category", name="uq_ws_cat_perf"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    learning_phase: Mapped[str] = mapped_column(String(40), nullable=False, default="exploration")
    video_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mature_video_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    median_views: Mapped[float | None] = mapped_column(Float, nullable=True)
    median_engaged_views: Mapped[float | None] = mapped_column(Float, nullable=True)
    median_retention_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    composite_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    allocation_weight: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    confidence_level: Mapped[str] = mapped_column(String(24), nullable=False, default="insufficient")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AudienceInsight(Base):
    __tablename__ = "audience_insights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    insight_type: Mapped[str] = mapped_column(String(40), nullable=False, default="category_ranking")
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="deterministic")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ContentStrategyHistory(Base):
    __tablename__ = "content_strategy_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    phase: Mapped[str] = mapped_column(String(40), nullable=False)
    primary_category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    allocation_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentDecision(Base):
    __tablename__ = "agent_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    decision_type: Mapped[str] = mapped_column(String(40), nullable=False)
    chosen_value: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VideoSeries(Base):
    __tablename__ = "video_series"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ser"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    format_type: Mapped[str] = mapped_column(String(32), nullable=False, default="two_part")
    is_fictional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    character_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    planned_total_episodes: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    planned_conclusion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SeriesEpisode(Base):
    __tablename__ = "series_episodes"
    __table_args__ = (UniqueConstraint("series_id", "episode_number", name="uq_series_ep_num"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ep"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)
    series_id: Mapped[str] = mapped_column(ForeignKey("video_series.id", ondelete="CASCADE"), index=True, nullable=False)
    episode_number: Mapped[int] = mapped_column(Integer, nullable=False)
    topic_text: Mapped[str] = mapped_column(Text, nullable=False)
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id", ondelete="SET NULL"), nullable=True)
    youtube_video_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    previous_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    scheduled_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    resource: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    detail: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="worker")  # worker | scheduler
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="healthy")
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
