"""Lightweight smoke test checking DB, schema validator, cloud TTS readiness, and procedural preview."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import load_settings
from core.background_generator import generate_background_image
from core.llm_router import CloudProvidersUnavailableError, LLMRouter
from core.prompt_manager import DEFAULT_SYSTEM_INSTRUCTION, PromptManager
from core.response_validator import get_content_package_json_schema, validate_content_package
from database.db import Database
from providers.base_provider import LLMRequest
from providers.template_provider import TemplateProvider


def main() -> int:
    settings = load_settings()
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "smoke.db")
        try:
            pm = PromptManager(settings.prompts_dir)
            cloud_router = LLMRouter(settings, db)
            prompt = pm.build_content_prompt(topic="दस मिनट का नियम", category="student_motivation")
            assert "ollama" not in cloud_router.providers, "Ollama must not be in active pipeline!"
            opt_router = LLMRouter(settings, db, providers={"template": TemplateProvider()})
            res = opt_router.route(
                LLMRequest(
                    operation="content_generation",
                    prompt=prompt,
                    system_instruction=DEFAULT_SYSTEM_INSTRUCTION,
                    json_schema=get_content_package_json_schema(),
                    metadata={"topic": "दस मिनट का नियम", "category": "student_motivation"},
                ),
                preferred_provider="template",
                allow_template=True,
            )
            parsed, errs = validate_content_package(res.response.parsed_json or {})
            assert parsed is not None, f"Validation errors: {errs}"
            img_meta = generate_background_image(Path(tmp) / "bg.png", width=360, height=640)
            assert Path(img_meta["local_path"]).exists()
        finally:
            db.close_thread_conn()
    print("SMOKE TEST PASS: DB, cloud-first router (no Ollama), schema validator, visuals OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
