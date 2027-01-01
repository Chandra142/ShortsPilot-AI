"""Official Gemini model discovery, ranking, and SQLite catalog caching."""

from __future__ import annotations

import json
import re
from typing import Any, List, Optional

from core.cost_guard import KNOWN_FREE_TIER_MODELS, is_paid_only_model, normalize_model_id
from core.security import redact_secrets
from database.db import Database, utc_now_iso
from providers.base_provider import ModelInfo

# Legacy/deprecated models that must NOT be selected automatically (per official Gemini docs).
DEPRECATED_PATTERNS = (
    "gemini-1.0",
    "gemini-1.5",
    "gemini-2.0",
    "gemini-2.5",
    "gemini-4-argon",
    "gemini-3.7-flash",
    "lyria-realtime-exp",
    "gemini-3.5-transcribe",
)

# Non-text generation models excluded from script/JSON routing.
NON_TEXT_GEN_PATTERNS = (
    "embedding",
    "imagen",
    "veo",
    "lyria",
    "aqa",
    "tts",
    "transcribe",
    "nano-banana",
    "image",
    "genie",
    "decision",
    "live",
    "omni",
    "robotics",
    "computer-use",
)

# Preferred model priority order for Hindi structured JSON + token efficiency + free tier.
# Only selected when genuinely returned by the user's API key via client.models.list().
PREFERRED_RANK = {
    "gemini-helium": 100.0,
    "gemini-4-hydrogen": 96.0,
    "gemini-3.5-flash-lite": 92.0,
    "gemini-3.1-flash-lite": 88.0,
    "gemini-3.8-flash": 86.0,
    "gemma-4-31b-it": 72.0,
    "gemma-4-26b-a4b-it": 70.0,
    "gemini-4-neon": 60.0,  # Frontier model; ranked below lighter free-tier defaults
    "gemini-4-carbon": 55.0,
}


def is_deprecated_model(model_id: str) -> bool:
    norm = normalize_model_id(model_id)
    return any(norm.startswith(p) or p in norm for p in DEPRECATED_PATTERNS)


def is_text_generation_candidate(model_id: str, supported_actions: Optional[List[str]] = None) -> bool:
    norm = normalize_model_id(model_id)
    if not norm:
        return False
    if any(p in norm for p in NON_TEXT_GEN_PATTERNS):
        return False
    if not (norm.startswith("gemini-") or norm.startswith("gemma-")):
        return False
    if supported_actions:
        actions_lower = {a.lower() for a in supported_actions}
        if not any(a in actions_lower for a in ("generatecontent", "generate_content", "interactions", "createinteraction")):
            return False
    return True


def score_model_for_shortspilot(model_id: str, is_deprecated: bool, is_paid_only: bool) -> float:
    norm = normalize_model_id(model_id)
    if is_deprecated:
        return -100.0
    if is_paid_only:
        return -50.0
    if norm in PREFERRED_RANK:
        return PREFERRED_RANK[norm]
    # Heuristic for genuinely newer models returned by Google's API in the future
    score = 50.0
    if "flash-lite" in norm:
        score += 28.0
    elif "helium" in norm:
        score += 32.0
    elif "hydrogen" in norm:
        score += 26.0
    elif "flash" in norm:
        score += 22.0
    elif "pro" in norm:
        score += 10.0
    ver_match = re.search(r"gemini-(\d+(?:\.\d+)?)", norm)
    if ver_match:
        try:
            score += min(15.0, float(ver_match.group(1)) * 2.0)
        except ValueError:
            pass
    if "preview" in norm or "exp" in norm:
        score -= 5.0
    return round(score, 2)


def classify_gemini_model_object(raw_model: Any) -> ModelInfo:
    """Convert a google-genai Model object (or mock dict/SimpleNamespace) into ModelInfo."""
    if isinstance(raw_model, dict):
        name = raw_model.get("name", "")
        display = raw_model.get("display_name", raw_model.get("displayName", ""))
        desc = raw_model.get("description", "")
        inp_lim = raw_model.get("input_token_limit", raw_model.get("inputTokenLimit"))
        out_lim = raw_model.get("output_token_limit", raw_model.get("outputTokenLimit"))
        actions = raw_model.get("supported_actions", raw_model.get("supportedGenerationMethods")) or []
    else:
        name = getattr(raw_model, "name", "") or ""
        display = getattr(raw_model, "display_name", "") or name
        desc = getattr(raw_model, "description", "") or ""
        inp_lim = getattr(raw_model, "input_token_limit", None)
        out_lim = getattr(raw_model, "output_token_limit", None)
        actions = getattr(raw_model, "supported_actions", None) or getattr(
            raw_model, "supported_generation_methods", None
        ) or []

    norm_id = normalize_model_id(name)
    deprecated = is_deprecated_model(norm_id)
    paid_only = is_paid_only_model(norm_id)
    text_gen = is_text_generation_candidate(norm_id, list(actions) if actions else None)
    tier_note = (
        "deprecated"
        if deprecated
        else ("paid_only" if paid_only else ("documented_free_tier" if norm_id in KNOWN_FREE_TIER_MODELS else "unverified"))
    )
    rank = score_model_for_shortspilot(norm_id, deprecated, paid_only) if text_gen else -999.0

    return ModelInfo(
        model_id=norm_id,
        provider="gemini",
        display_name=str(display or norm_id),
        description=redact_secrets(str(desc))[:300],
        supports_generation=text_gen,
        supports_json=text_gen,
        is_deprecated=deprecated,
        is_paid_only=paid_only,
        tier_note=tier_note,
        input_token_limit=int(inp_lim) if inp_lim is not None else None,
        output_token_limit=int(out_lim) if out_lim is not None else None,
        rank_score=rank,
        raw_info={"supported_actions": list(actions) if actions else []},
    )


class ModelDiscoveryService:
    """Discovers and persists available models in SQLite `model_catalog`."""

    def __init__(self, db: Database):
        self.db = db

    def save_catalog(self, provider: str, models: List[ModelInfo]) -> None:
        now_iso = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM model_catalog WHERE provider = ?", (provider,))
            for m in models:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO model_catalog (
                        model_id, provider, display_name, description,
                        supports_generation, supports_json, is_deprecated, is_paid_only,
                        tier_note, input_token_limit, output_token_limit, rank_score,
                        raw_json, discovered_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        m.model_id,
                        provider,
                        m.display_name,
                        m.description,
                        1 if m.supports_generation else 0,
                        1 if m.supports_json else 0,
                        1 if m.is_deprecated else 0,
                        1 if m.is_paid_only else 0,
                        m.tier_note,
                        m.input_token_limit,
                        m.output_token_limit,
                        m.rank_score,
                        json.dumps(m.raw_info, ensure_ascii=False),
                        now_iso,
                    ),
                )

    def load_catalog(self, provider: str = "gemini", only_usable: bool = False) -> List[ModelInfo]:
        sql = "SELECT * FROM model_catalog WHERE provider = ?"
        params: List[Any] = [provider]
        if only_usable:
            sql += " AND supports_generation = 1 AND is_deprecated = 0 AND is_paid_only = 0"
        sql += " ORDER BY rank_score DESC, model_id ASC"
        rows = self.db.fetch_all(sql, params)
        out: List[ModelInfo] = []
        for r in rows:
            out.append(
                ModelInfo(
                    model_id=r["model_id"],
                    provider=r["provider"],
                    display_name=r["display_name"],
                    description=r["description"],
                    supports_generation=bool(r["supports_generation"]),
                    supports_json=bool(r["supports_json"]),
                    is_deprecated=bool(r["is_deprecated"]),
                    is_paid_only=bool(r["is_paid_only"]),
                    tier_note=r["tier_note"],
                    input_token_limit=r["input_token_limit"],
                    output_token_limit=r["output_token_limit"],
                    rank_score=float(r["rank_score"]),
                )
            )
        return out

    def select_best_model(
        self,
        provider: str,
        requested_model: str,
        allow_paid: bool = False,
    ) -> Optional[str]:
        """Pick the best usable model for a provider when configured model is 'auto'."""
        req = (requested_model or "auto").strip()
        if req.lower() != "auto":
            return normalize_model_id(req) if provider == "gemini" else req

        candidates = self.load_catalog(provider, only_usable=True)
        if not allow_paid and provider == "gemini":
            free_candidates = [m for m in candidates if m.tier_note == "documented_free_tier"]
            if free_candidates:
                return free_candidates[0].model_id
        if candidates:
            return candidates[0].model_id
        if provider == "gemini":
            # Safe current documented free-tier default when catalog hasn't been fetched yet.
            return "gemini-helium"
        if provider == "groq":
            return "llama-3.3-70b-versatile"
        return None
