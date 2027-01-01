"""Optional Groq API backup provider using lightweight HTTP requests (OpenAI-compatible endpoint)."""

from __future__ import annotations

import time
from typing import Any, List, Optional

import requests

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

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"


class GroqProvider(LLMProvider):
    """Optional secondary LLM provider using Groq's REST API."""

    name = "groq"

    def __init__(
        self,
        api_key: str,
        default_model: str = "auto",
        timeout_seconds: int = 60,
        session: Optional[requests.Session] = None,
    ):
        self.api_key = (api_key or "").strip()
        if self.api_key:
            register_secrets([self.api_key])
        self.default_model = default_model or "auto"
        self.timeout_seconds = max(5, int(timeout_seconds))
        self._session = session

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def list_models(self) -> List[ModelInfo]:
        if not self.is_configured():
            return []
        client = self._session or requests
        try:
            resp = client.get(GROQ_MODELS_URL, headers=self._headers(), timeout=min(20, self.timeout_seconds))
            if resp.status_code != 200:
                raise ProviderError(
                    f"Groq models request failed with HTTP {resp.status_code}.",
                    category=ErrorCategory.AUTH if resp.status_code == 401 else ErrorCategory.UNKNOWN,
                    provider=self.name,
                    http_status=resp.status_code,
                    retryable=False,
                )
            data = resp.json()
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                f"Groq model listing failed: {redact_secrets(str(exc))}",
                category=ErrorCategory.NETWORK,
                provider=self.name,
            ) from exc

        models: List[ModelInfo] = []
        for item in data.get("data", []):
            mid = str(item.get("id", "")).strip()
            if not mid or "whisper" in mid.lower() or "guard" in mid.lower():
                continue
            models.append(
                ModelInfo(
                    model_id=mid,
                    provider=self.name,
                    display_name=mid,
                    tier_note="unverified",
                    rank_score=80.0 if "70b" in mid else (70.0 if "llama" in mid else 50.0),
                )
            )
        models.sort(key=lambda m: m.rank_score, reverse=True)
        return models

    def generate(self, request: LLMRequest) -> LLMResponse:
        if not self.is_configured():
            raise ProviderError(
                "GROQ_API_KEY is not configured.",
                category=ErrorCategory.UNCONFIGURED,
                provider=self.name,
                retryable=False,
            )

        model_id = request.model if (request.model and request.model != "auto") else self.default_model
        if not model_id or model_id == "auto":
            model_id = DEFAULT_GROQ_MODEL

        messages = []
        if request.system_instruction:
            messages.append({"role": "system", "content": request.system_instruction})
        messages.append({"role": "user", "content": request.prompt})

        body: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "temperature": request.temperature,
            "max_tokens": min(4096, max(64, int(request.max_output_tokens))),
        }
        if request.json_schema is not None:
            body["response_format"] = {"type": "json_object"}

        client = self._session or requests
        started = time.perf_counter()
        try:
            resp = client.post(
                GROQ_CHAT_URL,
                headers=self._headers(),
                json=body,
                timeout=max(5, int(request.timeout_seconds or self.timeout_seconds)),
            )
        except requests.Timeout as exc:
            raise ProviderError("Groq request timed out.", ErrorCategory.TIMEOUT, self.name) from exc
        except requests.RequestException as exc:
            raise ProviderError(
                f"Groq network error: {redact_secrets(str(exc))}",
                ErrorCategory.NETWORK,
                self.name,
            ) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)

        if resp.status_code != 200:
            err_msg = redact_secrets(resp.text[:300])
            if resp.status_code == 401:
                cat = ErrorCategory.AUTH
            elif resp.status_code == 403:
                cat = ErrorCategory.FORBIDDEN
            elif resp.status_code == 404:
                cat = ErrorCategory.NOT_FOUND
            elif resp.status_code == 429:
                cat = ErrorCategory.QUOTA_EXHAUSTED if "day" in err_msg.lower() else ErrorCategory.RATE_LIMIT
            elif resp.status_code in {500, 502, 503, 504}:
                cat = ErrorCategory.SERVER_ERROR
            else:
                cat = ErrorCategory.UNKNOWN
            raise ProviderError(
                f"Groq HTTP {resp.status_code}: {err_msg}",
                category=cat,
                provider=self.name,
                http_status=resp.status_code,
            )

        try:
            payload = resp.json()
        except Exception as exc:
            raise ProviderError("Groq returned non-JSON HTTP body.", ErrorCategory.INVALID_JSON, self.name, retryable=False) from exc

        choices = payload.get("choices") or []
        if not choices:
            raise ProviderError("Groq returned empty choices.", ErrorCategory.EMPTY, self.name, retryable=False)

        choice = choices[0]
        finish_reason = str(choice.get("finish_reason", "")).lower()
        raw_usage = payload.get("usage") or {}
        usage = UsageInfo(
            input_tokens=raw_usage.get("prompt_tokens"),
            output_tokens=raw_usage.get("completion_tokens"),
            total_tokens=raw_usage.get("total_tokens"),
        )
        text = ((choice.get("message") or {}).get("content") or "").strip()
        if finish_reason == "length":
            raise ProviderError("Groq response truncated (length limit).", ErrorCategory.TRUNCATED, self.name, retryable=False, usage=usage)
        if not text:
            raise ProviderError("Groq returned empty content.", ErrorCategory.EMPTY, self.name, retryable=False, usage=usage)

        parsed = None
        if request.json_schema is not None:
            parsed, err = extract_json_object(text)
            if parsed is None:
                raise ProviderError(f"Groq invalid JSON: {err}", ErrorCategory.INVALID_JSON, self.name, retryable=False, usage=usage)

        return LLMResponse(
            provider=self.name,
            model=str(payload.get("model") or model_id),
            text=text,
            parsed_json=parsed,
            usage=usage,
            latency_ms=latency_ms,
        )
