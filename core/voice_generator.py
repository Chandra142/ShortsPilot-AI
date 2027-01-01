"""Cloud-first pluggable Hindi narration manager with full-script quota optimization.

Default (`TTS_GENERATION_MODE=full_script`, `MAX_TTS_REQUESTS_PER_DAY=10`, `MAX_TTS_REQUESTS_PER_VIDEO=2`):
  - Sends the complete Hindi motivational script in **1 single Gemini TTS request**.
  - Falls back to at most **2 balanced narration chunks** only on non-quota synthesis errors.
  - Uses pure FFmpeg `silencedetect` to align scene boundaries to spoken pauses (`silence_aligned`),
    falling back transparently to proportional text-length timing (`estimated`) — zero Whisper/local AI.
  - Enforces per-model daily allowance and provider cooldown timestamps (`PAUSED_WAITING_QUOTA`) so
    exhausted models are never spammed.
  - Caches synthesized audio on disk in `cache/tts/` by SHA-256 signature.
  - Never silently substitutes legacy eSpeak NG or local neural TTS.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from config import Settings
from core.cost_guard import CostGuard
from core.scene_planner import SceneSpec
from core.security import sha256_text
from core.usage_tracker import UsageTracker
from database.db import Database
from providers.base_provider import (
    COOLDOWN_CATEGORIES,
    ErrorCategory,
    ProviderError,
    extract_quota_summary,
    format_duration_human,
)
from providers.cloud_tts_provider import (
    AzureSpeechTTSProvider,
    CloudTTSProvider,
    GeminiTTSProvider,
    GoogleCloudTTSProvider,
)
from providers.espeak_provider import EspeakNGProvider, measure_wav_duration
from providers.local_voice_provider import (
    align_scene_durations_with_silence,
    import_user_narration,
)


class CloudTTSUnavailableError(ProviderError):
    """Raised when no configured/authorized cloud Hindi TTS provider can synthesize audio."""

    def __init__(
        self,
        message: str,
        *,
        is_quota_error: bool = False,
        retry_after_seconds: Optional[int] = None,
        quota_summary: str = "",
    ):
        super().__init__(
            message,
            category=ErrorCategory.QUOTA_EXHAUSTED if is_quota_error else ErrorCategory.UNCONFIGURED,
            provider="tts",
            retryable=False,
            retry_after_seconds=retry_after_seconds,
        )
        self.is_quota_error = is_quota_error
        self.quota_summary = quota_summary or message


@dataclass
class VoiceSynthesisResult:
    narration_wav: Path
    scene_wavs: List[Path]
    scene_durations: List[float]
    total_duration: float
    provider_used: str
    timing_source: str  # measured | silence_aligned | estimated | user_provided
    notes: str = ""
    api_calls_made: int = 0
    cache_hits: int = 0


def concatenate_wavs_with_silence(
    wav_paths: List[Path],
    output_wav: Path,
    ffmpeg_path: str = "ffmpeg",
    sample_rate: int = 24000,
    silence_pad_sec: float = 0.0,
) -> float:
    output_wav = Path(output_wav)
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    if not wav_paths:
        raise ValueError("No WAV files provided to concatenate.")

    cmd: List[str] = [ffmpeg_path, "-y"]
    filter_parts: List[str] = []
    for idx, p in enumerate(wav_paths):
        cmd.extend(["-i", str(p)])
        pad = f",apad=pad_dur={silence_pad_sec:.2f}" if (silence_pad_sec > 0 and idx < len(wav_paths) - 1) else ""
        filter_parts.append(f"[{idx}:a]aformat=sample_rates={sample_rate}:channel_layouts=mono{pad}[a{idx}]")

    concat_inputs = "".join(f"[a{i}]" for i in range(len(wav_paths)))
    filter_graph = (
        ";".join(filter_parts)
        + f";{concat_inputs}concat=n={len(wav_paths)}:v=0:a=1[cat];"
        + "[cat]loudnorm=I=-16:TP=-1.5:LRA=11[out]"
    )
    cmd.extend(
        ["-filter_complex", filter_graph, "-map", "[out]", "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", "1", str(output_wav)]
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not output_wav.exists():
        raise RuntimeError(f"FFmpeg narration concat failed: {proc.stderr[-500:]}")
    return measure_wav_duration(output_wav)


def build_full_script_text(scenes: List[SceneSpec], language: str = "hi") -> str:
    """Join scene narration cleanly with sentence boundaries for natural single-request speech."""
    end_punct = "." if (language or "hi").strip().lower() == "en" else "।"
    parts: List[str] = []
    for s in scenes:
        t = (s.narration_hindi or "").strip()
        if not t:
            continue
        if not t.endswith(("।", "?", "!", ".", "—")):
            t += end_punct
        parts.append(t)
    return " ".join(parts).strip()


def split_scenes_into_two_chunks(scenes: List[SceneSpec]) -> Tuple[List[SceneSpec], List[SceneSpec]]:
    """Split scenes into two balanced halves by spoken character count (<= 2 TTS requests)."""
    if len(scenes) <= 1:
        return list(scenes), []
    lengths = [max(1, len((s.narration_hindi or "").strip())) for s in scenes]
    total = sum(lengths)
    best_idx = 1
    best_diff = total
    running = 0
    for i in range(1, len(scenes)):
        running += lengths[i - 1]
        diff = abs(total - 2 * running)
        if diff < best_diff:
            best_diff = diff
            best_idx = i
    return scenes[:best_idx], scenes[best_idx:]


def normalize_wav_loudness(src_wav: Path, dst_wav: Path, ffmpeg_path: str = "ffmpeg", sample_rate: int = 24000) -> float:
    return concatenate_wavs_with_silence([src_wav], dst_wav, ffmpeg_path=ffmpeg_path, sample_rate=sample_rate, silence_pad_sec=0.0)


class VoiceGenerator:
    """Synthesizes Hindi narration with full-script optimization, disk cache & per-model quota guards."""

    def __init__(
        self,
        settings: Settings,
        db: Optional[Database] = None,
        cloud_providers: Optional[Dict[str, CloudTTSProvider]] = None,
    ):
        self.settings = settings
        self.db = db
        self.cost_guard = CostGuard(settings, db) if db else None
        self.usage_tracker = UsageTracker(db) if db else None
        self.espeak = EspeakNGProvider(
            binary_path=settings.espeak_path,
            language=settings.tts_language,
            speed=settings.tts_speed,
            pitch=settings.tts_pitch,
            volume=settings.tts_volume,
        )
        if cloud_providers is not None:
            self.cloud_providers = cloud_providers
        else:
            eff_style = settings.gemini_tts_style
            if (settings.tts_language or "hi").strip().lower() == "en" and "hindi" in eff_style.lower():
                eff_style = eff_style.replace("Hindi", "English").replace("hindi", "English")
            providers: Dict[str, CloudTTSProvider] = {
                "gemini_tts": GeminiTTSProvider(
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_tts_model,
                    voice=settings.tts_voice,
                    style=eff_style,
                    timeout_seconds=settings.gemini_tts_timeout_seconds,
                ),
            }
            # Register secondary Gemini TTS candidate models (e.g. gemini-3.8-flash-tts) cleanly
            for fb_model in settings.tts_fallback_models:
                fb_clean = fb_model.strip()
                if fb_clean and fb_clean != settings.gemini_tts_model and fb_clean.startswith("gemini-"):
                    providers[f"gemini_tts:{fb_clean}"] = GeminiTTSProvider(
                        api_key=settings.gemini_api_key,
                        model=fb_clean,
                        voice=settings.tts_voice,
                        style=eff_style,
                        timeout_seconds=settings.gemini_tts_timeout_seconds,
                    )
            providers["azure_tts"] = AzureSpeechTTSProvider(
                subscription_key=settings.azure_speech_key,
                region=settings.azure_speech_region,
                voice=settings.azure_tts_voice,
            )
            providers["google_cloud_tts"] = GoogleCloudTTSProvider(
                api_key=settings.google_tts_api_key or settings.cloud_tts_api_key,
            )
            self.cloud_providers = providers

    @staticmethod
    def _cooldown_key(pname: str, model_id: str) -> str:
        return f"gemini_tts:{model_id}" if pname.startswith("gemini_tts") else pname

    @staticmethod
    def _log_provider_name(pname: str) -> str:
        return "gemini_tts" if pname.startswith("gemini_tts") else pname

    def get_cloud_status(self) -> List[Dict[str, object]]:
        statuses: List[Dict[str, object]] = []
        max_daily = int(
            (self.db.get_setting("max_tts_requests_per_day") if self.db else None)
            or self.settings.max_tts_requests_per_day
        )
        for pname, prov in self.cloud_providers.items():
            base_prov = self._log_provider_name(pname)
            model_id = prov.model_identifier()
            ckey = self._cooldown_key(pname, model_id)
            used_model = self.usage_tracker.count_tts_requests_today(model_prefix=model_id) if self.usage_tracker else 0
            cooldown_until = self.usage_tracker.is_in_cooldown(ckey) if self.usage_tracker else None
            decision_ok = True
            reason = "Ready" if prov.is_configured() else "Missing credentials"
            if prov.is_configured() and self.cost_guard is not None:
                dec = self.cost_guard.check_request(base_prov, model_id)
                decision_ok = dec.allowed
                reason = dec.reason
            if cooldown_until:
                decision_ok = False
                reason = f"Quota cooldown active until {cooldown_until}"
            elif prov.is_configured() and used_model >= max_daily:
                decision_ok = False
                reason = f"Daily app limit reached ({used_model}/{max_daily})"
            statuses.append(
                {
                    "provider": pname,
                    "base_provider": base_prov,
                    "configured": prov.is_configured(),
                    "permitted": prov.is_configured() and decision_ok,
                    "model_or_voice": model_id,
                    "used_today": used_model,
                    "daily_limit": max_daily,
                    "cooldown_until": cooldown_until,
                    "reason": reason,
                }
            )
        return statuses

    def _pick_cloud_chain(self, requested: str) -> List[str]:
        req = (requested or "gemini_tts").lower()
        if req in {"auto_cloud", "cloud", "gemini_tts"}:
            chain: List[str] = []
            if "gemini_tts" in self.cloud_providers:
                chain.append("gemini_tts")
            for k in self.cloud_providers:
                if k.startswith("gemini_tts:") and k not in chain:
                    chain.append(k)
            for opt in ("azure_tts", "google_cloud_tts"):
                if opt in self.cloud_providers and opt not in chain:
                    chain.append(opt)
            return chain
        if req in self.cloud_providers:
            return [req]
        # Allow matching explicit model key like "gemini-3.8-flash-tts"
        alt_key = f"gemini_tts:{req}"
        if alt_key in self.cloud_providers:
            return [alt_key]
        return []

    def _cache_path(self, pname: str, tts: CloudTTSProvider, text: str, mode_tag: str) -> Path:
        cache_dir = self.settings.cache_dir / "tts"
        cache_dir.mkdir(parents=True, exist_ok=True)
        base_prov = self._log_provider_name(pname)
        sig = f"{base_prov}|{tts.model_identifier()}|{getattr(tts, 'voice', '')}|{getattr(tts, 'style', '')}|{mode_tag}|{text.strip()}"
        return cache_dir / f"tts_{sha256_text(sig)[:24]}.wav"

    def _synthesize_one_cached(
        self,
        pname: str,
        tts: CloudTTSProvider,
        text: str,
        out_wav: Path,
        *,
        mode_tag: str,
        job_id: Optional[str],
        video_id: Optional[str],
        max_tts_daily: int,
        max_tts_video: int,
        max_retries: int,
    ) -> Tuple[float, bool, int]:
        """Returns (duration_seconds, was_cache_hit, outbound_attempts_made)."""
        base_prov = self._log_provider_name(pname)
        model_id = tts.model_identifier()
        ckey = self._cooldown_key(pname, model_id)
        cache_on = bool(self.settings.tts_audio_cache_enabled)
        cached_wav = self._cache_path(pname, tts, text, mode_tag)

        if cache_on and cached_wav.exists() and cached_wav.stat().st_size >= 512:
            shutil.copy2(cached_wav, out_wav)
            dur = measure_wav_duration(out_wav)
            if dur > 0.1:
                if self.usage_tracker is not None:
                    self.usage_tracker.record_attempt(
                        provider=base_prov, model=model_id, operation="tts_synthesis",
                        status="cached", is_cached_hit=True, job_id=job_id, video_id=video_id,
                    )
                return dur, True, 0

        if self.usage_tracker is not None:
            used_model = self.usage_tracker.count_tts_requests_today(model_prefix=model_id)
            if used_model >= max_tts_daily:
                raise ProviderError(
                    f"Daily TTS app allowance reached for {model_id} ({used_model}/{max_tts_daily}).",
                    category=ErrorCategory.QUOTA_EXHAUSTED,
                    provider=base_prov,
                    retryable=False,
                )
            budget_key = video_id or job_id
            if budget_key:
                used_vid = self.usage_tracker.count_tts_requests_for_video(budget_key)
                if used_vid >= max_tts_video:
                    raise ProviderError(
                        f"Per-video TTS request limit reached ({used_vid}/{max_tts_video}).",
                        category=ErrorCategory.QUOTA_EXHAUSTED,
                        provider=base_prov,
                        retryable=False,
                    )

        outbound = 0
        res = None
        for attempt_num in range(1, max_retries + 2):
            outbound += 1
            try:
                res = tts.synthesize(text, out_wav)
                break
            except ProviderError as synth_err:
                if self.usage_tracker is not None:
                    self.usage_tracker.record_attempt(
                        provider=base_prov, model=model_id, operation="tts_synthesis",
                        status="failed", attempt_number=attempt_num,
                        error_category=synth_err.category.value, error_message=synth_err.message,
                        http_status=synth_err.http_status, job_id=job_id, video_id=video_id,
                    )
                    # Record cooldown per TTS model using exact parsed retry delay!
                    if synth_err.category in COOLDOWN_CATEGORIES or synth_err.http_status == 429:
                        delay_s = synth_err.retry_after_seconds or (
                            self.settings.llm_cooldown_seconds if synth_err.category in COOLDOWN_CATEGORIES else 60
                        )
                        if synth_err.category == ErrorCategory.QUOTA_EXHAUSTED or synth_err.retry_after_seconds:
                            self.usage_tracker.mark_provider_failure(
                                ckey, synth_err.category.value, synth_err.message, cooldown_seconds=delay_s
                            )
                if synth_err.retryable and attempt_num <= max_retries:
                    wait_s = min(15.0, float(synth_err.retry_after_seconds or (2.0 * attempt_num)))
                    if wait_s <= 15.0:
                        time.sleep(wait_s)
                        continue
                raise

        assert res is not None
        if cache_on:
            shutil.copy2(out_wav, cached_wav)
        if self.usage_tracker is not None:
            self.usage_tracker.record_attempt(
                provider=base_prov, model=res.model_or_voice, operation="tts_synthesis",
                status="success", usage=res.usage, latency_ms=res.latency_ms,
                job_id=job_id, video_id=video_id,
                free_tier_confirmed=(
                    base_prov == "gemini_tts" and self.cost_guard.is_gemini_free_tier_confirmed()
                    if self.cost_guard else False
                ),
            )
            self.usage_tracker.mark_provider_success(ckey, res.latency_ms)
        return res.duration_seconds, False, outbound

    def synthesize_scenes(
        self,
        scenes: List[SceneSpec],
        work_dir: Path,
        *,
        provider: Optional[str] = None,
        generation_mode: Optional[str] = None,
        speed: Optional[int] = None,
        pitch: Optional[int] = None,
        volume: Optional[int] = None,
        user_audio_path: Optional[Path] = None,
        per_scene_audio_paths: Optional[List[Path]] = None,
        job_id: Optional[str] = None,
        video_id: Optional[str] = None,
    ) -> VoiceSynthesisResult:
        work_dir = Path(work_dir)
        audio_dir = work_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        chosen = (provider or self.settings.tts_provider or "gemini_tts").lower()
        gen_mode = (generation_mode or self.settings.tts_generation_mode or "full_script").lower()

        if per_scene_audio_paths:
            if len(per_scene_audio_paths) != len(scenes):
                raise ValueError("per_scene_audio_paths count must match scenes count.")
            scene_wavs: List[Path] = []
            durations: List[float] = []
            for idx, src in enumerate(per_scene_audio_paths, start=1):
                dst = audio_dir / f"scene_{idx:02d}.wav"
                dur = import_user_narration(src, dst, ffmpeg_path=self.settings.ffmpeg_path, max_mb=self.settings.max_upload_size_mb)
                scene_wavs.append(dst)
                durations.append(dur)
            narration_wav = work_dir / "narration.wav"
            total_dur = concatenate_wavs_with_silence(scene_wavs, narration_wav, self.settings.ffmpeg_path)
            return VoiceSynthesisResult(
                narration_wav=narration_wav, scene_wavs=scene_wavs, scene_durations=durations,
                total_duration=total_dur, provider_used="user_upload_per_scene", timing_source="measured",
                notes="User-provided per-scene narration WAVs measured directly.",
            )

        if user_audio_path is not None:
            narration_wav = work_dir / "narration.wav"
            total_dur = import_user_narration(
                user_audio_path, narration_wav, ffmpeg_path=self.settings.ffmpeg_path, max_mb=self.settings.max_upload_size_mb
            )
            durations, timing_src = align_scene_durations_with_silence(
                narration_wav, total_dur, [s.narration_hindi for s in scenes], ffmpeg_path=self.settings.ffmpeg_path
            )
            return VoiceSynthesisResult(
                narration_wav=narration_wav, scene_wavs=[], scene_durations=durations,
                total_duration=total_dur, provider_used="user_upload_full", timing_source=timing_src,
                notes=f"User-provided full-script audio aligned ({timing_src}); preview & approval required.",
            )

        # Explicit opt-in legacy offline eSpeak NG only!
        if chosen == "espeak":
            if not self.espeak.is_available():
                raise RuntimeError("Legacy eSpeak NG binary not found.")
            scene_wavs = []
            durations = []
            for s in scenes:
                out_wav = audio_dir / f"scene_{s.scene_number:02d}.wav"
                dur = self.espeak.synthesize(s.narration_hindi, out_wav, speed=speed, pitch=pitch, volume=volume)
                s.audio_path = str(out_wav)
                scene_wavs.append(out_wav)
                durations.append(dur)
            narration_wav = work_dir / "narration.wav"
            total_dur = concatenate_wavs_with_silence(scene_wavs, narration_wav, self.settings.ffmpeg_path, silence_pad_sec=0.18)
            measured_sum = sum(durations)
            if total_dur > measured_sum and len(durations) > 1:
                extra = (total_dur - measured_sum) / (len(durations) - 1)
                adjusted = [d + (extra if i < len(durations) - 1 else 0.0) for i, d in enumerate(durations)]
            else:
                adjusted = durations
            return VoiceSynthesisResult(
                narration_wav=narration_wav, scene_wavs=scene_wavs,
                scene_durations=[round(d, 3) for d in adjusted], total_duration=round(total_dur, 3),
                provider_used="espeak_legacy_opt_in", timing_source="measured",
                notes="Opt-in legacy offline eSpeak NG voice (synthetic formant speech).",
            )

        # Cloud-first TTS chain — NEVER silently substitute eSpeak NG!
        chain = self._pick_cloud_chain(chosen)
        reasons: List[str] = []
        any_quota_error = False
        min_retry_after: Optional[int] = None
        quota_summaries: List[str] = []

        max_tts_daily = int(
            (self.db.get_setting("max_tts_requests_per_day") if self.db else None)
            or self.settings.max_tts_requests_per_day
        )
        max_tts_video = int(
            (self.db.get_setting("max_tts_requests_per_video") if self.db else None)
            or self.settings.max_tts_requests_per_video
        )
        max_retries = max(0, min(1, int(self.settings.max_llm_retries)))  # Conservative to protect 10/day quota!

        for pname in chain:
            tts = self.cloud_providers[pname]
            base_prov = self._log_provider_name(pname)
            model_id = tts.model_identifier()
            ckey = self._cooldown_key(pname, model_id)
            if not tts.is_configured():
                reasons.append(f"{model_id}: missing credentials")
                continue

            if self.usage_tracker is not None:
                cooldown_until = self.usage_tracker.is_in_cooldown(ckey)
                if cooldown_until:
                    any_quota_error = True
                    # Compute remaining cooldown seconds cleanly
                    from datetime import datetime, timezone
                    try:
                        cd_dt = datetime.fromisoformat(cooldown_until)
                        rem = max(1, int((cd_dt - datetime.now(timezone.utc)).total_seconds()))
                        if min_retry_after is None or rem < min_retry_after:
                            min_retry_after = rem
                        msg = f"{model_id} in cooldown until {cooldown_until} ({format_duration_human(rem)} remaining)"
                    except ValueError:
                        msg = f"{model_id} in cooldown until {cooldown_until}"
                    reasons.append(msg)
                    quota_summaries.append(msg)
                    continue

            if self.cost_guard is not None:
                dec = self.cost_guard.check_request(base_prov, model_id)
                if not dec.allowed:
                    reasons.append(f"{model_id}: {dec.reason}")
                    if self.usage_tracker is not None:
                        self.usage_tracker.record_attempt(
                            provider=base_prov, model=model_id, operation="tts_synthesis",
                            status="blocked", error_category=ErrorCategory.BUDGET_EXCEEDED.value,
                            error_message=dec.reason, job_id=job_id, video_id=video_id,
                        )
                    continue

            try:
                if gen_mode == "full_script":
                    full_text = build_full_script_text(scenes, language=self.settings.tts_language)
                    raw_full = audio_dir / "full_raw.wav"
                    narration_wav = work_dir / "narration.wav"
                    try:
                        _, hit, calls = self._synthesize_one_cached(
                            pname, tts, full_text, raw_full,
                            mode_tag="full_script", job_id=job_id, video_id=video_id,
                            max_tts_daily=max_tts_daily, max_tts_video=max_tts_video, max_retries=max_retries,
                        )
                        total_dur = normalize_wav_loudness(raw_full, narration_wav, ffmpeg_path=self.settings.ffmpeg_path)
                        durs, timing_src = align_scene_durations_with_silence(
                            narration_wav, total_dur, [s.narration_hindi for s in scenes], ffmpeg_path=self.settings.ffmpeg_path
                        )
                        return VoiceSynthesisResult(
                            narration_wav=narration_wav, scene_wavs=[raw_full],
                            scene_durations=durs, total_duration=round(total_dur, 3),
                            provider_used=f"{base_prov}:{model_id}" if pname.startswith("gemini_tts:") else base_prov,
                            timing_source=timing_src,
                            notes=(
                                f"Full-script cloud TTS via {model_id} ({'cache hit' if hit else f'{calls} API call'}) "
                                f"• timing={timing_src}."
                            ),
                            api_calls_made=calls,
                            cache_hits=1 if hit else 0,
                        )
                    except ProviderError as full_err:
                        # On quota/429/auth errors, do NOT split into 2 chunks on the SAME exhausted model!
                        if full_err.category in COOLDOWN_CATEGORIES or full_err.http_status == 429:
                            raise
                        # Non-quota error (e.g. truncated/invalid full WAV): try 2 balanced chunks if budget allows!
                        chunk_a, chunk_b = split_scenes_into_two_chunks(scenes)
                        if not chunk_b or max_tts_video < 2:
                            raise
                        part1_wav = audio_dir / "chunk_01.wav"
                        part2_wav = audio_dir / "chunk_02.wav"
                        t1 = build_full_script_text(chunk_a, language=self.settings.tts_language)
                        t2 = build_full_script_text(chunk_b, language=self.settings.tts_language)
                        _, h1, c1 = self._synthesize_one_cached(
                            pname, tts, t1, part1_wav,
                            mode_tag="chunk2", job_id=job_id, video_id=video_id,
                            max_tts_daily=max_tts_daily, max_tts_video=max_tts_video, max_retries=0,
                        )
                        _, h2, c2 = self._synthesize_one_cached(
                            pname, tts, t2, part2_wav,
                            mode_tag="chunk2", job_id=job_id, video_id=video_id,
                            max_tts_daily=max_tts_daily, max_tts_video=max_tts_video, max_retries=0,
                        )
                        dur1 = measure_wav_duration(part1_wav)
                        dur2 = measure_wav_duration(part2_wav)
                        total_dur = concatenate_wavs_with_silence([part1_wav, part2_wav], narration_wav, self.settings.ffmpeg_path, silence_pad_sec=0.14)
                        d1s, src1 = align_scene_durations_with_silence(part1_wav, dur1, [s.narration_hindi for s in chunk_a], ffmpeg_path=self.settings.ffmpeg_path)
                        d2s, src2 = align_scene_durations_with_silence(part2_wav, dur2, [s.narration_hindi for s in chunk_b], ffmpeg_path=self.settings.ffmpeg_path)
                        extra = max(0.0, total_dur - (dur1 + dur2))
                        if extra > 0:
                            d1s[-1] = round(d1s[-1] + extra, 3)
                        combined_src = "silence_aligned" if (src1 == "silence_aligned" and src2 == "silence_aligned") else "estimated"
                        return VoiceSynthesisResult(
                            narration_wav=narration_wav, scene_wavs=[part1_wav, part2_wav],
                            scene_durations=d1s + d2s, total_duration=round(total_dur, 3),
                            provider_used=f"{base_prov}:{model_id}" if pname.startswith("gemini_tts:") else base_prov,
                            timing_source=combined_src,
                            notes=f"2-chunk cloud TTS fallback via {model_id} ({c1 + c2} API calls, {(1 if h1 else 0) + (1 if h2 else 0)} cache hits) • timing={combined_src}.",
                            api_calls_made=c1 + c2,
                            cache_hits=(1 if h1 else 0) + (1 if h2 else 0),
                        )

                # Optional explicit per-scene legacy mode
                scene_wavs = []
                durations = []
                total_calls = 0
                hits = 0
                for s in scenes:
                    out_wav = audio_dir / f"scene_{s.scene_number:02d}.wav"
                    dur, hit, calls = self._synthesize_one_cached(
                        pname, tts, s.narration_hindi, out_wav,
                        mode_tag="per_scene", job_id=job_id, video_id=video_id,
                        max_tts_daily=max_tts_daily, max_tts_video=max_tts_video, max_retries=max_retries,
                    )
                    s.audio_path = str(out_wav)
                    scene_wavs.append(out_wav)
                    durations.append(dur)
                    total_calls += calls
                    hits += 1 if hit else 0
                narration_wav = work_dir / "narration.wav"
                total_dur = concatenate_wavs_with_silence(scene_wavs, narration_wav, self.settings.ffmpeg_path, silence_pad_sec=0.14)
                measured_sum = sum(durations)
                if total_dur > measured_sum and len(durations) > 1:
                    extra = (total_dur - measured_sum) / (len(durations) - 1)
                    adjusted = [d + (extra if i < len(durations) - 1 else 0.0) for i, d in enumerate(durations)]
                else:
                    adjusted = durations
                return VoiceSynthesisResult(
                    narration_wav=narration_wav, scene_wavs=scene_wavs,
                    scene_durations=[round(d, 3) for d in adjusted], total_duration=round(total_dur, 3),
                    provider_used=base_prov, timing_source="measured",
                    notes=f"Per-scene TTS via {model_id} ({total_calls} API calls, {hits} cache hits).",
                    api_calls_made=total_calls, cache_hits=hits,
                )

            except ProviderError as exc:
                if exc.category == ErrorCategory.QUOTA_EXHAUSTED or exc.http_status == 429:
                    any_quota_error = True
                    qsum = extract_quota_summary(exc.message)
                    quota_summaries.append(qsum)
                    if exc.retry_after_seconds is not None:
                        if min_retry_after is None or exc.retry_after_seconds < min_retry_after:
                            min_retry_after = exc.retry_after_seconds
                    reasons.append(qsum)
                else:
                    reasons.append(f"{model_id}: {exc.message}")
                continue

        summary = "; ".join(quota_summaries) if quota_summaries else " | ".join(reasons)
        raise CloudTTSUnavailableError(
            "No cloud Hindi TTS provider is currently available/within quota "
            "(job paused; legacy eSpeak NG not substituted automatically): " + summary,
            is_quota_error=any_quota_error,
            retry_after_seconds=min_retry_after,
            quota_summary=summary,
        )

    def preview_voice(self, text: str, output_wav: Path, speed: Optional[int] = None) -> float:
        chosen = (self.settings.tts_provider or "gemini_tts").lower()
        if chosen == "espeak":
            return self.espeak.synthesize(text, output_wav, speed=speed)
        for pname in self._pick_cloud_chain(chosen):
            tts = self.cloud_providers[pname]
            if not tts.is_configured():
                continue
            if self.cost_guard and not self.cost_guard.check_request(self._log_provider_name(pname), tts.model_identifier()).allowed:
                continue
            return tts.synthesize(text, output_wav).duration_seconds
        raise CloudTTSUnavailableError("No cloud Hindi TTS provider configured/permitted for preview.")
