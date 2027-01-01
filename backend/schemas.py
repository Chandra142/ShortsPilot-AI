"""Pydantic v2 API schemas — strict validation, zero credentials ever serialized."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=10, max_length=256)
    workspace_name: str = Field(min_length=2, max_length=120)
    invite_token: Optional[str] = Field(default=None, max_length=256)


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=10, max_length=256)
    new_password: str = Field(min_length=10, max_length=256)


class CreateVideoRequest(BaseModel):
    topic: str = Field(default="", max_length=200)
    category: str = Field(default="auto", max_length=80)
    language: str = Field(default="hi", max_length=16)
    content_style: str = Field(default="motivational_storytelling", max_length=80)
    format_type: str = Field(default="standalone", max_length=24)  # standalone | auto_series | two_part | three_part
    is_fictional: bool = False


class UpdateVideoMetadataRequest(BaseModel):
    title: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=4900)
    hashtags: list[str] = Field(default_factory=list, max_length=15)


class ScheduleVideoRequest(BaseModel):
    visibility: str = Field(default="private", max_length=24)
    scheduled_publish_at_utc: Optional[str] = None
    confirm_approval: bool = False


class UpdateScheduleSettingsRequest(BaseModel):
    automation_enabled: Optional[bool] = None
    daily_video_limit: Optional[int] = Field(default=None, ge=1, le=4)
    daily_publish_limit: Optional[int] = Field(default=None, ge=1, le=4)
    generation_time_1: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    generation_time_2: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    publish_time_1: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    publish_time_2: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    analytics_sync_time: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    review_required_before_publish: Optional[bool] = None
    audience_learning_enabled: Optional[bool] = None
    allow_content_series: Optional[bool] = None
    locked_category: Optional[str] = Field(default=None, max_length=80)


class SaveAIProviderRequest(BaseModel):
    provider: str = Field(default="gemini", max_length=40)
    api_key: str = Field(min_length=10, max_length=256)
    free_tier_confirmed: bool = False
    allow_paid_usage: bool = False
    tts_voice: str = Field(default="Kore", max_length=40)


class OnboardingPreferencesRequest(BaseModel):
    language: str = Field(default="hi", max_length=16)
    niche_preference: str = Field(default="auto", max_length=80)
    content_style: str = Field(default="motivational_storytelling", max_length=80)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)


class AdminInviteRequest(BaseModel):
    email: EmailStr
    expires_days: int = Field(default=7, ge=1, le=30)


class AdminWorkspacePatchRequest(BaseModel):
    is_suspended: Optional[bool] = None
    daily_video_limit: Optional[int] = Field(default=None, ge=0, le=10)
    max_storage_mb: Optional[int] = Field(default=None, ge=100, le=102400)


class AdminFlagsRequest(BaseModel):
    public_registration_enabled: Optional[bool] = None
    demo_mode_enabled: Optional[bool] = None
    global_automation_paused: Optional[bool] = None
    emergency_publishing_stop: Optional[bool] = None


class ContactSalesRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    company: str = Field(default="", max_length=160)
    message: str = Field(min_length=10, max_length=2000)
