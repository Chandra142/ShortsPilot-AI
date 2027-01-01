"""Tests for cloud-first fallback chain (Gemini -> Groq; no Ollama, no silent template fallback)."""

from __future__ import annotations

import json

import pytest

from core.llm_router import CloudProvidersUnavailableError, LLMRouter
from core.response_validator import get_content_package_json_schema
from providers.base_provider import ErrorCategory, LLMProvider, LLMRequest, LLMResponse, ProviderError
from providers.template_provider import TemplateProvider


class _FailProvider(LLMProvider):
    def __init__(self, name: str, err: ProviderError):
        self.name = name
        self.err = err
        self.calls = 0

    def is_configured(self) -> bool:
        return True

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        raise self.err


class _OkProvider(LLMProvider):
    def __init__(self, name: str, payload: dict):
        self.name = name
        self.payload = payload
        self.calls = 0

    def is_configured(self) -> bool:
        return True

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            provider=self.name,
            model="llama-3.3-70b-versatile",
            text=json.dumps(self.payload, ensure_ascii=False),
            parsed_json=self.payload,
        )


def test_gemini_auth_error_skips_retry_and_falls_back_to_groq(tmp_settings, tmp_db, sample_package):
    tmp_settings.gemini_enabled = True
    tmp_settings.groq_enabled = True
    tmp_settings.gemini_free_tier_confirmed = True
    tmp_settings.max_llm_retries = 2
    tmp_db.set_setting("groq_free_tier_confirmed", "true")

    gem = _FailProvider("gemini", ProviderError("bad key", ErrorCategory.AUTH, "gemini", 401))
    groq = _OkProvider("groq", sample_package)
    router = LLMRouter(
        tmp_settings, tmp_db,
        providers={"gemini": gem, "groq": groq, "template": TemplateProvider()},
    )
    res = router.route(
        LLMRequest(
            operation="content_generation",
            prompt="hello",
            json_schema=get_content_package_json_schema(),
            metadata={"topic": "Topic A", "category": "student_motivation"},
        )
    )
    assert gem.calls == 1
    assert groq.calls == 1
    assert res.response.provider == "groq"
    assert res.used_fallback is True
    assert router.usage_tracker.is_in_cooldown("gemini") is not None


def test_cloud_mode_excludes_ollama_and_refuses_silent_template(tmp_settings, tmp_db):
    tmp_settings.operating_mode = "cloud"
    tmp_settings.offline_template_enabled = False
    router = LLMRouter(tmp_settings, tmp_db)
    assert "ollama" not in router.providers
    assert "template" not in router.providers
    with pytest.raises(CloudProvidersUnavailableError):
        router.route(
            LLMRequest(
                operation="content_generation",
                prompt="test",
                json_schema=get_content_package_json_schema(),
                metadata={"topic": "पढ़ाई की शुरुआत", "category": "student_motivation"},
            )
        )
