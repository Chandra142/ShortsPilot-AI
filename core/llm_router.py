"""Multi-provider cloud-first LLM router (Gemini primary, Groq optional backup).

Cloud-first rules:
- Ollama is removed from the active default execution pipeline (never auto-instantiated/loaded).
- Offline template engine is disabled in `OPERATING_MODE=cloud` / autonomous mode unless
  explicitly enabled AND explicitly requested.
- When all configured cloud providers fail or are blocked by CostGuard/limits, raises
  `CloudProvidersUnavailableError` so the pipeline PAUSES the job rather than silently
  substituting low-quality offline scripts.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from config import Settings
from core.cost_guard import CostGuard
from core.model_discovery import ModelDiscoveryService
from core.response_validator import (
    validate_content_package,
    validate_evaluation,
    validate_metadata,
    validate_topic_suggestions,
)
from core.security import redact_secrets
from core.usage_tracker import UsageTracker
from database.db import Database
from providers.base_provider import (
    COOLDOWN_CATEGORIES,
    ErrorCategory,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ModelInfo,
    ProviderError,
)
from providers.gemini_provider import GeminiProvider
from providers.groq_provider import GroqProvider
from providers.template_provider import TemplateProvider

logger = logging.getLogger(__name__)


class CloudProvidersUnavailableError(ProviderError):
    """Raised when no configured cloud LLM provider can satisfy a request."""

    def __init__(self, message: str, attempts: Optional[List[Dict[str, Any]]] = None):
        super().__init__(message, category=ErrorCategory.QUOTA_EXHAUSTED, provider="router", retryable=False)
        self.attempts = attempts or []


@dataclass
class RouteResult:
    response: LLMResponse
    attempts: List[Dict[str, Any]] = field(default_factory=list)
    used_fallback: bool = False
    fallback_reason: str = ""


class LLMRouter:
    """Routes requests across Gemini -> Groq (cloud-only by default) with strict budgets."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        providers: Optional[Dict[str, LLMProvider]] = None,
        sleep_fn: Any = time.sleep,
    ):
        self.settings = settings
        self.db = db
        self.cost_guard = CostGuard(settings, db)
        self.usage_tracker = UsageTracker(db, cache_ttl_hours=settings.llm_cache_ttl_hours)
        self.model_discovery = ModelDiscoveryService(db)
        self._sleep = sleep_fn

        if providers is not None:
            self.providers = providers
        else:
            # Ollama is intentionally excluded from the active cloud-first pipeline!
            self.providers = {
                "gemini": GeminiProvider(
                    api_key=settings.gemini_api_key,
                    default_model=settings.gemini_model,
                    max_output_tokens=settings.gemini_max_output_tokens,
                    timeout_seconds=settings.gemini_timeout_seconds,
                    temperature=settings.gemini_temperature,
                ),
                "groq": GroqProvider(
                    api_key=settings.groq_api_key,
                    default_model=settings.groq_model,
                    timeout_seconds=settings.groq_timeout_seconds,
                ),
            }
            if settings.offline_template_enabled:
                self.providers["template"] = TemplateProvider()

    def _is_template_allowed(self, preferred_provider: Optional[str] = None, allow_template_override: Optional[bool] = None) -> bool:
        if allow_template_override is not None:
            return bool(allow_template_override)
        # Never allow silent template substitution in cloud operating mode unless explicitly opted in.
        if preferred_provider and preferred_provider.lower() == "template":
            return self.settings.offline_template_enabled or self.settings.operating_mode != "cloud"
        return self.settings.offline_template_enabled and self.settings.operating_mode != "cloud"

    def _is_provider_enabled(self, name: str, *, allow_template_override: Optional[bool] = None) -> bool:
        n = name.lower()
        if n == "ollama":
            return False  # Removed from active cloud-first pipeline
        if n == "template" and allow_template_override is True:
            return True
        db_override = self.db.get_setting(f"provider_enabled_{n}")
        if db_override is not None:
            return db_override.strip().lower() in {"1", "true", "yes"}
        if n == "gemini":
            return self.settings.gemini_enabled
        if n == "groq":
            return self.settings.groq_enabled
        if n == "template":
            return self.settings.offline_template_enabled
        return False

    def get_provider_chain(
        self,
        preferred_provider: Optional[str] = None,
        *,
        allow_template: Optional[bool] = None,
    ) -> List[str]:
        template_ok = self._is_template_allowed(preferred_provider, allow_template)
        if preferred_provider and preferred_provider.lower() in {"template", "manual"}:
            if not template_ok or "template" not in self.providers:
                return []
            return ["template"]

        primary = (
            preferred_provider
            or self.db.get_setting("llm_primary_provider")
            or self.settings.llm_primary_provider
            or "gemini"
        ).strip().lower()

        raw_fallbacks = self.db.get_setting("llm_fallback_providers")
        if raw_fallbacks is not None:
            fallbacks = [x.strip().lower() for x in raw_fallbacks.split(",") if x.strip()]
        else:
            fallbacks = list(self.settings.llm_fallback_providers)

        chain: List[str] = [primary]
        if self.settings.llm_auto_fallback:
            for fb in fallbacks:
                if fb == "ollama":
                    continue
                if fb == "template" and not template_ok:
                    continue
                if fb not in chain:
                    chain.append(fb)
        if template_ok and "template" in self.providers and "template" not in chain and self.settings.llm_auto_fallback:
            chain.append("template")
        return [p for p in chain if p in self.providers]

    def _validate_structured_response(self, request: LLMRequest, response: LLMResponse) -> Tuple[bool, List[str]]:
        if request.json_schema is None or request.operation == "test_connection":
            return True, []
        data = response.parsed_json if response.parsed_json is not None else response.text
        if request.operation == "content_generation":
            req_lang = str((request.metadata or {}).get("language") or "hi").lower()
            parsed, errs = validate_content_package(data, language=req_lang)
            if parsed is not None:
                response.parsed_json = parsed.model_dump()
                return True, []
            return False, errs
        if request.operation == "topic_generation":
            parsed, errs = validate_topic_suggestions(data)
            if parsed is not None:
                response.parsed_json = parsed.model_dump()
                return True, []
            return False, errs
        if request.operation == "evaluation":
            parsed, errs = validate_evaluation(data)
            if parsed is not None:
                response.parsed_json = parsed.model_dump()
                return True, []
            return False, errs
        if request.operation == "metadata":
            parsed, errs = validate_metadata(data)
            if parsed is not None:
                response.parsed_json = parsed.model_dump()
                return True, []
            return False, errs
        return True, []

    def _selected_model_for(self, provider_name: str, request_model: str) -> str:
        if request_model and request_model != "auto":
            return request_model
        db_model = self.db.get_setting(f"{provider_name}_model")
        if db_model:
            return db_model
        if provider_name == "gemini":
            selected = self.model_discovery.select_best_model(
                "gemini",
                self.settings.gemini_model,
                allow_paid=self.settings.allow_paid_api,
            )
            return selected or "gemini-3.5-flash-lite"
        if provider_name == "groq":
            selected = self.model_discovery.select_best_model("groq", self.settings.groq_model)
            return selected or "llama-3.3-70b-versatile"
        return "offline-template-v1"

    def route(
        self,
        request: LLMRequest,
        *,
        job_id: Optional[str] = None,
        video_id: Optional[str] = None,
        preferred_provider: Optional[str] = None,
        use_cache: Optional[bool] = None,
        allow_template: Optional[bool] = None,
    ) -> RouteResult:
        chain = self.get_provider_chain(preferred_provider, allow_template=allow_template)
        attempts: List[Dict[str, Any]] = []
        if not chain:
            raise CloudProvidersUnavailableError(
                "No permitted LLM provider available (offline template fallback is disabled in cloud mode).",
                attempts=attempts,
            )

        cache_enabled = self.settings.llm_cache_enabled if use_cache is None else use_cache
        budget_key = video_id or job_id
        fallback_reasons: List[str] = []

        max_daily = int(self.db.get_setting("max_llm_requests_per_day") or self.settings.max_llm_requests_per_day)
        max_per_video = int(
            self.db.get_setting("max_llm_requests_per_video") or self.settings.max_llm_requests_per_video
        )
        max_retries = max(0, min(5, int(self.settings.max_llm_retries)))

        for chain_idx, prov_name in enumerate(chain):
            provider = self.providers[prov_name]
            is_local = prov_name == "template"

            if not self._is_provider_enabled(prov_name, allow_template_override=allow_template):
                reason = f"{prov_name}: disabled"
                fallback_reasons.append(reason)
                attempts.append({"provider": prov_name, "status": "skipped", "reason": reason})
                continue

            if not provider.is_configured():
                reason = f"{prov_name}: unconfigured (missing API key)"
                fallback_reasons.append(reason)
                attempts.append({"provider": prov_name, "status": "skipped", "reason": reason})
                continue

            if not is_local:
                cooldown_until = self.usage_tracker.is_in_cooldown(prov_name)
                if cooldown_until:
                    reason = f"{prov_name}: in cooldown until {cooldown_until}"
                    fallback_reasons.append(reason)
                    attempts.append({"provider": prov_name, "status": "cooldown", "reason": reason})
                    continue

            resolved_model = self._selected_model_for(prov_name, request.model)

            cache_key = ""
            if cache_enabled and request.operation != "test_connection" and not is_local:
                cache_key = self.usage_tracker.build_cache_key(
                    prov_name, resolved_model, request.operation, request.prompt, request.system_instruction
                )
                cached = self.usage_tracker.get_cached_response(cache_key)
                if cached:
                    cached_resp = LLMResponse(
                        provider=prov_name,
                        model=cached["model"],
                        text="",
                        parsed_json=cached["data"],
                        is_cached=True,
                        notes="Returned from local SQLite response cache (0 API calls).",
                    )
                    self.usage_tracker.record_attempt(
                        provider=prov_name,
                        model=cached["model"],
                        operation=request.operation,
                        status="cached",
                        job_id=job_id,
                        video_id=video_id,
                        is_cached_hit=True,
                        free_tier_confirmed=self.cost_guard.is_gemini_free_tier_confirmed(),
                    )
                    attempts.append({"provider": prov_name, "model": cached["model"], "status": "cached"})
                    return RouteResult(
                        response=cached_resp,
                        attempts=attempts,
                        used_fallback=chain_idx > 0,
                        fallback_reason="; ".join(fallback_reasons),
                    )

            cost_decision = self.cost_guard.check_request(prov_name, resolved_model)
            if not cost_decision.allowed:
                self.usage_tracker.record_attempt(
                    provider=prov_name,
                    model=resolved_model,
                    operation=request.operation,
                    status="blocked",
                    error_category=ErrorCategory.BUDGET_EXCEEDED.value,
                    error_message=cost_decision.reason,
                    job_id=job_id,
                    video_id=video_id,
                )
                fallback_reasons.append(f"{prov_name}: {cost_decision.reason}")
                attempts.append({"provider": prov_name, "status": "blocked", "reason": cost_decision.reason})
                continue

            free_tier_ok = (prov_name == "gemini" and self.cost_guard.is_gemini_free_tier_confirmed())
            total_attempts = 1 + (0 if is_local else max_retries)
            for attempt_num in range(1, total_attempts + 1):
                if not is_local:
                    used_today = self.usage_tracker.count_requests_today()
                    if used_today >= max_daily:
                        reason = f"Daily LLM request limit reached ({used_today}/{max_daily})."
                        self.usage_tracker.record_attempt(
                            provider=prov_name,
                            model=resolved_model,
                            operation=request.operation,
                            status="blocked",
                            attempt_number=attempt_num,
                            error_category=ErrorCategory.QUOTA_EXHAUSTED.value,
                            error_message=reason,
                            job_id=job_id,
                            video_id=video_id,
                        )
                        fallback_reasons.append(reason)
                        attempts.append({"provider": prov_name, "status": "limit_reached", "reason": reason})
                        break
                    if budget_key:
                        used_video = self.usage_tracker.count_requests_for_video(budget_key)
                        if used_video >= max_per_video:
                            reason = f"Per-video LLM request limit reached ({used_video}/{max_per_video})."
                            self.usage_tracker.record_attempt(
                                provider=prov_name,
                                model=resolved_model,
                                operation=request.operation,
                                status="blocked",
                                attempt_number=attempt_num,
                                error_category=ErrorCategory.QUOTA_EXHAUSTED.value,
                                error_message=reason,
                                job_id=job_id,
                                video_id=video_id,
                            )
                            fallback_reasons.append(reason)
                            attempts.append({"provider": prov_name, "status": "limit_reached", "reason": reason})
                            break

                req_for_provider = LLMRequest(
                    operation=request.operation,
                    prompt=request.prompt,
                    system_instruction=request.system_instruction,
                    json_schema=request.json_schema,
                    temperature=request.temperature,
                    max_output_tokens=request.max_output_tokens,
                    timeout_seconds=request.timeout_seconds,
                    model=resolved_model,
                    metadata=request.metadata,
                )

                try:
                    resp = provider.generate(req_for_provider)
                    ok, val_errors = self._validate_structured_response(req_for_provider, resp)
                    if not ok:
                        raise ProviderError(
                            "Schema validation failed: " + "; ".join(val_errors[:4]),
                            category=ErrorCategory.INVALID_JSON,
                            provider=prov_name,
                            retryable=False,
                            usage=resp.usage,
                        )

                    self.usage_tracker.record_attempt(
                        provider=prov_name,
                        model=resp.model,
                        operation=request.operation,
                        status="success",
                        attempt_number=attempt_num,
                        usage=resp.usage,
                        latency_ms=resp.latency_ms,
                        job_id=job_id,
                        video_id=video_id,
                        free_tier_confirmed=free_tier_ok,
                    )
                    if not is_local:
                        self.usage_tracker.mark_provider_success(prov_name, resp.latency_ms)
                    if cache_enabled and cache_key and resp.parsed_json is not None and not is_local:
                        self.usage_tracker.set_cached_response(
                            cache_key, prov_name, resp.model, request.operation, resp.parsed_json
                        )

                    attempts.append(
                        {"provider": prov_name, "model": resp.model, "status": "success", "attempt": attempt_num}
                    )
                    return RouteResult(
                        response=resp,
                        attempts=attempts,
                        used_fallback=chain_idx > 0,
                        fallback_reason="; ".join(fallback_reasons),
                    )
                except ProviderError as err:
                    safe_err = redact_secrets(err.message)
                    self.usage_tracker.record_attempt(
                        provider=prov_name,
                        model=resolved_model,
                        operation=request.operation,
                        status="failed",
                        attempt_number=attempt_num,
                        usage=err.usage,
                        http_status=err.http_status,
                        error_category=err.category.value,
                        error_message=safe_err,
                        job_id=job_id,
                        video_id=video_id,
                        free_tier_confirmed=free_tier_ok,
                    )
                    attempts.append(
                        {
                            "provider": prov_name,
                            "model": resolved_model,
                            "status": "failed",
                            "attempt": attempt_num,
                            "category": err.category.value,
                            "error": safe_err,
                        }
                    )

                    cooldown_s = (
                        self.settings.llm_cooldown_seconds
                        if err.category in COOLDOWN_CATEGORIES
                        else 0
                    )
                    if not is_local:
                        self.usage_tracker.mark_provider_failure(
                            prov_name, err.category.value, safe_err, cooldown_seconds=cooldown_s
                        )

                    if err.retryable and attempt_num < total_attempts:
                        backoff = min(8.0, 1.5 * (2 ** (attempt_num - 1)))
                        logger.warning(
                            "Retrying %s (%d/%d) after %s in %.1fs",
                            prov_name,
                            attempt_num,
                            total_attempts,
                            err.category.value,
                            backoff,
                        )
                        self._sleep(backoff)
                        continue

                    fallback_reasons.append(f"{prov_name} ({err.category.value}): {safe_err[:120]}")
                    break

        raise CloudProvidersUnavailableError(
            "All configured cloud LLM providers failed or are unavailable (job paused; offline template disabled): "
            + " | ".join(fallback_reasons),
            attempts=attempts,
        )

    def discover_models(self, provider_name: str = "gemini") -> List[ModelInfo]:
        provider = self.providers.get(provider_name)
        if provider is None:
            raise ValueError(f"Unknown provider: {provider_name}")
        models = provider.list_models()
        self.model_discovery.save_catalog(provider_name, models)
        return models
