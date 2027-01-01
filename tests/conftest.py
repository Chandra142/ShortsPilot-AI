"""Shared pytest fixtures for ShortsPilot AI tests."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict

import pytest

from config import Settings, load_settings
from database.db import Database


VALID_CONTENT_PACKAGE: Dict[str, Any] = {
    "topic": "हर रात का वादा और दस मिनट की शुरुआत",
    "category": "student_motivation",
    "target_audience": "Indian students and young adults",
    "hook": "हर रात हम सोचते हैं कि कल से पढ़ाई शुरू करेंगे, पर सुबह फिर वही बहाने आ जाते हैं।",
    "script_hindi": (
        "हर रात हम सोचते हैं कि कल से पढ़ाई शुरू करेंगे। "
        "लेकिन सुबह होते ही वही फोन, वही बहाने और वही अधूरे सपने। "
        "सोचो, अगर आज तुम सिर्फ दस मिनट पढ़ लो तो क्या होगा? "
        "शायद पूरी किताब खत्म नहीं होगी, लेकिन शुरुआत जरूर हो जाएगी। "
        "कल फिर दस मिनट पढ़ना। धीरे-धीरे यही छोटी आदत तुम्हारी सबसे बड़ी ताकत बन जाएगी। "
        "याद रखो, जिंदगी बदलने के लिए हर दिन बड़ा काम करना जरूरी नहीं।"
    ),
    "practical_takeaway": "आज फोन दूसरे कमरे में रखकर सिर्फ दस मिनट एक ही टॉपिक पढ़ो।",
    "ending": "जरूरी है कि तुम हर दिन थोड़ा आगे बढ़ो।",
    "scenes": [
        {
            "scene_number": 1,
            "narration_hindi": "हर रात हम सोचते हैं कि कल से पढ़ाई शुरू करेंगे।",
            "visual_keywords_english": ["student desk", "books", "night lamp"],
            "visual_description": "Quiet study desk at night with open notebook",
            "mood": "reflective",
            "caption_chunks": ["हर रात हम सोचते हैं", "कि कल से पढ़ाई शुरू करेंगे।"],
            "highlight_words": ["पढ़ाई"],
        },
        {
            "scene_number": 2,
            "narration_hindi": "लेकिन सुबह होते ही वही फोन, वही बहाने और वही अधूरे सपने।",
            "visual_keywords_english": ["smartphone", "morning window"],
            "visual_description": "Morning light and distracting phone on desk",
            "mood": "tense",
            "caption_chunks": ["सुबह होते ही वही फोन", "वही बहाने और अधूरे सपने।"],
            "highlight_words": ["बहाने"],
        },
        {
            "scene_number": 3,
            "narration_hindi": "सोचो, अगर आज तुम सिर्फ दस मिनट पढ़ लो तो क्या होगा?",
            "visual_keywords_english": ["clock", "focus"],
            "visual_description": "Minimal timer glowing softly",
            "mood": "focused",
            "caption_chunks": ["आज तुम सिर्फ दस मिनट", "पढ़ लो तो क्या होगा?"],
            "highlight_words": ["दस मिनट"],
        },
        {
            "scene_number": 4,
            "narration_hindi": "शायद पूरी किताब खत्म नहीं होगी, लेकिन शुरुआत जरूर हो जाएगी।",
            "visual_keywords_english": ["open book", "writing notes"],
            "visual_description": "Hand writing notes steadily",
            "mood": "hopeful",
            "caption_chunks": ["शायद पूरी किताब खत्म न हो", "लेकिन शुरुआत जरूर होगी।"],
            "highlight_words": ["शुरुआत"],
        },
        {
            "scene_number": 5,
            "narration_hindi": "याद रखो, जरूरी है कि तुम हर दिन थोड़ा आगे बढ़ो।",
            "visual_keywords_english": ["sunrise", "mountain horizon"],
            "visual_description": "Sunrise horizon symbolizing steady progress",
            "mood": "inspiring",
            "caption_chunks": ["हर दिन थोड़ा", "आगे बढ़ो।"],
            "highlight_words": ["आगे"],
        },
    ],
    "youtube_metadata": {
        "title": "दस मिनट का नियम: पढ़ाई की सच्ची शुरुआत | Hindi Motivation #Shorts",
        "description": "छोटी शुरुआत से आलस टूटता है। आज ही सिर्फ दस मिनट पढ़ाई शुरू करो। #HindiMotivation #Shorts",
        "hashtags": ["#HindiMotivation", "#StudentMotivation", "#Discipline", "#Shorts"],
        "keywords": ["hindi motivation", "student motivation", "10 minute rule", "study habit"],
        "thumbnail_text": "बस 10 मिनट",
    },
}


@pytest.fixture
def sample_package() -> Dict[str, Any]:
    return copy.deepcopy(VALID_CONTENT_PACKAGE)


@pytest.fixture
def tmp_settings(tmp_path: Path) -> Settings:
    s = load_settings(env_file=tmp_path / "nonexistent.env", base_dir=tmp_path)
    s.prompts_dir = Path(__file__).resolve().parent.parent / "prompts"
    s.gemini_api_key = ""
    s.groq_api_key = ""
    s.pexels_api_key = ""
    s.allow_paid_api = False
    s.gemini_free_tier_confirmed = False
    s.ensure_directories()
    return s


@pytest.fixture
def tmp_db(tmp_settings: Settings) -> Database:
    db = Database(tmp_settings.database_path)
    yield db
    db.close_thread_conn()
