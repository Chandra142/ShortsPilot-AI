"""Cloud-first architecture tests: Cloud Hindi TTS, Pexels anti-repetition, paused jobs, and RAM guard."""

from __future__ import annotations

import base64
import io
import wave
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.agent import AutonomousAgent
from core.cost_guard import CostGuard
from core.footage_manager import FootageManager, VisualAssetsUnavailableError
from core.pipeline import JobPausedError, ShortsPipeline
from core.resource_monitor import ResourceSnapshot
from core.scene_planner import SceneSpec
from core.script_generator import SAMPLE_OFFLINE_SCRIPT
from core.voice_generator import CloudTTSUnavailableError, VoiceGenerator
from providers.cloud_tts_provider import AzureSpeechTTSProvider, GeminiTTSProvider, GoogleCloudTTSProvider
from providers.pexels_provider import PexelsProvider


def _make_valid_wav_bytes(duration_sec: float = 0.5, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(duration_sec * sample_rate))
    return buf.getvalue()


def test_gemini_tts_writes_real_wav_and_tracks_usage(tmp_path):
    wav_bytes = _make_valid_wav_bytes(0.6)
    fake_interaction = SimpleNamespace(
        output_audio=SimpleNamespace(data=base64.b64encode(wav_bytes).decode("ascii"), mime_type="audio/wav"),
        usage=SimpleNamespace(total_input_tokens=45, total_output_tokens=120, total_tokens=165),
    )
    fake_inter = MagicMock()
    fake_inter.create.return_value = fake_interaction
    fake_client = SimpleNamespace(interactions=fake_inter, close=lambda: None)

    tts = GeminiTTSProvider(
        api_key="AIzaFakeTTSKey123456789012345",
        model="gemini-3.8-flash-lite-tts",
        voice="Kore",
        client_factory=lambda **_: fake_client,
    )
    out = tmp_path / "hi.wav"
    res = tts.synthesize("हर दिन दस मिनट पढ़ाई करो।", out)
    assert out.exists() and res.duration_seconds == pytest.approx(0.6, abs=0.05)
    assert res.usage.input_tokens == 45
    kw = fake_inter.create.call_args.kwargs
    assert kw["response_format"]["mime_type"] == "audio/wav"
    assert kw["store"] is False


def test_cost_guard_blocks_google_cloud_tts_and_unconfirmed_azure(tmp_settings, tmp_db):
    cg = CostGuard(tmp_settings, tmp_db)
    # Google Cloud TTS requires Cloud Billing even within free tier!
    assert cg.check_request("google_cloud_tts", "hi-IN-Neural2-B").allowed is False
    # Azure requires explicit F0 free-tier confirmation
    assert cg.check_request("azure_tts", "hi-IN-MadhurNeural").allowed is False
    tmp_db.set_setting("azure_f0_free_tier_confirmed", "true")
    assert cg.check_request("azure_tts", "hi-IN-MadhurNeural").allowed is True
    # Gemini TTS blocked until free tier confirmed
    assert cg.check_request("gemini_tts", "gemini-3.8-flash-lite-tts").allowed is False
    cg.set_gemini_free_tier_confirmed(True)
    assert cg.check_request("gemini_tts", "gemini-3.8-flash-lite-tts").allowed is True


def test_azure_tts_requires_key_and_region():
    assert AzureSpeechTTSProvider("key_only", "").is_configured() is False
    assert AzureSpeechTTSProvider("key_ok", "centralindia").is_configured() is True


def test_cloud_tts_never_silently_falls_back_to_espeak(tmp_settings, tmp_db, tmp_path):
    vg = VoiceGenerator(tmp_settings, db=tmp_db)
    scenes = [SceneSpec("s1", 1, "नमस्ते दोस्त", ["sunrise"], "desc", "sunrise_horizon", "hopeful", ["नमस्ते दोस्त"])]
    with pytest.raises(CloudTTSUnavailableError):
        vg.synthesize_scenes(scenes, tmp_path, provider="auto_cloud")


def test_pexels_streaming_download_and_no_silent_procedural_fallback(tmp_settings, tmp_db, tmp_path):
    # Disabled Pexels + ALLOW_PROCEDURAL_FALLBACK=false -> must fail cleanly!
    tmp_settings.pexels_enabled = False
    fm = FootageManager(tmp_settings, db=tmp_db)
    scenes = [SceneSpec("s1", 1, "पढ़ाई", ["student desk"], "desc", "study_desk_glow", "focused", ["पढ़ाई"])]
    with pytest.raises(VisualAssetsUnavailableError):
        fm.collect_for_scenes(scenes, tmp_path, source_mode="pexels", allow_procedural_fallback=False, enforce_resource_limits=False)

    # Mocked Pexels vertical clip streaming download
    fake_session = MagicMock()
    search_resp = MagicMock(status_code=200)
    search_resp.json.return_value = {
        "videos": [{
            "id": 999,
            "url": "https://www.pexels.com/video/999/",
            "duration": 10,
            "user": {"name": "Test Creator", "url": "https://www.pexels.com/@test"},
            "video_files": [{"file_type": "video/mp4", "width": 720, "height": 1280, "link": "https://cdn.example/999.mp4"}],
        }]
    }
    dl_resp = MagicMock(status_code=200)
    dl_resp.__enter__.return_value = dl_resp
    dl_resp.iter_content.return_value = [b"\x00\x00\x00\x18ftypmp42" + b"X" * 2048]
    fake_session.get.side_effect = [search_resp, dl_resp]

    px = PexelsProvider("pexels_test_key", tmp_settings.cache_dir, db=tmp_db, session=fake_session)
    clip = px.search_and_download_vertical_clip("student desk", target_width=720)
    assert clip is not None
    assert clip["creator_name"] == "Test Creator"
    assert clip["license_verified"] is True


def test_cloud_autonomous_pauses_when_api_missing(tmp_settings, tmp_db):
    agent = AutonomousAgent(tmp_settings, tmp_db)
    out = agent.run_daily_cycle(date_override="2027-01-01", enforce_resource_limits=False)
    assert out["status"] == "PAUSED_WAITING_API"
    job = tmp_db.fetch_one("SELECT status FROM generation_jobs WHERE id = ?", (out["job_id"],))
    assert job["status"] == "PAUSED_WAITING_API"


def test_pipeline_pauses_when_ram_drops_below_critical(tmp_settings, tmp_db, monkeypatch):
    tmp_settings.critical_min_available_ram_mb = 400
    low_snap = ResourceSnapshot(7916.0, 250.0, 96.8, 50.0, 15000.0, 60.0)
    monkeypatch.setattr("core.resource_monitor.get_resource_snapshot", lambda *a, **kw: low_snap)
    pipe = ShortsPipeline(tmp_settings, tmp_db)
    with pytest.raises(JobPausedError) as exc_info:
        pipe.run(
            mode="manual",
            topic="RAM Guard Test",
            manual_script=SAMPLE_OFFLINE_SCRIPT,
            enforce_resource_limits=True,
        )
    assert exc_info.value.status == "PAUSED_RESOURCES"
    job = tmp_db.fetch_one("SELECT status FROM generation_jobs WHERE id = ?", (exc_info.value.job_id,))
    assert job["status"] == "PAUSED_RESOURCES"
