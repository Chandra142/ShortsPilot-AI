"""Configurable SaaS plans & upgrade-request workflow (no fake payment charging).

Connects directly to `UsageLimit` entitlements so the owner can approve upgrades inside
`/admin` immediately, and cleanly exposes `checkout_enabled=False` until a live payment
gateway (e.g., Razorpay or Stripe) is configured by the operator.
"""

from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.auth import AuthContext, get_auth_context, require_super_admin
from backend.database import get_db
from backend.models import AuditLog, UsageLimit, Workspace

router = APIRouter(prefix="/api/plans", tags=["plans"])

PLANS = [
    {
        "id": "starter",
        "name": "Starter",
        "tagline": "For solo creators testing automated Shorts.",
        "monthly_inr": 0,
        "yearly_inr": 0,
        "monthly_usd": 0,
        "yearly_usd": 0,
        "highlighted": False,
        "limits": {
            "daily_video_limit": 1,
            "daily_publish_limit": 1,
            "max_llm_requests_per_day": 10,
            "max_tts_requests_per_day": 6,
            "max_storage_mb": 2048,
        },
        "features": [
            "1 AI Short generated per day",
            "Hindi & English pipeline",
            "Bring Your Own Gemini API key",
            "Wikimedia licensed visuals + credits",
            "Manual review before upload",
            "Basic YouTube Data API stats",
        ],
    },
    {
        "id": "pro",
        "name": "Creator Pro",
        "tagline": "Full daily growth loop with 2 Shorts/day and series.",
        "monthly_inr": 799,
        "yearly_inr": 7990,
        "monthly_usd": 9,
        "yearly_usd": 90,
        "highlighted": True,
        "limits": {
            "daily_video_limit": 2,
            "daily_publish_limit": 2,
            "max_llm_requests_per_day": 20,
            "max_tts_requests_per_day": 10,
            "max_storage_mb": 10240,
        },
        "features": [
            "2 AI Shorts generated per day (different categories)",
            "12:30 PM & 7:00 PM scheduled publishing slots",
            "Part 1 / Part 2 / Part 3 story series continuity",
            "4-phase audience learning & strategy reviews",
            "YouTube Analytics API v2 integration",
            "10 GB cloud media storage",
        ],
    },
    {
        "id": "agency",
        "name": "Studio Agency",
        "tagline": "Higher daily quotas and self-hosted commercial licensing.",
        "monthly_inr": 2499,
        "yearly_inr": 24990,
        "monthly_usd": 29,
        "yearly_usd": 290,
        "highlighted": False,
        "limits": {
            "daily_video_limit": 4,
            "daily_publish_limit": 4,
            "max_llm_requests_per_day": 40,
            "max_tts_requests_per_day": 20,
            "max_storage_mb": 30720,
        },
        "features": [
            "Up to 4 AI Shorts generated per day",
            "4 daily publishing slots + priority worker queue",
            "30 GB cloud media storage",
            "Full audit logs & data export",
            "Self-hosted Docker deployment option",
            "Direct onboarding assistance",
        ],
    },
]

PLANS_BY_ID = {p["id"]: p for p in PLANS}


class UpgradeRequestBody(BaseModel):
    plan_id: str = Field(pattern=r"^(starter|pro|agency)$")
    billing_cycle: str = Field(default="monthly", pattern=r"^(monthly|yearly)$")
    note: Optional[str] = Field(default="", max_length=400)


class AdminApplyPlanBody(BaseModel):
    plan_id: str = Field(pattern=r"^(beta|starter|pro|agency)$")


@router.get("")
def list_plans():
    checkout_enabled = bool(os.getenv("STRIPE_SECRET_KEY") or os.getenv("RAZORPAY_KEY_ID"))
    return {
        "checkout_enabled": checkout_enabled,
        "pricing_note": (
            "Suggested plan tiers — online card/UPI checkout is not connected yet. "
            "Request an upgrade below and the workspace owner can activate your tier."
            if not checkout_enabled
            else "Live checkout enabled."
        ),
        "plans": PLANS,
    }


@router.post("/request")
def request_upgrade(
    body: UpgradeRequestBody,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    if ctx.workspace.mode == "demo":
        raise HTTPException(status_code=403, detail="Create a real workspace account to request a plan upgrade.")
    plan = PLANS_BY_ID[body.plan_id]
    detail = f"plan={plan['id']}; cycle={body.billing_cycle}; note={(body.note or '').strip()[:200]}"
    db.add(
        AuditLog(
            workspace_id=ctx.workspace.id,
            actor_user_id=ctx.user.id,
            action="billing.upgrade_requested",
            resource=ctx.workspace.name,
            detail=detail,
        )
    )
    db.commit()
    return {
        "ok": True,
        "plan_id": plan["id"],
        "message": (
            f"Upgrade request for {plan['name']} ({body.billing_cycle}) recorded. "
            "No payment was charged—your administrator will review and activate it."
        ),
    }


@router.post("/admin/apply/{workspace_id}")
def admin_apply_plan(
    workspace_id: str,
    body: AdminApplyPlanBody,
    ctx: AuthContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == workspace_id).first()
    if not lim:
        lim = UsageLimit(workspace_id=workspace_id)
        db.add(lim)
    if body.plan_id == "beta":
        lim.entitlement_tier = "beta"
        lim.daily_video_limit = 2
        lim.daily_publish_limit = 2
        lim.max_storage_mb = 5120
    else:
        spec = PLANS_BY_ID[body.plan_id]["limits"]
        lim.entitlement_tier = body.plan_id
        lim.daily_video_limit = spec["daily_video_limit"]
        lim.daily_publish_limit = spec["daily_publish_limit"]
        lim.max_llm_requests_per_day = spec["max_llm_requests_per_day"]
        lim.max_tts_requests_per_day = spec["max_tts_requests_per_day"]
        lim.max_storage_mb = spec["max_storage_mb"]
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            actor_user_id=ctx.user.id,
            action="admin.plan_applied",
            resource=workspace_id,
            detail=f"tier={lim.entitlement_tier}",
        )
    )
    db.commit()
    return {"ok": True, "workspace_id": workspace_id, "entitlement_tier": lim.entitlement_tier}
