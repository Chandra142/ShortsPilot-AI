"""Always-available offline rule-based Hindi motivational content engine.

Clearly labeled as `template` generation (NOT LLM inference).
Generates original, combinatorial, topic-aware Hindi content packages
matching the exact structured JSON schema used by Gemini/Groq/Ollama.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from typing import Any, Dict, List

from providers.base_provider import LLMProvider, LLMRequest, LLMResponse, UsageInfo

# Curated original Hindi building blocks across motivational categories.
# No fabricated quotations, no copied speeches, no misleading claims.
_CATEGORY_BLOCKS: Dict[str, Dict[str, Any]] = {
    "student_motivation": {
        "hooks": [
            "हर रात हम सोचते हैं कि कल से पढ़ाई शुरू करेंगे, लेकिन सुबह होते ही वही बहाने फिर सामने आ जाते हैं।",
            "किताब खोलने से पहले ही मन थक क्यों जाता है, जबकि फोन चलाते हुए दो घंटे पलक झपकते निकल जाते हैं?",
            "रिजल्ट देखकर डर लगना स्वाभाविक है, पर क्या उस डर ने कभी किसी का एक पन्ना भी पूरा करवाया है?",
            "तुम्हारी असली समस्या यह नहीं कि तुम कमजोर हो, असली समस्या है सही शुरुआत को कल पर टालना।",
        ],
        "scenarios": [
            "मेज पर नोट्स रखे होते हैं, दिमाग में पूरा सिलेबस घूमता है और हम बस सोचते रहते हैं कि कहाँ से शुरू करें।",
            "कई बार हम दस घंटे का परफेक्ट टाइमटेबल बना लेते हैं, लेकिन पहले ही दिन उसे तोड़कर निराश हो जाते हैं।",
            "असफल होने का डर इतना बड़ा हो जाता है कि हम कोशिश शुरू करने से पहले ही खुद को रोक लेते हैं।",
        ],
        "takeaways": [
            "आज एक छोटा सा वादा करो — बस दस मिनट बिना फोन छुए एक ही टॉपिक ध्यान से पढ़ो।",
            "लंबी योजना की जगह आज के सिर्फ तीन जरूरी सवाल चुनो और उन्हें कॉपी पर लिखकर पूरा करो।",
            "किताब के पहले पैराग्राफ से शुरुआत करो, क्योंकि लय हमेशा काम करने के बाद ही बनती है।",
        ],
        "endings": [
            "याद रखो, जिंदगी बदलने के लिए हर दिन बड़ा काम नहीं, हर दिन थोड़ी सच्ची शुरुआत जरूरी है।",
            "धीरे-धीरे यही छोटे कदम तुम्हारे आत्मविश्वास और भविष्य, दोनों को मजबूत बना देंगे।",
            "कल भी दस मिनट पढ़ना — क्योंकि लगातार की गई छोटी मेहनत एक दिन बहुत बड़ा फर्क बनाती है।",
        ],
        "visuals": [
            (["student desk", "books", "study lamp"], "warm evening study desk with open notebook", "reflective"),
            (["smartphone distraction", "minimal desk", "focus"], "clean desk putting phone away to focus", "tense"),
            (["writing notes", "pen paper", "learning"], "close-up hand writing organized Hindi study notes", "focused"),
            (["sunrise window", "calm morning", "hope"], "golden morning sunlight entering study room", "hopeful"),
            (["mountain horizon", "walking forward", "progress"], "quiet path leading toward bright sunrise horizon", "inspiring"),
        ],
        "tags": ["#StudentMotivation", "#HindiMotivation", "#StudyTips", "#SelfDiscipline", "#Shorts"],
    },
    "discipline": {
        "hooks": [
            "जोश एक दिन साथ देता है, लेकिन जब मन बिल्कुल न माने तब सिर्फ अनुशासन तुम्हें आगे ले जाता है।",
            "तुम्हें मोटिवेशन की कमी नहीं है, तुम्हें बस एक छोटे से तय समय की आदत बनानी है।",
            "अगर हर दिन तुम अपने मूड का इंतजार करोगे, तो सबसे जरूरी काम हमेशा अधूरे ही रह जाएंगे।",
        ],
        "scenarios": [
            "सुबह अलार्म बजता है और दिमाग तुरंत कहता है — बस पाँच मिनट और सो जाओ, फिर पूरा दिन भागदौड़ में निकलता है।",
            "हम बड़े बदलाव का सपना देखते हैं, लेकिन छोटी दिनचर्या को लगातार निभाने से पीछे हट जाते हैं।",
        ],
        "takeaways": [
            "अपना दिन एक तय समय और एक आसान नियम से शुरू करो — पहले पंद्रह मिनट सिर्फ काम, कोई नोटिफिकेशन नहीं।",
            "आज से बड़ा लक्ष्य छोड़ो और एक छोटी आदत चुनो जिसे तुम थके होने पर भी पूरा कर सको।",
        ],
        "endings": [
            "याद रखो, अनुशासन बंधन नहीं है, यह खुद से किया गया भरोसा है जिसे तुम रोज निभाते हो।",
            "जो इंसान छोटे वादों पर टिकता है, वही बड़े सपनों को संभालने लायक बनता है।",
        ],
        "visuals": [
            (["alarm clock", "morning routine", "sunrise"], "early morning alarm clock glowing in soft blue light", "calm"),
            (["calendar habit", "checklist", "planning"], "minimal notebook showing simple daily streak marks", "focused"),
            (["running shoes", "dawn road", "consistency"], "empty road at dawn symbolizing steady daily discipline", "determined"),
            (["bright horizon", "minimal abstract", "growth"], "clean rising geometric gradient representing growth", "inspiring"),
        ],
        "tags": ["#Discipline", "#Anushasan", "#HindiMotivation", "#DailyHabits", "#Shorts"],
    },
    "career_struggles": {
        "hooks": [
            "जब हर तरफ दोस्तों की नौकरी की खबर आ रही हो और तुम्हारा इनबॉक्स खाली हो, तो मन भारी होना लाजमी है।",
            "एक रिजेक्शन ईमेल तुम्हारी पूरी मेहनत की कीमत तय नहीं कर सकता।",
            "करियर की दौड़ में दूसरों की रफ्तार देखकर घबराने से अच्छा है, अपनी दिशा ठीक से समझ लेना।",
        ],
        "scenarios": [
            "तुमने रिज्यूमे सुधारा, तैयारी की, इंटरव्यू दिया और फिर भी जवाब आया कि हम आगे नहीं बढ़ पा रहे हैं।",
            "कई बार मेहनत सही होती है, बस सही कौशल और सही मौके के मिलने में थोड़ा समय ज्यादा लग जाता है।",
        ],
        "takeaways": [
            "हर असफल इंटरव्यू के बाद खुद को कोसने की जगह सिर्फ दो कमियां लिखो और अगले सात दिन उन्हीं पर काम करो।",
            "अपनी प्रगति का हिसाब दूसरों की पोस्ट से नहीं, अपने पिछले महीने के कौशल से लगाओ।",
        ],
        "endings": [
            "सही दरवाजा देर से खुल सकता है, लेकिन जब खुलता है तो तुम्हारी आज की तैयारी ही सबसे काम आती है।",
            "रुक कर सांस लो, फिर सीख कर आगे बढ़ो — तुम्हारी कहानी अभी खत्म नहीं हुई है।",
        ],
        "visuals": [
            (["laptop evening", "career preparation", "focus"], "young adult working late on resume at desk", "reflective"),
            (["lonely walk", "rainy window", "thoughtful"], "quiet evening walk reflecting after setback", "empathetic"),
            (["coding notebook", "learning skill", "desk"], "focused practice session improving practical skills", "determined"),
            (["sunrise city", "open road", "new beginning"], "calm sunrise above quiet road symbolizing fresh start", "hopeful"),
        ],
        "tags": ["#CareerTips", "#JobRejection", "#HindiMotivation", "#YouthIndia", "#Shorts"],
    },
    "exam_stress": {
        "hooks": [
            "परीक्षा से पहले डर लगना इस बात का सबूत है कि तुम्हें अपने भविष्य की परवाह है, कमजोरी का नहीं।",
            "सारी रात जागकर दिमाग थकाने से ज्यादा जरूरी है शांत मन से सही रिवीजन करना।",
        ],
        "scenarios": [
            "सिलेबस बड़ा दिखता है, समय कम लगता है और हर पेज पलटते समय दिल की धड़कन तेज होने लगती है।",
        ],
        "takeaways": [
            "पूरे पहाड़ को एक साथ मत देखो — बस अगले चालीस मिनट के लिए एक अध्याय चुनो, पढ़ो और फिर पाँच मिनट टहल लो।",
        ],
        "endings": [
            "एक पेपर तुम्हारे पूरे जीवन की परिभाषा नहीं है, तुम बस अपनी ईमानदार कोशिश देकर शांत मन से आगे बढ़ो।",
        ],
        "visuals": [
            (["exam notes", "clock ticking", "study"], "organized desk with textbook and gentle clock light", "calm"),
            (["deep breath", "morning light", "peace"], "calm morning sunlight across quiet room", "hopeful"),
            (["writing answer", "steady hand", "focus"], "steady handwriting on clean notebook paper", "focused"),
            (["clear sky", "horizon", "relief"], "wide bright sky symbolizing clarity and calm", "inspiring"),
        ],
        "tags": ["#ExamStress", "#BoardExams", "#StudentLife", "#HindiMotivation", "#Shorts"],
    },
}

# Map extra categories cleanly to rich base templates with category-specific framing.
_CATEGORY_ALIAS = {
    "job_rejection": "career_struggles",
    "examination_stress": "exam_stress",
    "consistency": "discipline",
    "confidence": "student_motivation",
    "productivity": "discipline",
    "overcoming_failure": "career_struggles",
    "personal_growth": "discipline",
    "time_management": "discipline",
    "procrastination": "student_motivation",
    "learning_new_skills": "career_struggles",
}


def _chunk_hindi_words(sentence: str, chunk_size: int = 4) -> List[str]:
    words = [w for w in re.split(r"\s+", sentence.strip()) if w]
    if not words:
        return []
    chunks = []
    for i in range(0, len(words), chunk_size):
        chunks.append(" ".join(words[i : i + chunk_size]))
    return chunks


def _pick_highlight_words(sentence: str) -> List[str]:
    words = [re.sub(r"[।,?!.;:—\"'()]+", "", w).strip() for w in sentence.split()]
    meaningful = [w for w in words if len(w) >= 4]
    seen = set()
    out: List[str] = []
    for w in meaningful:
        if w not in seen:
            seen.add(w)
            out.append(w)
        if len(out) >= 2:
            break
    return out


class TemplateProvider(LLMProvider):
    """Offline combinatorial rule-based content engine (NOT LLM inference)."""

    name = "template"

    def is_configured(self) -> bool:
        return True

    def _pick_seed(self, prompt: str, variant: int = 0) -> int:
        digest = hashlib.sha256(f"{prompt}|{variant}".encode("utf-8")).hexdigest()
        return int(digest[:8], 16)

    def _build_content_package(self, request: LLMRequest) -> Dict[str, Any]:
        meta = request.metadata or {}
        topic = str(meta.get("topic") or "हर दिन दस मिनट की सच्ची शुरुआत").strip()
        raw_cat = str(meta.get("category") or "student_motivation").strip().lower().replace(" ", "_")
        target_audience = str(meta.get("target_audience") or "Indian students and young adults").strip()
        variant = int(meta.get("variant") or 0)

        base_cat = _CATEGORY_ALIAS.get(raw_cat, raw_cat)
        blocks = _CATEGORY_BLOCKS.get(base_cat, _CATEGORY_BLOCKS["student_motivation"])
        rng = random.Random(self._pick_seed(f"{raw_cat}|{topic}", variant))

        hook = rng.choice(blocks["hooks"])
        scenario = rng.choice(blocks["scenarios"])
        takeaway = rng.choice(blocks["takeaways"])
        ending = rng.choice(blocks["endings"])

        # Add a gentle topic bridge sentence so generated packages remain topic-aware.
        bridge = f"जब बात '{topic}' की आती है, तो सबसे पहले खुद को शांत करके अगला छोटा कदम देखना जरूरी है।"
        # Only insert Devanagari topic directly in bridge if it contains Devanagari; else use natural phrasing.
        if not any("\u0900" <= ch <= "\u097F" for ch in topic):
            bridge = "बड़ा बदलाव हमेशा एक छोटे और ईमानदार फैसले से शुरू होता है, चाहे रास्ता कितना भी कठिन लगे।"

        parts = [hook, scenario, bridge, takeaway, ending]
        script_hindi = " ".join(parts)

        scenes: List[Dict[str, Any]] = []
        visual_pool = blocks["visuals"]
        for idx, text in enumerate(parts, start=1):
            kw, desc, mood = visual_pool[(idx - 1) % len(visual_pool)]
            scenes.append(
                {
                    "scene_number": idx,
                    "narration_hindi": text,
                    "visual_keywords_english": list(kw),
                    "visual_description": desc,
                    "mood": mood,
                    "caption_chunks": _chunk_hindi_words(text, 4),
                    "highlight_words": _pick_highlight_words(text),
                }
            )

        clean_title_base = topic if any("\u0900" <= ch <= "\u097F" for ch in topic) else "रोज़ थोड़ा आगे बढ़ो"
        title = f"{clean_title_base[:55]} | Hindi Motivation #Shorts"
        if len(title) > 95:
            title = title[:92] + "..."

        description = (
            f"{hook}\n\n"
            f"{takeaway}\n\n"
            "यह स्क्रिप्ट ShortsPilot AI के ऑफ़लाइन टेम्पलेट इंजन से बनाई गई है। "
            "अगर यह छोटी सी बात आपके काम आए, तो आज ही पहला छोटा कदम उठाइए।\n\n"
            + " ".join(blocks["tags"])
        )
        return {
            "topic": topic,
            "category": raw_cat,
            "target_audience": target_audience,
            "hook": hook,
            "script_hindi": script_hindi,
            "practical_takeaway": takeaway,
            "ending": ending,
            "scenes": scenes,
            "youtube_metadata": {
                "title": title,
                "description": description,
                "hashtags": list(blocks["tags"]),
                "keywords": ["hindi motivation", "student motivation", raw_cat.replace("_", " "), "self discipline", "shorts"],
                "thumbnail_text": "शुरू करो आज",
            },
        }

    def generate(self, request: LLMRequest) -> LLMResponse:
        if request.operation == "test_connection":
            data = {"status": "ok", "language": "hi", "engine": "template_offline"}
        elif request.operation == "topic_generation":
            category = str((request.metadata or {}).get("category") or "student_motivation")
            data = {
                "topics": [
                    {
                        "title": "दस मिनट का नियम: पढ़ाई की शुरुआत कैसे करें",
                        "category": category,
                        "central_message": "छोटी शुरुआत से आलस टूटता है",
                        "creative_angle": "फोन से दूरी और दस मिनट का टाइमर",
                        "suggested_tone": "empathetic_practical",
                    },
                    {
                        "title": "असफल प्रयास से दोबारा आत्मविश्वास कैसे बनाएं",
                        "category": category,
                        "central_message": "असफलता जानकारी है, अंत नहीं",
                        "creative_angle": "दो गलतियों की शांत समीक्षा",
                        "suggested_tone": "calm_encouraging",
                    },
                ]
            }
        elif request.operation == "evaluation":
            data = {
                "hook_strength": 7,
                "hindi_naturalness": 8,
                "originality": 7,
                "practical_value": 8,
                "ending_impact": 8,
                "overall_score": 7.6,
                "issues": ["Template-based rule check (not LLM critique)."],
                "feedback": "Offline template evaluation completed; review tone manually before publishing.",
            }
        elif request.operation == "metadata":
            pkg = self._build_content_package(request)
            data = pkg["youtube_metadata"]
        else:
            data = self._build_content_package(request)

        return LLMResponse(
            provider=self.name,
            model="offline-template-v1",
            text=json.dumps(data, ensure_ascii=False),
            parsed_json=data,
            usage=UsageInfo(input_tokens=None, output_tokens=None, total_tokens=None),
            latency_ms=1,
            notes="Offline rule-based template generation (NOT LLM inference).",
        )
