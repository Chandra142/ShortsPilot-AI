"""Secure first super-administrator initialization CLI (never hardcodes passwords)."""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from backend.config import get_backend_settings
from backend.database import SessionLocal, init_schema
from backend.models import PublishingSchedule, UsageLimit, User, Workspace, WorkspaceMembership
from backend.security import hash_password


def bootstrap_admin(
    email: str,
    full_name: str,
    password: str,
    workspace_name: str = "Owner Studio",
    *,
    reset_password: bool = False,
) -> None:
    if len(password) < 12:
        raise ValueError("Administrator password must be at least 12 characters.")
    s = get_backend_settings()
    if not s.database_url.startswith("postgresql"):
        init_schema()
    db = SessionLocal()
    try:
        clean_email = email.strip().lower()
        existing = db.query(User).filter(User.email == clean_email).first()
        if existing:
            if not reset_password:
                print(
                    f"Admin account '{clean_email}' already exists. "
                    "Pass --reset-password to set a new password and unlock the account."
                )
                return
            existing.password_hash = hash_password(password)
            existing.failed_login_count = 0
            existing.locked_until = None
            existing.is_active = True
            existing.is_suspended = False
            db.commit()
            print(f"Password updated and account unlocked for '{clean_email}'.")
            return
        ws = db.query(Workspace).filter(Workspace.mode == "owner").first()
        if not ws:
            ws = Workspace(
                id="ws_owner",
                name=workspace_name,
                slug="owner-studio",
                mode="owner",
                timezone=s.default_timezone,
                onboarding_completed=True,
                onboarding_step=6,
                agent_active=False,
            )
            db.add(ws)
            db.flush()
            db.add(UsageLimit(workspace_id=ws.id, daily_video_limit=2, daily_publish_limit=2, allow_paid_api=False, entitlement_tier="owner"))
            db.add(PublishingSchedule(workspace_id=ws.id, automation_enabled=False))

        user = User(
            email=clean_email,
            full_name=full_name.strip(),
            password_hash=hash_password(password),
            role="super_admin",
            email_verified=True,
            is_active=True,
        )
        db.add(user)
        db.flush()
        db.add(WorkspaceMembership(workspace_id=ws.id, user_id=user.id, role="workspace_owner"))
        db.commit()
        print(f"Created super_admin '{clean_email}' attached to owner workspace '{ws.id}'.")
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize ShortsPilot AI first super-administrator.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", default="Owner")
    parser.add_argument("--workspace", default="Owner Studio (@RedditEmo)")
    parser.add_argument("--reset-password", action="store_true", help="Update password and unlock an existing admin account")
    args = parser.parse_args()
    pw = os.getenv("ADMIN_INIT_PASSWORD")
    if not pw:
        pw = getpass.getpass("Enter strong password (>= 12 chars): ")
        pw_confirm = getpass.getpass("Confirm password (type again): ")
        if pw != pw_confirm:
            print("ERROR: Passwords did not match. Please try again.", file=sys.stderr)
            return 1
    try:
        bootstrap_admin(args.email, args.name, pw, args.workspace, reset_password=args.reset_password)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
