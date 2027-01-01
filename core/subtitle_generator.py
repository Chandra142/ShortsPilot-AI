"""UTF-8 SRT and styled ASS Devanagari subtitle generator (libass complex-shaping safe).

Never splits Devanagari combining marks / matras / virama conjuncts.
Never fabricates word-level karaoke timestamps; distributes chunk durations
proportionally ONLY within each scene's real measured audio window.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from core.scene_planner import SceneSpec, chunk_hindi_captions


@dataclass
class CaptionEvent:
    start: float
    end: float
    text: str
    highlight_words: List[str]
    scene_number: int


def _fmt_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms_total, 3600000)
    mins, rem = divmod(rem, 60000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _fmt_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hrs, rem = divmod(cs_total, 360000)
    mins, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


def _hex_to_ass_bgr(hex_color: str, alpha: int = 0) -> str:
    """Convert #RRGGBB to ASS &HAABBGGRR format."""
    c = (hex_color or "#FFD166").strip().lstrip("#")
    if len(c) != 6:
        c = "FFD166"
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _wrap_two_lines(text: str, max_chars_per_line: int = 24) -> str:
    """Wrap Devanagari text across at most 2 lines at word boundaries only."""
    words = text.strip().split()
    if len(text) <= max_chars_per_line or len(words) <= 2:
        return text.strip()
    best_split = 1
    best_diff = 10_000
    for i in range(1, len(words)):
        left = " ".join(words[:i])
        right = " ".join(words[i:])
        diff = abs(len(left) - len(right))
        if diff < best_diff:
            best_diff = diff
            best_split = i
    return " ".join(words[:best_split]) + "\\N" + " ".join(words[best_split:])


def _escape_ass_text(text: str) -> str:
    return text.replace("{", "(").replace("}", ")")


def _apply_highlight_tags(text: str, highlight_words: List[str], highlight_ass_color: str) -> str:
    escaped = _escape_ass_text(text)
    if not highlight_words:
        return escaped
    for hw in sorted({w.strip() for w in highlight_words if w.strip()}, key=len, reverse=True):
        # Match whole word bounded by whitespace/punctuation/linebreaks (safe for Devanagari!)
        pattern = re.compile(rf"(?<!\S)({re.escape(hw)})(?=[।,?!.;:—\"'()]*($|\s|\\N))")
        escaped = pattern.sub(rf"{{\\c{highlight_ass_color}&\\b1}}\1{{\\c&H00FFFFFF&\\b1}}", escaped)
    return escaped


def build_caption_events(scenes: List[SceneSpec], max_total_duration: Optional[float] = None) -> List[CaptionEvent]:
    events: List[CaptionEvent] = []
    for scene in scenes:
        start = max(0.0, float(scene.start_time))
        end = max(start + 0.1, float(scene.end_time if scene.end_time > start else start + scene.duration))
        if max_total_duration is not None:
            end = min(end, max_total_duration)
        if end <= start:
            continue
        chunks = scene.caption_chunks or chunk_hindi_captions(scene.narration_hindi)
        if not chunks:
            continue
        weights = [max(1, len(c.replace(" ", ""))) for c in chunks]
        total_w = float(sum(weights))
        cur = start
        span = end - start
        for idx, (chunk, w) in enumerate(zip(chunks, weights)):
            if idx == len(chunks) - 1:
                nxt = end
            else:
                nxt = min(end, cur + span * (w / total_w))
            if nxt > cur:
                events.append(
                    CaptionEvent(
                        start=round(cur, 3),
                        end=round(nxt, 3),
                        text=chunk.strip(),
                        highlight_words=scene.highlight_words,
                        scene_number=scene.scene_number,
                    )
                )
            cur = nxt
    return events


def write_srt(events: List[CaptionEvent], output_path: Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    for idx, ev in enumerate(events, start=1):
        lines.append(str(idx))
        lines.append(f"{_fmt_srt_time(ev.start)} --> {_fmt_srt_time(ev.end)}")
        lines.append(ev.text)
        lines.append("")
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def resolve_devanagari_font_name(preferred_name: str, fonts_dir: Path) -> str:
    noto_files = list(fonts_dir.glob("NotoSansDevanagari*.ttf")) if fonts_dir.exists() else []
    if noto_files:
        return "Noto Sans Devanagari"
    # Windows fallback installed by default
    return preferred_name if preferred_name != "Noto Sans Devanagari" else "Nirmala UI"


def write_ass(
    events: List[CaptionEvent],
    output_path: Path,
    *,
    video_width: int = 720,
    video_height: int = 1280,
    font_name: str = "Noto Sans Devanagari",
    font_size: int = 44,
    highlight_color_hex: str = "#FFD166",
    sources: Optional[List[dict]] = None,
    total_duration: Optional[float] = None,
) -> Path:
    """Write mobile-safe styled ASS subtitles with Shorts UI margins, highlights, and CC BY credits."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    hl_bgr = _hex_to_ass_bgr(highlight_color_hex, alpha=0)

    # Keep clear of YouTube Shorts right-side buttons (~110px) and bottom description UI (~230px).
    margin_l = 48
    margin_r = 96
    margin_v = 240

    header = f"""[Script Info]
Title: ShortsPilot AI Hindi Captions
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes
PlayResX: {video_width}
PlayResY: {video_height}
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},&H00FFFFFF,&H0000FFFF,&H00120E1F,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,{margin_l},{margin_r},{margin_v},1
Style: Credit,{font_name},18,&H20E6ECF5,&H0000FFFF,&H600A0E1C,&H80000000,0,0,0,0,100,100,0,0,1,2,1,7,32,32,26,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    rows: List[str] = [header.strip()]
    for ev in events:
        wrapped = _wrap_two_lines(ev.text, max_chars_per_line=22)
        styled = _apply_highlight_tags(wrapped, ev.highlight_words, hl_bgr)
        # Subtle phrase fade-in/out + gentle pop scale
        anim = r"{\fad(90,90)\fscx96\fscy96\t(0,110,\fscx100\fscy100)}"
        rows.append(
            f"Dialogue: 0,{_fmt_ass_time(ev.start)},{_fmt_ass_time(ev.end)},Default,,0,0,0,,{anim}{styled}"
        )

    # On-video subtle CC BY attribution line during the final 3.5s (top-left, clear of Shorts UI).
    if sources:
        cc_by_items = []
        seen = set()
        for s in sources:
            if s.get("source_provider") == "wikimedia" and s.get("attribution_required"):
                creator = _escape_ass_text(str(s.get("creator_name") or "Wikimedia contributor")[:60])
                lic = _escape_ass_text(str(s.get("license_name") or "CC BY"))
                key = (creator, lic)
                if key not in seen:
                    seen.add(key)
                    cc_by_items.append(f"{creator} ({lic})")
        if cc_by_items:
            end_t = float(total_duration if total_duration else (events[-1].end if events else 4.0))
            start_t = max(0.0, end_t - 3.5)
            credit_line = "Visuals: " + ", ".join(cc_by_items[:3]) + " | Wikimedia Commons (modified)"
            rows.append(
                f"Dialogue: 1,{_fmt_ass_time(start_t)},{_fmt_ass_time(end_t)},Credit,,0,0,0,,{{\\fad(250,250)}}{credit_line}"
            )

    output_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return output_path


def generate_subtitles(
    scenes: List[SceneSpec],
    out_dir: Path,
    *,
    video_width: int = 720,
    video_height: int = 1280,
    fonts_dir: Optional[Path] = None,
    preferred_font_name: str = "Noto Sans Devanagari",
    font_size: int = 44,
    highlight_color_hex: str = "#FFD166",
    max_total_duration: Optional[float] = None,
    sources: Optional[List[dict]] = None,
) -> Tuple[Path, Path, List[CaptionEvent], str]:
    events = build_caption_events(scenes, max_total_duration=max_total_duration)
    font_used = resolve_devanagari_font_name(preferred_font_name, fonts_dir or Path("assets/fonts"))
    srt_path = write_srt(events, Path(out_dir) / "subtitles.srt")
    ass_path = write_ass(
        events,
        Path(out_dir) / "subtitles.ass",
        video_width=video_width,
        video_height=video_height,
        font_name=font_used,
        font_size=font_size,
        highlight_color_hex=highlight_color_hex,
        sources=sources,
        total_duration=max_total_duration,
    )
    return srt_path, ass_path, events, font_used
