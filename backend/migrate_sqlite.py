"""Safe, idempotent SQLite -> PostgreSQL/SQLAlchemy migration utility.

Preserves:
- Original SQLite DB completely untouched (creates timestamped backup first!)
- Exact video IDs (e.g., vid_2b5b72fa965b), YouTube video IDs (2gx8syW1mMg),
  upload idempotency keys, scripts, performance snapshots, category rankings,
  strategy history, decisions, series, episodes, and verifies row counts & video files.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.config import get_backend_settings
from backend.database import SessionLocal, init_schema
from backend.models import (
    AgentDecision,
    AudienceInsight,
    CategoryPerformance,
    ContentStrategyHistory,
    GenerationJob,
    PerformanceSnapshot,
    PublishingSchedule,
    Script,
    SeriesEpisode,
    UploadRecord,
    UsageLimit,
    Video,
    VideoSeries,
    Workspace,
    YouTubeConnection,
)
from backend.security import encrypt_secret


def _parse_dt(raw: Any) -> datetime:
    if not raw:
        return datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _opt_dt(raw: Any) -> Optional[datetime]:
    return _parse_dt(raw) if raw else None


def migrate_sqlite_to_saas(
    sqlite_path: Path,
    *,
    owner_workspace_id: str = "ws_owner",
    backup_dir: Optional[Path] = None,
    migrate_token_path: Optional[Path] = None,
) -> dict[str, Any]:
    if not sqlite_path.exists():
        raise FileNotFoundError(f"Source SQLite database not found: {sqlite_path}")

    # 1. Backup source SQLite consistently (never destroy or alter original!)
    bk_root = backup_dir or (sqlite_path.parent / "backups")
    bk_root.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    bk_file = bk_root / f"pre_saas_migration_{ts}.db"
    src_conn = sqlite3.connect(str(sqlite_path))
    dst_bk = sqlite3.connect(str(bk_file))
    try:
        src_conn.backup(dst_bk)
    finally:
        dst_bk.close()
    src_conn.row_factory = sqlite3.Row

    bs = get_backend_settings()
    if not bs.database_url.startswith("postgresql"):
        init_schema()
    db = SessionLocal()
    report: dict[str, Any] = {"backup_path": str(bk_file), "counts": {}, "missing_video_files": []}
    try:
        # 2. Ensure owner workspace exists
        ws = db.query(Workspace).filter(Workspace.id == owner_workspace_id).first()
        if not ws:
            ws = Workspace(
                id=owner_workspace_id,
                name="Owner Studio (@RedditEmo)",
                slug="owner-studio",
                mode="owner",
                timezone=bs.default_timezone,
                onboarding_completed=True,
                onboarding_step=6,
                agent_active=False,
            )
            db.add(ws)
            db.flush()
        if not db.query(UsageLimit).filter(UsageLimit.workspace_id == ws.id).first():
            db.add(UsageLimit(workspace_id=ws.id, daily_video_limit=2, daily_publish_limit=2, allow_paid_api=False, entitlement_tier="owner"))
        if not db.query(PublishingSchedule).filter(PublishingSchedule.workspace_id == ws.id).first():
            db.add(PublishingSchedule(workspace_id=ws.id, automation_enabled=False))

        def _table_exists(name: str) -> bool:
            return bool(src_conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())

        def _rows(name: str) -> list[dict]:
            if not _table_exists(name):
                return []
            return [dict(r) for r in src_conn.execute(f"SELECT * FROM {name}").fetchall()]

        # 3. Scripts
        scripts = _rows("scripts")
        for r in scripts:
            if not db.query(Script).filter(Script.id == r["id"]).first():
                db.add(Script(
                    id=r["id"], workspace_id=ws.id, topic_text=r.get("topic_text", ""),
                    category=r.get("category", "student_motivation"), hook=r.get("hook", ""),
                    body=r.get("body", ""), practical_takeaway=r.get("practical_takeaway", ""),
                    ending=r.get("ending", ""), script_hash=r.get("script_hash", ""),
                    word_count=int(r.get("word_count") or 0), provider=r.get("provider", "gemini"),
                    model=r.get("model", ""),
                    content_package_json=json.loads(r.get("content_package_json") or "{}"),
                    series_id=r.get("series_id"), part_number=r.get("part_number"), total_parts=r.get("total_parts"),
                    created_at=_parse_dt(r.get("created_at")),
                ))
        db.flush()
        report["counts"]["scripts"] = len(scripts)

        # 4. Videos (preserves exact IDs & paths)
        videos = _rows("videos")
        for r in videos:
            vp = str(r.get("video_path") or "")
            if vp and not Path(vp).exists():
                report["missing_video_files"].append(vp)
            if not db.query(Video).filter(Video.id == r["id"]).first():
                sc_ok = r.get("script_id") if db.query(Script).filter(Script.id == r.get("script_id")).first() else None
                db.add(Video(
                    id=r["id"], workspace_id=ws.id, script_id=sc_ok, job_id=r.get("job_id"),
                    topic_text=r.get("topic_text", ""), category=r.get("category", "student_motivation"),
                    title=r.get("title", ""), description=r.get("description", ""),
                    hashtags_json=json.loads(r.get("hashtags_json") or "[]"),
                    status=r.get("status", "READY_FOR_REVIEW"), quality_status=r.get("quality_status", "PENDING"),
                    quality_report_json=json.loads(r.get("quality_report_json") or "{}"),
                    sources_json=json.loads(r.get("sources_json") or "[]"),
                    output_dir=r.get("output_dir", ""), video_path=vp, cover_path=r.get("cover_path", ""),
                    narration_path=r.get("narration_path", ""), duration_seconds=float(r.get("duration_seconds") or 0.0),
                    file_size_bytes=int(r.get("file_size_bytes") or 0),
                    script_provider=r.get("script_provider", ""), tts_provider=r.get("tts_provider", ""),
                    opening_hook=r.get("opening_hook", ""), story_format=r.get("story_format", "standalone"),
                    emotional_tone=r.get("emotional_tone", ""),
                    series_id=r.get("series_id"), part_number=r.get("part_number"), total_parts=r.get("total_parts"),
                    published_at_utc=_opt_dt(r.get("published_at_utc")),
                    approved_at=_opt_dt(r.get("approved_at")),
                    created_at=_parse_dt(r.get("created_at")),
                    updated_at=_parse_dt(r.get("updated_at")),
                ))
        db.flush()
        report["counts"]["videos"] = len(videos)

        # 5. Upload records (preserves exact idempotency_key & youtube_video_id!)
        uploads = _rows("upload_records")
        for r in uploads:
            if not db.query(UploadRecord).filter(UploadRecord.idempotency_key == r["idempotency_key"]).first():
                if db.query(Video).filter(Video.id == r["video_id"]).first():
                    db.add(UploadRecord(
                        id=r["id"], workspace_id=ws.id, video_id=r["video_id"],
                        idempotency_key=r["idempotency_key"], youtube_video_id=r.get("youtube_video_id"),
                        visibility=r.get("visibility", "private"),
                        scheduled_publish_at_utc=_opt_dt(r.get("scheduled_publish_at_utc")),
                        altered_content_disclosure=bool(r.get("altered_content_disclosure", 1)),
                        made_for_kids=bool(r.get("made_for_kids", 0)),
                        status=r.get("status", "UPLOAD_PENDING"),
                        error_message=r.get("error_message", ""),
                        created_at=_parse_dt(r.get("created_at")),
                        updated_at=_parse_dt(r.get("updated_at")),
                    ))
        db.flush()
        report["counts"]["upload_records"] = len(uploads)

        # 6. Performance snapshots (preserves NULLs honestly!)
        snaps = _rows("video_performance_snapshots")
        existing_snaps = db.query(PerformanceSnapshot).filter(PerformanceSnapshot.workspace_id == ws.id).count()
        if existing_snaps == 0:
            for r in snaps:
                if db.query(Video).filter(Video.id == r["video_id"]).first():
                    db.add(PerformanceSnapshot(
                        workspace_id=ws.id, video_id=r["video_id"], youtube_video_id=r["youtube_video_id"],
                        snapshot_bucket=r.get("snapshot_bucket", "adhoc"), age_hours=r.get("age_hours"),
                        privacy_status=r.get("privacy_status", "unknown"),
                        views=r.get("views"), engaged_views=r.get("engaged_views"),
                        likes=r.get("likes"), comments=r.get("comments"), shares=r.get("shares"),
                        watch_time_minutes=r.get("watch_time_minutes"),
                        avg_view_duration_seconds=r.get("avg_view_duration_seconds"),
                        avg_percentage_viewed=r.get("avg_percentage_viewed"),
                        subscribers_gained=r.get("subscribers_gained"), subscribers_lost=r.get("subscribers_lost"),
                        traffic_sources_json=json.loads(r["traffic_sources_json"]) if r.get("traffic_sources_json") else None,
                        source_api=r.get("source_api", "data_api_v3"),
                        fetched_at=_parse_dt(r.get("fetched_at")),
                    ))
        report["counts"]["performance_snapshots"] = len(snaps)

        # 7. Category performance, strategy history, insights, decisions, series
        for r in _rows("category_performance"):
            if not db.query(CategoryPerformance).filter(CategoryPerformance.workspace_id == ws.id, CategoryPerformance.category == r["category"]).first():
                db.add(CategoryPerformance(
                    workspace_id=ws.id, category=r["category"], learning_phase=r.get("learning_phase", "exploration"),
                    video_count=int(r.get("video_count") or 0), mature_video_count=int(r.get("mature_video_count") or 0),
                    median_views=r.get("median_views"), median_engaged_views=r.get("median_engaged_views"),
                    median_retention_pct=r.get("median_retention_pct"), composite_score=r.get("composite_score"),
                    allocation_weight=float(r.get("allocation_weight") or 0.0), confidence_level=r.get("confidence_level", "insufficient"),
                ))

        if db.query(ContentStrategyHistory).filter(ContentStrategyHistory.workspace_id == ws.id).count() == 0:
            for r in _rows("content_strategy_history"):
                db.add(ContentStrategyHistory(
                    workspace_id=ws.id, phase=r["phase"], primary_category=r.get("primary_category"),
                    allocation_json=json.loads(r.get("allocation_json") or "{}"), reason=r.get("reason", ""),
                    created_at=_parse_dt(r.get("created_at")),
                ))

        if db.query(AgentDecision).filter(AgentDecision.workspace_id == ws.id).count() == 0:
            for r in _rows("agent_decisions"):
                db.add(AgentDecision(
                    workspace_id=ws.id, decision_type=r["decision_type"], chosen_value=r["chosen_value"],
                    reason=r.get("reason", ""), created_at=_parse_dt(r.get("created_at")),
                ))

        for r in _rows("video_series"):
            if not db.query(VideoSeries).filter(VideoSeries.id == r["id"]).first():
                db.add(VideoSeries(
                    id=r["id"], workspace_id=ws.id, title=r["title"], category=r["category"],
                    format_type=r.get("format_type", "two_part"), is_fictional=bool(r.get("is_fictional")),
                    character_notes=r.get("character_notes", ""), planned_total_episodes=int(r.get("planned_total_episodes") or 2),
                    planned_conclusion=r.get("planned_conclusion", ""), status=r.get("status", "ACTIVE"),
                ))
        db.flush()
        for r in _rows("series_episodes"):
            if not db.query(SeriesEpisode).filter(SeriesEpisode.id == r["id"]).first():
                db.add(SeriesEpisode(
                    id=r["id"], workspace_id=ws.id, series_id=r["series_id"],
                    episode_number=int(r["episode_number"]), topic_text=r["topic_text"],
                    video_id=r.get("video_id"), youtube_video_id=r.get("youtube_video_id"),
                    previous_summary=r.get("previous_summary", ""), status=r.get("status", "PENDING"),
                ))

        # 8. Optional encrypted owner YouTube connection metadata (channel identity only if token not supplied)
        settings_map = {r["key"]: r["value"] for r in _rows("app_settings")}
        if settings_map.get("youtube_channel_id") and not db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == ws.id).first():
            enc_tok = ""
            scopes_list: list[str] = []
            st_str = "disconnected"
            if migrate_token_path and migrate_token_path.exists():
                raw_txt = migrate_token_path.read_text(encoding="utf-8")
                enc_tok = encrypt_secret(raw_txt)
                scopes_list = json.loads(raw_txt).get("scopes") or []
                st_str = "connected"
            db.add(YouTubeConnection(
                workspace_id=ws.id,
                channel_id=settings_map.get("youtube_channel_id", ""),
                channel_title=settings_map.get("youtube_channel_title", ""),
                channel_handle=settings_map.get("youtube_channel_handle", ""),
                encrypted_token_json=enc_tok,
                scopes_json=scopes_list,
                status=st_str,
            ))

        db.commit()
        report["verified"] = {
            "videos_in_target": db.query(Video).filter(Video.workspace_id == ws.id).count(),
            "uploads_in_target": db.query(UploadRecord).filter(UploadRecord.workspace_id == ws.id).count(),
            "snapshots_in_target": db.query(PerformanceSnapshot).filter(PerformanceSnapshot.workspace_id == ws.id).count(),
        }
        return report
    finally:
        db.close()
        src_conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate legacy ShortsPilot AI SQLite DB safely to SaaS DB.")
    parser.add_argument("--sqlite", default="data/shortspilot.db")
    parser.add_argument("--migrate-token", action="store_true", help="Encrypt and import secrets/token.json into owner workspace")
    args = parser.parse_args()
    tok_p = Path("secrets/token.json") if args.migrate_token else None
    out = migrate_sqlite_to_saas(Path(args.sqlite), migrate_token_path=tok_p)
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
