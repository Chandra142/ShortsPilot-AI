"""Cloud-first unified end-to-end Shorts generation pipeline.

Shared by CLI, worker, autonomous agent, and Streamlit dashboard.
Enforces continuous mid-pipeline RAM/disk monitoring and pauses jobs cleanly
into `PAUSED_WAITING_API` or `PAUSED_RESOURCES` instead of silently substituting
low-quality offline templates or robotic voices.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

from config import Settings
from core.audio_mixer import find_verified_music_track, mix_narration_and_music
from core.duplicate_detector import DuplicateCheckResult
from core.feedback_engine import FeedbackEngine
from core.footage_manager import FootageManager, ResourceGuardError, VisualAssetsUnavailableError
from core.series_manager import SeriesManager
from core.job_manager import JobManager
from core.llm_router import CloudProvidersUnavailableError, LLMRouter
from core.metadata_generator import build_metadata, write_metadata_files
from core.prompt_manager import PromptManager
from core.quality_checker import QualityChecker, QualityReport
from core.resource_monitor import PeakResourceTracker, check_critical_thresholds, check_thresholds
from core.scene_planner import ScenePlanner
from core.script_generator import GeneratedScriptRecord, ScriptGenerator
from core.script_validator import validate_script
from core.security import sha256_file
from core.subtitle_generator import generate_subtitles
from core.topic_generator import TopicGenerator
from core.video_editor import VideoEditor
from core.voice_generator import CloudTTSUnavailableError, VoiceGenerator
from database.db import Database, new_id, utc_now_iso


@dataclass
class PipelineResult:
    video_id: str
    job_id: str
    script_id: str
    output_dir: Path
    final_video_path: Path
    cover_path: Path
    quality_report: QualityReport
    generation_report: Dict[str, Any]
    warnings: List[str] = field(default_factory=list)


class GenerationCancelled(RuntimeError):
    pass


class JobPausedError(RuntimeError):
    """Raised when a job is cleanly paused for API availability or hardware protection."""

    def __init__(self, status: str, reason: str, job_id: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason
        self.job_id = job_id


class ShortsPipeline:
    """Executes all stages sequentially with continuous RAM/disk safety guards."""

    def __init__(self, settings: Settings, db: Database, router: Optional[LLMRouter] = None):
        self.settings = settings
        self.db = db
        self.settings.ensure_directories()
        self.prompt_manager = PromptManager(settings.prompts_dir, settings.llm_input_token_budget)
        self.router = router or LLMRouter(settings, db)
        self.topics = TopicGenerator(db, self.prompt_manager)
        self.scripts = ScriptGenerator(db, self.router, self.prompt_manager)
        self.planner = ScenePlanner(db)
        self.voice = VoiceGenerator(settings, db=db)
        self.footage = FootageManager(settings, db)
        self.editor = VideoEditor(settings)
        self.qc = QualityChecker(settings)
        self.jobs = JobManager(db)

    def _check_cancel(self, job_id: str) -> None:
        if self.jobs.is_cancel_requested(job_id):
            raise GenerationCancelled("Job cancelled by user request.")

    def _check_resources(self, enforce: bool, warnings: List[str]) -> None:
        if not enforce:
            return
        safe, reason, _ = check_critical_thresholds(
            critical_min_available_ram_mb=self.settings.critical_min_available_ram_mb,
            min_free_disk_mb=self.settings.min_free_disk_mb,
            target_dir=self.settings.output_dir,
        )
        if not safe:
            raise ResourceGuardError(reason)
        ok, warn_list, _ = check_thresholds(
            min_available_ram_mb=self.settings.min_available_ram_mb,
            critical_min_available_ram_mb=self.settings.critical_min_available_ram_mb,
            min_free_disk_mb=self.settings.min_free_disk_mb,
            target_dir=self.settings.output_dir,
        )
        if not ok:
            for w in warn_list:
                if w not in warnings:
                    warnings.append(w)

    def _local_date_str(self) -> str:
        try:
            tz = ZoneInfo(self.settings.timezone)
        except Exception:
            tz = ZoneInfo("UTC")
        return datetime.now(tz).strftime("%Y-%m-%d")

    def run(
        self,
        *,
        mode: str = "manual",
        topic: str = "",
        category: str = "student_motivation",
        topic_id: Optional[str] = None,
        manual_script: Optional[str] = None,
        preferred_provider: Optional[str] = None,
        allow_template: Optional[bool] = None,
        tts_provider: Optional[str] = None,
        visual_source: Optional[str] = None,
        allow_procedural_fallback: Optional[bool] = None,
        tts_speed: Optional[int] = None,
        tts_pitch: Optional[int] = None,
        use_music: Optional[bool] = None,
        music_path: Optional[Path] = None,
        user_audio_path: Optional[Path] = None,
        existing_job_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        progress_cb: Optional[Callable[[str, float, str], None]] = None,
        enforce_resource_limits: bool = True,
        preview_mode: bool = False,
        series_id: Optional[str] = None,
        part_number: Optional[int] = None,
        total_parts: Optional[int] = None,
        parent_script_text: str = "",
        series_context: Optional[Dict[str, Any]] = None,
        strategy_context: str = "",
        experiment_variant: Optional[Dict[str, str]] = None,
        subtopic: str = "",
        visual_style: str = "cinematic_warm",
        language: Optional[str] = None,
    ) -> PipelineResult:
        eff_lang = "en" if ((language or self.settings.tts_language or "hi").strip().lower() == "en") else "hi"
        started_iso = utc_now_iso()
        t0 = time.perf_counter()
        warnings: List[str] = []
        effective_visual = visual_source or self.settings.visual_provider
        effective_tts = tts_provider or self.settings.tts_provider

        existing_script_id: Optional[str] = None
        existing_work_dir: Optional[Path] = None
        if existing_job_id:
            job_id = existing_job_id
            job = self.jobs.get_job(job_id)
            if job:
                existing_script_id = job.get("script_id") or None
                saved_out = (job.get("output_dir") or "").strip()
                if saved_out and Path(saved_out).exists() and "work_" in Path(saved_out).name:
                    existing_work_dir = Path(saved_out)
                if job["status"] in {"QUEUED", "PAUSED_WAITING_API", "PAUSED_WAITING_QUOTA", "PAUSED_RESOURCES"}:
                    saved_tts = json.loads(job.get("params_json") or "{}").get("tts_provider")
                    switching_tts = bool(tts_provider and tts_provider != saved_tts)
                    if job["status"] != "QUEUED":
                        requeued = self.jobs.retry_job(job_id, force=bool(user_audio_path or switching_tts))
                        if not requeued:
                            raise JobPausedError(
                                job["status"],
                                job.get("retry_reason") or job.get("error_message") or "Job cooldown still active.",
                                job_id,
                            )
                    self.jobs.claim_specific_job(job_id)
        else:
            job = self.jobs.create_job(
                mode=mode,
                topic_text=topic,
                category=category or "auto",
                params={
                    "visual_source": effective_visual,
                    "tts_provider": effective_tts,
                    "preferred_provider": preferred_provider or "auto",
                },
                idempotency_key=idempotency_key,
            )
            job_id = job["id"]
            if job["status"] == "QUEUED":
                self.jobs.claim_specific_job(job_id)

        if existing_work_dir is not None:
            work_dir = existing_work_dir
            video_id = work_dir.name.removeprefix("work_") if work_dir.name.startswith("work_") else new_id("vid")
        else:
            video_id = new_id("vid")
            work_dir = self.settings.temp_dir / f"work_{video_id}"
        work_dir.mkdir(parents=True, exist_ok=True)
        final_dir = self.settings.output_dir / self._local_date_str() / video_id
        preserve_work_dir = False
        checkpoint_stage = "start"

        def _notify(stage: str, pct: float, msg: str) -> None:
            self.jobs.heartbeat(job_id, pct)
            self.db.log_event(msg, "INFO", stage, job_id)
            if progress_cb:
                progress_cb(stage, pct, msg)

        with PeakResourceTracker(interval_seconds=0.5, target_dir=self.settings.output_dir) as tracker:
            try:
                # Continuous pre-flight check (never silently ignored when enforce_resource_limits=True!)
                self._check_resources(enforce_resource_limits, warnings)

                # STAGE 1: Script & Content Package (reuses saved checkpoint script on resume -> 0 LLM calls!)
                self._check_cancel(job_id)
                reused_script = None
                if existing_script_id and not (manual_script and manual_script.strip()):
                    srow = self.db.fetch_one("SELECT * FROM scripts WHERE id = ?", (existing_script_id,))
                    if srow and (srow.get("body") or "").strip():
                        pkg = json.loads(srow.get("content_package_json") or "{}")
                        reused_script = GeneratedScriptRecord(
                            script_id=srow["id"],
                            topic=srow["topic_text"],
                            category=srow["category"],
                            script_hindi=srow["body"],
                            provider=srow["provider"],
                            model=srow["model"],
                            content_package=pkg,
                            validation=validate_script(srow["body"], language=eff_lang),
                            duplicate=DuplicateCheckResult(
                                script_hash=str(srow.get("script_hash") or ""),
                                is_exact_duplicate=False,
                                is_near_duplicate=bool(srow.get("duplicate_flagged")),
                                max_similarity=float(srow.get("similarity_score") or 0.0),
                            ),
                        )
                if reused_script is not None:
                    _notify("GENERATING_SCRIPT", 22.0, f"Reusing checkpoint script {reused_script.script_id} (0 LLM calls)...")
                    script_rec = reused_script
                elif manual_script and manual_script.strip():
                    _notify("GENERATING_SCRIPT", 10.0, "Validating manual Hindi script...")
                    script_rec = self.scripts.save_manual_script(
                        script_hindi=manual_script,
                        topic=topic or ("Manual English Short" if eff_lang == "en" else "Manual Hindi Short"),
                        category=category,
                        topic_id=topic_id,
                        language=eff_lang,
                    )
                else:
                    _notify("GENERATING_SCRIPT", 10.0, "Generating or validating Hindi script...")
                    if not topic:
                        picked = self.topics.select_next_topic(
                            [category] if category and category != "auto" else None
                        )
                        topic = picked["title"]
                        category = picked["category"]
                        topic_id = picked["id"]
                    eff_strategy_ctx = strategy_context
                    if not eff_strategy_ctx and self.settings.audience_learning_enabled:
                        eff_strategy_ctx = FeedbackEngine(self.db).build_strategy_context(
                            category=category,
                            series_context=series_context,
                            experiment_variant=experiment_variant,
                        )
                    script_rec = self.scripts.generate_package(
                        topic=topic,
                        category=category,
                        topic_id=topic_id,
                        preferred_provider=preferred_provider,
                        job_id=job_id,
                        video_id=video_id,
                        allow_template=allow_template,
                        series_id=series_id,
                        part_number=part_number,
                        total_parts=total_parts,
                        parent_script_text=parent_script_text,
                        strategy_context=eff_strategy_ctx,
                        language=eff_lang,
                    )
                if not script_rec.validation.valid:
                    raise ValueError("Invalid script: " + "; ".join(script_rec.validation.errors))
                warnings.extend(script_rec.validation.warnings)
                if script_rec.used_fallback:
                    warnings.append(f"LLM fallback used ({script_rec.provider}): {script_rec.fallback_reason}")
                if script_rec.duplicate.is_near_duplicate:
                    warnings.append(
                        f"Similarity warning ({script_rec.duplicate.max_similarity:.0%}) against earlier script {script_rec.duplicate.matched_script_id}."
                    )
                if topic_id:
                    self.topics.mark_topic_used(topic_id)
                checkpoint_stage = "script"
                self.jobs.transition(job_id, "PLANNING_SCENES", progress_pct=25.0, script_id=script_rec.script_id, checkpoint_stage="script", output_dir=str(work_dir))

                # STAGE 2: Scene Planning
                self._check_cancel(job_id)
                _notify("PLANNING_SCENES", 28.0, "Planning scenes and Devanagari caption chunks...")
                llm_scenes = (script_rec.content_package or {}).get("scenes") or None
                scenes = self.planner.build_scenes(script_rec.script_hindi, llm_scenes=llm_scenes)
                checkpoint_stage = "scenes"
                self.jobs.transition(job_id, "GENERATING_VOICE", progress_pct=35.0, checkpoint_stage="scenes")

                # STAGE 3: Cloud Hindi Voice Synthesis (full-script default = 1 API call/video!)
                self._check_cancel(job_id)
                self._check_resources(enforce_resource_limits, warnings)
                _notify("GENERATING_VOICE", 40.0, f"Generating Hindi narration (provider={effective_tts}, mode={self.settings.tts_generation_mode})...")
                voice_res = self.voice.synthesize_scenes(
                    scenes,
                    work_dir,
                    provider=effective_tts,
                    speed=tts_speed,
                    pitch=tts_pitch,
                    user_audio_path=user_audio_path,
                    job_id=job_id,
                    video_id=video_id,
                )
                self.planner.apply_measured_durations(
                    scenes, voice_res.scene_durations, timing_source=voice_res.timing_source
                )
                if voice_res.timing_source in {"estimated", "silence_aligned"}:
                    warnings.append(
                        f"Timing source is '{voice_res.timing_source}' (not per-scene exact). Preview & approve caption sync before publishing."
                    )
                checkpoint_stage = "voice"
                self.jobs.transition(job_id, "COLLECTING_VISUALS", progress_pct=55.0, checkpoint_stage="voice", timing_source=voice_res.timing_source)

                # STAGE 4: Cloud Visual Asset Collection (Pexels primary)
                self._check_cancel(job_id)
                self._check_resources(enforce_resource_limits, warnings)
                _notify("COLLECTING_VISUALS", 58.0, f"Collecting scene visuals (mode={effective_visual})...")
                sources = self.footage.collect_for_scenes(
                    scenes,
                    work_dir,
                    source_mode=effective_visual,
                    seed=abs(hash(video_id)) % 10000,
                    allow_procedural_fallback=allow_procedural_fallback,
                    enforce_resource_limits=enforce_resource_limits,
                )
                self.jobs.transition(job_id, "RENDERING", progress_pct=66.0)

                # STAGE 5: Subtitles, Audio Mix, Low-Memory Sequential FFmpeg Rendering
                self._check_cancel(job_id)
                self._check_resources(enforce_resource_limits, warnings)
                _notify("RENDERING", 68.0, "Generating Devanagari SRT/ASS subtitles...")
                srt_path, ass_path, caption_events, font_used = generate_subtitles(
                    scenes,
                    work_dir,
                    video_width=self.settings.video_width,
                    video_height=self.settings.video_height,
                    fonts_dir=self.settings.assets_dir / "fonts",
                    preferred_font_name=self.settings.subtitle_font_name,
                    font_size=self.settings.subtitle_font_size,
                    highlight_color_hex=self.settings.subtitle_highlight_color,
                    max_total_duration=voice_res.total_duration,
                    sources=sources,
                )

                music_enabled = self.settings.background_music_enabled if use_music is None else use_music
                chosen_music = find_verified_music_track(self.settings.assets_dir / "music", music_path) if music_enabled else None
                mixed_audio, music_mixed = mix_narration_and_music(
                    voice_res.narration_wav,
                    work_dir / "mixed_audio.m4a",
                    music_path=chosen_music,
                    music_volume=self.settings.background_music_volume,
                    ffmpeg_path=self.settings.ffmpeg_path,
                )
                if music_enabled and not music_mixed:
                    warnings.append("Background music requested but no verified track found; rendered narration only.")

                def _scene_prog(done: int, total: int) -> None:
                    self._check_cancel(job_id)
                    # Mid-render continuous RAM & disk safety guard before and after each scene!
                    self._check_resources(enforce_resource_limits, warnings)
                    pct = 72.0 + (16.0 * (done / max(1, total)))
                    _notify("RENDERING", pct, f"Rendered scene {done}/{total}")

                scene_clips = self.editor.render_all_scenes(
                    scenes, sources, work_dir, on_progress=_scene_prog, preview_mode=preview_mode, reuse_existing=True
                )
                self._check_resources(enforce_resource_limits, warnings)
                silent_video = self.editor.concatenate_scenes(scene_clips, work_dir / "silent_concat.mp4")

                final_video_tmp = work_dir / "final_video.mp4"
                self.editor.finalize_video(
                    silent_video,
                    mixed_audio,
                    ass_path,
                    final_video_tmp,
                    fonts_dir=self.settings.assets_dir / "fonts",
                    total_duration=voice_res.total_duration,
                )

                # Metadata + Cover
                llm_meta = (script_rec.content_package or {}).get("youtube_metadata") or None
                metadata = build_metadata(
                    topic=script_rec.topic,
                    category=script_rec.category,
                    script_hindi=script_rec.script_hindi,
                    llm_metadata=llm_meta,
                    sources=sources,
                    tts_provider=voice_res.provider_used,
                    script_provider=script_rec.provider,
                    language=eff_lang,
                )
                if part_number and total_parts and f"part {part_number}" not in metadata["title"].lower():
                    suffix = f" | Part {part_number}"
                    metadata["title"] = (metadata["title"][: 100 - len(suffix)] + suffix).strip()
                # Clean cover frame from silent_video (no duplicate burned subtitle at bottom!)
                mid_frame = work_dir / "cover_base.png"
                self.editor.extract_frame(silent_video, min(2.0, max(0.3, voice_res.total_duration * 0.1)), mid_frame)
                cover_tmp = work_dir / "cover.png"
                self.editor.create_cover_image(mid_frame, cover_tmp, metadata["thumbnail_text"])

                self.jobs.transition(job_id, "CHECKING_QUALITY", progress_pct=92.0)
                _notify("CHECKING_QUALITY", 93.0, "Running 19-point FFprobe & decode quality check...")
                preview_dir_tmp = work_dir / "preview_frames"
                q_report = self.qc.validate(
                    final_video_tmp,
                    caption_events=caption_events,
                    sources=sources,
                    duplicate_flagged=script_rec.duplicate.is_near_duplicate,
                    preview_dir=preview_dir_tmp,
                )

                # Atomic output packaging
                staging_dir = final_dir.parent / f".staging_{video_id}"
                staging_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(final_video_tmp, staging_dir / "final_video.mp4")
                shutil.copy2(voice_res.narration_wav, staging_dir / "narration.wav")
                shutil.copy2(srt_path, staging_dir / "subtitles.srt")
                shutil.copy2(ass_path, staging_dir / "subtitles.ass")
                shutil.copy2(cover_tmp, staging_dir / "cover.png")
                (staging_dir / "script.txt").write_text(script_rec.script_hindi + "\n", encoding="utf-8")
                self.planner.write_scene_plan_json(scenes, staging_dir / "scene_plan.json")
                write_metadata_files(metadata, staging_dir)
                (staging_dir / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2), encoding="utf-8")
                if preview_dir_tmp.exists():
                    shutil.copytree(preview_dir_tmp, staging_dir / "preview_frames", dirs_exist_ok=True)

                q_report.preview_frames = [str(final_dir / "preview_frames" / Path(p).name) for p in q_report.preview_frames]
                self.qc.write_report(q_report, staging_dir / "quality_report.json")

                elapsed_sec = round(time.perf_counter() - t0, 2)
                peak_stats = tracker.summary()
                checksums = {
                    "final_video.mp4": sha256_file(staging_dir / "final_video.mp4"),
                    "narration.wav": sha256_file(staging_dir / "narration.wav"),
                }
                gen_report = {
                    "video_id": video_id,
                    "job_id": job_id,
                    "script_id": script_rec.script_id,
                    "operating_mode": self.settings.operating_mode,
                    "topic": script_rec.topic,
                    "category": script_rec.category,
                    "language": eff_lang,
                    "script_provider": script_rec.provider,
                    "llm_model": script_rec.model,
                    "tts_provider": voice_res.provider_used,
                    "subtitle_font": font_used,
                    "timing_source": voice_res.timing_source,
                    "visual_providers": sorted({s["source_provider"] for s in sources}),
                    "background_music_mixed": music_mixed,
                    "started_at": started_iso,
                    "completed_at": utc_now_iso(),
                    "processing_seconds": elapsed_sec,
                    "actual_duration_seconds": round(voice_res.total_duration, 3),
                    "rendering_settings": {
                        "width": self.settings.video_width,
                        "height": self.settings.video_height,
                        "fps": self.settings.video_fps,
                        "threads": self.settings.ffmpeg_threads,
                    },
                    "resource_usage": peak_stats,
                    "warnings": warnings,
                    "checksums_sha256": checksums,
                    "quality_status": q_report.overall_status,
                }
                (staging_dir / "generation_report.json").write_text(json.dumps(gen_report, ensure_ascii=False, indent=2), encoding="utf-8")

                final_dir.parent.mkdir(parents=True, exist_ok=True)
                if final_dir.exists():
                    shutil.rmtree(final_dir)
                staging_dir.replace(final_dir)

                final_mp4 = final_dir / "final_video.mp4"
                final_cover = final_dir / "cover.png"
                now_iso = utc_now_iso()
                story_fmt = (
                    f"{total_parts}_part_series" if (series_id and total_parts and total_parts >= 2) else "standalone"
                )
                opening_hook = str((script_rec.content_package or {}).get("hook") or "")[:300]
                emo_tone = str((scenes[0].mood if scenes else "") or "motivational")
                voice_cfg = f"{voice_res.provider_used}:{self.settings.tts_voice}"
                exp_id = (experiment_variant or {}).get("experiment_id")
                exp_var = (experiment_variant or {}).get("variant")
                self.db.execute(
                    """
                    INSERT INTO videos (
                        id, job_id, script_id, topic_text, category, title, description,
                        hashtags_json, keywords_json, thumbnail_text, status, output_dir,
                        video_path, cover_path, narration_path, srt_path, ass_path,
                        duration_seconds, file_size_bytes, width, height, fps,
                        script_provider, llm_model, tts_provider, visual_providers_json,
                        quality_status, quality_report_json, metadata_json, sources_json,
                        series_id, part_number, total_parts,
                        subtopic, opening_hook, story_format, emotional_tone, voice_config, visual_style,
                        experiment_id, experiment_variant,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'READY_FOR_REVIEW', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        video_id, job_id, script_rec.script_id, script_rec.topic, script_rec.category,
                        metadata["title"], metadata["description"],
                        json.dumps(metadata["hashtags"], ensure_ascii=False),
                        json.dumps(metadata["keywords"], ensure_ascii=False),
                        metadata["thumbnail_text"],
                        str(final_dir), str(final_mp4), str(final_cover),
                        str(final_dir / "narration.wav"), str(final_dir / "subtitles.srt"),
                        str(final_dir / "subtitles.ass"),
                        q_report.ffprobe_summary.get("duration_seconds", voice_res.total_duration),
                        final_mp4.stat().st_size,
                        q_report.ffprobe_summary.get("width", self.settings.video_width),
                        q_report.ffprobe_summary.get("height", self.settings.video_height),
                        q_report.ffprobe_summary.get("fps", self.settings.video_fps),
                        script_rec.provider, script_rec.model, voice_res.provider_used,
                        json.dumps(gen_report["visual_providers"]),
                        q_report.overall_status,
                        json.dumps(q_report.to_dict(), ensure_ascii=False),
                        json.dumps(metadata, ensure_ascii=False),
                        json.dumps(sources, ensure_ascii=False),
                        series_id, part_number, total_parts,
                        subtopic, opening_hook, story_fmt, emo_tone, voice_cfg, visual_style,
                        exp_id, exp_var,
                        now_iso, now_iso,
                    ),
                )
                # Update modern video_series/series_episodes tracking or legacy series_queue
                if series_id and part_number and total_parts:
                    modern_ser = self.db.fetch_one("SELECT id FROM video_series WHERE id = ?", (series_id,))
                    if modern_ser:
                        SeriesManager(self.db, max_episodes=self.settings.max_series_episodes).mark_episode_generated(
                            series_id=series_id,
                            episode_number=part_number,
                            video_id=video_id,
                            script_id=script_rec.script_id,
                            script_summary=script_rec.script_hindi[:450],
                        )
                    elif part_number == 1 and total_parts == 2:
                        existing_p2 = self.db.fetch_one(
                            "SELECT id FROM series_queue WHERE series_id = ? AND part_number = 2", (series_id,)
                        )
                        if not existing_p2:
                            self.db.execute(
                                """
                                INSERT INTO series_queue (
                                    id, series_id, part_number, total_parts, parent_video_id, parent_script_id,
                                    parent_script_summary, topic_text, category, status, created_at, updated_at
                                ) VALUES (?, ?, 2, 2, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
                                """,
                                (
                                    new_id("serq"), series_id, video_id, script_rec.script_id,
                                    script_rec.script_hindi[:450], script_rec.topic, script_rec.category,
                                    now_iso, now_iso,
                                ),
                            )
                self.planner.save_scenes(script_rec.script_id, scenes, video_id=video_id)
                for src in sources:
                    self.db.execute(
                        "INSERT INTO asset_usage (asset_id, video_id, scene_number, used_at) VALUES (?, ?, ?, ?)",
                        (src["asset_id"], video_id, src["scene_number"], now_iso),
                    )

                self.jobs.transition(
                    job_id,
                    "READY_FOR_REVIEW",
                    progress_pct=100.0,
                    video_id=video_id,
                    output_dir=str(final_dir),
                    peak_ram_mb=peak_stats.get("peak_combined_rss_mb", 0.0),
                )
                _notify("READY_FOR_REVIEW", 100.0, f"Completed {video_id} ({q_report.overall_status}) in {elapsed_sec}s.")
                return PipelineResult(
                    video_id=video_id,
                    job_id=job_id,
                    script_id=script_rec.script_id,
                    output_dir=final_dir,
                    final_video_path=final_mp4,
                    cover_path=final_cover,
                    quality_report=q_report,
                    generation_report=gen_report,
                    warnings=warnings,
                )

            except (CloudProvidersUnavailableError, CloudTTSUnavailableError, VisualAssetsUnavailableError) as exc:
                msg = str(exc)
                is_quota = isinstance(exc, CloudTTSUnavailableError) and exc.is_quota_error
                retry_sec = getattr(exc, "retry_after_seconds", None) if is_quota else None
                next_retry_iso = (
                    (datetime.now(timezone.utc) + timedelta(seconds=retry_sec)).isoformat(timespec="seconds")
                    if retry_sec
                    else ""
                )
                target_state = "PAUSED_WAITING_QUOTA" if is_quota else "PAUSED_WAITING_API"
                reason_text = exc.quota_summary if is_quota else msg[:400]
                self.jobs.transition(
                    job_id,
                    target_state,
                    error_message=msg,
                    output_dir=str(work_dir),
                    next_retry_at=next_retry_iso if is_quota else "",
                    retry_reason=reason_text,
                    checkpoint_stage=checkpoint_stage,
                )
                self.db.log_event(
                    f"Job paused ({target_state}, checkpoint={checkpoint_stage}): {reason_text}",
                    "WARNING",
                    target_state,
                    job_id,
                )
                preserve_work_dir = True
                raise JobPausedError(target_state, msg, job_id) from exc

            except ResourceGuardError as exc:
                msg = str(exc)
                self.jobs.transition(job_id, "PAUSED_RESOURCES", error_message=msg, output_dir=str(work_dir))
                self.db.log_event(f"Job paused due to critical resource threshold: {msg}", "WARNING", "PAUSED_RESOURCES", job_id)
                preserve_work_dir = True
                raise JobPausedError("PAUSED_RESOURCES", msg, job_id) from exc

            except GenerationCancelled as exc:
                self.jobs.transition(job_id, "CANCELLED", error_message=str(exc))
                self.db.log_event(str(exc), "WARNING", "CANCELLED", job_id)
                raise

            except Exception as exc:
                self.jobs.transition(job_id, "FAILED", error_message=str(exc))
                self.db.log_event(f"Pipeline failed: {exc}", "ERROR", "FAILED", job_id)
                raise

            finally:
                if not preserve_work_dir:
                    shutil.rmtree(work_dir, ignore_errors=True)
