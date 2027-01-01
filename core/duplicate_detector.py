"""Devanagari-safe Unicode normalization, SHA-256 exact dedupe, and similarity checks."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple

from core.security import sha256_text
from database.db import Database


def normalize_hindi_text(text: str) -> str:
    """Normalize Unicode (NFC) and strip punctuation/extra spaces while keeping Devanagari marks intact."""
    nfc = unicodedata.normalize("NFC", text or "")
    # Remove punctuation symbols but keep letters, combining marks (category M!), digits, spaces.
    kept = []
    for ch in nfc:
        cat = unicodedata.category(ch)
        if cat[0] in {"L", "M", "N"} or ch.isspace():
            kept.append(ch)
        else:
            kept.append(" ")
    return re.sub(r"\s+", " ", "".join(kept)).strip().lower()


def compute_script_hash(text: str) -> str:
    return sha256_text(normalize_hindi_text(text))


def _token_set(text: str) -> set[str]:
    norm = normalize_hindi_text(text)
    return {t for t in norm.split() if len(t) >= 2}


def compute_similarity(a: str, b: str) -> float:
    """Lightweight combined similarity: max of word Jaccard and SequenceMatcher ratio."""
    na = normalize_hindi_text(a)
    nb = normalize_hindi_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = _token_set(na), _token_set(nb)
    jaccard = len(ta & tb) / len(ta | tb) if (ta | tb) else 0.0
    seq = SequenceMatcher(None, na, nb).ratio()
    return round(max(jaccard, seq), 4)


@dataclass
class DuplicateCheckResult:
    script_hash: str
    is_exact_duplicate: bool
    is_near_duplicate: bool
    max_similarity: float
    matched_script_id: Optional[str] = None
    matched_topic: str = ""


class DuplicateDetector:
    """Checks candidate scripts against SQLite history."""

    def __init__(self, db: Database, near_duplicate_threshold: float = 0.78):
        self.db = db
        self.threshold = near_duplicate_threshold

    def check(self, script_text: str, exclude_script_id: Optional[str] = None) -> DuplicateCheckResult:
        h = compute_script_hash(script_text)
        exact_sql = "SELECT id, topic_text FROM scripts WHERE script_hash = ?"
        params: List[str] = [h]
        if exclude_script_id:
            exact_sql += " AND id != ?"
            params.append(exclude_script_id)
        exact = self.db.fetch_one(exact_sql + " LIMIT 1", params)
        if exact:
            return DuplicateCheckResult(
                script_hash=h,
                is_exact_duplicate=True,
                is_near_duplicate=True,
                max_similarity=1.0,
                matched_script_id=exact["id"],
                matched_topic=exact["topic_text"],
            )

        rows = self.db.fetch_all(
            "SELECT id, topic_text, body FROM scripts ORDER BY created_at DESC LIMIT 100"
        )
        best_sim = 0.0
        best_row: Optional[Dict[str, str]] = None
        for row in rows:
            if exclude_script_id and row["id"] == exclude_script_id:
                continue
            sim = compute_similarity(script_text, row["body"])
            if sim > best_sim:
                best_sim = sim
                best_row = row

        return DuplicateCheckResult(
            script_hash=h,
            is_exact_duplicate=False,
            is_near_duplicate=best_sim >= self.threshold,
            max_similarity=best_sim,
            matched_script_id=best_row["id"] if best_row and best_sim >= self.threshold else None,
            matched_topic=best_row["topic_text"] if best_row and best_sim >= self.threshold else "",
        )
