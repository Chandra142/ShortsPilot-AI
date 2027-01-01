"""Strict zero-budget cost guard for cloud LLM providers.

Important honesty note:
- A Google AI Pro consumer subscription does NOT prove unlimited Gemini API access.
- A model being returned by `models.list()` does NOT prove usage is free.
- Local application limits cannot guarantee an external cloud billing cap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from config import Settings
from database.db import Database

# Verified paid-only models from official Gemini API docs (do not call when ALLOW_PAID_API=false).
PAID_ONLY_MODEL_PATTERNS = (
    "nano-banana-3",
    "lyria-4",
    "lyria-3.5",
    "lyria-3-clip",
    "genie-4",
    "omni-1.2",
)

# Verified standard paid-tier rates (USD per 1M tokens) ONLY where explicitly confirmed in official docs.
# Models not listed here MUST return (None, "unknown") rather than fabricated prices.
VERIFIED_PAID_RATES_PER_1M: Dict[str, Dict[str, float]] = {
    "gemini-4-hydrogen": {
        "input": 1.50,
        "output": 7.50,
        "cached_input": 0.075,
    },
    "gemini-3.8-flash": {
        # Introductory rate through Dec 31, 2026 per official docs; standard rate begins Jan 1, 2027.
        "input": 0.75,
        "output": 3.75,
        "cached_input": 0.075,
    },
    "gemini-3.8-flash-lite-tts": {
        # Official introductory rates (text input / audio output); standard doubles to $1.00 / $12.00.
        "input": 0.50,
        "output": 6.00,
        "cached_input": 0.50,
    },
    "gemini-3.8-flash-tts": {
        # Official introductory rates (text input / audio output); standard doubles to $1.00 / $18.00.
        "input": 0.50,
        "output": 9.00,
        "cached_input": 0.50,
    },
    "gemini-decision-2": {
        "input": 0.10,
        "output": 0.0,
        "cached_input": 0.10,
    },
}

# Models documented as having a free tier in Google AI Studio / Gemini API (subject to account eligibility & quotas).
KNOWN_FREE_TIER_MODELS = {
    "gemini-4-hydrogen",
    "gemini-helium",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash-lite-tts",
    "gemini-3.8-flash-tts",
    "gemma-4-31b-it",
    "gemma-4-26b-a4b-it",
}


@dataclass
class CostDecision:
    allowed: bool
    reason: str
    cost_basis: str = "unknown"  # free_tier, verified_paid_rate, zero_local, unknown
    estimated_cost_usd: Optional[float] = None


def normalize_model_id(model_id: str) -> str:
    clean = (model_id or "").strip().lower()
    if clean.startswith("models/"):
        clean = clean[len("models/") :]
    return clean


def is_paid_only_model(model_id: str) -> bool:
    norm = normalize_model_id(model_id)
    return any(pattern in norm for pattern in PAID_ONLY_MODEL_PATTERNS)


def estimate_cost_usd(
    provider: str,
    model_id: str,
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    thought_tokens: Optional[int] = None,
    cached_tokens: Optional[int] = None,
    free_tier_confirmed: bool = False,
) -> Tuple[Optional[float], str]:
    """Estimate request cost without fabricating unverified pricing.

    Returns (cost_usd_or_none, cost_basis).
    """
    prov = (provider or "").lower()
    if prov in {"template", "ollama"}:
        return 0.0, "zero_local"

    if prov == "gemini" and free_tier_confirmed:
        return 0.0, "free_tier"

    if input_tokens is None and output_tokens is None:
        return None, "unknown"

    norm = normalize_model_id(model_id)
    rate = VERIFIED_PAID_RATES_PER_1M.get(norm)
    if prov != "gemini" or rate is None:
        return None, "unknown"

    inp = max(0, input_tokens or 0)
    cached = max(0, min(cached_tokens or 0, inp))
    uncached_inp = max(0, inp - cached)
    out = max(0, output_tokens or 0) + max(0, thought_tokens or 0)

    total = (
        (uncached_inp / 1_000_000.0) * rate["input"]
        + (cached / 1_000_000.0) * rate.get("cached_input", rate["input"])
        + (out / 1_000_000.0) * rate["output"]
    )
    return round(total, 6), "verified_paid_rate"


class CostGuard:
    """Enforces zero-budget defaults and explicit authorization before cloud API usage."""

    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db

    def is_gemini_free_tier_confirmed(self) -> bool:
        """Check whether user explicitly confirmed their AI Studio project has NO billing enabled."""
        if self.settings.gemini_free_tier_confirmed:
            return True
        db_val = self.db.get_setting("gemini_free_tier_confirmed", "false")
        return (db_val or "").strip().lower() in {"1", "true", "yes"}

    def set_gemini_free_tier_confirmed(self, confirmed: bool) -> None:
        self.db.set_setting("gemini_free_tier_confirmed", "true" if confirmed else "false")

    def get_spend_totals(self) -> Dict[str, float]:
        """Return actual tracked estimated spend for today and this UTC month."""
        daily_row = self.db.fetch_one(
            """
            SELECT COALESCE(SUM(estimated_cost_usd), 0.0) AS total
            FROM llm_usage_logs
            WHERE date(created_at) = date('now')
              AND estimated_cost_usd IS NOT NULL
            """
        )
        monthly_row = self.db.fetch_one(
            """
            SELECT COALESCE(SUM(estimated_cost_usd), 0.0) AS total
            FROM llm_usage_logs
            WHERE strftime('%Y-%m', created_at) = strftime('%Y-%m', 'now')
              AND estimated_cost_usd IS NOT NULL
            """
        )
        return {
            "daily_usd": float(daily_row["total"] if daily_row else 0.0),
            "monthly_usd": float(monthly_row["total"] if monthly_row else 0.0),
        }

    def check_request(self, provider: str, model_id: str) -> CostDecision:
        """Decide whether a request is allowed under zero-budget / spending rules."""
        prov = (provider or "").lower()
        if prov in {"template", "ollama"}:
            return CostDecision(True, "Local/offline provider incurs $0 API cost.", "zero_local", 0.0)

        norm_model = normalize_model_id(model_id)

        if not self.settings.allow_paid_api:
            # Reject known paid-only models strictly
            if is_paid_only_model(norm_model):
                return CostDecision(
                    False,
                    f"Blocked '{norm_model}': paid-only model while ALLOW_PAID_API=false.",
                    "blocked",
                )

            if prov == "gemini":
                if not self.is_gemini_free_tier_confirmed():
                    return CostDecision(
                        False,
                        (
                            "Blocked Gemini cloud request: billing status cannot be verified automatically. "
                            "Confirm your Google AI Studio project is NOT billing-enabled in AI Providers "
                            "or set GEMINI_FREE_TIER_CONFIRMED=true in .env (keeping ALLOW_PAID_API=false)."
                        ),
                        "blocked",
                    )
                if norm_model not in {"", "auto"} and norm_model not in KNOWN_FREE_TIER_MODELS:
                    # Honest guard: model availability does not prove it's free.
                    return CostDecision(
                        False,
                        (
                            f"Blocked unverified model '{norm_model}' under zero-budget mode. "
                            "Model availability does not prove free-tier eligibility. Choose a verified "
                            "free-tier model or explicitly set ALLOW_PAID_API=true."
                        ),
                        "blocked",
                    )
                return CostDecision(
                    True,
                    "Permitted under user-confirmed non-billing free-tier project.",
                    "free_tier",
                    0.0,
                )

            if prov == "groq":
                groq_confirmed = self.settings.groq_free_tier_confirmed or (
                    (self.db.get_setting("groq_free_tier_confirmed", "false") or "false").lower() in {"1", "true", "yes"}
                )
                if not groq_confirmed:
                    return CostDecision(
                        False,
                        (
                            "Blocked Groq cloud request: confirm free-tier key status in AI Providers "
                            "before calling Groq while ALLOW_PAID_API=false."
                        ),
                        "blocked",
                    )
                return CostDecision(True, "Permitted under user-confirmed Groq free tier.", "free_tier", 0.0)

            if prov == "gemini_tts":
                if not self.is_gemini_free_tier_confirmed():
                    return CostDecision(
                        False,
                        (
                            "Blocked Gemini TTS request: confirm your Google AI Studio project is NOT "
                            "billing-enabled before sending cloud TTS calls while ALLOW_PAID_API=false."
                        ),
                        "blocked",
                    )
                if norm_model not in {"gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts"}:
                    return CostDecision(
                        False,
                        f"Blocked unverified TTS model '{norm_model}' under zero-budget mode.",
                        "blocked",
                    )
                return CostDecision(True, "Permitted under user-confirmed Gemini free tier.", "free_tier", 0.0)

            if prov == "google_cloud_tts":
                return CostDecision(
                    False,
                    (
                        "Blocked Google Cloud Text-to-Speech: Google Cloud TTS requires a billing-enabled "
                        "GCP project even inside the 1M chars/month free tier. Set ALLOW_PAID_API=true "
                        "only if you intentionally enabled billing and set budget alerts."
                    ),
                    "blocked",
                )

            if prov == "azure_tts":
                azure_f0_confirmed = (
                    (self.db.get_setting("azure_f0_free_tier_confirmed", "false") or "false").lower()
                    in {"1", "true", "yes"}
                )
                if not azure_f0_confirmed:
                    return CostDecision(
                        False,
                        (
                            "Blocked Azure Speech TTS: confirm your Speech resource uses the F0 Free tier "
                            "(500k chars/month) in AI Providers before permitting calls while ALLOW_PAID_API=false."
                        ),
                        "blocked",
                    )
                return CostDecision(True, "Permitted under user-confirmed Azure F0 free tier.", "free_tier", 0.0)

        # Paid API explicitly authorized — enforce local soft caps (with disclaimer in UI/docs)
        totals = self.get_spend_totals()
        if self.settings.max_daily_api_cost_usd > 0 and totals["daily_usd"] >= self.settings.max_daily_api_cost_usd:
            return CostDecision(
                False,
                (
                    f"Daily estimated cost cap reached (${totals['daily_usd']:.4f} >= "
                    f"${self.settings.max_daily_api_cost_usd:.4f})."
                ),
                "blocked",
            )
        if self.settings.max_monthly_api_cost_usd > 0 and totals["monthly_usd"] >= self.settings.max_monthly_api_cost_usd:
            return CostDecision(
                False,
                (
                    f"Monthly estimated cost cap reached (${totals['monthly_usd']:.4f} >= "
                    f"${self.settings.max_monthly_api_cost_usd:.4f})."
                ),
                "blocked",
            )
        if self.settings.max_daily_api_cost_usd == 0 and self.settings.max_monthly_api_cost_usd == 0:
            return CostDecision(
                False,
                "Both daily and monthly cost caps are $0; raise caps explicitly to permit paid calls.",
                "blocked",
            )
        return CostDecision(True, "Permitted under configured paid API limits.", "verified_paid_rate")
