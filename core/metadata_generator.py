"""YouTube Shorts metadata builder and file writer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_HASHTAGS = ["#HindiMotivation", "#StudentMotivation", "#SelfDiscipline", "#Shorts"]
DEFAULT_EN_HASHTAGS = ["#Motivation", "#StudentMotivation", "#SelfDiscipline", "#Shorts"]


def build_metadata(
    *,
    topic: str,
    category: str,
    script_hindi: str,
    llm_metadata: Optional[Dict[str, Any]] = None,
    sources: Optional[List[Dict[str, Any]]] = None,
    tts_provider: str = "espeak",
    script_provider: str = "manual",
    language: str = "hi",
) -> Dict[str, Any]:
    lang = "en" if (language or "hi").strip().lower() == "en" else "hi"
    raw = llm_metadata or {}
    clean_title = str(raw.get("title") or "").strip()
    if not clean_title:
        if lang == "en":
            base = topic.strip() if topic.strip() else "Start Small Every Day"
            clean_title = f"{base[:58]} | Daily Motivation #Shorts"
        else:
            base = topic.strip() if any("\u0900" <= c <= "\u097F" for c in topic) else "हर दिन थोड़ा आगे बढ़ो"
            clean_title = f"{base[:58]} | Hindi Motivation #Shorts"
    if len(clean_title) > 100:
        clean_title = clean_title[:97] + "..."

    raw_tags = raw.get("hashtags") or (DEFAULT_EN_HASHTAGS if lang == "en" else DEFAULT_HASHTAGS)
    hashtags: List[str] = []
    seen = set()
    for t in raw_tags:
        tag = str(t).strip().replace(" ", "")
        if not tag:
            continue
        if not tag.startswith("#"):
            tag = "#" + tag
        if tag.lower() not in seen:
            seen.add(tag.lower())
            hashtags.append(tag)
    if "#shorts" not in {h.lower() for h in hashtags}:
        hashtags.append("#Shorts")
    hashtags = hashtags[:10]

    keywords = [str(k).strip() for k in (raw.get("keywords") or []) if str(k).strip()]
    if not keywords:
        keywords = (
            ["daily motivation", "student motivation", category.replace("_", " "), "self improvement", "shorts"]
            if lang == "en"
            else ["hindi motivation", "student motivation", category.replace("_", " "), "self improvement", "shorts"]
        )

    credits: List[str] = []
    for src in (sources or []):
        prov = src.get("source_provider")
        creator = (src.get("creator_name") or "").strip()
        title = (src.get("title") or "").strip()
        lic = (src.get("license_name") or "").strip()
        lic_url = (src.get("license_url") or "").strip()
        url = (src.get("source_url") or "").strip()
        if prov == "wikimedia":
            parts = [f"\"{title}\"" if title else "Media"]
            parts.append(f"by {creator or 'Wikimedia Commons contributor'}")
            lic_part = f"{lic or 'CC/PD'}" + (f" ({lic_url})" if lic_url else "")
            parts.append(f"License: {lic_part}")
            if url:
                parts.append(f"Source: {url}")
            parts.append("Changes: cropped to 9:16, color-graded, animated with pan/zoom, subtitled")
            credits.append(" | ".join(parts))
        elif prov == "pexels" and creator:
            credits.append(f"Visual by {creator} (Pexels) | Changes: cropped to 9:16, subtitled")
        elif prov == "user_upload" and creator:
            credits.append(f"Asset: {creator} ({lic or 'licensed'})")
    credits_block = ("\n\nCredits & Attributions:\n" + "\n".join(f"- {c}" for c in sorted(set(credits)))) if credits else ""

    synthetic_disclosure = (
        tts_provider in {"espeak", "tts"} or script_provider in {"gemini", "groq", "ollama", "template"}
    )
    disclosure_note = (
        "Disclosure: Narration uses synthetic speech and/or AI-assisted original scripting."
        if synthetic_disclosure
        else "Disclosure: Review synthetic-media status before publishing."
    )

    desc_body = str(raw.get("description") or "").strip()
    if not desc_body:
        if lang == "en":
            first_line = script_hindi.strip().split(".")[0].strip()
            desc_body = (
                f"{first_line}.\n\n"
                "Taking one small step every day builds both consistency and confidence. "
                "Share this with a friend who needs a steady reminder today.\n\n"
                + " ".join(hashtags)
            )
        else:
            first_line = script_hindi.strip().split("।")[0].strip()
            desc_body = (
                f"{first_line}।\n\n"
                "एक छोटा कदम रोज़ लेने से आदत और आत्मविश्वास दोनों बनते हैं। "
                "अगर यह संदेश काम आया हो, तो अपने दोस्त के साथ जरूर शेयर करें।\n\n"
                + " ".join(hashtags)
            )
    description = (desc_body + credits_block).strip()
    if len(description) > 4900:
        description = description[:4897] + "..."

    default_thumb = "Start Today" if lang == "en" else "शुरू करो आज"
    thumb_text = str(raw.get("thumbnail_text") or default_thumb).strip()[:50]

    return {
        "title": clean_title,
        "description": description,
        "hashtags": hashtags,
        "keywords": keywords[:20],
        "thumbnail_text": thumb_text,
        "language": lang,
        "category": category,
        "youtube_category_id": "27",  # Education
        "synthetic_content_disclosure_recommended": synthetic_disclosure,
        "disclosure_note": disclosure_note,
        "made_for_kids": False,
        "default_visibility": "private",
    }


def write_metadata_files(metadata: Dict[str, Any], out_dir: Path) -> Dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    title_path = out_dir / "title.txt"
    desc_path = out_dir / "description.txt"
    tags_path = out_dir / "hashtags.txt"
    json_path = out_dir / "metadata.json"

    title_path.write_text(metadata["title"] + "\n", encoding="utf-8")
    desc_path.write_text(metadata["description"] + "\n", encoding="utf-8")
    tags_path.write_text(" ".join(metadata["hashtags"]) + "\n", encoding="utf-8")
    json_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "title": title_path,
        "description": desc_path,
        "hashtags": tags_path,
        "metadata": json_path,
    }
