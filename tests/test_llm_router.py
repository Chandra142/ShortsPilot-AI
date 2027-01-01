"""Tests for LLMRouter caching, retry backoff, and daily/per-video request limits."""

from __future__ import annotations

import json

from core.llm_router import CloudProvidersUnavailableError, LLMRouter
from core.response_validator import get_content_package_json_schema
from providers.base_provider import (
    ErrorCategory,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ProviderError,
    UsageInfo,
)
from providers.template_provider import TemplateProvider
import pytest


class _StubProvider(LLMProvider):
    def __init__(self, name: str, script_actions: list):
        self.name = name
        self.actions = list(script_actions)
        self.calls = 0

    def is_configured(self) -> bool:
        return True

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        action = self.actions.pop(0)
        if isinstance(action, Exception):
            raise action
        return action


def test_router_retries_transient_error_then_caches(tmp_settings, tmp_db, sample_package):
    tmp_settings.gemini_enabled = True
    tmp_settings.gemini_free_tier_confirmed = True
    tmp_settings.max_llm_retries = 2

    good = LLMResponse(
        provider="gemini",
        model="gemini-helium",
        text=json.dumps(sample_package, ensure_ascii=False),
        parsed_json=sample_package,
        usage=UsageInfo(input_tokens=100, output_tokens=200, total_tokens=300),
        latency_ms=400,
    )
    stub = _StubProvider("gemini", [ProviderError("429", ErrorCategory.RATE_LIMIT, "gemini", 429), good])
    sleeps = []
    router = LLMRouter(
        tmp_settings,
        tmp_db,
        providers={"gemini": stub, "template": TemplateProvider()},
        sleep_fn=sleeps.append,
    )

    req = LLMRequest(
        operation="content_generation",
        prompt="same prompt",
        json_schema=get_content_package_json_schema(),
        metadata={"topic": "d", "category": "student_motivation"},
    )
    r1 = router.route(req, video_id="vid_1")
    assert r1.response.provider == "gemini"
    assert stub.calls == 2
    assert len(sleeps) == 1

    # Second call with identical prompt must hit SQLite cache (0 extra provider calls!)
    r2 = router.route(req, video_id="vid_2")
    assert r2.response.is_cached is True
    assert stub.calls == 2


def test_router_enforces_daily_limit_and_pauses_without_template(tmp_settings, tmp_db):
    tmp_settings.gemini_enabled = True
    tmp_settings.gemini_free_tier_confirmed = True
    tmp_settings.max_llm_requests_per_day = 1
    tmp_settings.max_llm_retries = 0
    tmp_settings.operating_mode = "cloud"
    tmp_settings.offline_template_enabled = False

    stub = _StubProvider("gemini", [ProviderError("500", ErrorCategory.SERVER_ERROR, "gemini", 500)])
    router = LLMRouter(
        tmp_settings, tmp_db,
        providers={"gemini": stub, "template": TemplateProvider()},
    )
    # First request consumes daily cap (1/1) and MUST raise CloudProvidersUnavailableError (no silent template!)
    with pytest.raises(CloudProvidersUnavailableError):
        router.route(
            LLMRequest(
                operation="content_generation", prompt="p1",
                json_schema=get_content_package_json_schema(),
                metadata={"topic": "Topic One", "category": "student_motivation"},
            )
        )
    assert stub.calls == 1

    # Second request must NOT call stub again because daily limit is exhausted!
    with pytest.raises(CloudProvidersUnavailableError):
        router.route(
            LLMRequest(
                operation="content_generation", prompt="p2",
                json_schema=get_content_package_json_schema(),
                metadata={"topic": "Topic Two", "category": "student_motivation"},
            )
        )
    assert stub.calls == 1

    # Explicit opt-in template fallback works when caller explicitly permits it!
    r3 = router.route(
        LLMRequest(
            operation="content_generation", prompt="p3",
            json_schema=get_content_package_json_schema(),
            metadata={"topic": "Topic Three", "category": "student_motivation"},
        ),
        allow_template=True,
    )
    assert r3.response.provider == "template"
