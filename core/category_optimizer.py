"""Four-phase deterministic category exploration and niche optimization engine.

Phases:
- A: exploration (min 14 days; 2 different categories/day rotated fairly)
- B: optimization (60% promising / 40% exploration; requires evidence)
- C: niche_development (80% winning niche / 20% experimental; requires >= 5 mature videos/category)
- D: continuous_improvement (weekly review + decline detection)

Never locks a niche solely based on elapsed time without mature video evidence.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from config import Settings
from core.topic_generator import EXPLORATION_CATEGORIES
from database.db import Database, utc_now_iso


class CategoryOptimizer:
    """Deterministically determines learning phase, allocations, and daily category picks."""

    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db

    def _learning_days_elapsed(self, now_utc: Optional[datetime] = None) -> int:
        start_raw = self.db.get_setting("learning_started_at", "")
        now_dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if not start_raw:
            self.db.set_setting("learning_started_at", now_dt.isoformat(timespec="seconds"))
            return 0
        try:
            start_dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=timezone.utc)
            return max(0, int((now_dt - start_dt).total_seconds() // 86400))
        except ValueError:
            return 0

    def set_manual_override(self, category: Optional[str]) -> None:
        clean = (category or "").strip().lower()
        self.db.set_setting("locked_category", "" if clean in {"", "auto", "none"} else clean)

    def reset_strategy(self) -> None:
        self.db.set_setting("locked_category", "")
        self.db.set_setting("audience_phase", "exploration")
        self.db.set_setting("audience_winning_category", "")
        self.db.set_setting("learning_started_at", utc_now_iso())

    def evaluate_phase(
        self,
        category_rankings: List[Dict[str, Any]],
        *,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        manual_lock = (self.db.get_setting("locked_category", "") or "").strip().lower()
        min_mature = max(2, int(self.settings.min_mature_videos_per_category))
        min_days = max(1, int(self.settings.exploration_min_days))
        elapsed_days = self._learning_days_elapsed(now_utc)

        if manual_lock:
            return {
                "phase": "niche_development",
                "mode": "manual_override",
                "primary_category": manual_lock,
                "exploit_ratio": float(self.settings.established_niche_exploit_ratio),
                "allocation": {manual_lock: 1.0},
                "elapsed_days": elapsed_days,
                "declining_categories": [],
                "reason": f"Manual category override active: '{manual_lock}'.",
                "display_label": f"Focused on {manual_lock.replace('_', ' ').title()}",
            }

        scored = [r for r in category_rankings if r.get("composite_score") is not None]
        confident_cats = [r for r in scored if int(r.get("mature_video_count") or 0) >= min_mature]
        emerging_cats = [r for r in scored if int(r.get("mature_video_count") or 0) >= 2]
        declining = self._detect_declining_categories([r["category"] for r in confident_cats])

        # Phase C — Niche Development (ONLY when >= 2 categories have >= min_mature videos OR top has clear lead + >= min_mature)
        if confident_cats:
            top = confident_cats[0]
            runner = confident_cats[1] if len(confident_cats) >= 2 else None
            top_score = float(top["composite_score"] or 0.0)
            runner_score = float(runner["composite_score"] or 0.0) if runner else 0.0
            clear_lead = runner is None or top_score >= runner_score * 1.15 or (top_score - runner_score) >= 12.0
            prev_phase = self.db.get_setting("audience_phase", "exploration") or "exploration"
            if clear_lead and len(confident_cats) >= 2 and elapsed_days >= min_days:
                if prev_phase in {"niche_development", "continuous_improvement"} and declining and top["category"] in declining:
                    phase = "continuous_improvement"
                    reason = (
                        f"Weekly review detected declining trend in '{top['category']}'; "
                        "re-opening balanced experimentation."
                    )
                    exploit = float(self.settings.optimization_exploit_ratio)
                else:
                    phase = "niche_development" if prev_phase != "niche_development" else "continuous_improvement"
                    exploit = float(self.settings.established_niche_exploit_ratio)
                    reason = (
                        f"Evidence-backed niche: '{top['category']}' (score {top_score:.1f}, "
                        f"{top['mature_video_count']} mature videos vs '{runner['category']}' {runner_score:.1f})."
                    )
                alloc = {top["category"]: round(exploit, 2), "exploration_pool": round(1.0 - exploit, 2)}
                self._persist_allocation_weights(alloc)
                return {
                    "phase": phase,
                    "mode": "auto_data_driven",
                    "primary_category": top["category"],
                    "exploit_ratio": exploit,
                    "allocation": alloc,
                    "elapsed_days": elapsed_days,
                    "declining_categories": declining,
                    "reason": reason,
                    "display_label": top["category"].replace("_", " ").title(),
                }

        # Phase B — Optimization (after min_days AND emerging multi-category signal >= 2 categories w/ >=2 mature videos)
        if elapsed_days >= min_days and len(emerging_cats) >= 2:
            top_two = [c["category"] for c in emerging_cats[:2]]
            exploit = float(self.settings.optimization_exploit_ratio)
            each_top = round(exploit / len(top_two), 2)
            alloc = {c: each_top for c in top_two}
            alloc["exploration_pool"] = round(max(0.0, 1.0 - sum(alloc.values())), 2)
            self._persist_allocation_weights(alloc)
            return {
                "phase": "optimization",
                "mode": "auto_data_driven",
                "primary_category": top_two[0],
                "exploit_ratio": exploit,
                "allocation": alloc,
                "elapsed_days": elapsed_days,
                "declining_categories": declining,
                "reason": (
                    f"Optimization phase ({int(exploit * 100)}/{int((1 - exploit) * 100)}): "
                    f"leaning toward promising categories {', '.join(top_two)} while continuing exploration."
                ),
                "display_label": top_two[0].replace("_", " ").title(),
            }

        # Phase A — Exploration (default; never exits prematurely on time alone!)
        even = round(1.0 / max(1, len(EXPLORATION_CATEGORIES)), 3)
        alloc = {c: even for c in EXPLORATION_CATEGORIES}
        self._persist_allocation_weights(alloc)
        total_mature = sum(int(r.get("mature_video_count") or 0) for r in category_rankings)
        return {
            "phase": "exploration",
            "mode": "auto_explore",
            "primary_category": None,
            "exploit_ratio": 0.0,
            "allocation": alloc,
            "elapsed_days": elapsed_days,
            "declining_categories": declining,
            "reason": (
                f"Exploration phase (day {elapsed_days + 1}/{min_days}, "
                f"{total_mature} mature public videos analyzed; need {min_mature} per category)."
            ),
            "display_label": "Learning audience interests",
        }

    def _persist_allocation_weights(self, alloc: Dict[str, float]) -> None:
        for cat, weight in alloc.items():
            if cat == "exploration_pool":
                continue
            self.db.execute(
                "UPDATE category_performance SET allocation_weight = ? WHERE category = ?",
                (float(weight), cat),
            )

    def _detect_declining_categories(self, categories: List[str]) -> List[str]:
        """Flag a category when its most recent 2 public videos trail earlier median by >25%."""
        declining: List[str] = []
        for cat in categories:
            rows = self.db.fetch_all(
                """
                SELECT s.views, s.fetched_at
                FROM video_performance_snapshots s
                INNER JOIN (
                    SELECT video_id, MAX(id) AS max_id
                    FROM video_performance_snapshots
                    WHERE privacy_status = 'public' AND views IS NOT NULL
                    GROUP BY video_id
                ) m ON m.max_id = s.id
                INNER JOIN videos v ON v.id = s.video_id
                WHERE v.category = ?
                ORDER BY COALESCE(v.published_at_utc, s.fetched_at) ASC
                """,
                (cat,),
            )
            if len(rows) < 5:
                continue
            hist = [float(r["views"]) for r in rows[:-2] if r.get("views") is not None]
            recent = [float(r["views"]) for r in rows[-2:] if r.get("views") is not None]
            if not hist or not recent:
                continue
            hist_med = sorted(hist)[len(hist) // 2]
            recent_avg = sum(recent) / len(recent)
            if hist_med > 0 and recent_avg < hist_med * 0.75:
                declining.append(cat)
        return declining

    def select_category_for_slot(
        self,
        *,
        strategy: Dict[str, Any],
        slot_number: int = 1,
        used_today_categories: Optional[List[str]] = None,
    ) -> Tuple[str, str]:
        """Pick one category deterministically respecting phase and daily diversity."""
        used = {c.strip().lower() for c in (used_today_categories or []) if c.strip()}
        phase = str(strategy.get("phase") or "exploration")
        primary = (strategy.get("primary_category") or "").strip().lower() or None

        # Niche Development / Manual Override: slot 1 exploits primary; slot 2 exploits only if allowed & distinct topic
        if phase in {"niche_development", "continuous_improvement"} and primary:
            if strategy.get("mode") == "manual_override":
                return primary, f"Manual override selected '{primary}'."
            if slot_number == 1:
                return primary, f"Exploit slot ({int(strategy.get('exploit_ratio', 0.8) * 100)}%) selected winning category '{primary}'."
            # Slot 2 rotates experimental category ~20% of the time (every 2nd day or when declining)
            declining = strategy.get("declining_categories") or []
            if primary in declining or (datetime.now(timezone.utc).toordinal() % 2 == 0):
                alt = self._least_used_exploration_category(exclude=used | {primary})
                return alt, f"Exploration slot paired with '{primary}' to test '{alt}'."
            return primary, f"Established niche slot selected '{primary}' with a fresh angle."

        # Optimization phase: slot 1 uses promising category; slot 2 explores a different one
        if phase == "optimization" and primary and slot_number == 1:
            return primary, f"Optimization exploit slot selected promising category '{primary}'."

        # Exploration phase (default): strictly pick a different category than used today!
        cat = self._least_used_exploration_category(exclude=used)
        return cat, f"Exploration slot {slot_number} rotated to least-used category '{cat}'."

    def _least_used_exploration_category(self, exclude: set[str]) -> str:
        rows = self.db.fetch_all(
            "SELECT category, COUNT(*) AS c FROM videos GROUP BY category"
        )
        counts = {str(r["category"]).lower(): int(r["c"]) for r in rows}
        pool = [c for c in EXPLORATION_CATEGORIES if c not in exclude]
        if not pool:
            pool = list(EXPLORATION_CATEGORIES)
        pool.sort(key=lambda c: (counts.get(c, 0), EXPLORATION_CATEGORIES.index(c)))
        return pool[0]
