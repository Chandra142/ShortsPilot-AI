"""SaaS background YouTube upload/scheduling and nightly analytics sync service.

Reuses existing ShortsPilot AI core logic (`core.audience_analyzer`, `core.performance_tracker`)
with strict per-workspace tenant isolation, encrypted OAuth refresh tokens, zero-cost guards,
and honest NULL handling for unavailable YouTube Analytics API v2 metrics.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from sqlalchemy.orm import Session

from backend.config import get_backend_settings
from backend.models import (
    AgentDecision,
    AuditLog,
    CategoryPerformance,
    ContentStrategyHistory,
    PerformanceSnapshot,
    Script,
    SeriesEpisode,
    SystemFlag,
    UploadRecord,
    Video,
    YouTubeConnection,
    Workspace,
)
from backend.security import redact_text
from backend.services.youtube_oauth import (
    WEB_YOUTUBE_SCOPES,
    refresh_workspace_access_token,
)
from core.audience_analyzer import HEURISTIC_WEIGHTS, _median, _winsorize_upper
from core.performance_tracker import classify_snapshot_bucket
from core.topic_generator import EXPLORATION_CATEGORIES

log = logging.getLogger("shortspilot.yt_worker")

MANAGE_SCOPES = {
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtubepartner",
}
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"


def _flag_on(db: Session, key: str, default: bool = False) -> bool:
    row = db.query(SystemFlag).filter(SystemFlag.key == key).first()
    return (row.value_text.lower() in {"1", "true", "yes", "on"}) if row else default


def _build_google_clients(
    db: Session,
    conn: YouTubeConnection,
) -> tuple[Optional[Any], Optional[Any], str]:
    """Build YouTube Data v3 (+ Analytics v2 if scope granted) from refreshed OAuth token."""
    access_token = refresh_workspace_access_token(db, conn)
    if not access_token:
        return None, None, conn.last_error_summary or "YouTube authorization unavailable."
    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        scopes = list(conn.scopes_json or WEB_YOUTUBE_SCOPES)
        creds = Credentials(token=access_token, scopes=scopes)
        yt_svc = build("youtube", "v3", credentials=creds, cache_discovery=False)
        an_svc = (
            build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
            if ANALYTICS_SCOPE in scopes
            else None
        )
        return yt_svc, an_svc, ""
    except Exception as exc:
        return None, None, redact_text(str(exc))[:250]


def _parse_iso(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _opt_int(val: Any) -> Optional[int]:
    if val is None or val == "":
        return None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def _opt_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def cleanup_published_video_files(video: Video, youtube_video_id: str, media_root: Optional[Path] = None) -> bool:
    """Safely remove heavy local video/audio files ONLY after YouTube confirms PUBLIC publication.

    Preserves all DB metadata, scripts, YouTube video ID/link, analytics snapshots, and learning history.
    """
    if video.status != "PUBLISHED" or not (youtube_video_id or "").strip():
        return False
    root = (media_root or get_backend_settings().media_root).resolve()
    removed = False
    if video.output_dir:
        out_dir = Path(video.output_dir).resolve()
        try:
            out_dir.relative_to(root)
            if out_dir != root and out_dir.exists() and out_dir.is_dir():
                shutil.rmtree(out_dir, ignore_errors=False)
                removed = True
        except ValueError:
            log.warning("Refusing to delete output_dir outside media_root for %s", video.id)
        except Exception as exc:
            log.warning("Could not delete published output_dir for %s: %s", video.id, redact_text(str(exc))[:160])

    # Clear dangling file pointers so UI cleanly switches to YouTube-link-only mode
    if not video.video_path or not Path(video.video_path).exists():
        video.video_path = ""
        video.file_size_bytes = 0
    if not video.narration_path or not Path(video.narration_path).exists():
        video.narration_path = ""
    if not video.cover_path or not Path(video.cover_path).exists():
        video.cover_path = ""
    return removed


def process_pending_youtube_uploads(
    db: Session,
    *,
    max_per_tick: int = 2,
    service_factory: Optional[Callable[[YouTubeConnection], Any]] = None,
) -> Dict[str, int]:
    """Upload or schedule queued approved videos via official YouTube Data API v3."""
    counts = {"uploaded": 0, "scheduled": 0, "skipped": 0, "failed": 0}
    if _flag_on(db, "emergency_publishing_stop", False):
        return counts

    pending = (
        db.query(UploadRecord)
        .filter(
            UploadRecord.status == "UPLOAD_PENDING",
        )
        .order_by(UploadRecord.created_at.asc())
        .limit(max_per_tick)
        .all()
    )
    for upl in pending:
        ws = db.query(Workspace).filter(Workspace.id == upl.workspace_id).first()
        vid = db.query(Video).filter(Video.id == upl.video_id, Video.workspace_id == upl.workspace_id).first()
        if not ws or ws.mode == "demo" or ws.is_suspended or not vid or vid.is_demo:
            counts["skipped"] += 1
            continue
        if vid.status not in {"APPROVED", "UPLOADED_PRIVATE", "SCHEDULED"} or vid.quality_status == "FAIL":
            upl.status = "FAILED"
            upl.error_message = "Video must be APPROVED and pass quality checks before upload."
            db.commit()
            counts["skipped"] += 1
            continue
        if vid.script_provider == "manual" and vid.tts_provider == "espeak":
            upl.status = "FAILED"
            upl.error_message = "Offline demo video blocked from YouTube upload."
            db.commit()
            counts["skipped"] += 1
            continue
        # Strict Part 1 -> Part 2 -> Part 3 ordering
        if vid.series_id and vid.part_number and vid.part_number > 1:
            prev = (
                db.query(SeriesEpisode)
                .filter(SeriesEpisode.series_id == vid.series_id, SeriesEpisode.episode_number == vid.part_number - 1)
                .first()
            )
            if prev and prev.status not in {"UPLOADED", "SCHEDULED", "PUBLISHED"}:
                counts["skipped"] += 1
                continue

        conn = db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == ws.id).first()
        if not conn or conn.status != "connected":
            counts["skipped"] += 1
            continue

        if service_factory is not None:
            yt_svc = service_factory(conn)
            err_msg = ""
        else:
            yt_svc, _, err_msg = _build_google_clients(db, conn)
        if not yt_svc:
            upl.error_message = err_msg or "YouTube client unavailable."
            db.commit()
            counts["skipped"] += 1
            continue

        sched_dt = upl.scheduled_publish_at_utc
        publish_at_iso = (
            (sched_dt if sched_dt.tzinfo else sched_dt.replace(tzinfo=timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
            if sched_dt
            else None
        )
        scopes = set(conn.scopes_json or [])

        try:
            # Case A: Already uploaded private video -> schedule via videos.update(part="status")
            if upl.youtube_video_id and publish_at_iso:
                if service_factory is None and not (scopes & MANAGE_SCOPES):
                    raise PermissionError("Missing youtube.force-ssl scope required by videos.update.")
                cur = yt_svc.videos().list(part="status", id=upl.youtube_video_id).execute()
                items = cur.get("items") or []
                if not items:
                    raise RuntimeError(f"YouTube video {upl.youtube_video_id} not found.")
                st_obj = items[0].get("status") or {}
                yt_svc.videos().update(
                    part="status",
                    body={
                        "id": upl.youtube_video_id,
                        "status": {
                            "privacyStatus": "private",
                            "publishAt": publish_at_iso,
                            "selfDeclaredMadeForKids": bool(st_obj.get("selfDeclaredMadeForKids", upl.made_for_kids)),
                            "containsSyntheticMedia": bool(st_obj.get("containsSyntheticMedia", upl.altered_content_disclosure)),
                        },
                    },
                ).execute()
                upl.status = "SCHEDULED"
                vid.status = "SCHEDULED"
                counts["scheduled"] += 1
            else:
                # Case B: Fresh resumable upload via videos.insert
                vp = Path(vid.video_path or "")
                if not vp.exists():
                    raise FileNotFoundError(f"Missing video file for {vid.id}.")
                from googleapiclient.http import MediaFileUpload

                sc_lang = "en" if (ws.primary_language or "hi").lower() == "en" else "hi"
                tags = [str(t).lstrip("#") for t in (vid.hashtags_json or [])][:15]
                body: Dict[str, Any] = {
                    "snippet": {
                        "title": str(vid.title)[:100],
                        "description": str(vid.description)[:4900],
                        "tags": tags,
                        "categoryId": "27",
                        "defaultLanguage": sc_lang,
                        "defaultAudioLanguage": sc_lang,
                    },
                    "status": {
                        "privacyStatus": "private",
                        "selfDeclaredMadeForKids": bool(upl.made_for_kids),
                        "containsSyntheticMedia": bool(upl.altered_content_disclosure),
                    },
                }
                if publish_at_iso:
                    body["status"]["publishAt"] = publish_at_iso
                media = MediaFileUpload(str(vp), mimetype="video/mp4", resumable=True, chunksize=2 * 1024 * 1024)
                req = yt_svc.videos().insert(part="snippet,status", body=body, media_body=media)
                resp = None
                while resp is None:
                    _, resp = req.next_chunk()
                yt_id = str((resp or {}).get("id", ""))
                if not yt_id:
                    raise RuntimeError("YouTube insert returned empty video ID.")
                upl.youtube_video_id = yt_id
                upl.status = "SCHEDULED" if publish_at_iso else "UPLOADED_PRIVATE"
                vid.status = upl.status
                counts["scheduled" if publish_at_iso else "uploaded"] += 1

            upl.error_message = ""
            if vid.series_id:
                ep = db.query(SeriesEpisode).filter(SeriesEpisode.video_id == vid.id).first()
                if ep:
                    ep.youtube_video_id = upl.youtube_video_id
                    ep.status = "SCHEDULED" if upl.status == "SCHEDULED" else "UPLOADED"
                    ep.scheduled_date = upl.scheduled_publish_at_utc
            db.add(AuditLog(workspace_id=ws.id, action="youtube.worker_upload", resource=vid.id, detail=f"{upl.status}:{upl.youtube_video_id}"))
            db.commit()
        except Exception as exc:
            upl.status = "FAILED"
            upl.error_message = redact_text(str(exc))[:380]
            db.commit()
            counts["failed"] += 1
            log.warning("YouTube worker upload failed for %s: %s", vid.id, upl.error_message)

    return counts


def sync_workspace_analytics(
    db: Session,
    workspace: Workspace,
    *,
    now_utc: Optional[datetime] = None,
    yt_service_override: Any = None,
    analytics_service_override: Any = None,
) -> Dict[str, Any]:
    """Pull real YouTube Data v3 (+ Analytics v2 when authorized) and update SaaS rankings."""
    if workspace.mode == "demo" or workspace.is_suspended:
        return {"synced": 0, "analytics_api_available": False, "reason": "Skipped demo/suspended workspace."}

    conn = db.query(YouTubeConnection).filter(YouTubeConnection.workspace_id == workspace.id).first()
    if (not conn or conn.status != "connected") and yt_service_override is None:
        return {"synced": 0, "analytics_api_available": False, "reason": "YouTube not connected."}

    uploads = (
        db.query(UploadRecord)
        .filter(UploadRecord.workspace_id == workspace.id, UploadRecord.youtube_video_id.is_not(None))
        .all()
    )
    if not uploads:
        return {"synced": 0, "analytics_api_available": False, "reason": "No uploaded videos."}

    if yt_service_override is not None:
        yt_svc = yt_service_override
        an_svc = analytics_service_override
    else:
        assert conn is not None
        yt_svc, an_svc, err_msg = _build_google_clients(db, conn)
        if not yt_svc:
            return {"synced": 0, "analytics_api_available": False, "reason": err_msg}

    now_dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    yt_map = {u.youtube_video_id: u for u in uploads if u.youtube_video_id}
    yt_ids = list(yt_map.keys())
    items_by_id: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(yt_ids), 50):
        resp = yt_svc.videos().list(part="snippet,statistics,status", id=",".join(yt_ids[i : i + 50])).execute()
        for item in resp.get("items") or []:
            items_by_id[str(item.get("id", ""))] = item

    synced = 0
    end_date = now_dt.strftime("%Y-%m-%d")
    for yt_id, upl in yt_map.items():
        item = items_by_id.get(yt_id)
        if not item:
            continue
        vid = db.query(Video).filter(Video.id == upl.video_id, Video.workspace_id == workspace.id).first()
        if not vid:
            continue
        snippet = item.get("snippet") or {}
        stats = item.get("statistics") or {}
        st_obj = item.get("status") or {}
        privacy = str(st_obj.get("privacyStatus") or "unknown").lower()

        pub_dt = _parse_iso(snippet.get("publishedAt")) or vid.published_at_utc or upl.created_at
        if pub_dt and pub_dt.tzinfo is None:
            pub_dt = pub_dt.replace(tzinfo=timezone.utc)
        age_hours = round((now_dt - pub_dt).total_seconds() / 3600.0, 2) if pub_dt else None
        bucket = classify_snapshot_bucket(age_hours)

        if privacy == "public":
            vid.status = "PUBLISHED"
            vid.published_at_utc = pub_dt
            upl.status = "PUBLISHED"
            upl.visibility = "public"
            if get_backend_settings().delete_local_after_publish and cleanup_published_video_files(vid, yt_id):
                db.add(AuditLog(
                    workspace_id=workspace.id,
                    action="video.local_files_cleaned",
                    resource=vid.id,
                    detail=f"Removed local media after YouTube confirmed public ({yt_id})",
                ))

        an_vals: Dict[str, Any] = {}
        source_api = "data_api_v3"
        if privacy == "public" and an_svc is not None:
            start_date = ((pub_dt - timedelta(days=1)) if pub_dt else (now_dt - timedelta(days=30))).strftime("%Y-%m-%d")
            try:
                ar = an_svc.reports().query(
                    ids="channel==MINE",
                    startDate=start_date,
                    endDate=end_date,
                    metrics="views,engagedViews,likes,comments,shares,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost",
                    filters=f"video=={yt_id}",
                ).execute()
                headers = [h.get("name", "") for h in (ar.get("columnHeaders") or [])]
                rows = ar.get("rows") or []
                if rows and headers:
                    rmap = dict(zip(headers, rows[0]))
                    an_vals = {
                        "engaged_views": _opt_int(rmap.get("engagedViews")),
                        "shares": _opt_int(rmap.get("shares")),
                        "watch_time_minutes": _opt_float(rmap.get("estimatedMinutesWatched")),
                        "avg_view_duration_seconds": _opt_float(rmap.get("averageViewDuration")),
                        "avg_percentage_viewed": _opt_float(rmap.get("averageViewPercentage")),
                        "subscribers_gained": _opt_int(rmap.get("subscribersGained")),
                        "subscribers_lost": _opt_int(rmap.get("subscribersLost")),
                    }
                    source_api = "data_api_v3+analytics_v2"
            except Exception:
                pass

        db.add(
            PerformanceSnapshot(
                workspace_id=workspace.id,
                video_id=vid.id,
                youtube_video_id=yt_id,
                snapshot_bucket=bucket,
                age_hours=age_hours,
                privacy_status=privacy,
                views=_opt_int(stats.get("viewCount")),
                engaged_views=an_vals.get("engaged_views"),
                likes=_opt_int(stats.get("likeCount")),
                comments=_opt_int(stats.get("commentCount")),
                shares=an_vals.get("shares"),
                watch_time_minutes=an_vals.get("watch_time_minutes"),
                avg_view_duration_seconds=an_vals.get("avg_view_duration_seconds"),
                avg_percentage_viewed=an_vals.get("avg_percentage_viewed"),
                subscribers_gained=an_vals.get("subscribers_gained"),
                subscribers_lost=an_vals.get("subscribers_lost"),
                source_api=source_api,
                fetched_at=now_dt,
            )
        )
        synced += 1

    db.flush()
    _recompute_workspace_strategy(db, workspace, now_dt)
    db.commit()
    return {"synced": synced, "analytics_api_available": an_svc is not None}


def _recompute_workspace_strategy(db: Session, workspace: Workspace, now_dt: datetime) -> None:
    """Pure Python winsorized-median category ranking (matches core/audience_analyzer.py)."""
    vids = db.query(Video).filter(Video.workspace_id == workspace.id, Video.is_demo.is_(False)).all()
    total_by_cat: Dict[str, int] = {}
    vid_cat: Dict[str, str] = {}
    for v in vids:
        c = (v.category or "uncategorized").lower()
        total_by_cat[c] = total_by_cat.get(c, 0) + 1
        vid_cat[v.id] = c

    snaps = (
        db.query(PerformanceSnapshot)
        .filter(PerformanceSnapshot.workspace_id == workspace.id, PerformanceSnapshot.privacy_status == "public")
        .order_by(PerformanceSnapshot.fetched_at.asc())
        .all()
    )
    latest_mature: Dict[str, PerformanceSnapshot] = {}
    for sn in snaps:
        if sn.age_hours is None or sn.age_hours >= 6.0:
            latest_mature[sn.video_id] = sn

    per_cat: Dict[str, Dict[str, list[float]]] = {}
    mature_counts: Dict[str, int] = {}
    for vid_id, sn in latest_mature.items():
        cat = vid_cat.get(vid_id, "uncategorized")
        mature_counts[cat] = mature_counts.get(cat, 0) + 1
        b = per_cat.setdefault(cat, {"views": [], "engaged_views": [], "retention_pct": [], "watch_seconds": [], "engagement_rate": [], "sub_conversion": [], "share_rate": []})
        if sn.views is not None:
            b["views"].append(float(sn.views))
        ev = sn.engaged_views if sn.engaged_views is not None else sn.views
        if ev is not None:
            b["engaged_views"].append(float(ev))
        if sn.avg_percentage_viewed is not None:
            b["retention_pct"].append(float(sn.avg_percentage_viewed))
        if sn.avg_view_duration_seconds is not None:
            b["watch_seconds"].append(float(sn.avg_view_duration_seconds))
        if sn.views and sn.views > 0 and (sn.likes is not None or sn.comments is not None):
            b["engagement_rate"].append(((float(sn.likes or 0) + float(sn.comments or 0)) / float(sn.views)) * 100.0)
        if sn.views and sn.views > 0 and sn.subscribers_gained is not None:
            b["sub_conversion"].append((float(sn.subscribers_gained) / float(sn.views)) * 100.0)
        if sn.views and sn.views > 0 and sn.shares is not None:
            b["share_rate"].append((float(sn.shares) / float(sn.views)) * 100.0)

    all_cats = sorted(set(total_by_cat.keys()) | set(per_cat.keys()))
    meds: Dict[str, Dict[str, Optional[float]]] = {
        c: {k: _median(_winsorize_upper(per_cat.get(c, {}).get(k, []))) for k in ("views", *HEURISTIC_WEIGHTS.keys())}
        for c in all_cats
    }
    maxes = {
        k: max((float(meds[c][k]) for c in all_cats if meds[c].get(k) is not None), default=0.0)
        for k in HEURISTIC_WEIGHTS
    }
    best_cat = None
    best_score = -1.0
    for cat in all_cats:
        mc = mature_counts.get(cat, 0)
        wsum, wav = 0.0, 0.0
        for k, w in HEURISTIC_WEIGHTS.items():
            mv, mx = meds[cat].get(k), maxes[k]
            if mv is not None and mx > 0:
                wsum += w * (float(mv) / mx)
                wav += w
        comp = round((wsum / wav) * 100.0, 2) if (wav > 0 and mc > 0) else None
        if comp is not None and mc >= 5 and comp > best_score:
            best_score, best_cat = comp, cat
        row = db.query(CategoryPerformance).filter(CategoryPerformance.workspace_id == workspace.id, CategoryPerformance.category == cat).first()
        if not row:
            row = CategoryPerformance(workspace_id=workspace.id, category=cat)
            db.add(row)
        row.learning_phase = workspace.audience_phase
        row.video_count = total_by_cat.get(cat, 0)
        row.mature_video_count = mc
        row.median_views = meds[cat]["views"]
        row.median_engaged_views = meds[cat]["engaged_views"]
        row.median_retention_pct = meds[cat]["retention_pct"]
        row.composite_score = comp
        row.confidence_level = "confident" if mc >= 5 else ("emerging" if mc >= 2 else "insufficient")
        row.updated_at = now_dt

    reason = (
        f"Niche signal led by '{best_cat}' (score {best_score:.1f})."
        if best_cat
        else f"Exploration active ({sum(mature_counts.values())} mature public videos; need 5/category)."
    )
    if best_cat:
        workspace.winning_category = best_cat
    db.add(ContentStrategyHistory(workspace_id=workspace.id, phase=workspace.audience_phase, primary_category=best_cat, allocation_json={}, reason=reason))
    db.add(AgentDecision(workspace_id=workspace.id, decision_type="strategy_review", chosen_value=best_cat or "exploration_pool", reason=reason))
