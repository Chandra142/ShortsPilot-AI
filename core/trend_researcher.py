"""Read-only own-channel comment theme research (untrusted data, zero scraping).

Safety guarantees:
- Reads ONLY comments from the connected channel's own videos via official YouTube Data API v3.
- Treats comment text strictly as untrusted data (sanitizes & counts keyword themes locally).
- Never executes commands, alters settings, or copies external creators' scripts.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Dict, List

from core.youtube_uploader import YouTubeUploader
from database.db import Database, utc_now_iso

THEME_KEYWORDS: Dict[str, tuple[str, ...]] = {
    "study_focus": ("study", "exam", "padhai", "focus", "पढ़ाई", "एग्जाम", "ध्यान", "timetable"),
    "job_career": ("job", "interview", "rejection", "career", "salary", "नौकरी", "इंटरव्यू"),
    "discipline_habits": ("habit", "discipline", "routine", "morning", "आलस", "अनुशासन", "आदत"),
    "confidence_mindset": ("confidence", "fear", "anxiety", "overthinking", "डर", "आत्मविश्वास"),
    "part2_request": ("part 2", "part2", "next part", "आगे", "दूसरा भाग", "story"),
    "relationships": ("friend", "parents", "family", "दोस्त", "परिवार", "माँ", "पापा"),
}


def _sanitize_untrusted_text(raw: str) -> str:
    txt = re.sub(r"https?://\S+", " ", str(raw or ""))
    txt = re.sub(r"[\x00-\x1f\x7f]+", " ", txt)
    return txt[:300].strip().lower()


class TrendResearcher:
    """Aggregates recurring viewer concerns/requests from own-channel comments."""

    def __init__(self, db: Database, uploader: YouTubeUploader):
        self.db = db
        self.uploader = uploader

    def summarize_own_comments(self, max_videos: int = 8) -> Dict[str, Any]:
        status = self.uploader.get_status()
        if not status.connected and self.uploader._service_factory is None:
            return {"themes": {}, "comments_scanned": 0, "reason": "YouTube not connected."}

        uploads = self.db.fetch_all(
            """
            SELECT u.youtube_video_id FROM upload_records u
            INNER JOIN video_performance_snapshots s ON s.video_id = u.video_id
            WHERE u.youtube_video_id IS NOT NULL AND s.privacy_status = 'public'
            GROUP BY u.youtube_video_id
            ORDER BY MAX(u.updated_at) DESC
            LIMIT ?
            """,
            (max_videos,),
        )
        if not uploads:
            return {"themes": {}, "comments_scanned": 0, "reason": "No public videos to inspect comments yet."}

        service = self.uploader._build_service()
        theme_counts: Counter[str] = Counter()
        scanned = 0
        for row in uploads:
            yt_id = row["youtube_video_id"]
            try:
                resp = service.commentThreads().list(
                    part="snippet", videoId=yt_id, maxResults=25, order="relevance", textFormat="plainText"
                ).execute()
            except Exception:
                continue
            for item in resp.get("items") or []:
                raw_txt = (
                    ((item.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
                ).get("textDisplay", "")
                clean = _sanitize_untrusted_text(raw_txt)
                if not clean:
                    continue
                scanned += 1
                for theme, kws in THEME_KEYWORDS.items():
                    if any(kw in clean for kw in kws):
                        theme_counts[theme] += 1

        themes = dict(theme_counts.most_common(6))
        if themes:
            summary = "Recurring viewer themes from own channel comments: " + ", ".join(
                f"{k} ({v})" for k, v in themes.items()
            )
            self.db.execute(
                "INSERT INTO audience_insights (insight_type, summary, evidence_json, source, created_at) VALUES ('comment_theme', ?, ?, 'channel_comments', ?)",
                (summary, json.dumps({"themes": themes, "comments_scanned": scanned}), utc_now_iso()),
            )
        return {"themes": themes, "comments_scanned": scanned, "reason": "OK"}

    def get_recent_audience_themes(self) -> List[str]:
        rows = self.db.fetch_all(
            "SELECT summary FROM audience_insights WHERE insight_type = 'comment_theme' ORDER BY id DESC LIMIT 2"
        )
        return [str(r["summary"]) for r in rows if r.get("summary")]
