"""Official cloud Hindi Text-to-Speech providers.

Provider priority (for `TTS_PROVIDER=auto_cloud`):
1. Gemini 3.8 TTS (`gemini-3.8-flash-lite-tts` / `gemini-3.8-flash-tts`)
   - Official `google-genai` SDK (`v1beta` Interactions API).
   - Native Hindi support (101 / 130 languages), unary returns complete 24 kHz mono WAV.
   - Reuses `GEMINI_API_KEY`; free tier available in Google AI Studio (no credit card on non-billing project).
2. Azure AI Speech (F0 Free Tier: 500k chars/mo, Hindi neural voices `hi-IN-MadhurNeural` / `hi-IN-SwaraNeural`)
   - Requires BOTH `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` (card verification required at Azure signup).
3. Google Cloud Text-to-Speech (`hi-IN-Neural2-B` / `hi-IN-Wavenet-B`)
   - 1M chars/mo free tier, BUT requires Cloud Billing enabled (blocked unless `ALLOW_PAID_API=true`).

Note: Unofficial reverse-engineered endpoints (e.g., scraping Edge browser TTS) are strictly excluded.
"""

from __future__ import annotations

import base64
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional
from xml.sax.saxutils import escape as xml_escape

import requests

from core.security import redact_secrets, register_secrets
from providers.base_provider import (
    ErrorCategory,
    ProviderError,
    UsageInfo,
    parse_retry_delay_seconds,
)
from providers.espeak_provider import measure_wav_duration
from providers.gemini_provider import classify_gemini_exception


@dataclass
class TTSResult:
    provider: str
    model_or_voice: str
    wav_path: Path
    duration_seconds: float
    latency_ms: int = 0
    usage: Optional[UsageInfo] = None


class CloudTTSProvider(ABC):
    name: str = "cloud_tts"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if required provider credentials are present."""

    @abstractmethod
    def model_identifier(self) -> str:
        """Return model or voice identifier for CostGuard and logging."""

    @abstractmethod
    def synthesize(self, text: str, output_wav: Path, *, timeout_seconds: int = 60) -> TTSResult:
        """Synthesize Hindi speech directly to a WAV file on disk."""


class GeminiTTSProvider(CloudTTSProvider):
    """Official Gemini 3.8 TTS using `google-genai` Interactions API (v1beta)."""

    name = "gemini_tts"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.8-flash-lite-tts",
        voice: str = "Kore",
        style: str = "warm, calm, clear and motivating Hindi narrator",
        timeout_seconds: int = 60,
        client_factory: Optional[Callable[..., Any]] = None,
    ):
        self.api_key = (api_key or "").strip()
        if self.api_key:
            register_secrets([self.api_key])
        self.model = model or "gemini-3.8-flash-lite-tts"
        self.voice = voice or "Kore"
        self.style = style or ""
        self.timeout_seconds = max(10, int(timeout_seconds))
        self._client_factory = client_factory

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def model_identifier(self) -> str:
        return self.model

    def _build_client(self, timeout_seconds: int) -> Any:
        if not self.api_key and self._client_factory is None:
            raise ProviderError("GEMINI_API_KEY is not set for Gemini TTS.", ErrorCategory.UNCONFIGURED, self.name, retryable=False)
        if self._client_factory is not None:
            return self._client_factory(api_key=self.api_key, timeout_ms=timeout_seconds * 1000)
        from google import genai
        return genai.Client(
            api_key=self.api_key,
            http_options={
                "api_version": "v1beta",
                "timeout": int(timeout_seconds * 1000),
                "retry_options": {"attempts": 1},  # Single controlled retry layer in VoiceGenerator!
            },
        )

    def synthesize(self, text: str, output_wav: Path, *, timeout_seconds: Optional[int] = None) -> TTSResult:
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Cannot synthesize empty narration text.")
        output_wav = Path(output_wav)
        output_wav.parent.mkdir(parents=True, exist_ok=True)

        client = self._build_client(timeout_seconds or self.timeout_seconds)
        started = time.perf_counter()
        try:
            content_item: dict[str, Any] = {"type": "text", "text": clean_text}
            if self.style:
                content_item["annotations"] = [{"type": "speech_metadata", "style": self.style}]

            interaction = client.interactions.create(
                model=self.model,
                input=[{"type": "user_input", "content": [content_item]}],
                response_format={"type": "audio", "mime_type": "audio/wav", "sample_rate": 24000},
                generation_config={"speech_config": [{"voice": self.voice}]},
                store=False,
            )
        except ProviderError:
            raise
        except Exception as exc:
            cat, code, msg = classify_gemini_exception(exc)
            hdrs = getattr(getattr(exc, "response", None), "headers", None)
            delay = parse_retry_delay_seconds(msg, dict(hdrs) if hdrs else None)
            raise ProviderError(
                f"Gemini TTS failed ({cat.value}): {msg}",
                category=cat,
                provider=self.name,
                http_status=code,
                retry_after_seconds=delay,
            ) from exc
        finally:
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

        latency_ms = int((time.perf_counter() - started) * 1000)
        out_audio = getattr(interaction, "output_audio", None)
        audio_b64 = getattr(out_audio, "data", None) if out_audio is not None else None
        if not audio_b64:
            raise ProviderError(
                "Gemini TTS returned no audio data.",
                category=ErrorCategory.EMPTY,
                provider=self.name,
                retryable=False,
            )

        raw_bytes = base64.b64decode(audio_b64)
        if len(raw_bytes) < 512 or raw_bytes[:4] != b"RIFF":
            raise ProviderError(
                f"Gemini TTS returned invalid audio payload ({len(raw_bytes)} bytes).",
                category=ErrorCategory.INVALID_JSON,
                provider=self.name,
                retryable=False,
            )
        output_wav.write_bytes(raw_bytes)
        dur = measure_wav_duration(output_wav)
        if dur <= 0.1:
            output_wav.unlink(missing_ok=True)
            raise ProviderError(
                f"Gemini TTS produced near-empty WAV ({dur:.2f}s).",
                category=ErrorCategory.EMPTY,
                provider=self.name,
                retryable=False,
            )
        u = getattr(interaction, "usage", None)
        usage = UsageInfo(
            input_tokens=getattr(u, "total_input_tokens", None) if u else None,
            output_tokens=getattr(u, "total_output_tokens", None) if u else None,
            total_tokens=getattr(u, "total_tokens", None) if u else None,
        )
        return TTSResult(
            provider=self.name,
            model_or_voice=f"{self.model}:{self.voice}",
            wav_path=output_wav,
            duration_seconds=dur,
            latency_ms=latency_ms,
            usage=usage,
        )


class AzureSpeechTTSProvider(CloudTTSProvider):
    """Official Azure AI Speech REST TTS (requires subscription key + region)."""

    name = "azure_tts"

    def __init__(
        self,
        subscription_key: str,
        region: str,
        voice: str = "hi-IN-MadhurNeural",
        session: Optional[requests.Session] = None,
    ):
        self.key = (subscription_key or "").strip()
        self.region = (region or "").strip()
        if self.key:
            register_secrets([self.key])
        self.voice = voice or "hi-IN-MadhurNeural"
        self._session = session

    def is_configured(self) -> bool:
        return bool(self.key and self.region)

    def model_identifier(self) -> str:
        return self.voice

    def synthesize(self, text: str, output_wav: Path, *, timeout_seconds: int = 45) -> TTSResult:
        if not self.is_configured():
            raise ProviderError(
                "Azure Speech requires BOTH AZURE_SPEECH_KEY and AZURE_SPEECH_REGION.",
                category=ErrorCategory.UNCONFIGURED,
                provider=self.name,
                retryable=False,
            )
        output_wav = Path(output_wav)
        output_wav.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1"
        ssml = (
            f"<speak version='1.0' xml:lang='hi-IN'>"
            f"<voice name='{xml_escape(self.voice)}'>{xml_escape(text.strip())}</voice></speak>"
        )
        headers = {
            "Ocp-Apim-Subscription-Key": self.key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
            "User-Agent": "ShortsPilotAI",
        }
        client = self._session or requests
        started = time.perf_counter()
        try:
            resp = client.post(url, headers=headers, data=ssml.encode("utf-8"), timeout=timeout_seconds)
        except requests.Timeout as exc:
            raise ProviderError("Azure TTS request timed out.", ErrorCategory.TIMEOUT, self.name) from exc
        except requests.RequestException as exc:
            raise ProviderError(f"Azure TTS network error: {redact_secrets(str(exc))}", ErrorCategory.NETWORK, self.name) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        if resp.status_code != 200:
            cat = ErrorCategory.AUTH if resp.status_code == 401 else (ErrorCategory.RATE_LIMIT if resp.status_code == 429 else ErrorCategory.UNKNOWN)
            delay = parse_retry_delay_seconds(resp.text, dict(resp.headers or {}))
            raise ProviderError(
                f"Azure TTS HTTP {resp.status_code}: {redact_secrets(resp.text[:250])}",
                category=cat,
                provider=self.name,
                http_status=resp.status_code,
                retry_after_seconds=delay,
            )
        output_wav.write_bytes(resp.content)
        return TTSResult(
            provider=self.name,
            model_or_voice=self.voice,
            wav_path=output_wav,
            duration_seconds=measure_wav_duration(output_wav),
            latency_ms=latency_ms,
        )


class GoogleCloudTTSProvider(CloudTTSProvider):
    """Official Google Cloud Text-to-Speech API (note: requires Cloud Billing enabled!)."""

    name = "google_cloud_tts"
    ENDPOINT = "https://texttospeech.googleapis.com/v1/text:synthesize"

    def __init__(
        self,
        api_key: str,
        voice_name: str = "hi-IN-Neural2-B",
        session: Optional[requests.Session] = None,
    ):
        self.api_key = (api_key or "").strip()
        if self.api_key:
            register_secrets([self.api_key])
        self.voice_name = voice_name or "hi-IN-Neural2-B"
        self._session = session

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def model_identifier(self) -> str:
        return self.voice_name

    def synthesize(self, text: str, output_wav: Path, *, timeout_seconds: int = 45) -> TTSResult:
        if not self.is_configured():
            raise ProviderError("GOOGLE_TTS_API_KEY / CLOUD_TTS_API_KEY is not configured.", ErrorCategory.UNCONFIGURED, self.name, retryable=False)
        output_wav = Path(output_wav)
        output_wav.parent.mkdir(parents=True, exist_ok=True)
        body = {
            "input": {"text": text.strip()},
            "voice": {"languageCode": "hi-IN", "name": self.voice_name},
            "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000},
        }
        client = self._session or requests
        started = time.perf_counter()
        try:
            resp = client.post(
                self.ENDPOINT,
                headers={"X-Goog-Api-Key": self.api_key, "Content-Type": "application/json"},
                json=body,
                timeout=timeout_seconds,
            )
        except requests.Timeout as exc:
            raise ProviderError("Google Cloud TTS timed out.", ErrorCategory.TIMEOUT, self.name) from exc
        except requests.RequestException as exc:
            raise ProviderError(f"Google Cloud TTS network error: {redact_secrets(str(exc))}", ErrorCategory.NETWORK, self.name) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        if resp.status_code != 200:
            cat = ErrorCategory.BILLING_RESTRICTED if "billing" in resp.text.lower() else (ErrorCategory.AUTH if resp.status_code == 401 else ErrorCategory.UNKNOWN)
            raise ProviderError(
                f"Google Cloud TTS HTTP {resp.status_code}: {redact_secrets(resp.text[:250])}",
                category=cat,
                provider=self.name,
                http_status=resp.status_code,
            )
        audio_b64 = (resp.json() or {}).get("audioContent")
        if not audio_b64:
            raise ProviderError("Google Cloud TTS returned empty audioContent.", ErrorCategory.EMPTY, self.name, retryable=False)
        output_wav.write_bytes(base64.b64decode(audio_b64))
        return TTSResult(
            provider=self.name,
            model_or_voice=self.voice_name,
            wav_path=output_wav,
            duration_seconds=measure_wav_duration(output_wav),
            latency_ms=latency_ms,
        )
