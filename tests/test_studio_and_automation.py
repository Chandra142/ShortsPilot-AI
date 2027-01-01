"""Tests for minimal studio navigation, schedule slots, OAuth expiry, and approval guards."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.scheduler import (
    compute_next_daily_run,
    get_windows_task_detail,
    next_available_publish_slot_utc,
    utc_iso_to_ist_label,
)
from core.youtube_uploader import YouTubeUploader


def test_next_daily_run_and_publish_slot_conversion():
    # 18:30 IST on 2026-12-31 == 13:00 UTC on 2026-12-31
    now_utc = datetime(2026, 12, 31, 13, 0, tzinfo=timezone.utc)
    # 08:00 IST already passed -> rolls to 2027-01-01 08:00 IST (02:30 UTC)
    next_gen = compute_next_daily_run("08:00", "Asia/Kolkata", now_utc=now_utc)
    assert next_gen.strftime("%Y-%m-%dT%H:%M:%SZ") == "2027-01-01T02:30:00Z"

    # 19:00 IST is 30 min ahead -> today's 19:00 IST (13:30 UTC)
    slot_1 = next_available_publish_slot_utc("19:00", "Asia/Kolkata", now_utc=now_utc)
    assert slot_1 == "2026-12-31T13:30:00Z"
    assert "07:00 PM IST" in utc_iso_to_ist_label(slot_1, "Asia/Kolkata")

    # Skip occupied slot -> rolls cleanly to tomorrow 19:00 IST (2027-01-01T13:30:00Z)
    slot_2 = next_available_publish_slot_utc(
        "19:00", "Asia/Kolkata", occupied_utc_isos={slot_1}, now_utc=now_utc
    )
    assert slot_2 == "2027-01-01T13:30:00Z"


def test_oauth_token_expiration_detection(tmp_settings, tmp_db, tmp_path):
    tmp_settings.youtube_client_secrets_path = tmp_path / "client_secret.json"
    tmp_settings.youtube_token_path = tmp_path / "token.json"
    tmp_settings.youtube_client_secrets_path.write_text('{"installed":{}}', encoding="utf-8")

    # Expired token with no refresh_token -> flagged expired!
    expired_iso = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    tmp_settings.youtube_token_path.write_text(
        json.dumps({"token": "x", "expiry": expired_iso}), encoding="utf-8"
    )
    yt = YouTubeUploader(tmp_settings, tmp_db)
    expired, msg = yt.check_token_health()
    assert expired is True
    assert "expired" in msg.lower() or "reconnect" in msg.lower()

    # Valid token with refresh_token -> healthy
    tmp_settings.youtube_token_path.write_text(
        json.dumps({"token": "x", "refresh_token": "r", "expiry": expired_iso}), encoding="utf-8"
    )
    expired2, _ = yt.check_token_health()
    assert expired2 is False


def test_schedule_persistence_and_approval_required_before_upload(tmp_settings, tmp_db, tmp_path):
    tmp_db.set_setting("daily_schedule_time", "08:00")
    tmp_db.set_setting("daily_publish_time", "19:00")
    tmp_db.set_setting("require_review_before_publish", "true")
    tmp_db.set_setting("allow_unattended_public_publish", "false")
    assert tmp_db.get_setting("daily_publish_time") == "19:00"
    assert tmp_db.get_setting("allow_unattended_public_publish") == "false"

    # Insert an unapproved READY_FOR_REVIEW video -> upload MUST refuse!
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    vp = tmp_path / "v.mp4"
    vp.write_bytes(b"mp4")
    tmp_db.execute(
        "INSERT INTO scripts (id,topic_text,category,body,script_hash,created_at,updated_at) VALUES ('sc1','t','discipline','b','h1',?,?)",
        (now, now),
    )
    tmp_db.execute(
        "INSERT INTO videos (id,script_id,topic_text,category,title,status,output_dir,video_path,quality_status,created_at,updated_at) VALUES ('v1','sc1','t','discipline','T','READY_FOR_REVIEW',?,?, 'PASS',?,?)",
        (str(tmp_path), str(vp), now, now),
    )
    yt = YouTubeUploader(tmp_settings, tmp_db)
    with pytest.raises(PermissionError):
        yt.upload_video("v1", visibility="private", explicit_user_approval=False)
    with pytest.raises(ValueError, match="APPROVED"):
        yt.upload_video("v1", visibility="private", explicit_user_approval=True)


def test_windows_task_detail_read_only():
    detail = get_windows_task_detail("ShortsPilotAI_NonExistent_Task_Check")
    assert isinstance(detail, dict)
    assert detail.get("registered") is False
