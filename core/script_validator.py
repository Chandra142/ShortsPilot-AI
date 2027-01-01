"""Quality and compliance validator for Hindi motivational scripts."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from core.response_validator import devanagari_ratio, word_count

# Heuristic checks to catch misleading promises or fabricated quote patterns.
_MISLEADING_PATTERNS = [
    (re.compile(r"(100%|पक्का|गारंटी).*(अमीर|करोड़पति|नौकरी मिल जाएगी|टॉपर बन)"), "Contains unrealistic guarantee/misleading promise."),
    (re.compile(r"(आइंस्टीन ने कहा था|एपीजे अब्दुल कलाम ने कहा था|गांधी जी ने कहा था)"), "Attributed quote detected — verify authenticity manually."),
    (re.compile(r"एक दिन में जिंदगी बदल"), "Overpromising phrase ('overnight life change')."),
]


@dataclass
class ScriptValidationResult:
    valid: bool
    word_count: int
    devanagari_ratio: float
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


_EN_MISLEADING_PATTERNS = [
    (re.compile(r"\b(100%|guaranteed|definitely)\b.*\b(rich|millionaire|hired|topper)\b", re.IGNORECASE), "Contains unrealistic guarantee/misleading promise."),
    (re.compile(r"\b(einstein said|gandhi said|steve jobs said)\b", re.IGNORECASE), "Attributed quote detected — verify authenticity manually."),
    (re.compile(r"\bchange your life overnight\b", re.IGNORECASE), "Overpromising phrase ('change your life overnight')."),
]


def validate_hindi_script(
    script_text: str,
    *,
    min_words: int = 45,
    target_min: int = 65,
    target_max: int = 100,
    max_words: int = 150,
    language: str = "hi",
) -> ScriptValidationResult:
    lang = (language or "hi").strip().lower()
    text = (script_text or "").strip()
    errors: List[str] = []
    warnings: List[str] = []

    if not text:
        return ScriptValidationResult(False, 0, 0.0, errors=["Script text is empty."])

    wc = word_count(text)
    ratio = devanagari_ratio(text)

    if lang == "en":
        letters = sum(1 for ch in text if ch.isalpha())
        latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
        latin_ratio = (latin / letters) if letters > 0 else 0.0
        if latin_ratio < 0.60:
            errors.append(f"English script must be mostly English Latin text (got {latin_ratio:.0%} English).")
    else:
        if ratio < 0.35:
            errors.append(f"Script must contain mostly Devanagari Hindi text (got {ratio:.0%} Devanagari).")
        elif ratio < 0.65:
            warnings.append(f"Script mixes significant Latin characters ({ratio:.0%} Devanagari). Verify TTS pronunciation.")

    if wc < min_words:
        errors.append(f"Script is too short ({wc} words; minimum {min_words}).")
    elif wc < target_min:
        warnings.append(f"Script is slightly shorter than target ({wc} words vs {target_min}-{target_max}).")

    if wc > max_words:
        errors.append(f"Script is too long ({wc} words; maximum {max_words}).")
    elif wc > target_max:
        warnings.append(f"Script is slightly longer than target ({wc} words vs {target_min}-{target_max}).")

    # Check sentence structure
    sentences = [s.strip() for s in re.split(r"[।.?!]+", text) if s.strip()]
    if len(sentences) < 3:
        warnings.append("Script has fewer than 3 sentences; consider adding hook, body, and ending.")

    patterns = _EN_MISLEADING_PATTERNS if lang == "en" else _MISLEADING_PATTERNS
    for pattern, msg in patterns:
        if pattern.search(text):
            warnings.append(msg)

    return ScriptValidationResult(
        valid=len(errors) == 0,
        word_count=wc,
        devanagari_ratio=round(ratio, 3),
        errors=errors,
        warnings=warnings,
    )


def validate_script(
    script_text: str,
    *,
    language: str = "hi",
    **kwargs,
) -> ScriptValidationResult:
    """Language-aware script validator supporting Hindi ('hi') and English ('en')."""
    return validate_hindi_script(script_text, language=language, **kwargs)
