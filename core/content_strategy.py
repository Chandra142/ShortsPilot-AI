"""Content strategy coordinator, history persistence, and optional Gemini summary.

Deterministic Python rules retain full authority over phase transitions and category
selection; Gemini is used optionally only for compact human-readable pattern insights
without ever receiving OAuth tokens, PII, or raw comment instructions.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from config import Settings
from core.audience_analyzer import AudienceAnalyzer
from core.category_optimizer import CategoryOptimizer
from core.llm_router import LLMRouter
from database.db import Database, utc_now_iso
from providers.base_provider import LLMRequest


class ContentStrategy:
    """Persists strategy history, agent decisions, and compact Gemini insights."""

    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        self.analyzer = AudienceAnalyzer(db)
        self.optimizer = CategoryOptimizer(settings, db)

    def review_and_update(
        self,
        *,
        router: Optional[LLMRouter] = None,
        allow_gemini_notes: bool = False,
    ) -> Dict[str, Any]:
        """Run deterministic audience analysis + phase review and persist decision audit."""
        prev_phase = self.db.get_setting("audience_phase", "exploration") or "exploration"
        rankings = self.analyzer.analyze_and_persist(
            learning_phase=prev_phase,
            min_mature_videos=self.settings.min_mature_videos_per_category,
        )
        strategy = self.optimizer.evaluate_phase(rankings)
        new_phase = strategy["phase"]

        self.db.set_setting("audience_phase", new_phase)
        self.db.set_setting("audience_winning_category", strategy.get("primary_category") or "")

        gemini_notes = ""
        if allow_gemini_notes and router is not None and any(r["mature_video_count"] >= 2 for r in rankings):
            gemini_notes = self._request_compact_gemini_notes(router, strategy, rankings[:6])

        evidence = {
            "elapsed_days": strategy.get("elapsed_days", 0),
            "top_categories": [
                {
                    "category": r["category"],
                    "mature_videos": r["mature_video_count"],
                    "median_views": r["median_views"],
                    "median_retention_pct": r["median_retention_pct"],
                    "score": r["composite_score"],
                }
                for r in rankings[:5]
            ],
            "declining_categories": strategy.get("declining_categories", []),
        }
        now_iso = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO content_strategy_history (
                phase, primary_category, allocation_json, reason, evidence_json, gemini_notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_phase,
                strategy.get("primary_category"),
                json.dumps(strategy.get("allocation", {})),
                strategy["reason"],
                json.dumps(evidence),
                gemini_notes,
                now_iso,
            ),
        )
        if new_phase != prev_phase:
            self.record_decision(
                decision_type="phase_transition",
                chosen_value=f"{prev_phase}->{new_phase}",
                reason=strategy["reason"],
                evidence=evidence,
            )
        else:
            self.record_decision(
                decision_type="strategy_review",
                chosen_value=strategy.get("primary_category") or "exploration_pool",
                reason=strategy["reason"],
                evidence=evidence,
            )
        return {**strategy, "rankings": rankings, "gemini_notes": gemini_notes}

    def record_decision(
        self,
        *,
        decision_type: str,
        chosen_value: str,
        reason: str,
        evidence: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.db.execute(
            """
            INSERT INTO agent_decisions (decision_type, chosen_value, reason, evidence_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (decision_type, chosen_value, reason[:600], json.dumps(evidence or {}), utc_now_iso()),
        )

    def get_current_snapshot(self) -> Dict[str, Any]:
        """Fast read-only snapshot for the minimal Home / Schedule dashboard."""
        rankings = self.db.fetch_all(
            "SELECT * FROM category_performance ORDER BY COALESCE(composite_score, -1) DESC, mature_video_count DESC, video_count DESC"
        )
        latest_hist = self.db.fetch_one(
            "SELECT * FROM content_strategy_history ORDER BY id DESC LIMIT 1"
        )
        latest_dec = self.db.fetch_one(
            "SELECT * FROM agent_decisions ORDER BY id DESC LIMIT 1"
        )
        insights = self.db.fetch_all(
            "SELECT * FROM audience_insights ORDER BY id DESC LIMIT 5"
        )
        phase = self.db.get_setting("audience_phase", "exploration") or "exploration"
        primary = (self.db.get_setting("audience_winning_category", "") or "").strip() or None
        total_mature = sum(int(r.get("mature_video_count") or 0) for r in rankings)
        has_signal = total_mature >= 2 and any(r.get("composite_score") is not None for r in rankings)
        return {
            "phase": phase,
            "primary_category": primary,
            "has_signal": has_signal,
            "best_category_label": (
                primary.replace("_", " ").title() if (primary and has_signal) else "Learning audience interests"
            ),
            "total_mature_videos": total_mature,
            "rankings": rankings,
            "latest_strategy": latest_hist,
            "latest_decision": latest_dec,
            "insights": insights,
        }

    def _request_compact_gemini_notes(
        self,
        router: LLMRouter,
        strategy: Dict[str, Any],
        top_rankings: List[Dict[str, Any]],
    ) -> str:
        """Send ONLY compact anonymized numbers (no secrets, no raw comments) for brief creative tips."""
        compact = [
            {
                "category": r["category"],
                "mature_videos": r["mature_video_count"],
                "median_views": r["median_views"],
                "retention_pct": r["median_retention_pct"],
                "score": r["composite_score"],
            }
            for r in top_rankings
        ]
        prompt = (
            "You are advising a Hindi motivational YouTube Shorts channel. "
            "Based ONLY on this compact category summary (do not fabricate missing metrics), "
            "write 2 concise bullet-point creative suggestions in English (max 60 words total):\n"
            f"Phase: {strategy['phase']}\nData: {json.dumps(compact)}"
        )
        try:
            res = router.route(
                LLMRequest(
                    operation="strategy_interpretation",
                    prompt=prompt,
                    temperature=0.3,
                    max_output_tokens=220,
                    timeout_seconds=30,
                ),
                use_cache=True,
                allow_template=False,
            )
            notes = (res.response.text or "").strip()[:500]
            if notes:
                self.db.execute(
                    "INSERT INTO audience_insights (insight_type, summary, evidence_json, source, created_at) VALUES ('creative_pattern', ?, ?, 'gemini_interpretation', ?)",
                    (notes, json.dumps({"phase": strategy["phase"]}), utc_now_iso()),
                )
            return notes
        except Exception:
            return ""
