"""Tests for persistent SQLite usage tracking, caching, and cooldown state."""

from __future__ import annotations

from core.usage_tracker import UsageTracker
from providers.base_provider import UsageInfo


def test_usage_tracker_preserves_null_tokens_and_counts_retries(tmp_db):
    ut = UsageTracker(tmp_db)
    # Provider without reported tokens (None must stay None, NOT fabricated!)
    ut.record_attempt(
        provider="template", model="offline-template-v1", operation="content_generation",
        status="success", usage=UsageInfo(input_tokens=None, output_tokens=None),
    )
    # Two outbound attempts (1 failed retry + 1 success)
    ut.record_attempt(
        provider="gemini", model="gemini-helium", operation="content_generation",
        status="failed", attempt_number=1, error_category="rate_limit", job_id="job_1",
        usage=UsageInfo(input_tokens=None, output_tokens=None),
    )
    ut.record_attempt(
        provider="gemini", model="gemini-helium", operation="content_generation",
        status="success", attempt_number=2, job_id="job_1",
        usage=UsageInfo(input_tokens=200, output_tokens=300, total_tokens=500),
        free_tier_confirmed=True, latency_ms=850,
    )
    assert ut.count_requests_today() == 2
    assert ut.count_requests_for_video("job_1") == 2
    summary = ut.get_summary_today()
    assert summary["input_tokens"] == 200
    assert summary["output_tokens"] == 300
    assert summary["token_reported_count"] == 1
    logs = ut.get_recent_logs()
    tpl_row = next(r for r in logs if r["provider"] == "template")
    assert tpl_row["input_tokens"] is None


def test_cache_and_cooldown(tmp_db):
    ut = UsageTracker(tmp_db, cache_ttl_hours=24)
    key = ut.build_cache_key("gemini", "gemini-helium", "content_generation", "prompt")
    ut.set_cached_response(key, "gemini", "gemini-helium", "content_generation", {"ok": True})
    hit = ut.get_cached_response(key)
    assert hit is not None and hit["data"] == {"ok": True}

    ut.mark_provider_failure("gemini", "auth_error", "401 bad key", cooldown_seconds=120)
    assert ut.is_in_cooldown("gemini") is not None
    ut.mark_provider_success("gemini", 120)
    assert ut.is_in_cooldown("gemini") is None


def test_text_and_tts_requests_tracked_separately(tmp_db):
    ut = UsageTracker(tmp_db)
    ut.record_attempt(
        provider="gemini", model="gemini-3.5-flash-lite", operation="content_generation",
        status="success", usage=UsageInfo(input_tokens=300, output_tokens=1000, total_tokens=1300),
        free_tier_confirmed=True, latency_ms=5000,
    )
    ut.record_attempt(
        provider="gemini_tts", model="gemini-3.8-flash-lite-tts:Kore", operation="tts_synthesis",
        status="success", usage=UsageInfo(input_tokens=20, output_tokens=120, total_tokens=140),
        free_tier_confirmed=True, latency_ms=3000,
    )
    assert ut.count_requests_today() == 1
    assert ut.count_tts_requests_today() == 1
    summary = ut.get_summary_today()
    assert summary["api_requests"] == 1
    assert summary["tts_requests"] == 1
    assert summary["text_input_tokens"] == 300
    assert summary["tts_input_tokens"] == 20


def test_tts_audio_cache_prevents_repeat_api_calls(tmp_settings, tmp_db, tmp_path):
    from pathlib import Path
    from core.scene_planner import SceneSpec
    from core.voice_generator import VoiceGenerator
    from providers.cloud_tts_provider import TTSResult
    import wave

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
            with wave.open(str(output_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(24000)
                wf.writeframes(b"\x01\x00" * 12000)
            return TTSResult("gemini_tts", "gemini-3.8-flash-lite-tts:Kore", Path(output_wav), 0.5, 50)

    tmp_settings.cache_dir = tmp_path / "cache"
    tmp_settings.gemini_free_tier_confirmed = True
    vg = VoiceGenerator(tmp_settings, db=tmp_db, cloud_providers={"gemini_tts": FakeTTS()})
    sc1 = [SceneSpec("s1", 1, "नमस्ते दोस्तों", ["sunrise"], "d", "sunrise_horizon", "hopeful", ["नमस्ते"])]
    vg.synthesize_scenes(sc1, tmp_path / "run1", provider="gemini_tts")
    sc2 = [SceneSpec("s1", 1, "नमस्ते दोस्तों", ["sunrise"], "d", "sunrise_horizon", "hopeful", ["नमस्ते"])]
    res2 = vg.synthesize_scenes(sc2, tmp_path / "run2", provider="gemini_tts")
    assert len(calls) == 1  # Second run hit disk cache!
    assert "cache hit" in res2.notes
