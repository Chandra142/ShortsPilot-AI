"""Lightweight audience-learning analyzer (pure Python + SQLite, zero ML libs).

Implements:
- Age-normalized cohort comparisons (never compares 1h video directly to lifetime views).
- Robust medians + viral-outlier capping.
- Configurable heuristic weights (30/25/15/15/10/5) with missing-metric redistribution.
- Honest NULL handling and confidence classification.
"""

from __future__ import annotations

import statistics
from typing import Any, Dict, List, Optional

from database.db import Database, utc_now_iso

# Configurable heuristic weights (not claimed to be YouTube's internal algorithm).
HEURISTIC_WEIGHTS: Dict[str, float] = {
    "engaged_views": 0.30,
    "retention_pct": 0.25,
    "watch_seconds": 0.15,
    "engagement_rate": 0.15,
    "sub_conversion": 0.10,
    "share_rate": 0.05,
}

TARGET_BUCKET_PRIORITY = ("7d", "48h", "24h", "30d", "6h", "adhoc")


def _median(values: List[float]) -> Optional[float]:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return None
    return float(statistics.median(clean))


def _winsorize_upper(values: List[float], cap_multiplier: float = 3.0) -> List[float]:
    """Dampen extreme viral outliers while keeping healthy comparisons intact."""
    clean = sorted(float(v) for v in values if v is not None)
    if len(clean) < 3:
        return clean
    med = float(statistics.median(clean))
    if med <= 0:
        return clean
    cap = med * cap_multiplier
    return [min(v, cap) for v in clean]


def _pick_age_comparable_snapshots(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Prefer snapshots from a comparable age bucket across videos; fallback to age >= 6h rate."""
    by_video: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        if r.get("privacy_status") != "public":
            continue
        age = r.get("age_hours")
        if age is not None and float(age) < 6.0:
            continue
        by_video.setdefault(r["video_id"], []).append(r)

    # Choose the richest bucket shared by >= 2 videos, else latest matured snapshot per video.
    bucket_counts: Dict[str, int] = {}
    for snaps in by_video.values():
        seen_b = {str(s.get("snapshot_bucket") or "adhoc") for s in snaps}
        for b in seen_b:
            bucket_counts[b] = bucket_counts.get(b, 0) + 1

    chosen_bucket = None
    for b in TARGET_BUCKET_PRIORITY:
        if b != "adhoc" and bucket_counts.get(b, 0) >= 2:
            chosen_bucket = b
            break

    selected: List[Dict[str, Any]] = []
    for vid_id, snaps in by_video.items():
        if chosen_bucket:
            matches = [s for s in snaps if s.get("snapshot_bucket") == chosen_bucket]
            if matches:
                selected.append(matches[-1])
                continue
        # Fallback: latest snapshot for this mature video
        snaps_sorted = sorted(snaps, key=lambda x: str(x.get("fetched_at") or ""))
        selected.append(snaps_sorted[-1])
    return selected


class AudienceAnalyzer:
    """Computes outlier-resistant, age-normalized category rankings in SQLite."""

    def __init__(self, db: Database, weights: Optional[Dict[str, float]] = None):
        self.db = db
        self.weights = dict(weights or HEURISTIC_WEIGHTS)

    def _compute_video_metrics(self, snap: Dict[str, Any]) -> Dict[str, Optional[float]]:
        views = snap.get("views")
        engaged = snap.get("engaged_views")
        base_views = engaged if engaged is not None else views
        age_h = snap.get("age_hours")

        # Normalize views to a 24h-equivalent pace only when age_hours is valid and >= 6h
        if base_views is not None and age_h is not None and float(age_h) >= 6.0 and snap.get("snapshot_bucket") == "adhoc":
            norm_engaged = float(base_views) * (24.0 / max(6.0, float(age_h)))
        else:
            norm_engaged = float(base_views) if base_views is not None else None

        likes = snap.get("likes")
        comments = snap.get("comments")
        shares = snap.get("shares")
        subs = snap.get("subscribers_gained")
        retention = snap.get("avg_percentage_viewed")
        watch_s = snap.get("avg_view_duration_seconds")

        eng_rate = None
        if views and float(views) > 0 and (likes is not None or comments is not None):
            eng_rate = ((float(likes or 0) + float(comments or 0)) / float(views)) * 100.0

        sub_conv = None
        if views and float(views) > 0 and subs is not None:
            sub_conv = (float(subs) / float(views)) * 100.0

        share_rate = None
        if views and float(views) > 0 and shares is not None:
            share_rate = (float(shares) / float(views)) * 100.0

        return {
            "views": float(views) if views is not None else None,
            "engaged_views": norm_engaged,
            "retention_pct": float(retention) if retention is not None else None,
            "watch_seconds": float(watch_s) if watch_s is not None else None,
            "engagement_rate": eng_rate,
            "sub_conversion": sub_conv,
            "share_rate": share_rate,
        }

    def analyze_and_persist(
        self,
        *,
        learning_phase: str = "exploration",
        min_mature_videos: int = 5,
    ) -> List[Dict[str, Any]]:
        """Analyze all public matured videos and persist category_performance rows."""
        all_videos = self.db.fetch_all(
            "SELECT id, category, status FROM videos WHERE status != 'FAILED'"
        )
        total_by_cat: Dict[str, int] = {}
        for v in all_videos:
            c = str(v.get("category") or "uncategorized").lower()
            total_by_cat[c] = total_by_cat.get(c, 0) + 1

        raw_snaps = self.db.fetch_all(
            """
            SELECT s.*, v.category
            FROM video_performance_snapshots s
            INNER JOIN videos v ON v.id = s.video_id
            WHERE s.privacy_status = 'public'
              AND (s.age_hours IS NULL OR s.age_hours >= 6.0)
            ORDER BY s.fetched_at ASC
            """
        )
        comparable = _pick_age_comparable_snapshots(raw_snaps)

        per_cat: Dict[str, Dict[str, List[float]]] = {}
        mature_counts: Dict[str, int] = {}
        for snap in comparable:
            cat = str(snap.get("category") or "uncategorized").lower()
            metrics = self._compute_video_metrics(snap)
            mature_counts[cat] = mature_counts.get(cat, 0) + 1
            bucket = per_cat.setdefault(cat, {k: [] for k in ("views", *self.weights.keys())})
            for k, val in metrics.items():
                if val is not None:
                    bucket[k].append(val)

        # Compute outlier-resistant medians per category
        all_cats = sorted(set(total_by_cat.keys()) | set(per_cat.keys()))
        raw_medians: Dict[str, Dict[str, Optional[float]]] = {}
        for cat in all_cats:
            b = per_cat.get(cat, {})
            raw_medians[cat] = {
                k: _median(_winsorize_upper(b.get(k, [])))
                for k in ("views", *self.weights.keys())
            }

        # Normalize each metric 0..1 across categories that actually have data
        metric_max: Dict[str, float] = {}
        for k in self.weights.keys():
            vals = [float(raw_medians[c][k]) for c in all_cats if raw_medians[c].get(k) is not None]
            metric_max[k] = max(vals) if vals and max(vals) > 0 else 0.0

        now_iso = utc_now_iso()
        ranked: List[Dict[str, Any]] = []
        for cat in all_cats:
            meds = raw_medians[cat]
            mcount = mature_counts.get(cat, 0)
            avail_weight = 0.0
            weighted_sum = 0.0
            for k, w in self.weights.items():
                mv = meds.get(k)
                mx = metric_max.get(k, 0.0)
                if mv is not None and mx > 0:
                    weighted_sum += w * (float(mv) / mx)
                    avail_weight += w
            # Redistribute weights proportionally across available reliable metrics
            composite = round((weighted_sum / avail_weight) * 100.0, 2) if avail_weight > 0 and mcount > 0 else None

            if mcount >= min_mature_videos:
                confidence = "confident"
            elif mcount >= 2:
                confidence = "emerging"
            else:
                confidence = "insufficient"

            row = {
                "category": cat,
                "learning_phase": learning_phase,
                "video_count": total_by_cat.get(cat, 0),
                "mature_video_count": mcount,
                "median_engaged_views": round(meds["engaged_views"], 2) if meds["engaged_views"] is not None else None,
                "median_views": round(meds["views"], 2) if meds["views"] is not None else None,
                "median_retention_pct": round(meds["retention_pct"], 2) if meds["retention_pct"] is not None else None,
                "median_watch_seconds": round(meds["watch_seconds"], 2) if meds["watch_seconds"] is not None else None,
                "median_engagement_rate": round(meds["engagement_rate"], 3) if meds["engagement_rate"] is not None else None,
                "median_sub_conversion": round(meds["sub_conversion"], 3) if meds["sub_conversion"] is not None else None,
                "median_share_rate": round(meds["share_rate"], 3) if meds["share_rate"] is not None else None,
                "composite_score": composite,
                "confidence_level": confidence,
                "allocation_weight": 0.0,
                "updated_at": now_iso,
            }
            ranked.append(row)

        ranked.sort(
            key=lambda r: (
                r["composite_score"] if r["composite_score"] is not None else -1.0,
                r["mature_video_count"],
                r["video_count"],
            ),
            reverse=True,
        )
        for r in ranked:
            self.db.execute(
                """
                INSERT INTO category_performance (
                    category, learning_phase, video_count, mature_video_count,
                    median_engaged_views, median_views, median_retention_pct, median_watch_seconds,
                    median_engagement_rate, median_sub_conversion, median_share_rate,
                    composite_score, confidence_level, allocation_weight, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(category) DO UPDATE SET
                    learning_phase = excluded.learning_phase,
                    video_count = excluded.video_count,
                    mature_video_count = excluded.mature_video_count,
                    median_engaged_views = excluded.median_engaged_views,
                    median_views = excluded.median_views,
                    median_retention_pct = excluded.median_retention_pct,
                    median_watch_seconds = excluded.median_watch_seconds,
                    median_engagement_rate = excluded.median_engagement_rate,
                    median_sub_conversion = excluded.median_sub_conversion,
                    median_share_rate = excluded.median_share_rate,
                    composite_score = excluded.composite_score,
                    confidence_level = excluded.confidence_level,
                    updated_at = excluded.updated_at
                """,
                (
                    r["category"], r["learning_phase"], r["video_count"], r["mature_video_count"],
                    r["median_engaged_views"], r["median_views"], r["median_retention_pct"],
                    r["median_watch_seconds"], r["median_engagement_rate"],
                    r["median_sub_conversion"], r["median_share_rate"],
                    r["composite_score"], r["confidence_level"], r["allocation_weight"], r["updated_at"],
                ),
            )
        return ranked
