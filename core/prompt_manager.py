"""Prompt template loader with compact history injection and input token budgeting."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

DEFAULT_SYSTEM_INSTRUCTION = (
    "You are an expert Hindi YouTube Shorts scriptwriter for Indian students and young adults. "
    "Write original, conversational Devanagari Hindi content without fabricated quotes or copied speeches. "
    "Return strictly valid JSON matching the requested schema."
)

ENGLISH_SYSTEM_INSTRUCTION = (
    "You are an expert English YouTube Shorts scriptwriter for students and young adults. "
    "Write original, conversational English content without fabricated quotes or copied speeches. "
    "Return strictly valid JSON matching the requested schema."
)


def system_instruction_for_language(language: str = "hi") -> str:
    return ENGLISH_SYSTEM_INSTRUCTION if (language or "hi").lower() == "en" else DEFAULT_SYSTEM_INSTRUCTION


def estimate_tokens(text: str) -> int:
    """Conservative heuristic estimate for budgeting (Devanagari uses ~1.5-2 chars/token in worst case)."""
    if not text:
        return 0
    ascii_chars = sum(1 for c in text if ord(c) < 128)
    non_ascii = len(text) - ascii_chars
    return max(1, int(ascii_chars / 3.5 + non_ascii / 1.5))


class PromptManager:
    """Loads prompt templates from prompts/ and keeps prompts compact."""

    def __init__(self, prompts_dir: Path, input_token_budget: int = 4000):
        self.prompts_dir = Path(prompts_dir)
        self.input_token_budget = max(512, input_token_budget)

    def _load(self, filename: str) -> str:
        path = self.prompts_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"Prompt template missing: {path}")
        return path.read_text(encoding="utf-8").strip()

    def format_history(self, recent_items: List[Dict[str, str]], max_items: int = 8) -> str:
        if not recent_items:
            return "- (none yet)"
        lines = []
        for item in recent_items[:max_items]:
            topic = (item.get("topic") or "").strip()[:80]
            hook = (item.get("hook") or "").strip()[:80]
            if hook:
                lines.append(f"- {topic} | Hook: {hook}")
            elif topic:
                lines.append(f"- {topic}")
        return "\n".join(lines) if lines else "- (none yet)"

    def _apply_budget(self, prompt: str) -> str:
        est = estimate_tokens(prompt)
        if est <= self.input_token_budget:
            return prompt
        # Trim history block safely if over budget
        max_chars = int(self.input_token_budget * 2.0)
        return prompt[:max_chars].rsplit("\n", 1)[0] + "\n(history truncated to stay inside token budget)"

    def build_content_prompt(
        self,
        *,
        topic: str,
        category: str,
        target_audience: str = "Indian students and young adults",
        recent_history: List[Dict[str, str]] | None = None,
        min_words: int = 65,
        max_words: int = 100,
        language: str = "hi",
    ) -> str:
        tpl_name = "content_generation_en.txt" if (language or "hi").lower() == "en" else "content_generation.txt"
        template = self._load(tpl_name)
        rendered = template.format(
            topic=topic.strip(),
            category=category.strip(),
            target_audience=target_audience.strip(),
            history_summary=self.format_history(recent_history or []),
            min_words=min_words,
            max_words=max_words,
        )
        return self._apply_budget(rendered)

    def build_topic_prompt(
        self,
        *,
        category: str,
        count: int = 5,
        target_audience: str = "Indian students and young adults",
        recent_history: List[Dict[str, str]] | None = None,
    ) -> str:
        template = self._load("topic_generation.txt")
        rendered = template.format(
            count=max(1, min(10, count)),
            category=category.strip(),
            target_audience=target_audience.strip(),
            history_summary=self.format_history(recent_history or [], max_items=12),
        )
        return self._apply_budget(rendered)

    def build_evaluation_prompt(
        self,
        *,
        topic: str,
        script_hindi: str,
        recent_history: List[Dict[str, str]] | None = None,
    ) -> str:
        template = self._load("script_evaluation.txt")
        rendered = template.format(
            topic=topic.strip(),
            script_hindi=script_hindi.strip(),
            history_summary=self.format_history(recent_history or [], max_items=6),
        )
        return self._apply_budget(rendered)

    def build_metadata_prompt(self, *, topic: str, category: str, script_hindi: str) -> str:
        template = self._load("metadata_generation.txt")
        rendered = template.format(
            topic=topic.strip(),
            category=category.strip(),
            script_hindi=script_hindi.strip(),
        )
        return self._apply_budget(rendered)
