"""Devanagari-safe scene planner with Hindi->English keyword mapping and real audio timing."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from database.db import Database, new_id, utc_now_iso

# Lightweight Hindi->English visual keyword mapping (from PROMPT.MD Section 10).
HINDI_VISUAL_KEYWORDS: Dict[str, List[str]] = {
    "पढ़ाई": ["student studying", "books", "study desk"],
    "किताब": ["open book", "notebook", "library"],
    "असफलता": ["setback", "lonely walk", "reflection"],
    "हार": ["setback", "rainy window", "reflection"],
    "मेहनत": ["writing notes", "hard work", "practice"],
    "समय": ["clock", "sunrise", "calendar"],
    "सपने": ["horizon", "mountain", "sunrise"],
    "आत्मविश्वास": ["confident student", "walking forward", "sunrise"],
    "फोन": ["smartphone desk", "digital distraction", "focus"],
    "बहाने": ["alarm clock", "morning window", "reflection"],
    "शुरुआत": ["first step", "open road", "dawn"],
    "आदत": ["daily habit", "checklist notebook", "morning"],
    "ताकत": ["mountain peak", "determined silhouette", "sunrise"],
    "नौकरी": ["office laptop", "resume desk", "career"],
    "इंटरव्यू": ["career preparation", "notebook", "laptop"],
    "परीक्षा": ["exam notes", "desk lamp", "clock"],
    "डर": ["dark clouds", "calm breathing", "hope"],
    "दिशा": ["compass", "open path", "sunrise"],
    "कौशल": ["laptop learning", "coding notebook", "practice"],
    "लक्ष्य": ["mountain horizon", "target", "morning light"],
}

_VISUAL_STYLE_ROTATION = [
    "sunrise_horizon",
    "study_desk_glow",
    "mountain_silhouette",
    "progress_clock",
    "geometric_focus",
    "particle_gradient",
]

_MOOD_PALETTE_KEYS = ["reflective", "focused", "tense", "hopeful", "determined", "inspiring"]


def split_devanagari_graphemes(word: str) -> List[str]:
    """Group Devanagari base consonants/vowels with their attached matras/virama/combining marks."""
    clusters: List[str] = []
    nfc = unicodedata.normalize("NFC", word)
    i = 0
    n = len(nfc)
    while i < n:
        ch = nfc[i]
        cluster = ch
        i += 1
        while i < n:
            nxt = nfc[i]
            cat = unicodedata.category(nxt)
            # Attach combining marks (Mn/Mc), nukta, matras, virama (\u094D), and following consonant after halant
            if cat in {"Mn", "Mc"} or nxt in {"\u200D", "\u200C"}:
                cluster += nxt
                i += 1
                if nxt == "\u094D" and i < n:
                    cluster += nfc[i]
                    i += 1
            else:
                break
        clusters.append(cluster)
    return clusters


def chunk_hindi_captions(text: str, max_words_per_chunk: int = 4, max_chars: int = 34) -> List[str]:
    """Split Hindi narration into short readable phrase chunks without ever splitting words or matras."""
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    if not words:
        return []
    chunks: List[str] = []
    current: List[str] = []
    cur_len = 0
    for w in words:
        w_len = len(w)
        would_exceed = current and (len(current) >= max_words_per_chunk or cur_len + 1 + w_len > max_chars)
        if would_exceed:
            chunks.append(" ".join(current))
            current = [w]
            cur_len = w_len
        else:
            current.append(w)
            cur_len = cur_len + (1 if cur_len else 0) + w_len
    if current:
        chunks.append(" ".join(current))
    return chunks


def extract_visual_keywords(narration: str) -> List[str]:
    keywords: List[str] = []
    for hi_word, en_list in HINDI_VISUAL_KEYWORDS.items():
        if hi_word in narration:
            for item in en_list:
                if item not in keywords:
                    keywords.append(item)
    if not keywords:
        keywords = ["minimal motivational background", "sunrise horizon", "calm study desk"]
    return keywords[:4]


def extract_highlight_words(narration: str, max_words: int = 2) -> List[str]:
    cleaned_words = [re.sub(r"[।,?!.;:—\"'()]+", "", w).strip() for w in narration.split()]
    stop = {"है", "हैं", "था", "थी", "की", "के", "का", "को", "में", "से", "पर", "और", "कि", "तो", "ही", "भी", "एक", "जो", "यह", "वह"}
    candidates = [w for w in cleaned_words if len(split_devanagari_graphemes(w)) >= 2 and w not in stop]
    seen = set()
    out: List[str] = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            out.append(c)
        if len(out) >= max_words:
            break
    return out


@dataclass
class SceneSpec:
    scene_id: str
    scene_number: int
    narration_hindi: str
    visual_keywords: List[str]
    visual_description: str
    visual_style: str
    mood: str
    caption_chunks: List[str]
    highlight_words: List[str] = field(default_factory=list)
    start_time: float = 0.0
    end_time: float = 0.0
    duration: float = 0.0
    timing_source: str = "estimated"  # measured, estimated, user_provided
    asset_id: Optional[str] = None
    audio_path: Optional[str] = None
    render_path: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "scene_number": self.scene_number,
            "narration": self.narration_hindi,
            "narration_hindi": self.narration_hindi,
            "visual_keywords": self.visual_keywords,
            "visual_keywords_english": self.visual_keywords,
            "visual_description": self.visual_description,
            "visual_style": self.visual_style,
            "mood": self.mood,
            "caption_chunks": self.caption_chunks,
            "highlight_words": self.highlight_words,
            "start_time": round(self.start_time, 3),
            "end_time": round(self.end_time, 3),
            "duration": round(self.duration, 3),
            "timing_source": self.timing_source,
            "asset_id": self.asset_id,
            "audio_path": self.audio_path,
            "render_path": self.render_path,
        }


class ScenePlanner:
    """Converts scripts or LLM content packages into 5-8 editable, persistent scenes."""

    def __init__(self, db: Optional[Database] = None):
        self.db = db

    def split_script_into_sentences(self, script_hindi: str, min_scenes: int = 5, max_scenes: int = 8) -> List[str]:
        raw = [s.strip() for s in re.split(r"(?<=[।?!.])\s+|\n+", (script_hindi or "").strip()) if s.strip()]
        if not raw:
            return []

        # If too many short sentences, merge adjacent pairs cleanly.
        scenes = list(raw)
        while len(scenes) > max_scenes:
            # Merge shortest adjacent pair
            best_i = min(range(len(scenes) - 1), key=lambda i: len(scenes[i]) + len(scenes[i + 1]))
            scenes[best_i] = f"{scenes[best_i]} {scenes[best_i + 1]}"
            scenes.pop(best_i + 1)

        # If fewer than min_scenes, split longest sentences on commas/conjunctions.
        while len(scenes) < min_scenes:
            longest_i = max(range(len(scenes)), key=lambda i: len(scenes[i]))
            parts = [p.strip() for p in re.split(r"[,;—]\s*", scenes[longest_i]) if p.strip()]
            if len(parts) < 2:
                words = scenes[longest_i].split()
                if len(words) < 6:
                    break
                mid = len(words) // 2
                parts = [" ".join(words[:mid]), " ".join(words[mid:])]
            scenes[longest_i : longest_i + 1] = [parts[0], " ".join(parts[1:])]
        return scenes[:max_scenes]

    def build_scenes(
        self,
        script_hindi: str,
        llm_scenes: Optional[List[Dict[str, Any]]] = None,
    ) -> List[SceneSpec]:
        """Build scene plans ignoring any AI-fabricated timing estimates."""
        specs: List[SceneSpec] = []
        if llm_scenes and len(llm_scenes) >= 3:
            for idx, item in enumerate(llm_scenes[:10], start=1):
                narration = str(item.get("narration_hindi") or item.get("narration") or "").strip()
                if not narration:
                    continue
                kws = [str(k).strip() for k in (item.get("visual_keywords_english") or item.get("visual_keywords") or []) if str(k).strip()]
                if not kws:
                    kws = extract_visual_keywords(narration)
                chunks = [str(c).strip() for c in (item.get("caption_chunks") or []) if str(c).strip()]
                if not chunks:
                    chunks = chunk_hindi_captions(narration)
                highlights = [str(h).strip() for h in (item.get("highlight_words") or []) if str(h).strip()]
                if not highlights:
                    highlights = extract_highlight_words(narration)
                specs.append(
                    SceneSpec(
                        scene_id=new_id("scn"),
                        scene_number=idx,
                        narration_hindi=narration,
                        visual_keywords=kws,
                        visual_description=str(item.get("visual_description") or f"Motivational visual for scene {idx}"),
                        visual_style=_VISUAL_STYLE_ROTATION[(idx - 1) % len(_VISUAL_STYLE_ROTATION)],
                        mood=str(item.get("mood") or _MOOD_PALETTE_KEYS[(idx - 1) % len(_MOOD_PALETTE_KEYS)]),
                        caption_chunks=chunks,
                        highlight_words=highlights,
                        # NEVER trust AI-generated timing estimates!
                        start_time=0.0,
                        end_time=0.0,
                        duration=0.0,
                        timing_source="estimated",
                    )
                )
        else:
            sentences = self.split_script_into_sentences(script_hindi)
            for idx, narration in enumerate(sentences, start=1):
                kws = extract_visual_keywords(narration)
                specs.append(
                    SceneSpec(
                        scene_id=new_id("scn"),
                        scene_number=idx,
                        narration_hindi=narration,
                        visual_keywords=kws,
                        visual_description=", ".join(kws),
                        visual_style=_VISUAL_STYLE_ROTATION[(idx - 1) % len(_VISUAL_STYLE_ROTATION)],
                        mood=_MOOD_PALETTE_KEYS[(idx - 1) % len(_MOOD_PALETTE_KEYS)],
                        caption_chunks=chunk_hindi_captions(narration),
                        highlight_words=extract_highlight_words(narration),
                        timing_source="estimated",
                    )
                )
        return specs

    @staticmethod
    def apply_measured_durations(
        scenes: List[SceneSpec],
        durations: List[float],
        timing_source: str = "measured",
    ) -> List[SceneSpec]:
        """Assign authoritative start_time, end_time, and duration from real audio measurements."""
        cursor = 0.0
        for scene, dur in zip(scenes, durations):
            d = max(0.2, float(dur))
            scene.start_time = round(cursor, 3)
            scene.duration = round(d, 3)
            scene.end_time = round(cursor + d, 3)
            scene.timing_source = timing_source
            cursor += d
        return scenes

    def save_scenes(self, script_id: str, scenes: List[SceneSpec], video_id: Optional[str] = None) -> None:
        if self.db is None:
            return
        now_iso = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            if video_id:
                conn.execute("DELETE FROM scenes WHERE video_id = ?", (video_id,))
            else:
                conn.execute("DELETE FROM scenes WHERE script_id = ? AND video_id IS NULL", (script_id,))
            for s in scenes:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO scenes (
                        id, video_id, script_id, scene_number, narration_hindi,
                        visual_keywords_json, visual_description, visual_style, mood,
                        caption_chunks_json, highlight_words_json,
                        start_time, end_time, duration_seconds, timing_source,
                        asset_id, audio_path, render_path, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        s.scene_id,
                        video_id,
                        script_id,
                        s.scene_number,
                        s.narration_hindi,
                        json.dumps(s.visual_keywords, ensure_ascii=False),
                        s.visual_description,
                        s.visual_style,
                        s.mood,
                        json.dumps(s.caption_chunks, ensure_ascii=False),
                        json.dumps(s.highlight_words, ensure_ascii=False),
                        s.start_time,
                        s.end_time,
                        s.duration,
                        s.timing_source,
                        s.asset_id,
                        s.audio_path,
                        s.render_path,
                        now_iso,
                    ),
                )

    @staticmethod
    def write_scene_plan_json(scenes: List[SceneSpec], path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps([s.to_dict() for s in scenes], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    def load_scenes_for_video(self, video_id: str) -> List[SceneSpec]:
        if self.db is None:
            return []
        rows = self.db.fetch_all(
            "SELECT * FROM scenes WHERE video_id = ? ORDER BY scene_number ASC",
            (video_id,),
        )
        out: List[SceneSpec] = []
        for r in rows:
            out.append(
                SceneSpec(
                    scene_id=r["id"],
                    scene_number=int(r["scene_number"]),
                    narration_hindi=r["narration_hindi"],
                    visual_keywords=json.loads(r["visual_keywords_json"] or "[]"),
                    visual_description=r["visual_description"] or "",
                    visual_style=r["visual_style"] or "sunrise_horizon",
                    mood=r["mood"] or "reflective",
                    caption_chunks=json.loads(r["caption_chunks_json"] or "[]"),
                    highlight_words=json.loads(r["highlight_words_json"] or "[]"),
                    start_time=float(r["start_time"] or 0.0),
                    end_time=float(r["end_time"] or 0.0),
                    duration=float(r["duration_seconds"] or 0.0),
                    timing_source=r["timing_source"] or "estimated",
                    asset_id=r["asset_id"],
                    audio_path=r["audio_path"],
                    render_path=r["render_path"],
                )
            )
        return out
