"""Lightweight A/B creative experiment tracking backed by SQLite."""

from __future__ import annotations

import json
import statistics
from typing import Any, Dict, Optional

from database.db import Database, new_id, utc_now_iso


class ExperimentManager:
    """Tracks simple creative experiments (hook style, tone, duration band, series format)."""

    def __init__(self, db: Database):
        self.db = db

    def start_experiment(
        self, *, name: str, dimension: str, variant_a: str, variant_b: str
    ) -> str:
        eid = new_id("exp")
        self.db.execute(
            """
            INSERT INTO content_experiments (
                id, name, dimension, variant_a, variant_b, status, started_at
            ) VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?)
            """,
            (eid, name.strip(), dimension.strip(), variant_a.strip(), variant_b.strip(), utc_now_iso()),
        )
        return eid

    def assign_variant(self) -> Optional[Dict[str, str]]:
        exp = self.db.fetch_one(
            "SELECT * FROM content_experiments WHERE status = 'ACTIVE' ORDER BY started_at ASC LIMIT 1"
        )
        if not exp:
            return None
        count_a = self.db.fetch_one(
            "SELECT COUNT(*) AS c FROM videos WHERE experiment_id = ? AND experiment_variant = ?",
            (exp["id"], exp["variant_a"]),
        )["c"]
        count_b = self.db.fetch_one(
            "SELECT COUNT(*) AS c FROM videos WHERE experiment_id = ? AND experiment_variant = ?",
            (exp["id"], exp["variant_b"]),
        )["c"]
        chosen = exp["variant_a"] if count_a <= count_b else exp["variant_b"]
        return {"experiment_id": exp["id"], "dimension": exp["dimension"], "variant": chosen}

    def evaluate_active(self, min_per_variant: int = 3) -> list[Dict[str, Any]]:
        results: list[Dict[str, Any]] = []
        active = self.db.fetch_all("SELECT * FROM content_experiments WHERE status = 'ACTIVE'")
        for exp in active:
            rows = self.db.fetch_all(
                """
                SELECT v.experiment_variant AS variant, s.views, s.avg_percentage_viewed
                FROM videos v
                INNER JOIN (
                    SELECT video_id, MAX(id) AS max_id
                    FROM video_performance_snapshots
                    WHERE privacy_status = 'public' AND views IS NOT NULL
                    GROUP BY video_id
                ) m ON m.video_id = v.id
                INNER JOIN video_performance_snapshots s ON s.id = m.max_id
                WHERE v.experiment_id = ?
                """,
                (exp["id"],),
            )
            va = [float(r["views"]) for r in rows if r["variant"] == exp["variant_a"] and r["views"] is not None]
            vb = [float(r["views"]) for r in rows if r["variant"] == exp["variant_b"] and r["views"] is not None]
            if len(va) >= min_per_variant and len(vb) >= min_per_variant:
                ma, mb = statistics.median(va), statistics.median(vb)
                winner = exp["variant_a"] if ma > mb * 1.15 else (exp["variant_b"] if mb > ma * 1.15 else "tie")
                ev = {"median_a": ma, "median_b": mb, "n_a": len(va), "n_b": len(vb)}
                self.db.execute(
                    "UPDATE content_experiments SET status='CONCLUDED', winner=?, evidence_json=?, concluded_at=? WHERE id=?",
                    (winner, json.dumps(ev), utc_now_iso(), exp["id"]),
                )
                results.append({"id": exp["id"], "winner": winner, "evidence": ev})
        return results
