"""ShortsPilot AI cloud-first CLI (shares core pipeline with dashboard)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from config import load_settings
from core.agent import AutonomousAgent
from core.job_manager import JobManager
from core.llm_router import LLMRouter
from core.pipeline import JobPausedError, ShortsPipeline
from core.quality_checker import QualityChecker
from core.recovery_manager import cleanup_temp_and_cache, recover_system_state
from core.resource_monitor import get_resource_snapshot
from core.script_generator import SAMPLE_OFFLINE_SCRIPT
from core.security import register_secrets
from core.voice_generator import VoiceGenerator
from database.db import Database
from providers.pexels_provider import PexelsProvider
from providers.wikimedia_provider import WikimediaCommonsProvider
from scripts.backup import create_backup
from scripts.benchmark import run_benchmark
from scripts.doctor import print_report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shortspilot",
        description="ShortsPilot AI — Cloud-First Hindi YouTube Shorts Automation Agent CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Run cloud-first environment diagnostics")
    demo = sub.add_parser("demo", help="Generate a sample Short (cloud default; --offline-demo for opt-in local smoke test)")
    demo.add_argument("--offline-demo", action="store_true", help="Explicitly run offline legacy eSpeak + procedural smoke demo")

    gen = sub.add_parser("generate", help="Generate a complete YouTube Short draft")
    gen.add_argument("--topic", default="", help="Video topic")
    gen.add_argument("--category", default="student_motivation", help="Topic category")
    gen.add_argument("--script-file", default="", help="Path to UTF-8 Hindi script file (optional manual mode)")
    gen.add_argument("--provider", default="", help="Preferred LLM provider: gemini, groq, template")
    gen.add_argument("--tts", default="", help="TTS provider: auto_cloud, gemini_tts, azure_tts, google_cloud_tts, espeak")
    gen.add_argument("--visual-source", default="", choices=["", "wikimedia", "auto", "pexels", "local", "procedural"])
    gen.add_argument("--allow-procedural-fallback", action="store_true")
    gen.add_argument("--preview", action="store_true")
    gen.add_argument("--ignore-ram-guard", action="store_true")

    daily = sub.add_parser("daily", help="Run one idempotent cloud-first daily autonomous cycle")
    daily.add_argument("--date", default="", help="Schedule date override YYYY-MM-DD")
    daily.add_argument("--slot", type=int, choices=[1, 2], default=None, help="Run a single slot (1 or 2)")
    daily.add_argument("--visual-source", default="", choices=["", "wikimedia", "auto", "pexels", "local", "procedural"])
    daily.add_argument("--tts", default="")
    daily.add_argument("--provider", default="")
    daily.add_argument("--force", action="store_true")

    analyze = sub.add_parser("analyze", help="Sync real YouTube stats, analyze audience, and update strategy")
    analyze.add_argument("--gemini-notes", action="store_true", help="Allow compact Gemini strategy interpretation (uses 1 text call)")

    publish = sub.add_parser("publish", help="Preview or schedule explicitly APPROVED videos into 12:30/19:00 IST YouTube slots")
    publish.add_argument("--apply", action="store_true", help="Actually upload/schedule APPROVED videos (default is safe dry-run)")

    worker = sub.add_parser("worker", help="Process queued generation jobs")
    worker.add_argument("--once", action="store_true")

    sub.add_parser("status", help="Show system status, paused/active jobs, RAM, disk, and LLM usage")
    sub.add_parser("list-videos", help="List generated videos in SQLite")

    retry = sub.add_parser("retry", help="Re-queue a failed, cancelled, or paused job")
    retry.add_argument("--job-id", required=True)
    retry.add_argument("--force", action="store_true", help="Override active cooldown (use only when switching provider/WAV)")

    resume = sub.add_parser("resume", help="Resume a paused job from its last checkpoint")
    resume.add_argument("--job-id", required=True)
    resume.add_argument("--user-audio", default="", help="Optional WAV/MP3 path to finish without TTS API calls")
    resume.add_argument("--tts", default="", help="Optional TTS provider override (e.g. gemini-3.8-flash-tts)")

    cancel = sub.add_parser("cancel", help="Cancel a queued/active/paused job")
    cancel.add_argument("--job-id", required=True)

    val = sub.add_parser("validate", help="Re-run quality checks on an existing video ID")
    val.add_argument("--video-id", required=True)

    sub.add_parser("backup", help="Create a safe SQLite backup (excludes secrets)")
    sub.add_parser("cleanup", help="Prune temporary files and enforce cache limit")
    sub.add_parser("benchmark", help="Run a generation cycle with psutil measurements")
    sub.add_parser("list-models", help="Discover currently available Gemini models via API key")

    tllm = sub.add_parser("test-llm", help="Test connectivity to configured LLM provider")
    tllm.add_argument("--provider", default="gemini")
    sub.add_parser("test-tts", help="Report configured cloud TTS status")
    sub.add_parser("test-wikimedia", help="Test keyless Wikimedia Commons API connectivity (no credentials)")
    sub.add_parser("test-pexels", help="Test optional disabled Pexels API connectivity")
    sub.add_parser("youtube-status", help="Show YouTube OAuth connection status")
    yt_conn = sub.add_parser("youtube-connect", help="Launch official Google Desktop OAuth flow")
    yt_conn.add_argument("--expected-handle", default="", help="Optional handle to verify (e.g. @RedditEmo)")
    yt_prev = sub.add_parser("youtube-preview", help="Display full YouTube upload preview without uploading")
    yt_prev.add_argument("--video-id", required=True)
    yt_ver = sub.add_parser("youtube-verify", help="Verify uploaded YouTube video ID and processing status")
    yt_ver.add_argument("--yt-id", required=True)
    yt_up = sub.add_parser("youtube-upload", help="Upload an approved cloud Short (explicit approval required)")
    yt_up.add_argument("--video-id", required=True)
    yt_up.add_argument("--visibility", default="private", choices=["private", "unlisted", "public"])
    yt_up.add_argument("--approve", action="store_true", help="Explicit user approval to upload")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = load_settings()
    settings.ensure_directories()
    register_secrets(settings.secret_values())

    if args.command == "doctor":
        return print_report()
    if args.command == "backup":
        create_backup()
        return 0
    if args.command == "cleanup":
        print(json.dumps(cleanup_temp_and_cache(settings, clear_temp_all=True), indent=2))
        return 0
    if args.command == "benchmark":
        run_benchmark()
        return 0
    if args.command == "test-wikimedia":
        wm = WikimediaCommonsProvider(settings.cache_dir, max_requests_per_minute=settings.wikimedia_max_requests_per_minute)
        out = wm.test_connection()
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0 if out["ok"] else 1
    if args.command == "test-pexels":
        px = PexelsProvider(settings.pexels_api_key, settings.cache_dir)
        out = px.test_connection()
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0 if out["ok"] else 1

    db = Database(settings.database_path)
    try:
        if args.command == "test-tts":
            vg = VoiceGenerator(settings, db=db)
            print(json.dumps(vg.get_cloud_status(), indent=2, ensure_ascii=False))
            return 0

        if args.command == "demo":
            pipe = ShortsPipeline(settings, db)
            try:
                if args.offline_demo:
                    res = pipe.run(
                        mode="manual",
                        topic="हर रात का वादा और दस मिनट का नियम",
                        category="student_motivation",
                        manual_script=SAMPLE_OFFLINE_SCRIPT,
                        tts_provider="espeak",
                        visual_source="procedural",
                        allow_procedural_fallback=True,
                        enforce_resource_limits=False,
                        progress_cb=lambda st, pct, msg: print(f"[{pct:5.1f}%] {st}: {msg}"),
                    )
                else:
                    res = pipe.run(
                        mode="semi_auto",
                        topic="हर रात का वादा और दस मिनट का नियम",
                        category="student_motivation",
                        progress_cb=lambda st, pct, msg: print(f"[{pct:5.1f}%] {st}: {msg}"),
                    )
            except JobPausedError as exc:
                print(json.dumps({"status": exc.status, "job_id": exc.job_id, "reason": exc.reason}, indent=2, ensure_ascii=False))
                return 3
            print(json.dumps({
                "video_id": res.video_id,
                "output_dir": str(res.output_dir),
                "quality_status": res.quality_report.overall_status,
                "script_provider": res.generation_report["script_provider"],
                "tts_provider": res.generation_report["tts_provider"],
                "visual_providers": res.generation_report["visual_providers"],
                "duration_seconds": res.generation_report["actual_duration_seconds"],
                "warnings": res.warnings,
            }, indent=2, ensure_ascii=False))
            return 0 if res.quality_report.overall_status != "FAIL" else 2

        if args.command == "generate":
            manual_text = None
            if args.script_file:
                sf = Path(args.script_file)
                if not sf.exists():
                    print(f"ERROR: Script file not found: {sf}", file=sys.stderr)
                    return 1
                manual_text = sf.read_text(encoding="utf-8")
            pipe = ShortsPipeline(settings, db)
            try:
                res = pipe.run(
                    mode="manual" if manual_text else ("semi_auto" if args.topic else "autonomous"),
                    topic=args.topic,
                    category=args.category,
                    manual_script=manual_text,
                    preferred_provider=args.provider or None,
                    tts_provider=args.tts or None,
                    visual_source=args.visual_source or None,
                    allow_procedural_fallback=True if args.allow_procedural_fallback else None,
                    preview_mode=args.preview,
                    enforce_resource_limits=not args.ignore_ram_guard,
                    progress_cb=lambda st, pct, msg: print(f"[{pct:5.1f}%] {st}: {msg}"),
                )
            except JobPausedError as exc:
                print(json.dumps({"status": exc.status, "job_id": exc.job_id, "reason": exc.reason}, indent=2, ensure_ascii=False))
                return 3
            print(json.dumps({
                "video_id": res.video_id,
                "output_dir": str(res.output_dir),
                "quality_status": res.quality_report.overall_status,
                "script_provider": res.generation_report["script_provider"],
                "tts_provider": res.generation_report["tts_provider"],
                "visual_providers": res.generation_report["visual_providers"],
                "warnings": res.warnings,
            }, indent=2, ensure_ascii=False))
            return 0 if res.quality_report.overall_status != "FAIL" else 2

        if args.command == "daily":
            agent = AutonomousAgent(settings, db)
            out = agent.run_daily_cycle(
                date_override=args.date or None,
                slot=args.slot,
                visual_source=args.visual_source or None,
                tts_provider=args.tts or None,
                preferred_provider=args.provider or None,
                force=args.force,
            )
            print(json.dumps(out, indent=2, ensure_ascii=False))
            return 0 if out["status"] in {"COMPLETED", "SKIPPED_DUPLICATE", "SKIPPED_DAILY_LIMIT"} else 3

        if args.command == "analyze":
            agent = AutonomousAgent(settings, db)
            out = agent.run_analysis_cycle(allow_gemini_notes=args.gemini_notes)
            print(json.dumps(out, indent=2, ensure_ascii=False))
            return 0

        if args.command == "publish":
            agent = AutonomousAgent(settings, db)
            out = agent.publish_approved_queue(explicit_user_approval=bool(args.apply), dry_run=not args.apply)
            print(json.dumps(out, indent=2, ensure_ascii=False))
            return 0

        if args.command == "worker":
            recover_system_state(db, settings)
            jm = JobManager(db)
            if settings.tts_auto_resume:
                for pjob in jm.get_eligible_paused_jobs():
                    jm.retry_job(pjob["id"])
            pipe = ShortsPipeline(settings, db)
            processed = 0
            while True:
                job = jm.claim_next_job()
                if not job:
                    break
                params = json.loads(job.get("params_json") or "{}")
                try:
                    pipe.run(
                        mode=job["mode"],
                        topic=job["topic_text"],
                        category=job["category"],
                        manual_script=params.get("manual_script"),
                        preferred_provider=params.get("preferred_provider"),
                        tts_provider=params.get("tts_provider"),
                        visual_source=params.get("visual_source"),
                        tts_speed=params.get("tts_speed"),
                        use_music=params.get("use_music"),
                        existing_job_id=job["id"],
                    )
                except JobPausedError as exc:
                    print(f"Job {job['id']} paused ({exc.status}): {exc.reason}", file=sys.stderr)
                except Exception as exc:
                    print(f"Job {job['id']} failed: {exc}", file=sys.stderr)
                processed += 1
                if args.once:
                    break
            print(f"Worker processed {processed} job(s).")
            return 0

        if args.command == "resume":
            jm = JobManager(db)
            job = jm.get_job(args.job_id)
            if not job:
                print(f"Job not found: {args.job_id}", file=sys.stderr)
                return 1
            user_wav = Path(args.user_audio) if args.user_audio else None
            if user_wav and not user_wav.exists():
                print(f"Audio file not found: {user_wav}", file=sys.stderr)
                return 1
            params = json.loads(job.get("params_json") or "{}")
            pipe = ShortsPipeline(settings, db)
            try:
                res = pipe.run(
                    mode=job["mode"],
                    topic=job["topic_text"],
                    category=job["category"],
                    preferred_provider=params.get("preferred_provider"),
                    tts_provider=args.tts or params.get("tts_provider"),
                    visual_source=params.get("visual_source"),
                    allow_procedural_fallback=params.get("allow_procedural_fallback"),
                    use_music=params.get("use_music"),
                    user_audio_path=user_wav,
                    existing_job_id=job["id"],
                    progress_cb=lambda st, pct, msg: print(f"[{pct:5.1f}%] {st}: {msg}"),
                )
                print(json.dumps({
                    "video_id": res.video_id,
                    "output_dir": str(res.output_dir),
                    "quality_status": res.quality_report.overall_status,
                    "timing_source": res.generation_report["timing_source"],
                    "tts_provider": res.generation_report["tts_provider"],
                }, indent=2, ensure_ascii=False))
                return 0
            except JobPausedError as exc:
                print(json.dumps({"status": exc.status, "job_id": exc.job_id, "reason": exc.reason}, indent=2, ensure_ascii=False))
                return 3

        if args.command == "status":
            snap = get_resource_snapshot(settings.output_dir)
            router = LLMRouter(settings, db)
            paused = db.fetch_all(
                "SELECT id, status, stage, checkpoint_stage, next_retry_at, retry_reason, error_message, updated_at FROM generation_jobs WHERE status IN ('PAUSED_WAITING_API','PAUSED_WAITING_QUOTA','PAUSED_RESOURCES') ORDER BY updated_at DESC LIMIT 10"
            )
            print(json.dumps({
                "operating_mode": settings.operating_mode,
                "overview": db.get_overview_stats(),
                "paused_jobs": paused,
                "tts_by_model_today": router.usage_tracker.get_tts_usage_by_model_today(),
                "resources": {
                    "total_ram_mb": snap.total_ram_mb,
                    "available_ram_mb": snap.available_ram_mb,
                    "cpu_pct": snap.cpu_pct,
                    "free_disk_mb": snap.free_disk_mb,
                },
                "llm_today": router.usage_tracker.get_summary_today(),
                "config_warnings": settings.validate(),
            }, indent=2, ensure_ascii=False))
            return 0

        if args.command == "list-videos":
            rows = db.fetch_all(
                "SELECT id, title, category, status, quality_status, duration_seconds, script_provider, tts_provider, created_at FROM videos ORDER BY created_at DESC LIMIT 50"
            )
            print(json.dumps(rows, indent=2, ensure_ascii=False))
            return 0

        if args.command == "retry":
            ok = JobManager(db).retry_job(args.job_id, force=args.force)
            print("Re-queued." if ok else "Cannot retry job (may be in active quota cooldown; use --force only when switching provider/WAV).")
            return 0 if ok else 3

        if args.command == "cancel":
            print("Cancellation requested." if JobManager(db).request_cancel(args.job_id) else "Cannot cancel job.")
            return 0

        if args.command == "validate":
            row = db.fetch_one("SELECT * FROM videos WHERE id = ?", (args.video_id,))
            if not row:
                print(f"Video not found: {args.video_id}", file=sys.stderr)
                return 1
            report = QualityChecker(settings).validate(Path(row["video_path"]), sources=json.loads(row.get("sources_json") or "[]"))
            print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
            return 0 if report.overall_status != "FAIL" else 2

        if args.command == "list-models":
            models = LLMRouter(settings, db).discover_models("gemini")
            print(json.dumps([
                {"model_id": m.model_id, "supports_generation": m.supports_generation, "tier_note": m.tier_note, "rank_score": m.rank_score}
                for m in models
            ], indent=2, ensure_ascii=False))
            return 0

        if args.command == "test-llm":
            prov = LLMRouter(settings, db).providers.get(args.provider)
            if not prov:
                print(f"Unknown or disabled provider: {args.provider}", file=sys.stderr)
                return 1
            resp = prov.test_connection()
            print(json.dumps({"provider": resp.provider, "model": resp.model, "latency_ms": resp.latency_ms, "status": resp.raw_status, "text": resp.text}, indent=2, ensure_ascii=False))
            return 0

        if args.command in {"youtube-status", "youtube-connect", "youtube-preview", "youtube-verify", "youtube-upload"}:
            from core.youtube_uploader import YouTubeUploader
            yt = YouTubeUploader(settings, db)
            if args.command == "youtube-status":
                st_yt = yt.get_status()
                print(json.dumps(st_yt.__dict__, indent=2, ensure_ascii=False))
                return 0
            if args.command == "youtube-connect":
                info = yt.connect_desktop_oauth(expected_handle=args.expected_handle)
                print(json.dumps(info, indent=2, ensure_ascii=False))
                return 0
            if args.command == "youtube-preview":
                prev = yt.build_upload_preview(args.video_id)
                print(json.dumps(prev, indent=2, ensure_ascii=False))
                return 0
            if args.command == "youtube-verify":
                print(json.dumps(yt.verify_uploaded_video(args.yt_id), indent=2, ensure_ascii=False))
                return 0
            if args.command == "youtube-upload":
                prev = yt.build_upload_preview(args.video_id, visibility=args.visibility)
                if prev["is_offline_demo"]:
                    print("BLOCKED: Refusing to upload offline eSpeak smoke-test demo.", file=sys.stderr)
                    return 2
                if not args.approve:
                    print("ERROR: Explicit --approve flag required after reviewing preview.", file=sys.stderr)
                    return 2
                out = yt.upload_video(
                    args.video_id,
                    visibility=args.visibility,
                    explicit_user_approval=True,
                    altered_content_disclosure=True,
                    made_for_kids=False,
                )
                if out.get("youtube_video_id"):
                    out["verification"] = yt.verify_uploaded_video(out["youtube_video_id"])
                print(json.dumps(out, indent=2, ensure_ascii=False))
                return 0
        return 1
    finally:
        db.close_thread_conn()


if __name__ == "__main__":
    raise SystemExit(main())
