"""Tests for 2-different-category daily runs, real YouTube view-based category lock-in,
and Part 1 / Part 2 series continuity.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from core.analytics import AnalyticsService
from core.topic_generator import TopicGenerator
from core.youtube_uploader import YouTubeUploader


def _seed_video(db, vid_id: str, cat: str, views: int | None, likes: int = 0) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    sid = f"scr_{vid_id}"
    db.execute(
        "INSERT INTO scripts (id,topic_text,category,body,script_hash,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
        (sid, f"Topic {vid_id}", cat, "हिंदी स्क्रिप्ट।", f"hash_{vid_id}", now, now),
    )
    db.execute(
        "INSERT INTO videos (id,script_id,topic_text,category,title,status,output_dir,video_path,quality_status,created_at,updated_at) VALUES (?,?,?,?,?,'PUBLISHED','o','o/v.mp4','PASS',?,?)",
        (vid_id, sid, f"Topic {vid_id}", cat, f"Title {vid_id}", now, now),
    )
    if views is not None:
        db.execute(
            "INSERT INTO analytics_snapshots (video_id,youtube_video_id,views,likes,comments,raw_json,fetched_at) VALUES (?,?,?,?,0,'{}',?)",
            (vid_id, f"yt_{vid_id}", views, likes, now),
        )


def test_topic_selector_enforces_different_categories():
    from pathlib import Path
    import tempfile
    from database.db import Database

    with tempfile.TemporaryDirectory() as td:
        db = Database(Path(td) / "t.db")
        tg = TopicGenerator(db)
        first = tg.select_next_topic()
        second = tg.select_next_topic(exclude_categories=[first["category"]])
        assert first["category"] != second["category"]
        db.close_thread_conn()


def test_audience_strategy_explores_then_locks_onto_clear_winner(tmp_settings, tmp_db):
    yt = YouTubeUploader(tmp_settings, tmp_db)
    svc = AnalyticsService(tmp_db, yt)

    # 0 views -> stays exploring honestly
    strat0 = svc.determine_audience_strategy()
    assert strat0["phase"] == "exploring"
    assert strat0["winning_category"] is None

    # 3 videos in discipline (high views: avg 300) vs 3 in productivity (low views: avg 80)
    for i, v in enumerate((280, 320, 300)):
        _seed_video(tmp_db, f"d{i}", "discipline", views=v, likes=25)
    for i, v in enumerate((70, 80, 90)):
        _seed_video(tmp_db, f"p{i}", "productivity", views=v, likes=5)

    perf = svc.get_category_performance()
    assert perf[0]["category"] == "discipline"
    assert perf[0]["avg_views"] == 300.0

    strat = svc.determine_audience_strategy()
    assert strat["phase"] == "focused"
    assert strat["mode"] == "auto_data_driven"
    assert strat["winning_category"] == "discipline"

    # Manual override wins when set
    tmp_db.set_setting("locked_category", "job_rejection")
    strat_manual = svc.determine_audience_strategy()
    assert strat_manual["phase"] == "focused"
    assert strat_manual["mode"] == "manual_lock"
    assert strat_manual["winning_category"] == "job_rejection"


def test_youtube_stats_sync_reads_real_statistics(tmp_settings, tmp_db, tmp_path):
    _seed_video(tmp_db, "v_sync", "discipline", views=None)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tmp_db.execute(
        "INSERT INTO upload_records (id,video_id,idempotency_key,youtube_video_id,status,created_at,updated_at) VALUES ('u1','v_sync','yt_upload:v_sync','YT123','UPLOADED_PRIVATE',?,?)",
        (now, now),
    )
    fake_svc = MagicMock()
    fake_svc.videos.return_value.list.return_value.execute.return_value = {
        "items": [{"id": "YT123", "statistics": {"viewCount": "412", "likeCount": "39", "commentCount": "7"}}]
    }
    yt = YouTubeUploader(tmp_settings, tmp_db, service_factory=lambda: fake_svc)
    tmp_settings.youtube_client_secrets_path = tmp_path / "cs.json"
    tmp_settings.youtube_token_path = tmp_path / "tok.json"
    tmp_settings.youtube_client_secrets_path.write_text('{"installed":{}}', encoding="utf-8")
    tmp_settings.youtube_token_path.write_text('{"token":"t","refresh_token":"r"}', encoding="utf-8")

    # Stub optional import check so mocked test runs regardless of environment
    import core.youtube_uploader as ytu
    orig = ytu._optional_imports_available
    ytu._optional_imports_available = lambda: True
    try:
        synced = AnalyticsService(tmp_db, yt).sync_uploaded_video_metrics()
    finally:
        ytu._optional_imports_available = orig

    assert synced == 1
    snap = tmp_db.fetch_one("SELECT views, likes, comments FROM analytics_snapshots WHERE youtube_video_id='YT123'")
    assert snap["views"] == 412 and snap["likes"] == 39 and snap["comments"] == 7


def test_series_queue_persists_part2_continuity(tmp_db):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _seed_video(tmp_db, "p1", "job_rejection", views=None)
    tmp_db.execute(
        """
        INSERT INTO series_queue (
            id, series_id, part_number, total_parts, parent_video_id, parent_script_id,
            parent_script_summary, topic_text, category, status, created_at, updated_at
        ) VALUES ('sq1', 'ser_abc', 2, 2, 'p1', 'scr_p1', 'Part 1 Hindi recap text', 'नौकरी रिजेक्शन से वापसी', 'job_rejection', 'PENDING', ?, ?)
        """,
        (now, now),
    )
    row = tmp_db.fetch_one("SELECT * FROM series_queue WHERE status='PENDING'")
    assert row["part_number"] == 2 and row["total_parts"] == 2
    assert "Part 1 Hindi recap" in row["parent_script_summary"]
