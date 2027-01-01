"""Common interface and structured datatypes for all LLM providers."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from enum import Enum
from typing import Any, Dict, List, Optional


def parse_retry_delay_seconds(message: str = "", headers: Optional[Dict[str, Any]] = None) -> Optional[int]:
    """Parse HTTP `Retry-After` headers or Google Gemini `retry in 20h20m54s` strings into seconds."""
    if headers:
        raw_hdr = headers.get("Retry-After") or headers.get("retry-after")
        if raw_hdr is not None:
            txt = str(raw_hdr).strip()
            try:
                return max(1, int(round(float(txt))))
            except ValueError:
                try:
                    dt = parsedate_to_datetime(txt)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    delta = int((dt - datetime.now(timezone.utc)).total_seconds())
                    return max(1, delta)
                except Exception:
                    pass

    text = str(message or "")
    # Matches "Please retry in 20h20m54s", "retry in 47s", "retry in 5m12s", "retry in 1.5s"
    m_compound = re.search(
        r"retry\s+in\s+(?:(\d+)\s*h)?\s*(?:(\d+)\s*m(?!s))?\s*(?:(\d+(?:\.\d+)?)\s*s)?",
        text,
        re.IGNORECASE,
    )
    if m_compound and any(m_compound.groups()):
        hrs = int(m_compound.group(1) or 0)
        mins = int(m_compound.group(2) or 0)
        secs = float(m_compound.group(3) or 0)
        total = int(round(hrs * 3600 + mins * 60 + secs))
        if total > 0:
            return total

    # Matches JSON `"retryDelay": "47s"`
    m_json = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)\s*s", text, re.IGNORECASE)
    if m_json:
        return max(1, int(round(float(m_json.group(1)))))
    return None


def format_duration_human(seconds: float) -> str:
    secs = max(0, int(round(seconds)))
    hrs, rem = divmod(secs, 3600)
    mins, s = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}h {mins}m {s}s"
    if mins > 0:
        return f"{mins}m {s}s"
    return f"{s}s"


def extract_quota_summary(message: str) -> str:
    """Turn verbose HTTP 429 JSON payloads into a clean user-facing quota explanation."""
    text = str(message or "")
    lim_match = re.search(r"limit:\s*([^)\n]+)", text, re.IGNORECASE)
    model_match = re.search(r"model\s+([a-zA-Z0-9._\-]+)", text, re.IGNORECASE)
    delay = parse_retry_delay_seconds(text)
    parts: List[str] = []
    if model_match:
        parts.append(f"Quota reached for {model_match.group(1)}")
    else:
        parts.append("Cloud API quota reached")
    if lim_match:
        parts.append(f"({lim_match.group(1).strip()})")
    if delay:
        parts.append(f"— retry eligible in {format_duration_human(delay)}")
    return " ".join(parts)


class ErrorCategory(str, Enum):
    NONE = ""
    AUTH = "auth_error"  # 401 / invalid key
    FORBIDDEN = "forbidden"  # 403 / permission denied
    NOT_FOUND = "not_found"  # 404 / unsupported model
    RATE_LIMIT = "rate_limit"  # 429 transient rate limit
    QUOTA_EXHAUSTED = "quota_exhausted"  # 429 daily/project quota hit
    SERVER_ERROR = "server_error"  # 500 / 503
    TIMEOUT = "timeout"
    NETWORK = "network_error"
    EMPTY = "empty_response"
    INVALID_JSON = "invalid_json"
    TRUNCATED = "truncated_response"
    SAFETY_BLOCK = "safety_block"
    BILLING_RESTRICTED = "billing_restricted"
    BUDGET_EXCEEDED = "budget_exceeded"
    DISABLED = "provider_disabled"
    UNCONFIGURED = "unconfigured"
    RESOURCE_LIMIT = "resource_limit"
    UNKNOWN = "unknown_error"


RETRYABLE_CATEGORIES = {
    ErrorCategory.RATE_LIMIT,
    ErrorCategory.SERVER_ERROR,
    ErrorCategory.TIMEOUT,
    ErrorCategory.NETWORK,
}

COOLDOWN_CATEGORIES = {
    ErrorCategory.AUTH,
    ErrorCategory.FORBIDDEN,
    ErrorCategory.QUOTA_EXHAUSTED,
    ErrorCategory.BILLING_RESTRICTED,
}


@dataclass
class UsageInfo:
    """Actual token usage reported by a provider. None means provider did not report it."""

    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    thought_tokens: Optional[int] = None
    cached_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


@dataclass
class LLMRequest:
    """Normalized request sent to any LLM provider."""

    operation: str  # content_generation, topic_generation, evaluation, metadata, test_connection
    prompt: str
    system_instruction: str = ""
    json_schema: Optional[Dict[str, Any]] = None
    temperature: float = 0.8
    max_output_tokens: int = 4096
    timeout_seconds: int = 60
    model: str = "auto"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    """Normalized response returned by any LLM provider."""

    provider: str
    model: str
    text: str
    parsed_json: Optional[Dict[str, Any]] = None
    usage: UsageInfo = field(default_factory=UsageInfo)
    latency_ms: int = 0
    is_cached: bool = False
    raw_status: str = "completed"
    notes: str = ""


class ProviderError(Exception):
    """Structured error raised by LLM providers."""

    def __init__(
        self,
        message: str,
        category: ErrorCategory = ErrorCategory.UNKNOWN,
        provider: str = "",
        http_status: Optional[int] = None,
        retryable: Optional[bool] = None,
        usage: Optional[UsageInfo] = None,
        retry_after_seconds: Optional[int] = None,
    ):
        super().__init__(message)
        self.message = message
        self.category = category
        self.provider = provider
        self.http_status = http_status
        self.retryable = (category in RETRYABLE_CATEGORIES) if retryable is None else retryable
        self.usage = usage or UsageInfo()
        self.retry_after_seconds = (
            retry_after_seconds
            if retry_after_seconds is not None
            else parse_retry_delay_seconds(message)
        )


@dataclass
class ModelInfo:
    """Metadata describing a discovered or supported model."""

    model_id: str
    provider: str
    display_name: str = ""
    description: str = ""
    supports_generation: bool = True
    supports_json: bool = True
    is_deprecated: bool = False
    is_paid_only: bool = False
    tier_note: str = "unverified"
    input_token_limit: Optional[int] = None
    output_token_limit: Optional[int] = None
    rank_score: float = 0.0
    raw_info: Dict[str, Any] = field(default_factory=dict)


class LLMProvider(ABC):
    """Abstract base class implemented by Gemini, Groq, Ollama, and Template providers."""

    name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider has credentials/runtime needed to attempt calls."""

    @abstractmethod
    def generate(self, request: LLMRequest) -> LLMResponse:
        """Execute a single generation request and return LLMResponse or raise ProviderError."""

    def list_models(self) -> List[ModelInfo]:
        """Discover models available to this provider (optional override)."""
        return []

    def test_connection(self) -> LLMResponse:
        """Run a minimal connectivity probe."""
        return self.generate(
            LLMRequest(
                operation="test_connection",
                prompt='Return JSON object {"status":"ok","language":"hi"}',
                system_instruction="Respond only with minimal valid JSON.",
                json_schema={
                    "type": "object",
                    "properties": {
                        "status": {"type": "string"},
                        "language": {"type": "string"},
                    },
                    "required": ["status"],
                },
                max_output_tokens=64,
                timeout_seconds=25,
            )
        )
