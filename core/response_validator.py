"""Strict Pydantic v2 schemas and JSON response validators for ShortsPilot AI."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError, ValidationInfo, field_validator


def count_devanagari_chars(text: str) -> int:
    return sum(1 for ch in text if "\u0900" <= ch <= "\u097F")


def devanagari_ratio(text: str) -> float:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    return count_devanagari_chars(text) / len(letters)


def word_count(text: str) -> int:
    tokens = [t for t in re.split(r"\s+", (text or "").strip()) if t]
    return len(tokens)


class ScenePayload(BaseModel):
    scene_number: int = Field(ge=1, le=20)
    narration_hindi: str = Field(min_length=4, max_length=600)
    visual_keywords_english: List[str] = Field(min_length=1, max_length=8)
    visual_description: str = Field(min_length=3, max_length=400)
    mood: str = Field(default="reflective", min_length=2, max_length=60)
    caption_chunks: List[str] = Field(min_length=1, max_length=12)
    highlight_words: List[str] = Field(default_factory=list, max_length=6)

    @field_validator("narration_hindi", "visual_description", "mood")
    @classmethod
    def _strip_text(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Field cannot be blank.")
        return clean

    @field_validator("visual_keywords_english", "caption_chunks", "highlight_words")
    @classmethod
    def _clean_list(cls, values: List[str]) -> List[str]:
        return [str(x).strip() for x in values if str(x).strip()]


class YouTubeMetadataPayload(BaseModel):
    title: str = Field(min_length=5, max_length=100)
    description: str = Field(min_length=10, max_length=4900)
    hashtags: List[str] = Field(min_length=1, max_length=15)
    keywords: List[str] = Field(min_length=1, max_length=25)
    thumbnail_text: str = Field(min_length=2, max_length=60)

    @field_validator("hashtags")
    @classmethod
    def _normalize_hashtags(cls, values: List[str]) -> List[str]:
        out: List[str] = []
        seen = set()
        for raw in values:
            tag = str(raw).strip().replace(" ", "")
            if not tag:
                continue
            if not tag.startswith("#"):
                tag = "#" + tag
            key = tag.lower()
            if key not in seen:
                seen.add(key)
                out.append(tag)
        if not out:
            raise ValueError("At least one valid hashtag is required.")
        return out


class ContentPackagePayload(BaseModel):
    """Exact structured output schema required by UPDATED_PROPT.MD Section 4."""

    topic: str = Field(min_length=3, max_length=160)
    category: str = Field(min_length=2, max_length=80)
    target_audience: str = Field(default="Indian students and young adults", min_length=3, max_length=160)
    hook: str = Field(min_length=5, max_length=400)
    script_hindi: str = Field(min_length=40, max_length=2000)
    practical_takeaway: str = Field(min_length=5, max_length=500)
    ending: str = Field(min_length=5, max_length=400)
    scenes: List[ScenePayload] = Field(min_length=3, max_length=12)
    youtube_metadata: YouTubeMetadataPayload

    @field_validator("script_hindi")
    @classmethod
    def _must_match_language(cls, v: str, info: ValidationInfo) -> str:
        clean = v.strip()
        lang = str((info.context or {}).get("language") or "hi").lower()
        if lang == "en":
            latin = sum(1 for ch in clean if ch.isascii() and ch.isalpha())
            letters = sum(1 for ch in clean if ch.isalpha())
            if letters == 0 or (latin / letters) < 0.60:
                raise ValueError("script must be primarily written in English.")
            return clean
        if devanagari_ratio(clean) < 0.35:
            raise ValueError("script_hindi must be primarily written in Devanagari Hindi.")
        return clean

    @field_validator("scenes")
    @classmethod
    def _check_unique_scenes(cls, scenes: List[ScenePayload]) -> List[ScenePayload]:
        seen_nums = set()
        seen_texts = set()
        for scene in scenes:
            if scene.scene_number in seen_nums:
                raise ValueError(f"Duplicate scene_number: {scene.scene_number}")
            seen_nums.add(scene.scene_number)
            norm = re.sub(r"\s+", " ", scene.narration_hindi.lower())
            if norm in seen_texts:
                raise ValueError("Duplicate scene narration detected.")
            seen_texts.add(norm)
        return sorted(scenes, key=lambda s: s.scene_number)


class TopicSuggestionItem(BaseModel):
    title: str = Field(min_length=4, max_length=140)
    category: str = Field(min_length=2, max_length=80)
    central_message: str = Field(min_length=6, max_length=280)
    creative_angle: str = Field(min_length=4, max_length=220)
    suggested_tone: str = Field(default="empathetic_practical", max_length=60)


class TopicSuggestionsPayload(BaseModel):
    topics: List[TopicSuggestionItem] = Field(min_length=1, max_length=10)


class ScriptEvaluationPayload(BaseModel):
    hook_strength: int = Field(ge=1, le=10)
    hindi_naturalness: int = Field(ge=1, le=10)
    originality: int = Field(ge=1, le=10)
    practical_value: int = Field(ge=1, le=10)
    ending_impact: int = Field(ge=1, le=10)
    overall_score: float = Field(ge=1.0, le=10.0)
    issues: List[str] = Field(default_factory=list)
    feedback: str = Field(default="", max_length=1000)


def _strip_json_schema_unsupported(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Keep API JSON schema compact so Gemini serving never hits too-many-states 400 errors.

    Full bounds (`min_length`, `max_length`, array sizes, Devanagari ratio, dedupe) are
    still strictly enforced locally by Pydantic after receiving the response.
    """
    drop_keys = {
        "title", "$defs", "definitions", "minLength", "maxLength",
        "minimum", "maximum", "minItems", "maxItems", "description",
    }
    if not isinstance(schema, dict):
        return schema
    cleaned: Dict[str, Any] = {}
    for k, v in schema.items():
        if k in drop_keys:
            continue
        if k == "properties" and isinstance(v, dict):
            cleaned[k] = {pk: _strip_json_schema_unsupported(pv) for pk, pv in v.items()}
        elif k == "items" and isinstance(v, dict):
            cleaned[k] = _strip_json_schema_unsupported(v)
        elif k == "default":
            continue
        else:
            cleaned[k] = v
    return cleaned


def _inline_refs(schema: Dict[str, Any]) -> Dict[str, Any]:
    defs = schema.get("$defs", {})

    def _resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                ref_name = node["$ref"].split("/")[-1]
                return _resolve(dict(defs.get(ref_name, {})))
            return {k: _resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [_resolve(item) for item in node]
        return node

    return _strip_json_schema_unsupported(_resolve(schema))


def get_content_package_json_schema() -> Dict[str, Any]:
    """Return a compact, self-contained JSON Schema for Gemini Interactions response_format."""
    return _inline_refs(ContentPackagePayload.model_json_schema())


def get_topic_suggestions_json_schema() -> Dict[str, Any]:
    return _inline_refs(TopicSuggestionsPayload.model_json_schema())


def get_evaluation_json_schema() -> Dict[str, Any]:
    return _inline_refs(ScriptEvaluationPayload.model_json_schema())


def get_metadata_json_schema() -> Dict[str, Any]:
    return _inline_refs(YouTubeMetadataPayload.model_json_schema())


def extract_json_object(raw_text: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Safely parse JSON text, stripping accidental markdown fences. Returns (obj, error)."""
    text = (raw_text or "").strip()
    if not text:
        return None, "Empty response text."

    # Strip ```json ... ``` fences if a fallback model adds them
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        obj = json.loads(text)
    except json.JSONDecodeError as first_err:
        # Try extracting outermost {...}
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(text[start : end + 1])
            except json.JSONDecodeError as second_err:
                return None, f"Invalid JSON: {second_err.msg}"
        else:
            return None, f"Invalid JSON (possible truncation): {first_err.msg}"

    if not isinstance(obj, dict):
        return None, "Expected top-level JSON object."
    return obj, ""


def validate_content_package(
    raw_data: Dict[str, Any] | str,
    *,
    language: str = "hi",
) -> Tuple[Optional[ContentPackagePayload], List[str]]:
    """Validate a complete content package response strictly for Hindi or English."""
    if isinstance(raw_data, str):
        parsed, err = extract_json_object(raw_data)
        if parsed is None:
            return None, [err]
        data = parsed
    else:
        data = raw_data

    try:
        payload = ContentPackagePayload.model_validate(data, context={"language": (language or "hi").lower()})
    except ValidationError as exc:
        errors = [
            f"{'.'.join(str(p) for p in e.get('loc', []))}: {e.get('msg', 'invalid')}"
            for e in exc.errors()
        ]
        return None, errors

    wc = word_count(payload.script_hindi)
    warnings_or_errors: List[str] = []
    if wc < 40:
        warnings_or_errors.append(f"script_hindi too short ({wc} words; minimum 40).")
    if wc > 160:
        warnings_or_errors.append(f"script_hindi too long ({wc} words; maximum 160).")
    if warnings_or_errors:
        return None, warnings_or_errors

    return payload, []


def validate_topic_suggestions(raw_data: Dict[str, Any] | str) -> Tuple[Optional[TopicSuggestionsPayload], List[str]]:
    data = extract_json_object(raw_data)[0] if isinstance(raw_data, str) else raw_data
    if not isinstance(data, dict):
        return None, ["Invalid topic suggestions JSON."]
    try:
        return TopicSuggestionsPayload.model_validate(data), []
    except ValidationError as exc:
        return None, [str(e.get("msg", "invalid")) for e in exc.errors()]


def validate_evaluation(raw_data: Dict[str, Any] | str) -> Tuple[Optional[ScriptEvaluationPayload], List[str]]:
    data = extract_json_object(raw_data)[0] if isinstance(raw_data, str) else raw_data
    if not isinstance(data, dict):
        return None, ["Invalid evaluation JSON."]
    try:
        return ScriptEvaluationPayload.model_validate(data), []
    except ValidationError as exc:
        return None, [str(e.get("msg", "invalid")) for e in exc.errors()]


def validate_metadata(raw_data: Dict[str, Any] | str) -> Tuple[Optional[YouTubeMetadataPayload], List[str]]:
    data = extract_json_object(raw_data)[0] if isinstance(raw_data, str) else raw_data
    if not isinstance(data, dict):
        return None, ["Invalid metadata JSON."]
    try:
        return YouTubeMetadataPayload.model_validate(data), []
    except ValidationError as exc:
        return None, [str(e.get("msg", "invalid")) for e in exc.errors()]
