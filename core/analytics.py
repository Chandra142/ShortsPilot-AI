"""Real YouTube Analytics retrieval and honest audience-interest category selection."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from core.youtube_uploader import YouTubeUploader
from database.db import Database, utc_now_iso

# Conservative statistical thresholds before leaving Exploration phase for a single niche.
DEFAULT_MIN_MEASURED_VIDEOS = 6
DEFAULT_MIN_TOP_CATEGORY_VIDEOS = 3
DEFAULT_MIN_TOTAL_VIEWS = 300
DEFAULT_MIN_LEAD_RATIO = 1.5


class AnalyticsService:
    """Fetches real YouTube stats and guides explore-then-focus category selection."""

    def __init__(self, db: Database, uploader: YouTubeUploader):
        self.db = db
        self.uploader = uploader

    def get_summary(self) -> Dict[str, Any]:
        status = self.uploader.get_status()
        local_counts = self.db.fetch_all(
            "SELECT category, COUNT(*) AS video_count, AVG(duration_seconds) AS avg_dur FROM videos GROUP BY category"
        )
        snapshots = self.db.fetch_all(
            "SELECT * FROM analytics_snapshots ORDER BY fetched_at DESC LIMIT 50"
        )
        cat_perf = self.get_category_performance()
        strategy = self.determine_audience_strategy()
        return {
            "youtube_connected": status.connected,
            "connection_message": status.message,
            "snapshot_count": len(snapshots),
            "category_breakdown": local_counts,
            "category_performance": cat_perf,
            "audience_strategy": strategy,
            "snapshots": snapshots,
            "recommendations": self._build_honest_recommendations(strategy, cat_perf),
        }

    def sync_uploaded_video_metrics(self) -> int:
        """Pull latest real YouTube statistics for uploaded/published videos (never fabricates stats)."""
        if not self.uploader.get_status().connected:
            return 0
        uploads = self.db.fetch_all(
            "SELECT video_id, youtube_video_id FROM upload_records WHERE youtube_video_id IS NOT NULL AND youtube_video_id != ''"
        )
        if not uploads:
            return 0
        service = self.uploader._build_service()
        synced = 0
        now_iso = utc_now_iso()
        for row in uploads:
            yt_id = row["youtube_video_id"]
            resp = service.videos().list(part="statistics", id=yt_id).execute()
            items = resp.get("items") or []
            if not items:
                continue
            stats = items[0].get("statistics") or {}
            self.db.execute(
                """
                INSERT INTO analytics_snapshots (
                    video_id, youtube_video_id, views, likes, comments, raw_json, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["video_id"],
                    yt_id,
                    int(stats["viewCount"]) if "viewCount" in stats else None,
                    int(stats["likeCount"]) if "likeCount" in stats else None,
                    int(stats["commentCount"]) if "commentCount" in stats else None,
                    json.dumps(stats),
                    now_iso,
                ),
            )
            synced += 1
        return synced

    def get_category_performance(self) -> List[Dict[str, Any]]:
        """Aggregate each video's LATEST real snapshot per category (ignores private/unmeasured nulls)."""
        rows = self.db.fetch_all(
            """
            SELECT v.id AS video_id, v.category,
                   s.views, s.likes, s.comments, s.fetched_at
            FROM videos v
            LEFT JOIN (
                SELECT a1.* FROM analytics_snapshots a1
                INNER JOIN (
                    SELECT video_id, MAX(id) AS max_id
                    FROM analytics_snapshots
                    GROUP BY video_id
                ) latest ON latest.max_id = a1.id
            ) s ON s.video_id = v.id
            ORDER BY v.category ASC
            """
        )
        agg: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            cat = str(r["category"] or "uncategorized")
            slot = agg.setdefault(
                cat,
                {
                    "category": cat,
                    "total_videos": 0,
                    "measured_videos": 0,
                    "total_views": 0,
                    "total_likes": 0,
                    "total_comments": 0,
                },
            )
            slot["total_videos"] += 1
            if r.get("views") is not None:
                slot["measured_videos"] += 1
                slot["total_views"] += int(r["views"] or 0)
                slot["total_likes"] += int(r["likes"] or 0)
                slot["total_comments"] += int(r["comments"] or 0)

        results: List[Dict[str, Any]] = []
        for slot in agg.values():
            mv = slot["measured_videos"]
            tv = slot["total_views"]
            slot["avg_views"] = round(tv / mv, 1) if mv > 0 else None
            eng = slot["total_likes"] + slot["total_comments"]
            slot["engagement_rate"] = round((eng / tv) * 100.0, 2) if tv > 0 else None
            results.append(slot)

        results.sort(key=lambda x: ((x["avg_views"] or -1.0), x["total_views"], x["total_videos"]), reverse=True)
        return results

    def determine_audience_strategy(
        self,
        *,
        min_measured_videos: int = DEFAULT_MIN_MEASURED_VIDEOS,
        min_top_category_videos: int = DEFAULT_MIN_TOP_CATEGORY_VIDEOS,
        min_total_views: int = DEFAULT_MIN_TOTAL_VIEWS,
        min_lead_ratio: float = DEFAULT_MIN_LEAD_RATIO,
    ) -> Dict[str, Any]:
        """Decide whether to keep exploring different categories or focus on a proven winner."""
        manual_lock = (self.db.get_setting("locked_category", "") or "").strip().lower()
        cat_perf = self.get_category_performance()

        if manual_lock and manual_lock != "auto":
            return {
                "phase": "focused",
                "mode": "manual_lock",
                "winning_category": manual_lock,
                "measured_videos": sum(c["measured_videos"] for c in cat_perf),
                "total_views": sum(c["total_views"] for c in cat_perf),
                "reason": f"Manually focused on '{manual_lock}'.",
            }

        measured_total = sum(c["measured_videos"] for c in cat_perf)
        views_total = sum(c["total_views"] for c in cat_perf)
        eligible_cats = [c for c in cat_perf if c["measured_videos"] >= min_top_category_videos and (c["avg_views"] or 0) > 0]

        if measured_total >= min_measured_videos and views_total >= min_total_views and eligible_cats:
            eligible_cats.sort(key=lambda c: float(c["avg_views"] or 0.0), reverse=True)
            top = eligible_cats[0]
            runner_up_avg = float(eligible_cats[1]["avg_views"]) if len(eligible_cats) >= 2 else 0.0
            top_avg = float(top["avg_views"] or 0.0)
            if runner_up_avg <= 0 or top_avg >= runner_up_avg * min_lead_ratio:
                self.db.set_setting("audience_phase", "focused")
                self.db.set_setting("audience_winning_category", top["category"])
                return {
                    "phase": "focused",
                    "mode": "auto_data_driven",
                    "winning_category": top["category"],
                    "top_avg_views": top_avg,
                    "runner_up_avg_views": runner_up_avg,
                    "measured_videos": measured_total,
                    "total_views": views_total,
                    "reason": (
                        f"Clean audience signal: '{top['category']}' averages {top_avg:.0f} views "
                        f"across {top['measured_videos']} videos (vs {runner_up_avg:.0f} runner-up)."
                    ),
                }

        self.db.set_setting("audience_phase", "exploring")
        return {
            "phase": "exploring",
            "mode": "auto_explore",
            "winning_category": None,
            "measured_videos": measured_total,
            "min_measured_videos": min_measured_videos,
            "total_views": views_total,
            "min_total_views": min_total_views,
            "reason": (
                f"Exploring diverse categories ({measured_total}/{min_measured_videos} measured videos, "
                f"{views_total}/{min_total_views} real views recorded)."
            ),
        }

    @staticmethod
    def _build_honest_recommendations(
        strategy: Dict[str, Any], cat_perf: List[Dict[str, Any]]
    ) -> List[str]:
        if strategy["phase"] == "focused":
            return [strategy["reason"]]
        if not cat_perf or strategy["measured_videos"] == 0:
            return [
                "No real public view counts yet. Keep publishing 2 videos/day across different categories and sync YouTube views once videos are Public."
            ]
        return [
            strategy["reason"] + " Continue rotating categories until one clearly outperforms."
        ]
