"""Tests for core offline modules: duplicates, scenes, subtitles, security, scheduler, YouTube mocks, and real integration."""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from core.agent import AutonomousAgent
from core.duplicate_detector import DuplicateDetector, compute_similarity
from core.pipeline import ShortsPipeline
from core.scene_planner import ScenePlanner, split_devanagari_graphemes
from core.scheduler import ist_to_utc_iso, validate_future_publish_time
from core.script_generator import SAMPLE_OFFLINE_SCRIPT
from core.security import ensure_safe_path, redact_secrets, validate_upload_file
from core.subtitle_generator import generate_subtitles
from core.topic_generator import TopicGenerator
from core.youtube_uploader import YouTubeUploader
from database.db import utc_now_iso


def test_security_redaction_and_safe_path(tmp_path):
    msg = "Failed with AIzaAbCdEfGhIjKlMnOpQrStUvWxYz1234 and gsk_1234567890abcdefghijklmnop"
    cleaned = redact_secrets(msg)
    assert "AIza" not in cleaned
    assert "gsk_" not in cleaned

    base = tmp_path / "allowed"
    base.mkdir()
    assert ensure_safe_path(base, base / "ok.txt").name == "ok.txt"
    with pytest.raises(ValueError):
        ensure_safe_path(base, base / ".." / "escape.txt")

    with pytest.raises(ValueError):
        validate_upload_file("evil.exe", 100, {".mp3", ".wav"}, 10)


def test_devanagari_grapheme_and_subtitles(tmp_path):
    complex_words = ["क्योंकि", "क्षमता", "दृष्टिकोण", "प्रेरणा", "आत्मविश्वास", "प्रगति"]
    for w in complex_words:
        clusters = split_devanagari_graphemes(w)
        assert "".join(clusters) == w
        assert len(clusters) >= 2

    planner = ScenePlanner()
    scenes = planner.build_scenes("क्योंकि क्षमता और दृष्टिकोण से प्रेरणा, आत्मविश्वास तथा प्रगति आती है।")
    planner.apply_measured_durations(scenes, [3.0] * len(scenes), timing_source="measured")
    srt, ass, events, font = generate_subtitles(scenes, tmp_path, fonts_dir=tmp_path)
    assert srt.exists() and ass.exists()
    ass_text = ass.read_text(encoding="utf-8")
    for w in ["क्योंकि", "क्षमता", "दृष्टिकोण", "प्रेरणा", "आत्मविश्वास", "प्रगति"]:
        assert w in ass_text
    assert all(e.end > e.start for e in events)


def test_duplicate_detector_hindi_normalization(tmp_db):
    tg = TopicGenerator(tmp_db)
    assert len(tg.list_topics()) >= 10
    tmp_db.execute(
        """
        INSERT INTO scripts (
            id, topic_text, category, body, script_hash, word_count, created_at, updated_at
        ) VALUES ('scr_1', 'Test', 'student_motivation', ?, ?, 50, ?, ?)
        """,
        (SAMPLE_OFFLINE_SCRIPT, DuplicateDetector(tmp_db).check(SAMPLE_OFFLINE_SCRIPT).script_hash, utc_now_iso(), utc_now_iso()),
    )
    dd = DuplicateDetector(tmp_db)
    res = dd.check(SAMPLE_OFFLINE_SCRIPT)
    assert res.is_exact_duplicate is True
    assert compute_similarity("आज दस मिनट पढ़ाई करो", "आज दस मिनट पढ़ाई करो!") > 0.99


def test_scheduler_ist_to_utc_and_future_validation():
    utc_str = ist_to_utc_iso("2027-01-15 10:30", "Asia/Kolkata")
    assert utc_str == "2027-01-15T05:00:00Z"
    ok_future, _ = validate_future_publish_time(
        (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    assert ok_future is True
    ok_past, _ = validate_future_publish_time("2020-01-01T00:00:00Z")
    assert ok_past is False


def test_youtube_uploader_safety_and_mocked_private_upload(tmp_settings, tmp_db, tmp_path):
    dummy_mp4 = tmp_path / "sample.mp4"
    dummy_mp4.write_bytes(b"0" * 4096)
    tmp_db.execute(
        """
        INSERT INTO scripts (id, topic_text, category, body, script_hash, word_count, created_at, updated_at)
        VALUES ('scr_yt', 't', 'student_motivation', 'बड़ी बात', 'h1', 2, ?, ?)
        """,
        (utc_now_iso(), utc_now_iso()),
    )
    tmp_db.execute(
        """
        INSERT INTO videos (
            id, script_id, topic_text, category, title, description, hashtags_json,
            status, output_dir, video_path, quality_status, created_at, updated_at
        ) VALUES ('vid_yt', 'scr_yt', 't', 'student_motivation', 'Test Title', 'Desc', '["#Shorts"]',
                  'APPROVED', ?, ?, 'PASS', ?, ?)
        """,
        (str(tmp_path), str(dummy_mp4), utc_now_iso(), utc_now_iso()),
    )
    uploader = YouTubeUploader(tmp_settings, tmp_db, service_factory=lambda: MagicMock())
    # Must refuse without explicit approval!
    with pytest.raises(PermissionError):
        uploader.upload_video("vid_yt", explicit_user_approval=False)

    # Mock resumable upload
    mock_service = MagicMock()
    mock_req = MagicMock()
    mock_req.next_chunk.return_value = (None, {"id": "YT_TEST_123"})
    mock_service.videos.return_value.insert.return_value = mock_req

    import sys, types
    fake_http = types.ModuleType("googleapiclient.http")
    fake_http.MediaFileUpload = lambda *a, **kw: MagicMock()
    sys.modules.setdefault("googleapiclient", types.ModuleType("googleapiclient"))
    sys.modules["googleapiclient.http"] = fake_http

    uploader_ok = YouTubeUploader(tmp_settings, tmp_db, service_factory=lambda: mock_service)
    r1 = uploader_ok.upload_video("vid_yt", visibility="private", explicit_user_approval=True)
    assert r1["status"] == "UPLOADED_PRIVATE"
    assert r1["youtube_video_id"] == "YT_TEST_123"
    # Second attempt blocked by idempotency!
    r2 = uploader_ok.upload_video("vid_yt", visibility="private", explicit_user_approval=True)
    assert r2["status"] == "SKIPPED_ALREADY_UPLOADED"


@pytest.mark.integration
def test_real_offline_pipeline_and_daily_idempotency(tmp_settings, tmp_db):
    if shutil.which(tmp_settings.ffmpeg_path) is None:
        pytest.skip("FFmpeg not installed")
    root = Path(__file__).resolve().parent.parent
    tmp_settings.espeak_path = str(root / "tools" / "espeak-ng" / "eSpeak NG" / "espeak-ng.exe")
    if not Path(tmp_settings.espeak_path).exists():
        pytest.skip("eSpeak NG not installed")

    # Explicitly opt into legacy offline pipeline only for regression testing on CPU-only machine.
    tmp_settings.offline_template_enabled = True
    tmp_settings.operating_mode = "manual_offline"
    tmp_settings.daily_video_limit = 1
    agent = AutonomousAgent(tmp_settings, tmp_db)
    r1 = agent.run_daily_cycle(
        date_override="2026-12-31",
        visual_source="procedural",
        tts_provider="espeak",
        preferred_provider="template",
        allow_template=True,
        allow_procedural_fallback=True,
        enforce_resource_limits=False,
    )
    assert r1["status"] == "COMPLETED"
    assert r1["quality_status"] in {"PASS", "WARNING"}
    # Running again for the exact same scheduled occurrence must skip duplicate!
    r2 = agent.run_daily_cycle(
        date_override="2026-12-31",
        visual_source="procedural",
        tts_provider="espeak",
        preferred_provider="template",
        allow_template=True,
        allow_procedural_fallback=True,
        enforce_resource_limits=False,
    )
    assert r2["status"] == "SKIPPED_DUPLICATE"
