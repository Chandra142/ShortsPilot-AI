"""YouTube performance tracking engine (Data API v3 + Analytics API v2).

Honesty guarantees:
- Stores unavailable metrics as NULL, never fabricates 0.
- Excludes private videos from audience-learning cohorts.
- Collects snapshot buckets (6h, 24h, 48h, 7d, 30d) for age-normalized comparison.
- Graceful fallback when stored OAuth token lacks yt-analytics.readonly scope.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from core.youtube_uploader import YouTubeUploader
from database.db import Database, utc_now_iso

SNAPSHOT_BUCKETS = (
    ("6h", 5.0, 12.0),
    ("24h", 18.0, 36.0),
    ("48h", 36.0, 72.0),
    ("7d", 144.0, 240.0),
    ("30d", 648.0, 840.0),
)


def classify_snapshot_bucket(age_hours: Optional[float]) -> str:
    if age_hours is None or age_hours < 0:
        return "adhoc"
    for label, lo, hi in SNAPSHOT_BUCKETS:
        if lo <= age_hours <= hi:
            return label
    return "adhoc"


def _parse_iso_utc(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _opt_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (ValueError, TypeError):
        return None


def _opt_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


class PerformanceTracker:
    """Collects versioned real YouTube snapshots for age-normalized learning."""

    def __init__(
        self,
        db: Database,
        uploader: YouTubeUploader,
        analytics_service_factory: Optional[Callable[[], Any]] = None,
    ):
        self.db = db
        self.uploader = uploader
        self._analytics_factory = analytics_service_factory

    def _get_analytics_service(self) -> Optional[Any]:
        if self._analytics_factory is not None:
            return self._analytics_factory()
        if not self.uploader.has_analytics_scope():
            return None
        try:
            return self.uploader.build_analytics_service()
        except Exception:
            return None

    def _fetch_analytics_metrics(
        self,
        analytics_svc: Any,
        yt_id: str,
        start_date: str,
        end_date: str,
    ) -> Dict[str, Any]:
        """Query YouTube Analytics API v2 for supported per-video metrics (NULL on missing)."""
        out: Dict[str, Any] = {
            "engaged_views": None,
            "shares": None,
            "watch_time_minutes": None,
            "avg_view_duration_seconds": None,
            "avg_percentage_viewed": None,
            "subscribers_gained": None,
            "subscribers_lost": None,
            "traffic_sources_json": None,
            "demographics_json": None,
            "returning_viewers_pct": None,
            "retention_json": None,
            "analytics_views": None,
            "analytics_likes": None,
            "analytics_comments": None,
        }
        try:
            resp = analytics_svc.reports().query(
                ids="channel==MINE",
                startDate=start_date,
                endDate=end_date,
                metrics=(
                    "views,engagedViews,likes,comments,shares,"
                    "estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
                    "subscribersGained,subscribersLost"
                ),
                filters=f"video=={yt_id}",
            ).execute()
            headers = [h.get("name", "") for h in (resp.get("columnHeaders") or [])]
            rows = resp.get("rows") or []
            if rows and headers:
                row_map = dict(zip(headers, rows[0]))
                out["analytics_views"] = _opt_int(row_map.get("views"))
                out["engaged_views"] = _opt_int(row_map.get("engagedViews"))
                out["analytics_likes"] = _opt_int(row_map.get("likes"))
                out["analytics_comments"] = _opt_int(row_map.get("comments"))
                out["shares"] = _opt_int(row_map.get("shares"))
                out["watch_time_minutes"] = _opt_float(row_map.get("estimatedMinutesWatched"))
                out["avg_view_duration_seconds"] = _opt_float(row_map.get("averageViewDuration"))
                out["avg_percentage_viewed"] = _opt_float(row_map.get("averageViewPercentage"))
                out["subscribers_gained"] = _opt_int(row_map.get("subscribersGained"))
                out["subscribers_lost"] = _opt_int(row_map.get("subscribersLost"))
        except Exception:
            # Older API metric combos occasionally omit engagedViews; retry core subset
            try:
                resp = analytics_svc.reports().query(
                    ids="channel==MINE",
                    startDate=start_date,
                    endDate=end_date,
                    metrics="views,likes,comments,shares,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost",
                    filters=f"video=={yt_id}",
                ).execute()
                headers = [h.get("name", "") for h in (resp.get("columnHeaders") or [])]
                rows = resp.get("rows") or []
                if rows and headers:
                    row_map = dict(zip(headers, rows[0]))
                    out["analytics_views"] = _opt_int(row_map.get("views"))
                    out["analytics_likes"] = _opt_int(row_map.get("likes"))
                    out["analytics_comments"] = _opt_int(row_map.get("comments"))
                    out["shares"] = _opt_int(row_map.get("shares"))
                    out["watch_time_minutes"] = _opt_float(row_map.get("estimatedMinutesWatched"))
                    out["avg_view_duration_seconds"] = _opt_float(row_map.get("averageViewDuration"))
                    out["avg_percentage_viewed"] = _opt_float(row_map.get("averageViewPercentage"))
                    out["subscribers_gained"] = _opt_int(row_map.get("subscribersGained"))
                    out["subscribers_lost"] = _opt_int(row_map.get("subscribersLost"))
            except Exception:
                return out

        # Best-effort traffic sources
        try:
            tr = analytics_svc.reports().query(
                ids="channel==MINE",
                startDate=start_date,
                endDate=end_date,
                dimensions="insightTrafficSourceType",
                metrics="views",
                filters=f"video=={yt_id}",
                sort="-views",
            ).execute()
            if tr.get("rows"):
                out["traffic_sources_json"] = json.dumps(
                    {str(r[0]): int(r[1]) for r in tr["rows"] if len(r) >= 2}
                )
        except Exception:
            pass

        # Best-effort viewer demographics (empty for small channels / privacy thresholds)
        try:
            dm = analytics_svc.reports().query(
                ids="channel==MINE",
                startDate=start_date,
                endDate=end_date,
                dimensions="ageGroup,gender",
                metrics="viewerPercentage",
                filters=f"video=={yt_id}",
            ).execute()
            if dm.get("rows"):
                out["demographics_json"] = json.dumps(
                    [{"age_group": r[0], "gender": r[1], "pct": float(r[2])} for r in dm["rows"] if len(r) >= 3]
                )
        except Exception:
            pass

        return out

    def sync_all(self, *, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
        """Sync real stats for all uploaded videos using Data API v3 (+ Analytics API v2 if authorized)."""
        status = self.uploader.get_status()
        if not status.connected and self.uploader._service_factory is None:
            return {
                "synced": 0,
                "public_synced": 0,
                "private_skipped_for_learning": 0,
                "analytics_api_available": False,
                "reason": status.message or "YouTube not connected.",
            }

        uploads = self.db.fetch_all(
            """
            SELECT u.video_id, u.youtube_video_id, u.created_at AS uploaded_at,
                   v.published_at_utc
            FROM upload_records u
            INNER JOIN videos v ON v.id = u.video_id
            WHERE u.youtube_video_id IS NOT NULL AND u.youtube_video_id != ''
            """
        )
        if not uploads:
            return {
                "synced": 0,
                "public_synced": 0,
                "private_skipped_for_learning": 0,
                "analytics_api_available": self._get_analytics_service() is not None,
                "reason": "No uploaded videos found yet.",
            }

        now_dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        now_iso = now_dt.isoformat(timespec="seconds")
        yt_service = self.uploader._build_service()
        analytics_svc = self._get_analytics_service()
        analytics_available = analytics_svc is not None

        # Batch fetch Data API v3 statistics + privacy status (up to 50 IDs per request)
        id_map = {r["youtube_video_id"]: r for r in uploads}
        yt_ids = list(id_map.keys())
        fetched_items: Dict[str, Dict[str, Any]] = {}
        for i in range(0, len(yt_ids), 50):
            batch = yt_ids[i : i + 50]
            resp = yt_service.videos().list(part="snippet,statistics,status", id=",".join(batch)).execute()
            for item in resp.get("items") or []:
                fetched_items[str(item.get("id", ""))] = item

        synced = 0
        public_synced = 0
        private_count = 0
        end_date = now_dt.strftime("%Y-%m-%d")

        for yt_id, meta in id_map.items():
            item = fetched_items.get(yt_id)
            if not item:
                continue
            vid_id = meta["video_id"]
            stats = item.get("statistics") or {}
            st_obj = item.get("status") or {}
            snippet = item.get("snippet") or {}
            privacy = str(st_obj.get("privacyStatus") or "unknown").lower()

            published_raw = snippet.get("publishedAt") or meta.get("published_at_utc") or meta.get("uploaded_at")
            pub_dt = _parse_iso_utc(published_raw)
            age_hours = round((now_dt - pub_dt).total_seconds() / 3600.0, 2) if pub_dt else None
            bucket = classify_snapshot_bucket(age_hours)

            if privacy == "public" and snippet.get("publishedAt"):
                self.db.execute(
                    "UPDATE videos SET published_at_utc = ?, status = 'PUBLISHED', updated_at = ? WHERE id = ?",
                    (snippet["publishedAt"], now_iso, vid_id),
                )
                self.db.execute(
                    "UPDATE upload_records SET status = 'PUBLISHED', visibility = 'public', updated_at = ? WHERE youtube_video_id = ?",
                    (now_iso, yt_id),
                )

            views = _opt_int(stats.get("viewCount"))
            likes = _opt_int(stats.get("likeCount"))
            comments = _opt_int(stats.get("commentCount"))
            source_api = "data_api_v3"
            an_data: Dict[str, Any] = {}

            # Only query Analytics API v2 for public videos (private videos excluded from learning)
            if privacy == "public" and analytics_svc is not None:
                start_dt = (pub_dt - timedelta(days=1)) if pub_dt else (now_dt - timedelta(days=30))
                start_date = min(start_dt, now_dt).strftime("%Y-%m-%d")
                an_data = self._fetch_analytics_metrics(analytics_svc, yt_id, start_date, end_date)
                if any(v is not None for k, v in an_data.items() if k != "analytics_views"):
                    source_api = "data_api_v3+analytics_v2"
                if views is None and an_data.get("analytics_views") is not None:
                    views = an_data["analytics_views"]
                if likes is None and an_data.get("analytics_likes") is not None:
                    likes = an_data["analytics_likes"]
                if comments is None and an_data.get("analytics_comments") is not None:
                    comments = an_data["analytics_comments"]

            self.db.execute(
                """
                INSERT INTO video_performance_snapshots (
                    video_id, youtube_video_id, snapshot_bucket, age_hours, privacy_status,
                    views, engaged_views, likes, comments, shares,
                    watch_time_minutes, avg_view_duration_seconds, avg_percentage_viewed,
                    retention_json, subscribers_gained, subscribers_lost,
                    traffic_sources_json, demographics_json, returning_viewers_pct,
                    source_api, raw_json, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid_id, yt_id, bucket, age_hours, privacy,
                    views,
                    an_data.get("engaged_views"),
                    likes,
                    comments,
                    an_data.get("shares"),
                    an_data.get("watch_time_minutes"),
                    an_data.get("avg_view_duration_seconds"),
                    an_data.get("avg_percentage_viewed"),
                    an_data.get("retention_json"),
                    an_data.get("subscribers_gained"),
                    an_data.get("subscribers_lost"),
                    an_data.get("traffic_sources_json"),
                    an_data.get("demographics_json"),
                    an_data.get("returning_viewers_pct"),
                    source_api,
                    json.dumps({"data_api": stats, "privacy": privacy, "analytics_present": bool(an_data)}),
                    now_iso,
                ),
            )
            # Mirror basic counts into legacy analytics_snapshots for compatibility
            self.db.execute(
                """
                INSERT INTO analytics_snapshots (
                    video_id, youtube_video_id, views, likes, comments,
                    watch_time_minutes, avg_view_duration_seconds, avg_percentage_viewed,
                    raw_json, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid_id, yt_id, views, likes, comments,
                    an_data.get("watch_time_minutes"),
                    an_data.get("avg_view_duration_seconds"),
                    an_data.get("avg_percentage_viewed"),
                    json.dumps(stats),
                    now_iso,
                ),
            )
            synced += 1
            if privacy == "public":
                public_synced += 1
            else:
                private_count += 1

        reason = (
            "Synced Data API v3 + Analytics API v2."
            if analytics_available
            else "Synced Data API v3 statistics only (reauthorize YouTube for yt-analytics.readonly metrics)."
        )
        return {
            "synced": synced,
            "public_synced": public_synced,
            "private_skipped_for_learning": private_count,
            "analytics_api_available": analytics_available,
            "reason": reason,
            "fetched_at": now_iso,
        }

    def get_latest_views_map(self) -> Dict[str, Dict[str, Any]]:
        """Return latest real view/privacy snapshot per local video_id (NULLs kept honest)."""
        rows = self.db.fetch_all(
            """
            SELECT s.*
            FROM video_performance_snapshots s
            INNER JOIN (
                SELECT video_id, MAX(id) AS max_id
                FROM video_performance_snapshots
                GROUP BY video_id
            ) m ON m.max_id = s.id
            """
        )
        return {r["video_id"]: r for r in rows}

    def get_channel_views_summary(self, days: int = 30) -> Dict[str, Any]:
        """Sum latest views across PUBLIC videos published/synced within period (excludes private tests)."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        rows = self.db.fetch_all(
            """
            SELECT s.views, s.privacy_status, s.avg_percentage_viewed, s.fetched_at, v.published_at_utc
            FROM video_performance_snapshots s
            INNER JOIN (
                SELECT video_id, MAX(id) AS max_id
                FROM video_performance_snapshots
                GROUP BY video_id
            ) m ON m.max_id = s.id
            INNER JOIN videos v ON v.id = s.video_id
            WHERE s.privacy_status = 'public' AND COALESCE(v.published_at_utc, s.fetched_at) >= ?
            """,
            (cutoff,),
        )
        measured = [int(r["views"]) for r in rows if r.get("views") is not None]
        retentions = [float(r["avg_percentage_viewed"]) for r in rows if r.get("avg_percentage_viewed") is not None]
        return {
            "period_label": f"Last {days} days (public videos)",
            "public_video_count": len(rows),
            "measured_video_count": len(measured),
            "total_views": sum(measured) if measured else None,
            "avg_retention_pct": round(sum(retentions) / len(retentions), 1) if retentions else None,
        }

    def get_public_learning_cohort(self, min_age_hours: float = 6.0) -> List[Dict[str, Any]]:
        """Return latest comparable snapshot per PUBLIC mature video (>= min_age_hours)."""
        rows = self.db.fetch_all(
            """
            SELECT v.id AS video_id, v.category, v.duration_seconds, v.opening_hook,
                   v.story_format, v.emotional_tone, v.series_id, v.published_at_utc,
                   s.youtube_video_id, s.snapshot_bucket, s.age_hours, s.privacy_status,
                   s.views, s.engaged_views, s.likes, s.comments, s.shares,
                   s.watch_time_minutes, s.avg_view_duration_seconds, s.avg_percentage_viewed,
                   s.subscribers_gained, s.subscribers_lost, s.returning_viewers_pct,
                   s.source_api, s.fetched_at
            FROM videos v
            INNER JOIN (
                SELECT s1.* FROM video_performance_snapshots s1
                INNER JOIN (
                    SELECT video_id, MAX(id) AS max_id
                    FROM video_performance_snapshots
                    WHERE privacy_status = 'public'
                      AND (age_hours IS NULL OR age_hours >= ?)
                    GROUP BY video_id
                ) m ON m.max_id = s1.id
            ) s ON s.video_id = v.id
            WHERE v.status != 'FAILED'
            ORDER BY v.category ASC, s.age_hours ASC
            """,
            (min_age_hours,),
        )
        return rows
