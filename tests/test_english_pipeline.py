"""Tests verifying end-to-end English ('en') language support alongside Hindi ('hi')."""

from __future__ import annotations

from pathlib import Path

from core.metadata_generator import build_metadata
from core.prompt_manager import PromptManager, system_instruction_for_language
from core.response_validator import validate_content_package
from core.scene_planner import SceneSpec
from core.script_generator import SAMPLE_ENGLISH_SCRIPT
from core.script_validator import validate_script
from core.subtitle_generator import generate_subtitles
from core.voice_generator import build_full_script_text


def test_english_script_validator_accepts_english_and_rejects_hindi():
    res_ok = validate_script(SAMPLE_ENGLISH_SCRIPT, language="en")
    assert res_ok.valid is True, res_ok.errors
    assert res_ok.word_count >= 50

    res_wrong = validate_script("हर रात हम सोचते हैं कि कल से पढ़ाई शुरू करेंगे। आज से शुरू करो।", language="en")
    assert res_wrong.valid is False
    assert any("English" in e for e in res_wrong.errors)

    # Hindi validation remains strict and unchanged
    res_hi_rejects_en = validate_script(SAMPLE_ENGLISH_SCRIPT, language="hi")
    assert res_hi_rejects_en.valid is False


def test_english_content_package_validation_and_prompt():
    pm = PromptManager(Path(__file__).resolve().parent.parent / "prompts")
    prompt = pm.build_content_prompt(
        topic="Ten minutes of daily focus",
        category="discipline",
        language="en",
    )
    assert "conversational English" in prompt
    assert "English" in system_instruction_for_language("en")

    sample_pkg = {
        "topic": "Ten Minutes of Focus",
        "category": "discipline",
        "target_audience": "Students and young adults",
        "hook": "Stop waiting for perfect motivation.",
        "script_hindi": SAMPLE_ENGLISH_SCRIPT,
        "practical_takeaway": "Commit to ten honest minutes today.",
        "ending": "Take one steady step forward.",
        "scenes": [
            {
                "scene_number": 1,
                "narration_hindi": "Every night we promise ourselves we will finally start tomorrow.",
                "visual_keywords_english": ["student desk night"],
                "visual_description": "Quiet desk lamp at night",
                "mood": "reflective",
                "caption_chunks": ["Every night we promise", "we will start tomorrow"],
                "highlight_words": ["promise"],
            },
            {
                "scene_number": 2,
                "narration_hindi": "Yet morning arrives with the same scrolling and unfinished plans.",
                "visual_keywords_english": ["morning sunlight window"],
                "visual_description": "Morning light across desk",
                "mood": "calm",
                "caption_chunks": ["Morning arrives with", "the same scrolling"],
                "highlight_words": ["morning"],
            },
            {
                "scene_number": 3,
                "narration_hindi": "Give just ten honest minutes today and break the hardest wall.",
                "visual_keywords_english": ["open book study"],
                "visual_description": "Open notebook and pen",
                "mood": "motivating",
                "caption_chunks": ["Give just ten minutes", "and begin today"],
                "highlight_words": ["ten"],
            },
        ],
        "youtube_metadata": {
            "title": "The 10 Minute Rule to Beat Procrastination #Shorts",
            "description": "Start small every day with ten honest minutes.",
            "hashtags": ["#Motivation", "#SelfDiscipline", "#Shorts"],
            "keywords": ["discipline", "focus", "motivation"],
            "thumbnail_text": "10 Minute Rule",
        },
    }
    parsed_en, errs_en = validate_content_package(sample_pkg, language="en")
    assert parsed_en is not None and not errs_en
    # Default Hindi validator MUST still reject English!
    parsed_hi, errs_hi = validate_content_package(sample_pkg, language="hi")
    assert parsed_hi is None and errs_hi


def test_english_tts_punctuation_metadata_and_subtitles(tmp_path: Path):
    scenes = [
        SceneSpec(
            scene_id="s1", scene_number=1,
            narration_hindi="Start with ten quiet minutes today",
            visual_keywords=["open book"], visual_description="Book on desk",
            visual_style="photo", mood="motivating",
            caption_chunks=["Start with ten", "quiet minutes today"],
            highlight_words=["ten"], start_time=0.0, end_time=3.5, duration=3.5,
        )
    ]
    full_en = build_full_script_text(scenes, language="en")
    assert full_en.endswith(".")
    assert "।" not in full_en

    full_hi = build_full_script_text(scenes, language="hi")
    assert full_hi.endswith("।")

    meta = build_metadata(
        topic="Ten Minute Habit", category="discipline",
        script_hindi=SAMPLE_ENGLISH_SCRIPT, language="en",
        tts_provider="gemini_tts", script_provider="gemini",
    )
    assert meta["language"] == "en"
    assert "#Motivation" in meta["hashtags"]
    assert "Daily Motivation" in meta["title"]
    assert "Start Today" == meta["thumbnail_text"]

    srt, ass, events, _font = generate_subtitles(
        scenes, tmp_path, video_width=720, video_height=1280,
        fonts_dir=Path("assets/fonts"), max_total_duration=3.5,
    )
    assert srt.exists() and ass.exists() and len(events) == 2
    assert "quiet minutes today" in srt.read_text(encoding="utf-8")
