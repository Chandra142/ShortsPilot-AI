"""End-to-end backend, security, RBAC, isolation, demo, worker, scheduler, and migration tests.

Uses an isolated temporary SQLite SQLAlchemy database (never modifies production records).
All credentials and YouTube tokens in this file are synthetic test placeholders.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.config import get_backend_settings
from backend.database import Base, get_db
from backend.main import create_app
from backend.models import (
    AIProviderConfig,
    Invitation,
    OAuthState,
    PublishingSchedule,
    SystemFlag,
    UsageLimit,
    User,
    Video,
    Workspace,
    WorkspaceMembership,
)
from backend.security import (
    decrypt_secret,
    encrypt_secret,
    hash_opaque_token,
    hash_password,
    redact_text,
    safe_resolve_under_root,
    verify_password,
)
from backend.seed_demo import seed_demo_workspace
from workers.scheduler import tick_scheduler
from workers.worker import claim_next_job, recover_stale_jobs


@pytest.fixture()
def saas_env(tmp_path: Path):
    db_file = tmp_path / "saas_test.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    TestSession = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    # Seed isolated demo workspace + owner super_admin
    db = TestSession()
    seed_demo_workspace(db)
    owner_ws = Workspace(id="ws_owner_t", name="Owner Test", slug="owner-t", mode="owner", onboarding_completed=True, onboarding_step=6)
    owner_user = User(email="owner@example.com", full_name="Owner", password_hash=hash_password("StrongOwnerPass123!"), role="super_admin", email_verified=True)
    db.add_all([owner_ws, owner_user])
    db.flush()
    db.add(WorkspaceMembership(workspace_id=owner_ws.id, user_id=owner_user.id, role="workspace_owner"))
    db.add(UsageLimit(workspace_id=owner_ws.id, daily_video_limit=2, allow_paid_api=False))
    db.add(PublishingSchedule(workspace_id=owner_ws.id, automation_enabled=True))
    db.add(Video(id="vid_owner_1", workspace_id=owner_ws.id, title="Owner Private Video", category="discipline", status="READY_FOR_REVIEW", quality_status="PASS"))
    # Pre-seed an invitation token for customer A
    raw_inv_a = "inv_customer_a_token_123456"
    db.add(Invitation(email="alice@example.com", token_hash=hash_opaque_token(raw_inv_a), expires_at=datetime.now(timezone.utc) + timedelta(days=3)))
    raw_inv_b = "inv_customer_b_token_123456"
    db.add(Invitation(email="bob@example.com", token_hash=hash_opaque_token(raw_inv_b), expires_at=datetime.now(timezone.utc) + timedelta(days=3)))
    db.commit()
    db.close()

    def _override_db():
        s = TestSession()
        try:
            yield s
        finally:
            s.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    yield {"client": client, "Session": TestSession, "inv_a": raw_inv_a, "inv_b": raw_inv_b, "tmp_path": tmp_path}
    eng.dispose()


def _login(client: TestClient, email: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def test_argon2id_fernet_and_secret_redaction():
    pw = "SuperStrongPassword!2026"
    ph = hash_password(pw)
    assert ph.startswith("$argon2id$")
    assert verify_password(pw, ph) is True
    assert verify_password("wrong", ph) is False

    enc = encrypt_secret("AIzaFakeSecretKeyForTests123456", key_material="x" * 32)
    assert "AIza" not in enc
    assert decrypt_secret(enc, key_material="x" * 32) == "AIzaFakeSecretKeyForTests123456"
    assert "[REDACTED]" in redact_text("err AIzaFakeSecretKeyForTests123456 leaked")


def test_path_traversal_blocked(tmp_path: Path):
    allowed = tmp_path / "media"
    allowed.mkdir()
    good = allowed / "vid.mp4"
    good.write_bytes(b"ok")
    outside = tmp_path / "secret.txt"
    outside.write_text("nope", encoding="utf-8")
    assert safe_resolve_under_root(good, [allowed]) == good.resolve()
    assert safe_resolve_under_root(outside, [allowed]) is None
    assert safe_resolve_under_root(allowed / ".." / "secret.txt", [allowed]) is None


def test_unauthenticated_and_invite_only_registration_guards(saas_env):
    c = saas_env["client"]
    # Unauthenticated calls blocked
    assert c.get("/api/dashboard").status_code == 401
    assert c.get("/api/videos").status_code == 401
    assert c.get("/api/admin/overview").status_code == 401

    # Public registration blocked when invite-only
    r_no_inv = c.post("/api/auth/register", json={"email": "rand@example.com", "full_name": "Rand User", "workspace_name": "Rand WS", "password": "LongPassword123!"})
    assert r_no_inv.status_code == 403

    # Valid invite creates CUSTOMER (never admin!)
    r_ok = c.post("/api/auth/register", json={"email": "alice@example.com", "full_name": "Alice Creator", "workspace_name": "Alice Studio", "password": "LongPassword123!", "invite_token": saas_env["inv_a"]})
    assert r_ok.status_code == 201
    assert r_ok.json()["user"]["role"] == "customer"
    # Non-admin blocked from /api/admin/overview
    assert c.get("/api/admin/overview").status_code == 403


def test_cross_workspace_isolation_and_csrf_protection(saas_env):
    c = saas_env["client"]
    # Register Alice
    r_a = c.post("/api/auth/register", json={"email": "alice@example.com", "full_name": "Alice", "workspace_name": "Alice WS", "password": "LongPassword123!", "invite_token": saas_env["inv_a"]})
    assert r_a.status_code == 201
    csrf_a = r_a.json()["csrf_token"]

    # CSRF missing -> 403 on state-changing POST
    r_no_csrf = c.post("/api/jobs", json={"topic": "Test", "category": "auto"})
    assert r_no_csrf.status_code == 403

    # Alice CANNOT access Owner's video (IDOR blocked -> 404!)
    assert c.get("/api/videos/vid_owner_1").status_code == 404
    assert c.post("/api/videos/vid_owner_1/approve", headers={"X-CSRF-Token": csrf_a}).status_code == 404
    assert c.delete("/api/videos/vid_owner_1?confirm=true", headers={"X-CSRF-Token": csrf_a}).status_code == 404
    assert c.get("/api/videos/vid_owner_1/media/video").status_code == 404


def test_demo_mode_isolated_from_production(saas_env):
    c = saas_env["client"]
    r = c.get("/api/demo/overview")
    assert r.status_code == 200
    body = r.json()
    assert body["is_demo"] is True
    assert all(v["id"] != "vid_owner_1" for v in body["videos"])
    assert "AIza" not in str(body)

    sim = c.post("/api/demo/simulate-create")
    assert sim.status_code == 200 and sim.json()["status"] == "SIMULATED"


def test_admin_console_flags_and_byok_masking(saas_env):
    c = saas_env["client"]
    csrf = _login(c, "owner@example.com", "StrongOwnerPass123!")
    r_adm = c.get("/api/admin/overview")
    assert r_adm.status_code == 200
    assert "workspaces" in r_adm.json()

    # Save Gemini BYOK with mocked verification -> never echoed back in plaintext!
    with patch("backend.api.workspace_routes.verify_gemini_api_key", return_value=(True, "Verified")):
        r_save = c.post(
            "/api/settings/ai-provider",
            headers={"X-CSRF-Token": csrf},
            json={"provider": "gemini", "api_key": "AIzaFakeKeyMaterial99998888", "free_tier_confirmed": True},
        )
    assert r_save.status_code == 200
    assert "AIzaFakeKeyMaterial99998888" not in r_save.text
    assert "..." in r_save.json()["key_hint"]

    r_set = c.get("/api/settings")
    assert "AIzaFakeKeyMaterial99998888" not in r_set.text


def test_invalid_oauth_state_rejected(saas_env):
    c = saas_env["client"]
    r = c.get("/api/settings/youtube/callback?code=fake&state=bogus_state", follow_redirects=False)
    assert r.status_code == 307
    assert "youtube=error" in r.headers["location"]


def test_worker_claim_stale_recovery_and_scheduler_slots(saas_env):
    db = saas_env["Session"]()
    try:
        # IST 14:15 on 2027-01-03 = UTC 08:45 -> both Slot 1 (08:00) and Slot 2 (14:00) due!
        res = tick_scheduler(db, now_utc=datetime(2027, 1, 3, 8, 45, tzinfo=timezone.utc))
        assert res["slot1_queued"] == 1 and res["slot2_queued"] == 1
        # Running again same minute is strictly idempotent (0 duplicates!)
        res2 = tick_scheduler(db, now_utc=datetime(2027, 1, 3, 8, 45, tzinfo=timezone.utc))
        assert res2["slot1_queued"] == 0 and res2["slot2_queued"] == 0

        # Worker claims FIFO respecting global_concurrency=1
        j1 = claim_next_job(db, "w_test_1")
        assert j1 is not None and j1.status == "GENERATING_SCRIPT"

        # Simulate stale heartbeat -> auto recovered back to QUEUED
        j1.heartbeat_at = datetime.now(timezone.utc) - timedelta(minutes=45)
        db.commit()
        assert recover_stale_jobs(db, stale_minutes=30) == 1
        db.refresh(j1)
        assert j1.status == "QUEUED"
    finally:
        db.close()


def test_assistant_chat_public_guide_and_auth_byok_isolation(saas_env):
    c = saas_env["client"]
    # Public visitor gets built-in guide without consuming Gemini quota
    r_pub = c.post("/api/assistant/chat", json={"message": "How do I connect YouTube?"})
    assert r_pub.status_code == 200
    assert r_pub.json()["source"] == "guide"
    assert "OAuth" in r_pub.json()["reply"]

    # Authenticated user with verified Gemini BYOK key routes through Gemini (CSRF required!)
    csrf = _login(c, "owner@example.com", "StrongOwnerPass123!")
    assert c.post("/api/assistant/chat", json={"message": "Hello"}).status_code == 403

    with patch("backend.api.workspace_routes.verify_gemini_api_key", return_value=(True, "Verified")):
        c.post(
            "/api/settings/ai-provider",
            headers={"X-CSRF-Token": csrf},
            json={"provider": "gemini", "api_key": "AIzaFakeAssistantKey12345", "free_tier_confirmed": True},
        )
    with patch("backend.api.assistant_routes._ask_gemini", return_value="Here is a helpful AI answer."):
        r_ai = c.post(
            "/api/assistant/chat",
            headers={"X-CSRF-Token": csrf},
            json={"message": "Give me a study tip"},
        )
    assert r_ai.status_code == 200
    assert r_ai.json() == {"reply": "Here is a helpful AI answer.", "source": "gemini"}
    assert "AIza" not in r_ai.text


def test_worker_youtube_schedule_existing_and_emergency_stop(saas_env):
    from unittest.mock import MagicMock
    from backend.models import UploadRecord, YouTubeConnection
    from backend.services.youtube_worker import process_pending_youtube_uploads

    db = saas_env["Session"]()
    try:
        ws = db.query(Workspace).filter(Workspace.id == "ws_owner_t").first()
        vid = db.query(Video).filter(Video.id == "vid_owner_1").first()
        vid.status = "APPROVED"
        db.add(YouTubeConnection(
            workspace_id=ws.id, channel_id="UC_TEST", status="connected",
            scopes_json=["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl"],
        ))
        future_dt = datetime.now(timezone.utc) + timedelta(hours=3)
        db.add(UploadRecord(
            workspace_id=ws.id, video_id=vid.id, idempotency_key="yt_upload:vid_owner_1",
            youtube_video_id="YT_EXIST_1", status="UPLOAD_PENDING",
            scheduled_publish_at_utc=future_dt, altered_content_disclosure=True, made_for_kids=False,
        ))
        db.commit()

        # Emergency publishing stop blocks queue immediately
        db.add(SystemFlag(key="emergency_publishing_stop", value_text="true"))
        db.commit()
        fake_yt = MagicMock()
        assert process_pending_youtube_uploads(db, service_factory=lambda _c: fake_yt)["scheduled"] == 0

        # Lift emergency stop -> executes videos.update preserving disclosures!
        db.query(SystemFlag).filter(SystemFlag.key == "emergency_publishing_stop").first().value_text = "false"
        db.commit()
        fake_yt.videos.return_value.list.return_value.execute.return_value = {
            "items": [{"id": "YT_EXIST_1", "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}]
        }
        res = process_pending_youtube_uploads(db, service_factory=lambda _c: fake_yt)
        assert res["scheduled"] == 1
        upd_kwargs = fake_yt.videos.return_value.update.call_args.kwargs
        assert upd_kwargs["body"]["status"]["containsSyntheticMedia"] is True
        db.refresh(vid)
        assert vid.status == "SCHEDULED"
    finally:
        db.close()


def test_sync_workspace_analytics_nulls_and_published_sync(saas_env):
    from unittest.mock import MagicMock
    from backend.models import CategoryPerformance, ContentStrategyHistory, PerformanceSnapshot, UploadRecord, YouTubeConnection
    from backend.services.youtube_worker import sync_workspace_analytics

    db = saas_env["Session"]()
    try:
        ws = db.query(Workspace).filter(Workspace.id == "ws_owner_t").first()
        vid = db.query(Video).filter(Video.id == "vid_owner_1").first()
        pub_dt = datetime.now(timezone.utc) - timedelta(hours=24)
        db.add(YouTubeConnection(workspace_id=ws.id, channel_id="UC_TEST", status="connected"))
        db.add(UploadRecord(
            workspace_id=ws.id, video_id=vid.id, idempotency_key="yt_upload:sync1",
            youtube_video_id="YT_SYNC_1", visibility="private", status="UPLOADED_PRIVATE",
        ))
        db.commit()

        fake_yt = MagicMock()
        fake_yt.videos.return_value.list.return_value.execute.return_value = {
            "items": [{
                "id": "YT_SYNC_1",
                "snippet": {"publishedAt": pub_dt.isoformat().replace("+00:00", "Z")},
                "status": {"privacyStatus": "public"},
                "statistics": {"viewCount": "140", "likeCount": "12", "commentCount": "1"},
            }]
        }
        fake_an = MagicMock()
        fake_an.reports.return_value.query.return_value.execute.return_value = {
            "columnHeaders": [{"name": "views"}, {"name": "engagedViews"}, {"name": "averageViewPercentage"}],
            "rows": [[140, 95, 64.5]],
        }
        out = sync_workspace_analytics(db, ws, yt_service_override=fake_yt, analytics_service_override=fake_an)
        assert out["synced"] == 1 and out["analytics_api_available"] is True

        snap = db.query(PerformanceSnapshot).filter(PerformanceSnapshot.youtube_video_id == "YT_SYNC_1").first()
        assert snap.views == 140 and snap.engaged_views == 95 and snap.avg_percentage_viewed == 64.5
        assert snap.shares is None  # missing metric stays honestly NULL!
        upl = db.query(UploadRecord).filter(UploadRecord.youtube_video_id == "YT_SYNC_1").first()
        assert upl.status == "PUBLISHED" and upl.visibility == "public"
        assert db.query(CategoryPerformance).filter(CategoryPerformance.workspace_id == ws.id).count() >= 1
        assert db.query(ContentStrategyHistory).filter(ContentStrategyHistory.workspace_id == ws.id).count() >= 1
    finally:
        db.close()


def test_plans_upgrade_request_and_admin_apply(saas_env):
    c = saas_env["client"]
    r_list = c.get("/api/plans")
    assert r_list.status_code == 200
    assert r_list.json()["checkout_enabled"] is False
    plan_ids = [p["id"] for p in r_list.json()["plans"]]
    assert plan_ids == ["starter", "pro", "agency"]

    # Customer requests Pro upgrade (no charge!) -> logged; customer cannot self-apply
    r_reg = c.post("/api/auth/register", json={
        "email": "alice@example.com", "full_name": "Alice", "workspace_name": "Alice Studio",
        "password": "LongPassword123!", "invite_token": saas_env["inv_a"],
    })
    csrf_a = r_reg.json()["csrf_token"]
    ws_a = r_reg.json()["workspace"]["id"]

    r_req = c.post("/api/plans/request", headers={"X-CSRF-Token": csrf_a}, json={"plan_id": "pro", "billing_cycle": "yearly"})
    assert r_req.status_code == 200 and "No payment was charged" in r_req.json()["message"]
    assert c.post(f"/api/plans/admin/apply/{ws_a}", headers={"X-CSRF-Token": csrf_a}, json={"plan_id": "agency"}).status_code == 403

    # Owner super_admin applies Creator Pro -> updates actual UsageLimit entitlements!
    csrf_o = _login(c, "owner@example.com", "StrongOwnerPass123!")
    r_app = c.post(f"/api/plans/admin/apply/{ws_a}", headers={"X-CSRF-Token": csrf_o}, json={"plan_id": "pro"})
    assert r_app.status_code == 200 and r_app.json()["entitlement_tier"] == "pro"
    db = saas_env["Session"]()
    try:
        lim = db.query(UsageLimit).filter(UsageLimit.workspace_id == ws_a).first()
        assert lim.entitlement_tier == "pro" and lim.daily_video_limit == 2 and lim.max_storage_mb == 10240
    finally:
        db.close()


def test_export_workspace_xlsx_sheets_and_formula_safety(saas_env):
    import io
    from openpyxl import load_workbook

    c = saas_env["client"]
    _login(c, "owner@example.com", "StrongOwnerPass123!")
    db = saas_env["Session"]()
    try:
        v = db.query(Video).filter(Video.id == "vid_owner_1").first()
        v.title = "=HYPERLINK(\"http://evil.example\")"
        db.commit()
    finally:
        db.close()

    r = c.get("/api/settings/export/xlsx")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert r.content[:4] == b"PK\x03\x04"

    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Workspace", "Videos", "Scripts", "Series", "Decisions"]
    # Formula injection neutralized with leading apostrophe!
    assert wb["Videos"]["A2"].value.startswith("'")
    assert "AIza" not in str([[cell.value for cell in row] for row in wb["Workspace"].iter_rows()])


def test_normalize_database_url_for_neon_and_render():
    from backend.config import normalize_database_url

    assert (
        normalize_database_url("postgres://u:p@ep-abc.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://u:p@ep-abc.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql://u:p@ep-abc.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://u:p@ep-abc.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql+psycopg://u:p@host/db")
        == "postgresql+psycopg://u:p@host/db"
    )
    assert normalize_database_url("sqlite:///data/test.db") == "sqlite:///data/test.db"


def test_worker_once_and_github_dispatch_helper(saas_env, monkeypatch):
    from unittest.mock import MagicMock, patch
    from backend.config import get_backend_settings
    from backend.api.workspace_routes import _trigger_github_worker
    from workers import worker as worker_mod

    monkeypatch.setenv("GITHUB_DISPATCH_TOKEN", "ghp_fake_test_token")
    monkeypatch.setenv("GITHUB_REPO", "Chandra142/ShortsPilot-AI")
    get_backend_settings.cache_clear()
    try:
        fake_resp = MagicMock(status_code=204)
        with patch("backend.api.workspace_routes.httpx.post", return_value=fake_resp) as m_post:
            assert _trigger_github_worker() is True
            assert "actions/workflows/render-worker.yml/dispatches" in m_post.call_args.args[0]
    finally:
        monkeypatch.delenv("GITHUB_DISPATCH_TOKEN", raising=False)
        monkeypatch.delenv("GITHUB_REPO", raising=False)
        get_backend_settings.cache_clear()

    # Worker --once mode updates heartbeat and returns clean summary with zero jobs queued
    monkeypatch.setattr(worker_mod, "SessionLocal", saas_env["Session"])
    with patch("workers.worker.process_pending_youtube_uploads", return_value={"uploaded": 0, "scheduled": 0, "failed": 0}):
        summary = worker_mod.run_worker_once(max_jobs=1)
    assert summary["processed"] == 0
    assert summary["uploads_processed"] == 0


def test_cleanup_published_video_files_safety_guards(saas_env, tmp_path):
    from backend.services.youtube_worker import cleanup_published_video_files

    media_root = tmp_path / "output"
    vid_dir = media_root / "ws_owner_t" / "vid_pub_1"
    vid_dir.mkdir(parents=True)
    mp4 = vid_dir / "final_video.mp4"
    mp4.write_bytes(b"fake mp4")

    db = saas_env["Session"]()
    try:
        v = db.query(Video).filter(Video.id == "vid_owner_1").first()
        v.output_dir = str(vid_dir)
        v.video_path = str(mp4)
        v.file_size_bytes = 8

        # Must REFUSE deletion when not PUBLISHED yet
        v.status = "SCHEDULED"
        assert cleanup_published_video_files(v, "YT_123", media_root=media_root) is False
        assert mp4.exists()

        # Must DELETE safely once PUBLISHED with YouTube ID inside media_root
        v.status = "PUBLISHED"
        assert cleanup_published_video_files(v, "YT_123", media_root=media_root) is True
        assert not vid_dir.exists()
        assert v.video_path == "" and v.file_size_bytes == 0

        # Must REFUSE path traversal outside media_root
        outside = tmp_path / "outside_dir"
        outside.mkdir()
        (outside / "keep.txt").write_text("safe")
        v.output_dir = str(outside)
        assert cleanup_published_video_files(v, "YT_123", media_root=media_root) is False
        assert (outside / "keep.txt").exists()
    finally:
        db.close()
