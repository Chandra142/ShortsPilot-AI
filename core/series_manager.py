"""Multi-part Part 1 / Part 2 / Part 3 series manager with strict episode continuity.

Guarantees:
- Consistent series ID, title, voice config, visual style, and character notes.
- Distinguishes fictional stories clearly from factual claims.
- Enforces strict episode ordering (never publishes/generates Part 2 before Part 1).
- Never abandons an active series solely because Part 1 had low initial views.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from database.db import Database, new_id, utc_now_iso

FICTIONAL_CATEGORIES = {"fictional_stories", "emotional_storytelling"}


class SeriesManager:
    """Manages persistent multi-part Hindi storytelling series and episode queues."""

    def __init__(self, db: Database, max_episodes: int = 3):
        self.db = db
        self.max_episodes = max(2, min(5, int(max_episodes)))

    def create_series(
        self,
        *,
        title: str,
        category: str,
        episode_topics: List[str],
        format_type: str = "two_part",
        is_fictional: Optional[bool] = None,
        character_notes: str = "",
        voice_config: str = "Kore",
        visual_style: str = "cinematic_warm",
        planned_conclusion: str = "",
    ) -> Dict[str, Any]:
        """Create a persistent series and seed Episode 1..N in strict order."""
        total = max(2, min(self.max_episodes, len(episode_topics)))
        topics = [t.strip() for t in episode_topics[:total] if t.strip()]
        if len(topics) < 2:
            topics = [title.strip(), f"{title.strip()} — आगे की कहानी"]
        total = len(topics)
        fictional_flag = 1 if (is_fictional if is_fictional is not None else category in FICTIONAL_CATEGORIES) else 0
        sid = new_id("ser")
        now_iso = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO video_series (
                id, title, category, format_type, is_fictional, character_notes,
                voice_config, visual_style, planned_total_episodes, planned_conclusion,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?)
            """,
            (
                sid, title.strip(), category.strip().lower(), format_type,
                fictional_flag, character_notes.strip(), voice_config, visual_style,
                total, planned_conclusion.strip(), now_iso, now_iso,
            ),
        )
        for idx, ep_topic in enumerate(topics, start=1):
            self.db.execute(
                """
                INSERT INTO series_episodes (
                    id, series_id, episode_number, topic_text, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'PENDING', ?, ?)
                """,
                (new_id("ep"), sid, idx, ep_topic, now_iso, now_iso),
            )
        return self.get_series(sid) or {}

    def get_series(self, series_id: str) -> Optional[Dict[str, Any]]:
        row = self.db.fetch_one("SELECT * FROM video_series WHERE id = ?", (series_id,))
        if not row:
            return None
        row["episodes"] = self.db.fetch_all(
            "SELECT * FROM series_episodes WHERE series_id = ? ORDER BY episode_number ASC",
            (series_id,),
        )
        return row

    def get_next_eligible_episode(
        self,
        *,
        exclude_categories: Optional[List[str]] = None,
        ignore_category_exclusion: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Return the earliest PENDING episode whose predecessor (if any) is already generated."""
        excl = {c.strip().lower() for c in (exclude_categories or []) if c.strip()}
        series_rows = self.db.fetch_all(
            "SELECT * FROM video_series WHERE status = 'ACTIVE' ORDER BY created_at ASC"
        )
        for ser in series_rows:
            if not ignore_category_exclusion and str(ser["category"]).lower() in excl:
                continue
            eps = self.db.fetch_all(
                "SELECT * FROM series_episodes WHERE series_id = ? ORDER BY episode_number ASC",
                (ser["id"],),
            )
            for idx, ep in enumerate(eps):
                if ep["status"] != "PENDING":
                    continue
                if idx == 0 or eps[idx - 1]["status"] in {"GENERATED", "UPLOADED", "SCHEDULED", "PUBLISHED"}:
                    return {
                        **ep,
                        "series_title": ser["title"],
                        "category": ser["category"],
                        "is_fictional": bool(ser["is_fictional"]),
                        "character_notes": ser["character_notes"],
                        "voice_config": ser["voice_config"],
                        "visual_style": ser["visual_style"],
                        "total_parts": int(ser["planned_total_episodes"]),
                        "planned_conclusion": ser["planned_conclusion"],
                        "previous_summary": ep.get("previous_summary") or (eps[idx - 1].get("previous_summary", "") if idx > 0 else ""),
                    }
        return None

    def mark_episode_generated(
        self,
        *,
        series_id: str,
        episode_number: int,
        video_id: str,
        script_id: str,
        script_summary: str,
    ) -> None:
        now_iso = utc_now_iso()
        self.db.execute(
            """
            UPDATE series_episodes
            SET video_id = ?, script_id = ?, status = 'GENERATED', updated_at = ?
            WHERE series_id = ? AND episode_number = ?
            """,
            (video_id, script_id, now_iso, series_id, episode_number),
        )
        # Seed continuity recap onto the NEXT episode
        self.db.execute(
            """
            UPDATE series_episodes
            SET previous_summary = ?, updated_at = ?
            WHERE series_id = ? AND episode_number = ?
            """,
            ((script_summary or "")[:450], now_iso, series_id, episode_number + 1),
        )
        remaining = self.db.fetch_one(
            "SELECT COUNT(*) AS c FROM series_episodes WHERE series_id = ? AND status = 'PENDING'",
            (series_id,),
        )["c"]
        if remaining == 0:
            self.db.execute(
                "UPDATE video_series SET status = 'COMPLETED', updated_at = ? WHERE id = ?",
                (now_iso, series_id),
            )

    def can_publish_episode(self, series_id: Optional[str], part_number: Optional[int]) -> tuple[bool, str]:
        """Prevent publishing Part 2/3 before Part 1 is uploaded/scheduled/published."""
        if not series_id or not part_number or part_number <= 1:
            return True, "OK"
        prev = self.db.fetch_one(
            "SELECT status, episode_number FROM series_episodes WHERE series_id = ? AND episode_number = ?",
            (series_id, part_number - 1),
        )
        if prev and prev["status"] not in {"UPLOADED", "SCHEDULED", "PUBLISHED"}:
            return False, f"Cannot publish Part {part_number} before Part {part_number - 1} is uploaded/scheduled."
        return True, "OK"

    def mark_episode_uploaded(
        self,
        *,
        video_id: str,
        youtube_video_id: str,
        status: str = "UPLOADED",
        scheduled_date: Optional[str] = None,
    ) -> None:
        self.db.execute(
            """
            UPDATE series_episodes
            SET youtube_video_id = ?, status = ?, scheduled_date = COALESCE(?, scheduled_date), updated_at = ?
            WHERE video_id = ?
            """,
            (youtube_video_id, status, scheduled_date, utc_now_iso(), video_id),
        )

    def list_upcoming_episodes(self, limit: int = 10) -> List[Dict[str, Any]]:
        """List pending/generated upcoming episodes for the minimal Schedule page."""
        return self.db.fetch_all(
            """
            SELECT e.*, s.title AS series_title, s.category, s.planned_total_episodes, s.is_fictional
            FROM series_episodes e
            INNER JOIN video_series s ON s.id = e.series_id
            WHERE e.status IN ('PENDING', 'GENERATED')
            ORDER BY s.created_at ASC, e.episode_number ASC
            LIMIT ?
            """,
            (limit,),
        )
