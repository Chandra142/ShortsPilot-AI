"""Daily autonomous orchestration engine with 2-category exploration, audience learning,
Part 1 / Part 2 / Part 3 series continuity, idempotency, PID lock, and review-queue handoff.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from config import Settings
from core.analytics import AnalyticsService
from core.category_optimizer import CategoryOptimizer
from core.content_strategy import ContentStrategy
from core.experiment_manager import ExperimentManager
from core.feedback_engine import FeedbackEngine
from core.performance_tracker import PerformanceTracker
from core.pipeline import JobPausedError, PipelineResult, ShortsPipeline
from core.recovery_manager import recover_system_state
from core.resource_monitor import check_thresholds
from core.series_manager import SeriesManager
from core.trend_researcher import TrendResearcher
from core.youtube_uploader import YouTubeUploader
from database.db import Database, new_id, utc_now_iso

# Categories whose deeper stories work well as optional Part 1 / Part 2 / Part 3 series.
SERIES_ELIGIBLE_CATEGORIES = {
    "career_struggles",
    "job_rejection",
    "overcoming_failure",
    "discipline",
    "examination_stress",
    "learning_new_skills",
    "emotional_storytelling",
    "fictional_stories",
    "friendship_relationships",
}


class ExclusiveRunLock:
    """Simple PID lockfile preventing overlapping daily/worker runs."""

    def __init__(self, lock_path: Path):
        self.lock_path = Path(lock_path)
        self.acquired = False

    def __enter__(self) -> "ExclusiveRunLock":
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.lock_path.exists():
            try:
                old_pid = int(self.lock_path.read_text(encoding="utf-8").strip())
                import psutil
                if psutil.pid_exists(old_pid) and old_pid != os.getpid():
                    raise RuntimeError(f"Another ShortsPilot agent run is active (PID {old_pid}).")
            except ValueError:
                pass
        self.lock_path.write_text(str(os.getpid()), encoding="utf-8")
        self.acquired = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.acquired:
            try:
                self.lock_path.unlink(missing_ok=True)
            except OSError:
                pass


class AutonomousAgent:
    """Runs daily generation (default: 2 distinct-category Shorts while exploring audience interest)."""

    def __init__(self, settings: Settings, db: Database, pipeline: Optional[ShortsPipeline] = None):
        self.settings = settings
        self.db = db
        self.pipeline = pipeline or ShortsPipeline(settings, db)
        self.uploader = YouTubeUploader(settings, db)
        self.analytics = AnalyticsService(db, self.uploader)
        self.tracker = PerformanceTracker(db, self.uploader)
        self.trends = TrendResearcher(db, self.uploader)
        self.strategy_engine = ContentStrategy(settings, db)
        self.optimizer = CategoryOptimizer(settings, db)
        self.series_mgr = SeriesManager(db, max_episodes=settings.max_series_episodes)
        self.feedback = FeedbackEngine(db)
        self.experiments = ExperimentManager(db)
        self.lock_path = settings.database_path.parent / "agent.lock"

    def run_analysis_cycle(self, *, allow_gemini_notes: bool = False) -> Dict[str, Any]:
        """Run the 10:00 PM IST performance sync, comment summary, and strategy review."""
        with ExclusiveRunLock(self.lock_path):
            learning_on = (
                self.db.get_setting("audience_learning_enabled", str(self.settings.audience_learning_enabled).lower())
                or "true"
            ).lower() == "true"
            try:
                sync_res = self.tracker.sync_all()
            except Exception as exc:
                sync_res = {"synced": 0, "analytics_api_available": False, "reason": str(exc)[:300]}
                self.strategy_engine.record_decision(
                    decision_type="analytics_skip",
                    chosen_value="sync_failed",
                    reason=f"Analytics sync skipped: {str(exc)[:200]}",
                )
            try:
                comment_res = self.trends.summarize_own_comments()
            except Exception as exc:
                comment_res = {"themes": {}, "comments_scanned": 0, "reason": str(exc)[:200]}

            if not learning_on:
                return {
                    "status": "PAUSED_LEARNING_OFF",
                    "sync": sync_res,
                    "comments": comment_res,
                    "strategy": self.strategy_engine.get_current_snapshot(),
                }

            strat = self.strategy_engine.review_and_update(
                router=self.pipeline.router if allow_gemini_notes else None,
                allow_gemini_notes=allow_gemini_notes,
            )
            exp_updates = self.experiments.evaluate_active()
            return {
                "status": "COMPLETED",
                "sync": sync_res,
                "comments": comment_res,
                "phase": strat["phase"],
                "primary_category": strat.get("primary_category"),
                "reason": strat["reason"],
                "display_label": strat.get("display_label"),
                "experiments_concluded": exp_updates,
            }

    def _today_key(self, date_override: Optional[str] = None) -> tuple[str, str]:
        if date_override:
            day = date_override
        else:
            try:
                tz = ZoneInfo(self.settings.timezone)
            except Exception:
                tz = ZoneInfo("UTC")
            day = datetime.now(tz).strftime("%Y-%m-%d")
        return day, f"daily:{day}"

    def preview_next_topic(
        self,
        preferred_categories: Optional[List[str]] = None,
        exclude_categories: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        return self.pipeline.topics.select_next_topic(
            preferred_categories=preferred_categories,
            exclude_categories=exclude_categories,
        )

    def _should_start_series(self, category: str, slot_index: int) -> bool:
        """Start a 2-part series occasionally when category suits deeper storytelling & no episode is waiting."""
        enabled_cfg = "true" if self.settings.allow_content_series else "false"
        enabled = (self.db.get_setting("auto_series_enabled", enabled_cfg) or enabled_cfg).lower() == "true"
        if not enabled or category not in SERIES_ELIGIBLE_CATEGORIES:
            return False
        pending_legacy = self.db.fetch_one("SELECT COUNT(*) AS c FROM series_queue WHERE status = 'PENDING'")["c"]
        pending_modern = self.db.fetch_one("SELECT COUNT(*) AS c FROM series_episodes WHERE status = 'PENDING'")["c"]
        if pending_legacy > 0 or pending_modern > 0:
            return False
        total_vids = self.db.fetch_one("SELECT COUNT(*) AS c FROM videos")["c"]
        return slot_index == 0 and (total_vids > 0 and total_vids % 4 == 0)

    def run_daily_cycle(
        self,
        *,
        date_override: Optional[str] = None,
        slot: Optional[int] = None,
        visual_source: Optional[str] = None,
        tts_provider: Optional[str] = None,
        preferred_provider: Optional[str] = None,
        preferred_categories: Optional[List[str]] = None,
        allow_template: bool = False,
        allow_procedural_fallback: Optional[bool] = None,
        enforce_resource_limits: bool = True,
        force: bool = False,
    ) -> Dict[str, Any]:
        day_str, base_idem = self._today_key(date_override)
        limit = int(self.db.get_setting("daily_video_limit") or self.settings.daily_video_limit)
        learning_on = (
            self.db.get_setting("audience_learning_enabled", str(self.settings.audience_learning_enabled).lower())
            or "true"
        ).lower() == "true"

        with ExclusiveRunLock(self.lock_path):
            recover_system_state(self.db, self.settings)

            # Check if requested slot already ran today (strict slot idempotency)
            if slot is not None and not force:
                slot_idem = f"{base_idem}:slot{slot}"
                prev_slot = self.db.fetch_one(
                    "SELECT * FROM scheduled_jobs WHERE idempotency_key = ? AND status IN ('COMPLETED','READY_FOR_REVIEW')",
                    (slot_idem,),
                )
                if prev_slot:
                    return {
                        "status": "SKIPPED_DUPLICATE",
                        "schedule_date": day_str,
                        "idempotency_key": slot_idem,
                        "message": f"Slot {slot} for {day_str} already completed.",
                    }

            # 1. Non-fatal performance sync + strategy evaluation
            if learning_on:
                try:
                    self.tracker.sync_all()
                except Exception as exc:
                    self.db.log_event(f"View sync skipped: {exc}", "INFO", "ANALYTICS", None)
                strategy = self.strategy_engine.review_and_update(allow_gemini_notes=False)
            else:
                strategy = self.strategy_engine.get_current_snapshot()
                strategy.setdefault("mode", "learning_paused")
                strategy.setdefault("reason", "Audience learning paused; rotating categories evenly.")
            focus_cat = (
                strategy.get("primary_category")
                if strategy.get("phase") in {"niche_development", "continuous_improvement"}
                else None
            )

            # Check how many slots are already completed today
            existing_rows = self.db.fetch_all(
                "SELECT * FROM scheduled_jobs WHERE schedule_date = ? AND status IN ('COMPLETED','READY_FOR_REVIEW')",
                (day_str,),
            )
            done_today = len(existing_rows)
            if done_today >= limit and not force:
                return {
                    "status": "SKIPPED_DUPLICATE",
                    "schedule_date": day_str,
                    "idempotency_key": base_idem,
                    "audience_strategy": strategy,
                    "message": f"Daily run for {day_str} already executed ({done_today}/{limit} videos).",
                }

            # Categories already generated on this IST date (enforces 2 different categories during exploration!)
            cats_today_rows = self.db.fetch_all(
                """
                SELECT DISTINCT v.category
                FROM videos v
                LEFT JOIN scheduled_jobs s ON s.job_id = v.job_id
                WHERE s.schedule_date = ?
                   OR date(datetime(v.created_at, '+330 minutes')) = ?
                """,
                (day_str, day_str),
            )
            used_categories: List[str] = [str(r["category"]).lower() for r in cats_today_rows if r.get("category")]

            res_ok, warnings, snap = check_thresholds(
                min_available_ram_mb=self.settings.min_available_ram_mb,
                critical_min_available_ram_mb=self.settings.critical_min_available_ram_mb,
                min_free_disk_mb=self.settings.min_free_disk_mb,
                target_dir=self.settings.output_dir,
            )
            if not res_ok and enforce_resource_limits and snap.available_ram_mb < self.settings.critical_min_available_ram_mb:
                return {
                    "status": "PAUSED_RESOURCES",
                    "schedule_date": day_str,
                    "warnings": warnings,
                    "available_ram_mb": snap.available_ram_mb,
                }

            slot_numbers = [slot] if (slot is not None) else (
                [done_today + 1] if force else list(range(done_today + 1, limit + 1))
            )
            generated_items: List[Dict[str, Any]] = []
            last_result: Optional[Dict[str, Any]] = None
            gen_time_label = self.settings.generation_time_2 if (slot == 2) else self.settings.generation_time_1

            for slot_offset, slot_num in enumerate(slot_numbers):
                idem_key = f"{base_idem}:slot{slot_num}" if (limit > 1 or slot is not None) else base_idem
                if force:
                    idem_key = f"{base_idem}:force{int(datetime.now().timestamp())}"

                existing_sched = self.db.fetch_one(
                    "SELECT * FROM scheduled_jobs WHERE idempotency_key = ?", (idem_key,)
                )
                if existing_sched and existing_sched["status"] in {"COMPLETED", "READY_FOR_REVIEW", "RUNNING"} and not force:
                    continue

                # Check modern video_series eligible episode first (reserves 1 slot, keeps other exploring)
                series_ctx = self.series_mgr.get_next_eligible_episode(
                    exclude_categories=used_categories if strategy.get("phase") == "exploration" else None,
                    ignore_category_exclusion=bool(focus_cat),
                )
                pending_p2 = None
                if series_ctx is None:
                    p2_candidates = self.db.fetch_all(
                        "SELECT * FROM series_queue WHERE status = 'PENDING' ORDER BY created_at ASC LIMIT 5"
                    )
                    for cand in p2_candidates:
                        if focus_cat or str(cand["category"]).lower() not in used_categories:
                            pending_p2 = cand
                            break

                series_id = None
                part_num = None
                total_parts = None
                parent_text = ""
                decision_reason = ""
                if series_ctx is not None:
                    topic_text = series_ctx["topic_text"]
                    cat = series_ctx["category"]
                    topic_id = None
                    series_id = series_ctx["series_id"]
                    part_num = int(series_ctx["episode_number"])
                    total_parts = int(series_ctx["total_parts"])
                    parent_text = series_ctx.get("previous_summary", "")
                    decision_reason = f"Continuing series '{series_ctx['series_title']}' Episode {part_num}/{total_parts}."
                elif pending_p2 is not None:
                    topic_text = pending_p2["topic_text"]
                    cat = pending_p2["category"]
                    topic_id = None
                    series_id = pending_p2["series_id"]
                    part_num = int(pending_p2["part_number"])
                    total_parts = int(pending_p2["total_parts"])
                    parent_text = pending_p2.get("parent_script_summary", "")
                    decision_reason = f"Continuing legacy series Part {part_num}/{total_parts}."
                else:
                    if preferred_categories:
                        pref_list = [c for c in preferred_categories if c.lower() not in used_categories] or preferred_categories
                        topic_row = self.preview_next_topic(preferred_categories=pref_list, exclude_categories=used_categories)
                        cat = topic_row["category"]
                        decision_reason = f"Caller-preferred category '{cat}'."
                    else:
                        cat, decision_reason = self.optimizer.select_category_for_slot(
                            strategy=strategy,
                            slot_number=slot_num,
                            used_today_categories=used_categories,
                        )
                        topic_row = self.preview_next_topic(preferred_categories=[cat], exclude_categories=[] if focus_cat else used_categories)
                    topic_text = topic_row["title"]
                    cat = topic_row["category"]
                    topic_id = topic_row["id"]
                    if self._should_start_series(cat, slot_offset):
                        created_ser = self.series_mgr.create_series(
                            title=topic_text,
                            category=cat,
                            episode_topics=[topic_text, f"{topic_text} — आगे की सीख"],
                            format_type="two_part",
                            voice_config=self.settings.tts_voice,
                        )
                        series_id = created_ser["id"]
                        part_num = 1
                        total_parts = 2
                        series_ctx = {
                            "series_title": topic_text,
                            "episode_number": 1,
                            "total_parts": 2,
                            "is_fictional": bool(created_ser.get("is_fictional")),
                            "previous_summary": "",
                        }
                        self.strategy_engine.record_decision(
                            decision_type="series_creation",
                            chosen_value=series_id,
                            reason=f"Started 2-part series in '{cat}' for deeper storytelling.",
                        )

                self.strategy_engine.record_decision(
                    decision_type="category_selection",
                    chosen_value=cat,
                    reason=decision_reason,
                    evidence={"slot": slot_num, "phase": strategy.get("phase"), "used_today": list(used_categories)},
                )
                exp_variant = self.experiments.assign_variant()
                strategy_ctx = self.feedback.build_strategy_context(
                    category=cat,
                    series_context=series_ctx,
                    experiment_variant=exp_variant,
                )

                now_iso = utc_now_iso()
                sched_id = existing_sched["id"] if existing_sched else new_id("sch")
                if existing_sched:
                    self.db.execute(
                        "UPDATE scheduled_jobs SET status = 'RUNNING', updated_at = ? WHERE id = ?",
                        (now_iso, sched_id),
                    )
                else:
                    self.db.execute(
                        """
                        INSERT INTO scheduled_jobs (
                            id, schedule_date, idempotency_key, run_time_local, timezone, status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 'RUNNING', ?, ?)
                        """,
                        (sched_id, day_str, idem_key, gen_time_label, self.settings.timezone, now_iso, now_iso),
                    )

                try:
                    res: PipelineResult = self.pipeline.run(
                        mode="autonomous",
                        topic=topic_text,
                        category=cat,
                        topic_id=topic_id,
                        preferred_provider=preferred_provider,
                        allow_template=allow_template,
                        tts_provider=tts_provider,
                        visual_source=visual_source,
                        allow_procedural_fallback=allow_procedural_fallback,
                        idempotency_key=f"{idem_key}:v{1 if not force else int(datetime.now().timestamp())}",
                        enforce_resource_limits=enforce_resource_limits,
                        series_id=series_id,
                        part_number=part_num,
                        total_parts=total_parts,
                        parent_script_text=parent_text,
                        series_context=series_ctx,
                        strategy_context=strategy_ctx,
                        experiment_variant=exp_variant,
                    )
                    if pending_p2 is not None:
                        self.db.execute(
                            "UPDATE series_queue SET status='COMPLETED', created_video_id=?, updated_at=? WHERE id=?",
                            (res.video_id, utc_now_iso(), pending_p2["id"]),
                        )
                    part_tag = f" [Part {part_num}/{total_parts}]" if part_num and total_parts else ""
                    self.db.execute(
                        "UPDATE scheduled_jobs SET job_id = ?, status = 'COMPLETED', note = ?, updated_at = ? WHERE id = ?",
                        (res.job_id, f"Generated {res.video_id} ({cat}){part_tag} — {res.quality_report.overall_status}", utc_now_iso(), sched_id),
                    )
                    used_categories.append(cat.lower())
                    item = {
                        "video_id": res.video_id,
                        "job_id": res.job_id,
                        "category": cat,
                        "output_dir": str(res.output_dir),
                        "quality_status": res.quality_report.overall_status,
                        "part_number": part_num,
                        "total_parts": total_parts,
                        "warnings": res.warnings,
                    }
                    generated_items.append(item)
                    last_result = {
                        "status": "COMPLETED",
                        "schedule_date": day_str,
                        "idempotency_key": idem_key,
                        **item,
                    }
                except JobPausedError as exc:
                    self.db.execute(
                        "UPDATE scheduled_jobs SET job_id = ?, status = ?, note = ?, updated_at = ? WHERE id = ?",
                        (exc.job_id, exc.status, exc.reason[:300], utc_now_iso(), sched_id),
                    )
                    return {
                        "status": exc.status,
                        "schedule_date": day_str,
                        "idempotency_key": idem_key,
                        "job_id": exc.job_id,
                        "videos": generated_items,
                        "audience_strategy": strategy,
                        "message": exc.reason,
                    }
                except Exception as exc:
                    self.db.execute(
                        "UPDATE scheduled_jobs SET status = 'FAILED', note = ?, updated_at = ? WHERE id = ?",
                        (str(exc)[:300], utc_now_iso(), sched_id),
                    )
                    raise

            if not generated_items:
                return {
                    "status": "SKIPPED_DUPLICATE",
                    "schedule_date": day_str,
                    "idempotency_key": base_idem,
                    "audience_strategy": strategy,
                    "message": f"Daily run for {day_str} already executed.",
                }
            assert last_result is not None
            return {
                **last_result,
                "videos": generated_items,
                "categories_used": [v["category"] for v in generated_items],
                "audience_strategy": strategy,
            }

    def publish_approved_queue(
        self,
        *,
        explicit_user_approval: bool = False,
        dry_run: bool = True,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Schedule explicitly APPROVED videos into 12:30 PM / 7:00 PM IST YouTube slots.

        Safety guarantees:
        - NEVER uploads or schedules unapproved (READY_FOR_REVIEW/DRAFT/REJECTED) or FAIL videos.
        - NEVER uploads offline eSpeak demos.
        - Enforces strict Part 1 -> Part 2 -> Part 3 ordering.
        - Defaults to dry_run=True unless explicit_user_approval=True is passed.
        """
        from core.scheduler import next_available_publish_slot_from_list_utc, utc_iso_to_ist_label

        pub_t1 = self.db.get_setting("publish_time_1", self.settings.publish_time_1) or self.settings.publish_time_1
        pub_t2 = self.db.get_setting("publish_time_2", self.settings.publish_time_2) or self.settings.publish_time_2
        publish_times = [pub_t1, pub_t2]
        daily_pub_limit = max(1, int(self.db.get_setting("daily_publish_limit", str(self.settings.daily_publish_limit)) or self.settings.daily_publish_limit))

        occupied_rows = self.db.fetch_all(
            "SELECT scheduled_publish_at_utc FROM upload_records WHERE scheduled_publish_at_utc IS NOT NULL AND status = 'SCHEDULED'"
        )
        occupied: set[str] = {r["scheduled_publish_at_utc"] for r in occupied_rows if r.get("scheduled_publish_at_utc")}

        approved = self.db.fetch_all(
            """
            SELECT * FROM videos
            WHERE status = 'APPROVED' AND quality_status != 'FAIL'
            ORDER BY COALESCE(series_id, id) ASC, COALESCE(part_number, 0) ASC, created_at ASC
            """
        )
        planned: List[Dict[str, Any]] = []
        skipped: List[Dict[str, str]] = []
        for vid in approved:
            if len(planned) >= daily_pub_limit:
                break
            if vid["script_provider"] == "manual" and vid["tts_provider"] == "espeak":
                skipped.append({"video_id": vid["id"], "reason": "offline_demo_blocked"})
                continue
            ok_ord, ord_msg = self.series_mgr.can_publish_episode(vid.get("series_id"), vid.get("part_number"))
            if not ok_ord:
                skipped.append({"video_id": vid["id"], "reason": ord_msg})
                continue
            slot_utc = next_available_publish_slot_from_list_utc(
                publish_times, self.settings.timezone, occupied_utc_isos=occupied, now_utc=now_utc
            )
            occupied.add(slot_utc)
            existing_upl = self.db.fetch_one(
                "SELECT id, youtube_video_id, status FROM upload_records WHERE video_id = ? AND youtube_video_id IS NOT NULL ORDER BY updated_at DESC LIMIT 1",
                (vid["id"],),
            )
            action = "videos.update" if existing_upl and existing_upl.get("youtube_video_id") else "videos.insert"
            entry: Dict[str, Any] = {
                "video_id": vid["id"],
                "title": vid["title"],
                "action": action,
                "scheduled_publish_at_utc": slot_utc,
                "scheduled_publish_ist": utc_iso_to_ist_label(slot_utc, self.settings.timezone),
            }
            if not dry_run:
                if not explicit_user_approval:
                    raise PermissionError("Explicit approval is required to schedule uploads.")
                if action == "videos.update":
                    res = self.uploader.schedule_existing_video(
                        vid["id"], scheduled_publish_at_utc=slot_utc, explicit_user_approval=True
                    )
                else:
                    res = self.uploader.upload_video(
                        vid["id"],
                        visibility="private",
                        scheduled_publish_at_utc=slot_utc,
                        explicit_user_approval=True,
                        altered_content_disclosure=True,
                        made_for_kids=False,
                    )
                entry["result"] = res
            planned.append(entry)

        return {
            "mode": "dry_run" if dry_run else "applied",
            "publish_times_ist": publish_times,
            "approved_eligible": len(planned),
            "scheduled": planned,
            "skipped": skipped,
        }
