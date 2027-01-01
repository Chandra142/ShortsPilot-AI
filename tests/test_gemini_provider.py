"""Tests for GeminiProvider using mocked google-genai client (zero live API spend)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from core.response_validator import get_content_package_json_schema
from providers.base_provider import ErrorCategory, LLMRequest, ProviderError
from providers.gemini_provider import GeminiProvider


class _FakeInteractions:
    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.last_kwargs = None

    def create(self, **kwargs):
        self.last_kwargs = kwargs
        if self.exc is not None:
            raise self.exc
        return self.response


class _FakeModels:
    def __init__(self, items):
        self._items = items

    def list(self):
        return iter(self._items)


class _FakeClient:
    def __init__(self, interactions_obj, models_items=()):
        self.interactions = interactions_obj
        self.models = _FakeModels(models_items)
        self.closed = False

    def close(self):
        self.closed = True


class _HttpErr(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def test_gemini_structured_json_and_hindi_unicode(sample_package):
    usage = SimpleNamespace(
        total_input_tokens=180,
        total_output_tokens=420,
        total_thought_tokens=12,
        total_cached_tokens=0,
        total_tokens=612,
    )
    fake_interaction = SimpleNamespace(
        status="completed",
        output_text=json.dumps(sample_package, ensure_ascii=False),
        usage=usage,
        errors=[],
    )
    inter = _FakeInteractions(response=fake_interaction)
    client = _FakeClient(inter)
    provider = GeminiProvider(
        api_key="AIzaFakeTestKeyForUnitTestsOnly12345",
        default_model="gemini-helium",
        client_factory=lambda **_: client,
    )

    resp = provider.generate(
        LLMRequest(
            operation="content_generation",
            prompt="Generate Hindi short",
            system_instruction="Be concise",
            json_schema=get_content_package_json_schema(),
            max_output_tokens=2048,
        )
    )
    assert client.closed is True
    assert resp.provider == "gemini"
    assert resp.model == "gemini-helium"
    assert resp.usage.input_tokens == 180
    assert resp.usage.output_tokens == 420
    assert "पढ़ाई" in resp.parsed_json["script_hindi"]
    assert inter.last_kwargs["store"] is False
    assert inter.last_kwargs["response_format"]["mime_type"] == "application/json"


def test_gemini_missing_key_raises_unconfigured():
    provider = GeminiProvider(api_key="")
    assert provider.is_configured() is False
    with pytest.raises(ProviderError) as exc_info:
        provider.generate(LLMRequest(operation="test_connection", prompt="hi"))
    assert exc_info.value.category == ErrorCategory.UNCONFIGURED
    assert exc_info.value.retryable is False


@pytest.mark.parametrize(
    "exc,expected_cat,expected_retry",
    [
        (_HttpErr(401, "API_KEY_INVALID AIzaSecretLeak123456789012345"), ErrorCategory.AUTH, False),
        (_HttpErr(403, "PERMISSION_DENIED"), ErrorCategory.FORBIDDEN, False),
        (_HttpErr(403, "billing account required"), ErrorCategory.BILLING_RESTRICTED, False),
        (_HttpErr(404, "model not found"), ErrorCategory.NOT_FOUND, False),
        (_HttpErr(429, "rate limit exceeded"), ErrorCategory.RATE_LIMIT, True),
        (_HttpErr(429, "daily quota exceeded"), ErrorCategory.QUOTA_EXHAUSTED, False),
        (_HttpErr(503, "service unavailable"), ErrorCategory.SERVER_ERROR, True),
        (TimeoutError("request timed out"), ErrorCategory.TIMEOUT, True),
        (ConnectionError("network unreachable"), ErrorCategory.NETWORK, True),
    ],
)
def test_gemini_error_classification_and_redaction(exc, expected_cat, expected_retry):
    secret = "AIzaSecretLeak123456789012345"
    client = _FakeClient(_FakeInteractions(exc=exc))
    provider = GeminiProvider(api_key=secret, client_factory=lambda **_: client)

    with pytest.raises(ProviderError) as exc_info:
        provider.generate(LLMRequest(operation="content_generation", prompt="test"))
    assert exc_info.value.category == expected_cat
    assert exc_info.value.retryable is expected_retry
    assert secret not in exc_info.value.message


def test_gemini_empty_truncated_invalid_json_and_safety():
    # Empty
    c1 = _FakeClient(_FakeInteractions(SimpleNamespace(status="completed", output_text="", usage=None, errors=[])))
    p1 = GeminiProvider(api_key="AIzaTestKey12345678901234567890", client_factory=lambda **_: c1)
    with pytest.raises(ProviderError) as e1:
        p1.generate(LLMRequest(operation="content_generation", prompt="x"))
    assert e1.value.category == ErrorCategory.EMPTY

    # Truncated
    c2 = _FakeClient(_FakeInteractions(SimpleNamespace(status="incomplete", output_text='{"topic":"hi', usage=None, errors=[])))
    p2 = GeminiProvider(api_key="AIzaTestKey12345678901234567890", client_factory=lambda **_: c2)
    with pytest.raises(ProviderError) as e2:
        p2.generate(LLMRequest(operation="content_generation", prompt="x", json_schema={"type": "object"}))
    assert e2.value.category == ErrorCategory.TRUNCATED

    # Invalid JSON
    c3 = _FakeClient(_FakeInteractions(SimpleNamespace(status="completed", output_text="not json at all", usage=None, errors=[])))
    p3 = GeminiProvider(api_key="AIzaTestKey12345678901234567890", client_factory=lambda **_: c3)
    with pytest.raises(ProviderError) as e3:
        p3.generate(LLMRequest(operation="content_generation", prompt="x", json_schema={"type": "object"}))
    assert e3.value.category == ErrorCategory.INVALID_JSON

    # Safety block
    c4 = _FakeClient(_FakeInteractions(SimpleNamespace(status="failed", output_text="", usage=None, errors=["PROHIBITED_CONTENT safety"])))
    p4 = GeminiProvider(api_key="AIzaTestKey12345678901234567890", client_factory=lambda **_: c4)
    with pytest.raises(ProviderError) as e4:
        p4.generate(LLMRequest(operation="content_generation", prompt="x"))
    assert e4.value.category == ErrorCategory.SAFETY_BLOCK
