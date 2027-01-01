"""Comprehensive tests for full-script TTS, 2-chunk fallback, silence sync,
HTTP 429 retryDelay parsing, per-model quotas, PAUSED_WAITING_QUOTA, and auto-resume.
"""

from __future__ import annotations

import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from core.job_manager import JobManager
from core.scene_planner import SceneSpec
from core.usage_tracker import UsageTracker
from core.voice_generator import (
    CloudTTSUnavailableError,
    VoiceGenerator,
    build_full_script_text,
    split_scenes_into_two_chunks,
)
from providers.base_provider import (
    ErrorCategory,
    ProviderError,
    UsageInfo,
    extract_quota_summary,
    parse_retry_delay_seconds,
)
from providers.cloud_tts_provider import TTSResult
from providers.local_voice_provider import (
    align_scene_durations_with_silence,
    estimate_scene_durations_from_full_audio,
)


def _write_test_wav(path: Path, seconds: float = 1.0, sr: int = 24000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x20\x00" * int(sr * seconds))
    return path


def _sample_scenes(n: int = 4) -> list[SceneSpec]:
    texts = [
        "रात को बड़े प्लान बनाते हो।",
        "सुबह मोटिवेशन गायब हो जाता है।",
        "सिर्फ दस मिनट किताब खोलो।",
        "शुरुआत करने से ही डर भागेगा।",
    ][:n]
    return [
        SceneSpec(f"s{i+1}", i + 1, t, ["study"], "d", "sunrise_horizon", "hopeful", [t])
        for i, t in enumerate(texts)
    ]


@pytest.mark.parametrize(
    "msg,headers,expected",
    [
        ("Please retry in 20h20m54s or upgrade", None, 20 * 3600 + 20 * 60 + 54),
        ("Please retry in 47s.", None, 47),
        ("Please retry in 5m12s", None, 5 * 60 + 12),
        ('{"retryDelay": "15s"}', None, 15),
        ("rate limit", {"Retry-After": "90"}, 90),
        ("unknown error without delay", None, None),
    ],
)
def test_parse_retry_delay_seconds(msg, headers, expected):
    assert parse_retry_delay_seconds(msg, headers) == expected


def test_extract_quota_summary_human_readable():
    raw = (
        "Error code: 429 - {'error': {'message': 'Rate limit exceeded for model "
        "gemini-3.8-flash-lite-tts (limit: 10 requests per day on Free Tier). "
        "Please retry in 20h20m54s or upgrade your tier.'}}"
    )
    summary = extract_quota_summary(raw)
    assert "gemini-3.8-flash-lite-tts" in summary
    assert "10 requests per day" in summary
    assert "20h 20m 54s" in summary


def test_full_script_tts_uses_one_call_and_caches(tmp_settings, tmp_db, tmp_path):
    calls = []

    class FakeTTS:
        name = "gemini_tts"
        voice = "Kore"
        style = "warm"

        def is_configured(self):
            return True

        def model_identifier(self):
            return "gemini-3.8-flash-lite-tts"

        def synthesize(self, text, output_wav, *, timeout_seconds=None):
            calls.append(text)
            _write_test_wav(Path(output_wav), seconds=4.0)
            return TTSResult(
                "gemini_tts", "gemini-3.8-flash-lite-tts:Kore", Path(output_wav), 4.0, 120,
                usage=UsageInfo(input_tokens=80, output_tokens=100, total_tokens=180),
            )

    tmp_settings.cache_dir = tmp_path / "cache"
    tmp_settings.gemini_free_tier_confirmed = True
    tmp_settings.tts_generation_mode = "full_script"
    vg = VoiceGenerator(tmp_settings, db=tmp_db, cloud_providers={"gemini_tts": FakeTTS()})
    scenes = _sample_scenes(4)

    r1 = vg.synthesize_scenes(scenes, tmp_path / "run1", provider="gemini_tts", job_id="j_full_1")
    assert len(calls) == 1
    assert r1.api_calls_made == 1
    assert r1.total_duration > 3.5
    assert r1.timing_source in {"silence_aligned", "estimated"}

    # Second run reuses SHA-256 disk cache -> 0 outbound calls!
    r2 = vg.synthesize_scenes(scenes, tmp_path / "run2", provider="gemini_tts", job_id="j_full_2")
    assert len(calls) == 1
    assert r2.cache_hits == 1
    assert r2.api_calls_made == 0


def test_two_chunk_fallback_on_non_quota_full_script_error(tmp_settings, tmp_db, tmp_path):
    calls = []

    class FlakyFullTTS:
        name = "gemini_tts"
        voice = "Kore"
        style = "warm"

        def is_configured(self):
            return True

        def model_identifier(self):
            return "gemini-3.8-flash-lite-tts"

        def synthesize(self, text, output_wav, *, timeout_seconds=None):
            calls.append(text)
            if len(calls) == 1:
                raise ProviderError("Invalid WAV returned", ErrorCategory.INVALID_JSON, "gemini_tts", retryable=False)
            _write_test_wav(Path(output_wav), seconds=2.0)
            return TTSResult("gemini_tts", "gemini-3.8-flash-lite-tts:Kore", Path(output_wav), 2.0, 90)

    tmp_settings.cache_dir = tmp_path / "cache"
    tmp_settings.gemini_free_tier_confirmed = True
    tmp_settings.max_tts_requests_per_video = 3  # allow 1 failed full + 2 chunk fallbacks
    vg = VoiceGenerator(tmp_settings, db=tmp_db, cloud_providers={"gemini_tts": FlakyFullTTS()})
    scenes = _sample_scenes(4)
    chunk_a, chunk_b = split_scenes_into_two_chunks(scenes)
    assert len(chunk_a) >= 1 and len(chunk_b) >= 1

    res = vg.synthesize_scenes(scenes, tmp_path / "run_chunk", provider="gemini_tts", job_id="j_chunk")
    assert len(calls) == 3  # 1 failed full + 2 balanced chunks
    assert len(res.scene_wavs) == 2
    assert len(res.scene_durations) == 4


def test_quota_429_sets_cooldown_and_falls_back_to_secondary_model(tmp_settings, tmp_db, tmp_path):
    lite_calls = []
    flash_calls = []

    class ExhaustedLite:
        name = "gemini_tts"
        voice = "Kore"
        style = "warm"

        def is_configured(self):
            return True

        def model_identifier(self):
            return "gemini-3.8-flash-lite-tts"

        def synthesize(self, text, output_wav, *, timeout_seconds=None):
            lite_calls.append(text)
            raise ProviderError(
                "Error code: 429 - Rate limit exceeded for model gemini-3.8-flash-lite-tts "
                "(limit: 10 requests per day on Free Tier). Please retry in 20h20m54s.",
                category=ErrorCategory.QUOTA_EXHAUSTED,
                provider="gemini_tts",
                http_status=429,
                retryable=False,
            )

    class HealthyFlash:
        name = "gemini_tts"
        voice = "Kore"
        style = "warm"

        def is_configured(self):
            return True

        def model_identifier(self):
            return "gemini-3.8-flash-tts"

        def synthesize(self, text, output_wav, *, timeout_seconds=None):
            flash_calls.append(text)
            _write_test_wav(Path(output_wav), seconds=3.0)
            return TTSResult("gemini_tts", "gemini-3.8-flash-tts:Kore", Path(output_wav), 3.0, 110)

    tmp_settings.cache_dir = tmp_path / "cache"
    tmp_settings.gemini_free_tier_confirmed = True
    tmp_settings.max_tts_requests_per_video = 2
    vg = VoiceGenerator(
        tmp_settings,
        db=tmp_db,
        cloud_providers={
            "gemini_tts": ExhaustedLite(),
            "gemini_tts:gemini-3.8-flash-tts": HealthyFlash(),
        },
    )
    scenes = _sample_scenes(3)
    res = vg.synthesize_scenes(scenes, tmp_path / "fb_run", provider="auto_cloud", job_id="j_fb")
    assert len(lite_calls) == 1
    assert len(flash_calls) == 1
    assert "gemini-3.8-flash-tts" in res.provider_used
    # Exhausted primary is now in per-model cooldown -> second job skips it completely!
    ut = UsageTracker(tmp_db)
    assert ut.is_in_cooldown("gemini_tts:gemini-3.8-flash-lite-tts") is not None
    assert ut.is_in_cooldown("gemini_tts:gemini-3.8-flash-tts") is None


def test_daily_quota_limit_blocks_outbound_call_and_respects_zero_budget(tmp_settings, tmp_db, tmp_path):
    calls = []

    class DummyTTS:
        name = "gemini_tts"
        voice = "Kore"
        style = "warm"

        def is_configured(self):
            return True

        def model_identifier(self):
            return "gemini-3.8-flash-lite-tts"

        def synthesize(self, text, output_wav, *, timeout_seconds=None):
            calls.append(text)
            _write_test_wav(Path(output_wav), seconds=1.0)
            return TTSResult("gemini_tts", "gemini-3.8-flash-lite-tts:Kore", Path(output_wav), 1.0, 10)

    tmp_settings.cache_dir = tmp_path / "cache"
    tmp_settings.gemini_free_tier_confirmed = True
    tmp_settings.max_tts_requests_per_day = 2
    ut = UsageTracker(tmp_db)
    for _ in range(2):
        ut.record_attempt(
            provider="gemini_tts", model="gemini-3.8-flash-lite-tts:Kore",
            operation="tts_synthesis", status="success",
        )
    vg = VoiceGenerator(tmp_settings, db=tmp_db, cloud_providers={"gemini_tts": DummyTTS()})
    with pytest.raises(CloudTTSUnavailableError) as exc:
        vg.synthesize_scenes(_sample_scenes(2), tmp_path / "cap_run", provider="gemini_tts", job_id="j_cap")
    assert exc.value.is_quota_error is True
    assert len(calls) == 0  # Zero outbound call sent!

    # Zero-budget guard: unconfirmed project is blocked too!
    tmp_settings.gemini_free_tier_confirmed = False
    tmp_settings.allow_paid_api = False
    tmp_settings.max_tts_requests_per_day = 10
    with pytest.raises(CloudTTSUnavailableError):
        vg.synthesize_scenes(_sample_scenes(2), tmp_path / "zb_run", provider="gemini_tts", job_id="j_zb")
    assert len(calls) == 0


def test_paused_waiting_quota_cooldown_and_auto_resume(tmp_db):
    jm = JobManager(tmp_db)
    job = jm.create_job(mode="semi_auto", topic_text="टेस्ट टॉपिक", category="discipline")
    jid = job["id"]
    jm.claim_specific_job(jid)

    future_ts = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(timespec="seconds")
    jm.transition(
        jid, "PAUSED_WAITING_QUOTA", progress_pct=40.0,
        next_retry_at=future_ts, retry_reason="Quota exhausted", checkpoint_stage="scenes",
    )
    # Cooldown active -> immediate retry blocked & excluded from auto-resume list!
    assert jm.retry_job(jid) is False
    assert jm.get_eligible_paused_jobs() == []

    # Cooldown expired -> auto-resume eligible & preserves checkpoint progress!
    past_ts = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
    tmp_db.execute("UPDATE generation_jobs SET next_retry_at = ? WHERE id = ?", (past_ts, jid))
    eligible = jm.get_eligible_paused_jobs()
    assert [j["id"] for j in eligible] == [jid]
    assert jm.retry_job(jid) is True
    updated = jm.get_job(jid)
    assert updated["status"] == "QUEUED"
    assert updated["progress_pct"] == 40.0


def test_silence_alignment_vs_estimated_fallback(tmp_path):
    dummy = _write_test_wav(tmp_path / "speech.wav", seconds=12.0)
    scenes = ["एक दो तीन चार", "पांच छह सात आठ", "नौ दस ग्यारह बारह"]
    with patch("providers.local_voice_provider.detect_silence_boundaries", return_value=[3.9, 8.1]):
        durs, src = align_scene_durations_with_silence(dummy, 12.0, scenes)
        assert src == "silence_aligned"
        assert durs == [3.9, 4.2, 3.9]

    with patch("providers.local_voice_provider.detect_silence_boundaries", return_value=[]):
        durs_est, src_est = align_scene_durations_with_silence(dummy, 12.0, scenes)
        assert src_est == "estimated"
        assert round(sum(durs_est), 3) == 12.0

    est_only, est_src = estimate_scene_durations_from_full_audio(10.0, scenes)
    assert est_src == "estimated"
    assert round(sum(est_only), 3) == 10.0
    assert "।" in build_full_script_text(_sample_scenes(2))
