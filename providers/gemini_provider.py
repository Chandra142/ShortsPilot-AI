"""Official Google Gemini API provider using the current google-genai SDK.

Uses the Interactions API (`client.interactions.create`) with unified top-level
`response_format` for strict JSON Schema output and `store=False` for minimal retention.
Never uses deprecated `google-generativeai` SDKs or obsolete model IDs.
"""

from __future__ import annotations

import time
from typing import Any, Callable, List, Optional

from core.cost_guard import normalize_model_id
from core.model_discovery import classify_gemini_model_object
from core.response_validator import extract_json_object
from core.security import redact_secrets, register_secrets
from providers.base_provider import (
    ErrorCategory,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ModelInfo,
    ProviderError,
    UsageInfo,
)

DEFAULT_FALLBACK_MODEL = "gemini-3.5-flash-lite"


def _extract_usage(interaction: Any) -> UsageInfo:
    usage = getattr(interaction, "usage", None)
    if usage is None:
        return UsageInfo()
    return UsageInfo(
        input_tokens=_as_optional_int(getattr(usage, "total_input_tokens", None)),
        output_tokens=_as_optional_int(getattr(usage, "total_output_tokens", None)),
        thought_tokens=_as_optional_int(getattr(usage, "total_thought_tokens", None)),
        cached_tokens=_as_optional_int(getattr(usage, "total_cached_tokens", None)),
        total_tokens=_as_optional_int(getattr(usage, "total_tokens", None)),
    )


def _as_optional_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def classify_gemini_exception(exc: Exception) -> tuple[ErrorCategory, Optional[int], str]:
    """Classify Google GenAI SDK / HTTP exceptions safely with secret redaction."""
    raw_msg = redact_secrets(str(exc))
    lowered = raw_msg.lower()
    status_code: Optional[int] = None

    for attr in ("code", "status_code", "http_status"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            status_code = val
            break
    if status_code is None:
        resp = getattr(exc, "response", None)
        if resp is not None and isinstance(getattr(resp, "status_code", None), int):
            status_code = resp.status_code

    if status_code == 401 or "api_key_invalid" in lowered or "invalid api key" in lowered or "unauthenticated" in lowered:
        return ErrorCategory.AUTH, status_code or 401, raw_msg
    if status_code == 403 or "permission_denied" in lowered or "forbidden" in lowered:
        if "billing" in lowered or "payment" in lowered or "free tier is not available" in lowered:
            return ErrorCategory.BILLING_RESTRICTED, 403, raw_msg
        return ErrorCategory.FORBIDDEN, status_code or 403, raw_msg
    if status_code == 404 or "not_found" in lowered or "is not found" in lowered or "model not found" in lowered:
        return ErrorCategory.NOT_FOUND, status_code or 404, raw_msg
    if status_code == 429 or "resource_exhausted" in lowered or "rate limit" in lowered or "quota" in lowered:
        if any(k in lowered for k in ("per day", "daily", "quota exceeded", "billing", "free_tier_requests")):
            return ErrorCategory.QUOTA_EXHAUSTED, status_code or 429, raw_msg
        return ErrorCategory.RATE_LIMIT, status_code or 429, raw_msg
    if status_code in {500, 502, 503, 504} or "unavailable" in lowered or "internal error" in lowered or "overloaded" in lowered:
        return ErrorCategory.SERVER_ERROR, status_code, raw_msg
    if "billing" in lowered or "payment required" in lowered or status_code == 402:
        return ErrorCategory.BILLING_RESTRICTED, status_code or 402, raw_msg
    if "safety" in lowered or "prohibited" in lowered or "blocked" in lowered:
        return ErrorCategory.SAFETY_BLOCK, status_code, raw_msg
    if "timeout" in lowered or "timed out" in lowered or isinstance(exc, TimeoutError):
        return ErrorCategory.TIMEOUT, status_code, raw_msg
    if any(k in lowered for k in ("connection", "dns", "network", "name resolution", "unreachable", "connecterror")):
        return ErrorCategory.NETWORK, status_code, raw_msg
    return ErrorCategory.UNKNOWN, status_code, raw_msg


class GeminiProvider(LLMProvider):
    """Google Gemini API provider backed by the official `google-genai` SDK."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        default_model: str = "auto",
        max_output_tokens: int = 4096,
        timeout_seconds: int = 60,
        temperature: float = 0.8,
        client_factory: Optional[Callable[..., Any]] = None,
    ):
        self.api_key = (api_key or "").strip()
        if self.api_key:
            register_secrets([self.api_key])
        self.default_model = default_model or "auto"
        self.max_output_tokens = max(64, int(max_output_tokens))
        self.timeout_seconds = max(5, int(timeout_seconds))
        self.temperature = temperature
        self._client_factory = client_factory

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _build_client(self, timeout_seconds: int) -> Any:
        if not self.api_key and self._client_factory is None:
            raise ProviderError(
                "GEMINI_API_KEY is not configured.",
                category=ErrorCategory.UNCONFIGURED,
                provider=self.name,
                retryable=False,
            )
        if self._client_factory is not None:
            return self._client_factory(api_key=self.api_key, timeout_ms=timeout_seconds * 1000)

        try:
            from google import genai
        except ImportError as exc:
            raise ProviderError(
                "google-genai SDK is not installed. Run: pip install -U google-genai",
                category=ErrorCategory.UNCONFIGURED,
                provider=self.name,
                retryable=False,
            ) from exc

        return genai.Client(
            api_key=self.api_key,
            http_options={
                "timeout": int(timeout_seconds * 1000),
                "retry_options": {"attempts": 1},  # LLMRouter owns bounded retries so calls never multiply!
            },
        )

    @staticmethod
    def _close_client(client: Any) -> None:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass

    def _resolve_model(self, requested: str) -> str:
        candidate = requested if (requested and requested != "auto") else self.default_model
        if not candidate or candidate.lower() == "auto":
            return DEFAULT_FALLBACK_MODEL
        return normalize_model_id(candidate)

    def list_models(self) -> List[ModelInfo]:
        """Discover currently available models via official `client.models.list()`."""
        client = self._build_client(timeout_seconds=min(30, self.timeout_seconds))
        try:
            raw_models = list(client.models.list())
        except ProviderError:
            raise
        except Exception as exc:
            cat, code, msg = classify_gemini_exception(exc)
            raise ProviderError(
                f"Gemini model discovery failed: {msg}",
                category=cat,
                provider=self.name,
                http_status=code,
            ) from exc
        finally:
            self._close_client(client)

        discovered = [classify_gemini_model_object(m) for m in raw_models]
        discovered.sort(key=lambda m: (m.supports_generation, not m.is_deprecated, m.rank_score), reverse=True)
        return discovered

    def generate(self, request: LLMRequest) -> LLMResponse:
        model_id = self._resolve_model(request.model)
        timeout = max(5, int(request.timeout_seconds or self.timeout_seconds))
        max_tokens = max(64, int(request.max_output_tokens or self.max_output_tokens))

        client = self._build_client(timeout_seconds=timeout)
        started = time.perf_counter()
        try:
            kwargs: dict[str, Any] = {
                "model": model_id,
                "input": request.prompt,
                "store": False,
                "generation_config": {"max_output_tokens": max_tokens},
            }
            if request.system_instruction:
                kwargs["system_instruction"] = request.system_instruction
            if request.json_schema is not None:
                kwargs["response_format"] = {
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": request.json_schema,
                }

            interaction = client.interactions.create(**kwargs)
        except ProviderError:
            raise
        except Exception as exc:
            cat, code, msg = classify_gemini_exception(exc)
            raise ProviderError(
                f"Gemini request failed ({cat.value}): {msg}",
                category=cat,
                provider=self.name,
                http_status=code,
            ) from exc
        finally:
            self._close_client(client)

        latency_ms = int((time.perf_counter() - started) * 1000)
        usage = _extract_usage(interaction)
        status = str(getattr(interaction, "status", "completed") or "completed").lower()
        errors = getattr(interaction, "errors", None) or []

        if status in {"failed", "cancelled"}:
            err_text = redact_secrets(str(errors)) if errors else f"Interaction status: {status}"
            cat = ErrorCategory.SAFETY_BLOCK if "safety" in err_text.lower() or "prohibited" in err_text.lower() else ErrorCategory.SERVER_ERROR
            raise ProviderError(
                f"Gemini interaction {status}: {err_text}",
                category=cat,
                provider=self.name,
                usage=usage,
            )

        text = (getattr(interaction, "output_text", None) or "").strip()
        if status == "incomplete":
            raise ProviderError(
                "Gemini response was truncated (status=incomplete). Increase GEMINI_MAX_OUTPUT_TOKENS.",
                category=ErrorCategory.TRUNCATED,
                provider=self.name,
                retryable=False,
                usage=usage,
            )
        if not text:
            raise ProviderError(
                "Gemini returned an empty response.",
                category=ErrorCategory.EMPTY,
                provider=self.name,
                retryable=False,
                usage=usage,
            )

        parsed = None
        if request.json_schema is not None:
            parsed, json_err = extract_json_object(text)
            if parsed is None:
                raise ProviderError(
                    f"Gemini returned invalid JSON: {json_err}",
                    category=ErrorCategory.INVALID_JSON,
                    provider=self.name,
                    retryable=False,
                    usage=usage,
                )

        return LLMResponse(
            provider=self.name,
            model=model_id,
            text=text,
            parsed_json=parsed,
            usage=usage,
            latency_ms=latency_ms,
            raw_status=status,
        )
