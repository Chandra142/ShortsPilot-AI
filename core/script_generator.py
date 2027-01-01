"""Unified script + complete content-package generator powered by LLMRouter and manual input."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.duplicate_detector import DuplicateCheckResult, DuplicateDetector
from core.llm_router import LLMRouter
from core.prompt_manager import DEFAULT_SYSTEM_INSTRUCTION, PromptManager, system_instruction_for_language
from core.response_validator import get_content_package_json_schema, word_count
from core.script_validator import ScriptValidationResult, validate_script
from database.db import Database, new_id, utc_now_iso
from providers.base_provider import LLMRequest

SAMPLE_ENGLISH_SCRIPT = (
    "Every night we promise ourselves we will finally start tomorrow. "
    "Yet morning arrives with the same scrolling, the same excuses, and the same unfinished plans. "
    "Think about what happens if you give just ten honest minutes today. "
    "You will not finish the whole book, but you will break the hardest wall: beginning. "
    "Give ten minutes again tomorrow. Slowly, that small habit becomes quiet confidence. "
    "Remember, changing your direction does not require one massive leap. "
    "It only asks you to move one steady step forward today."
)

SAMPLE_OFFLINE_SCRIPT = (
    "हर रात हम सोचते हैं कि कल से पढ़ाई शुरू करेंगे। "
    "लेकिन सुबह होते ही वही फोन, वही बहाने और वही अधूरे सपने। "
    "सोचो, अगर आज तुम सिर्फ दस मिनट पढ़ लो तो क्या होगा? "
    "शायद पूरी किताब खत्म नहीं होगी, लेकिन शुरुआत जरूर हो जाएगी। "
    "कल फिर दस मिनट पढ़ना। धीरे-धीरे यही छोटी आदत तुम्हारी सबसे बड़ी ताकत बन जाएगी। "
    "याद रखो, जिंदगी बदलने के लिए हर दिन बड़ा काम करना जरूरी नहीं। "
    "जरूरी है कि तुम हर दिन थोड़ा आगे बढ़ो।"
)


@dataclass
class GeneratedScriptRecord:
    script_id: str
    topic: str
    category: str
    script_hindi: str
    provider: str
    model: str
    content_package: Dict[str, Any]
    validation: ScriptValidationResult
    duplicate: DuplicateCheckResult
    used_fallback: bool = False
    fallback_reason: str = ""
    attempts: List[Dict[str, Any]] = field(default_factory=list)


class ScriptGenerator:
    """Generates, validates, deduplicates, and persists Hindi scripts and content packages."""

    def __init__(self, db: Database, router: LLMRouter, prompt_manager: PromptManager):
        self.db = db
        self.router = router
        self.prompt_manager = prompt_manager
        self.deduper = DuplicateDetector(db)

    def _recent_history(self, limit: int = 8) -> List[Dict[str, str]]:
        rows = self.db.fetch_all(
            "SELECT topic_text AS topic, hook FROM scripts ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        return [{"topic": r["topic"], "hook": r["hook"]} for r in rows]

    def _persist_script(
        self,
        *,
        script_id: str,
        topic_id: Optional[str],
        topic: str,
        category: str,
        target_audience: str,
        script_hindi: str,
        hook: str,
        takeaway: str,
        ending: str,
        provider: str,
        model: str,
        package: Dict[str, Any],
        dup: DuplicateCheckResult,
        params: Dict[str, Any],
        series_id: Optional[str] = None,
        part_number: Optional[int] = None,
        total_parts: Optional[int] = None,
    ) -> None:
        now_iso = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO scripts (
                id, topic_id, topic_text, category, target_audience,
                hook, body, practical_takeaway, ending,
                script_hash, word_count, provider, model,
                generation_params_json, content_package_json,
                duplicate_flagged, similarity_score, status,
                series_id, part_number, total_parts, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                script_id,
                topic_id,
                topic,
                category,
                target_audience,
                hook,
                script_hindi,
                takeaway,
                ending,
                dup.script_hash,
                word_count(script_hindi),
                provider,
                model,
                json.dumps(params, ensure_ascii=False),
                json.dumps(package, ensure_ascii=False),
                1 if dup.is_near_duplicate else 0,
                dup.max_similarity,
                "flagged_duplicate" if dup.is_near_duplicate else "ready",
                series_id,
                part_number,
                total_parts,
                now_iso,
                now_iso,
            ),
        )

    def generate_package(
        self,
        *,
        topic: str,
        category: str = "student_motivation",
        topic_id: Optional[str] = None,
        target_audience: str = "Indian students and young adults",
        preferred_provider: Optional[str] = None,
        job_id: Optional[str] = None,
        video_id: Optional[str] = None,
        allow_regenerate_on_duplicate: bool = True,
        persist: bool = True,
        use_cache: Optional[bool] = None,
        allow_template: Optional[bool] = None,
        series_id: Optional[str] = None,
        part_number: Optional[int] = None,
        total_parts: Optional[int] = None,
        parent_script_text: str = "",
        strategy_context: str = "",
        language: str = "hi",
    ) -> GeneratedScriptRecord:
        lang = "en" if (language or "hi").strip().lower() == "en" else "hi"
        history = self._recent_history()
        script_id = new_id("scr")
        budget_id = video_id or job_id or script_id
        max_regen_rounds = 2 if allow_regenerate_on_duplicate else 1

        last_record: Optional[GeneratedScriptRecord] = None
        for variant in range(max_regen_rounds):
            prompt = self.prompt_manager.build_content_prompt(
                topic=topic,
                category=category,
                target_audience=target_audience,
                recent_history=history,
                language=lang,
            )
            if strategy_context and strategy_context.strip():
                prompt += "\n\n" + strategy_context.strip()
            if part_number and total_parts and total_parts >= 2:
                if part_number == 1:
                    prompt += (
                        f"\nSERIES INSTRUCTION (PART 1 OF {total_parts}): Deliver the strong hook, relatable problem, "
                        f"and first genuine insight (standalone value!), then end teasing Part 2. "
                        "Include 'Part 1' naturally at the end of the title."
                    )
                elif part_number < total_parts:
                    recap = (parent_script_text or "")[:360]
                    prompt += (
                        f"\nSERIES INSTRUCTION (PART {part_number} OF {total_parts}): Briefly recap the previous episode, "
                        f"deliver a meaningful turning-point insight, and tease Part {part_number + 1}. "
                        f"Include 'Part {part_number}' in the title. Previous context: {recap}"
                    )
                else:
                    recap = (parent_script_text or "")[:360]
                    prompt += (
                        f"\nSERIES INSTRUCTION (PART {part_number} OF {total_parts} — FINALE): Open briefly recapping the previous part, "
                        "then reveal the practical resolution and memorable payoff. "
                        f"Include 'Part {part_number}' in the title. Previous context: {recap}"
                    )
            if variant > 0:
                prompt += f"\nIMPORTANT: Provide a completely fresh angle and wording (variant {variant + 1})."

            route_res = self.router.route(
                LLMRequest(
                    operation="content_generation",
                    prompt=prompt,
                    system_instruction=system_instruction_for_language(lang),
                    json_schema=get_content_package_json_schema(),
                    temperature=self.router.settings.gemini_temperature,
                    max_output_tokens=self.router.settings.gemini_max_output_tokens,
                    timeout_seconds=self.router.settings.gemini_timeout_seconds,
                    metadata={
                        "topic": topic,
                        "category": category,
                        "target_audience": target_audience,
                        "variant": variant,
                        "language": lang,
                    },
                ),
                job_id=job_id,
                video_id=budget_id,
                preferred_provider=preferred_provider,
                use_cache=False if variant > 0 else use_cache,
                allow_template=allow_template,
            )
            pkg = dict(route_res.response.parsed_json or {})
            script_text = str(pkg.get("script_hindi", "")).strip()
            validation = validate_script(script_text, language=lang)
            dup = self.deduper.check(script_text)

            record = GeneratedScriptRecord(
                script_id=script_id,
                topic=str(pkg.get("topic") or topic),
                category=str(pkg.get("category") or category),
                script_hindi=script_text,
                provider=route_res.response.provider,
                model=route_res.response.model,
                content_package=pkg,
                validation=validation,
                duplicate=dup,
                used_fallback=route_res.used_fallback,
                fallback_reason=route_res.fallback_reason,
                attempts=route_res.attempts,
            )
            last_record = record
            if not dup.is_near_duplicate:
                break
            # Check remaining budget before regenerating
            used = self.router.usage_tracker.count_requests_for_video(budget_id)
            if used >= self.router.settings.max_llm_requests_per_video and route_res.response.provider != "template":
                break

        assert last_record is not None
        if persist:
            pkg = last_record.content_package
            self._persist_script(
                script_id=last_record.script_id,
                topic_id=topic_id,
                topic=last_record.topic,
                category=last_record.category,
                target_audience=target_audience,
                script_hindi=last_record.script_hindi,
                hook=str(pkg.get("hook", "")),
                takeaway=str(pkg.get("practical_takeaway", "")),
                ending=str(pkg.get("ending", "")),
                provider=last_record.provider,
                model=last_record.model,
                package=pkg,
                dup=last_record.duplicate,
                params={
                    "preferred_provider": preferred_provider or "auto",
                    "used_fallback": last_record.used_fallback,
                    "fallback_reason": last_record.fallback_reason,
                    "series_id": series_id,
                    "part_number": part_number,
                    "total_parts": total_parts,
                },
                series_id=series_id,
                part_number=part_number,
                total_parts=total_parts,
            )
        return last_record

    def save_manual_script(
        self,
        *,
        script_hindi: str,
        topic: str = "Manual Hindi Motivational Short",
        category: str = "student_motivation",
        topic_id: Optional[str] = None,
        allow_duplicate: bool = True,
        persist: bool = True,
        language: str = "hi",
    ) -> GeneratedScriptRecord:
        lang = "en" if (language or "hi").strip().lower() == "en" else "hi"
        clean = (script_hindi or "").strip()
        validation = validate_script(clean, language=lang)
        dup = self.deduper.check(clean)
        sentences = [s.strip() for s in re.split(r"(?<=[।?!.])\s+", clean) if s.strip()]
        hook = sentences[0] if sentences else clean[:100]
        ending = sentences[-1] if len(sentences) > 1 else ""
        takeaway = sentences[-2] if len(sentences) > 2 else ""

        script_id = new_id("scr")
        pkg = {
            "topic": topic,
            "category": category,
            "target_audience": "Indian students and young adults",
            "hook": hook,
            "script_hindi": clean,
            "practical_takeaway": takeaway,
            "ending": ending,
            "scenes": [],  # Planned locally by ScenePlanner
            "youtube_metadata": {},
        }
        if persist and (allow_duplicate or not dup.is_exact_duplicate):
            self._persist_script(
                script_id=script_id,
                topic_id=topic_id,
                topic=topic,
                category=category,
                target_audience="Indian students and young adults",
                script_hindi=clean,
                hook=hook,
                takeaway=takeaway,
                ending=ending,
                provider="manual",
                model="user-input",
                package=pkg,
                dup=dup,
                params={"source": "manual"},
            )
        return GeneratedScriptRecord(
            script_id=script_id,
            topic=topic,
            category=category,
            script_hindi=clean,
            provider="manual",
            model="user-input",
            content_package=pkg,
            validation=validation,
            duplicate=dup,
        )
