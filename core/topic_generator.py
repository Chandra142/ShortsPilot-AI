"""Curated original Hindi motivational topic library and unused-topic selector."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from core.llm_router import LLMRouter
from core.prompt_manager import DEFAULT_SYSTEM_INSTRUCTION, PromptManager
from core.response_validator import get_topic_suggestions_json_schema
from database.db import Database, new_id, utc_now_iso
from providers.base_provider import LLMRequest

CATEGORIES: Dict[str, str] = {
    "student_motivation": "Student Motivation",
    "career_struggles": "Career Struggles & Job Rejection",
    "emotional_storytelling": "Emotional Storytelling",
    "discipline": "Self-Discipline",
    "personal_growth": "Personal Growth",
    "life_lessons": "Life Lessons",
    "confidence": "Confidence & Mental Resilience",
    "productivity": "Productivity",
    "psychology_insights": "Psychology Insights",
    "friendship_relationships": "Friendship & Relationships",
    "fictional_stories": "Inspirational Fictional Stories",
    "overcoming_failure": "Overcoming Failure",
    # Retained legacy category aliases for backwards compatibility with existing records
    "job_rejection": "Job Rejection",
    "examination_stress": "Examination Stress",
    "consistency": "Consistency",
    "time_management": "Time Management",
    "procrastination": "Procrastination",
    "learning_new_skills": "Learning New Skills",
}

# The 12 core initial exploration categories rotated fairly in Phase A.
EXPLORATION_CATEGORIES: List[str] = [
    "student_motivation",
    "career_struggles",
    "emotional_storytelling",
    "discipline",
    "personal_growth",
    "life_lessons",
    "confidence",
    "productivity",
    "psychology_insights",
    "friendship_relationships",
    "fictional_stories",
    "overcoming_failure",
]


@dataclass
class TopicSeed:
    title: str
    category: str
    central_message: str
    creative_angle: str
    suggested_tone: str = "empathetic_practical"


# Original curated topic seeds covering all 13 requested categories.
CURATED_TOPICS: List[TopicSeed] = [
    TopicSeed("हर रात का वादा और सुबह का आलस: 10 मिनट का नियम", "student_motivation", "छोटी शुरुआत से आलस टूटता है", "फोन दूर रखकर सिर्फ दस मिनट पढ़ना"),
    TopicSeed("टाइमटेबल हर बार क्यों टूट जाता है?", "time_management", "सख्त योजना से बेहतर आसान दिनचर्या", "केवल तीन जरूरी कामों की सूची"),
    TopicSeed("नौकरी का रिजेक्शन ईमेल: खुद को कैसे संभालें", "job_rejection", "रिजेक्शन तुम्हारी योग्यता का अंत नहीं", "दो कमियाँ लिखकर अगले सात दिन सुधार"),
    TopicSeed("जब दोस्तों की नौकरी लगे और तुम अभी तैयारी में हो", "career_struggles", "हर इंसान की रफ्तार अलग होती है", "अपनी तुलना पिछले महीने से करना"),
    TopicSeed("परीक्षा के डर को शांत करने का सरल तरीका", "examination_stress", "डर को कम करने के लिए छोटे हिस्से", "एक बार में केवल एक अध्याय"),
    TopicSeed("मोटिवेशन नहीं, सुबह के पहले 15 मिनट की आदत", "discipline", "मूड से बड़ा रोज़ का नियम है", "जागने के बाद बिना स्क्रॉल किए काम"),
    TopicSeed("छोटी लेकिन रोज़ की मेहनत का असली जादू", "consistency", "लगातार थोड़ा करना कभी-कभार बहुत करने से बेहतर", "छोटी स्ट्रीक को न टूटने देना"),
    TopicSeed("सबके सामने बोलने से डर लगे तो क्या करें", "confidence", "आत्मविश्वास अभ्यास से बढ़ता है", "अकेले 60 सेकंड बोलने का अभ्यास"),
    TopicSeed("फोन स्क्रॉल करने की आदत कैसे कम करें", "productivity", "ध्यान को बचाना ही आज की असली शक्ति", "पढ़ाई के वक्त फोन दूसरे कमरे में"),
    TopicSeed("असफल प्रयास के बाद दोबारा शुरुआत की हिम्मत", "overcoming_failure", "असफलता सीख देती है, पहचान नहीं", "कागज पर सीख लिखकर नया प्लान"),
    TopicSeed("दूसरों से अपनी जिंदगी की तुलना बंद करो", "personal_growth", "असली तरक्की अपने आप से बेहतर बनना है", "एक स्किल पर नब्बे दिन ध्यान"),
    TopicSeed("काम कल पर टालने के पीछे का असली डर", "procrastination", "परफेक्शन के इंतजार में काम अटकता है", "अधूरा ही सही, पहले 5 मिनट शुरू"),
    TopicSeed("कॉलेज के साथ नया कौशल कैसे सीखें", "learning_new_skills", "रोज़ तीस मिनट का अभ्यास काफी है", "ट्यूटोरियल देखने से ज्यादा बनाना"),
    TopicSeed("पढ़ाई में ध्यान नहीं लगता? पहले माहौल बदलो", "student_motivation", "साफ मेज से साफ सोच आती है", "सिर्फ एक किताब और एक पेन"),
    TopicSeed("इंटरव्यू से एक रात पहले की घबराहट", "job_rejection", "सवाल याद करने से बेहतर बुनियादी समझ", "पाँच मुख्य प्रोजेक्ट कहानियाँ दोहराना"),
    TopicSeed("नींद छोड़कर पढ़ना फायदा नहीं नुकसान है", "examination_stress", "ताज़ा दिमाग तेज़ याद रखता है", "सुबह का शांत रिवीजन"),
    TopicSeed("जो काम मुश्किल लगे, उसे सुबह सबसे पहले निपटाओ", "time_management", "ऊर्जा वाले समय का सही उपयोग", "सबसे कठिन सवाल से शुरुआत"),
    TopicSeed("खुद पर शक आए तो अपने पुराने कदम देखो", "confidence", "तुम पहले भी कठिन समय पार कर चुके हो", "पुरानी जीती हुई चुनौती याद करना"),
    TopicSeed("कोडिंग या स्किल सीखते वक्त अटक जाना सामान्य है", "learning_new_skills", "अटकने पर ही असली समझ बनती है", "गलती पढ़ो, छोटा टुकड़ा जांचो"),
    TopicSeed("हर दिन 1% बेहतर बनने का सच्चा मतलब", "personal_growth", "धीमी तरक्की भी पक्की तरक्की होती है", "रात को आज की एक सीख लिखना"),
    # Additional curated seeds covering the 12 core exploration categories
    TopicSeed("माँ-बाप की चुप्पी के पीछे का भरोसा", "emotional_storytelling", "परिवार की खामोश उम्मीदें हमें तोड़ती नहीं संभालती हैं", "घर लौटकर एक सच्ची बातचीत", "emotional_warm"),
    TopicSeed("जो इंसान अकेले चलना सीख ले, वही आगे जाता है", "life_lessons", "हर किसी की मंजूरी जरूरी नहीं होती", "अकेले शांत बैठकर सही फैसला लेना"),
    TopicSeed("छोटी जीत का दिमाग पर असली मनोवैज्ञानिक असर", "psychology_insights", "छोटे लक्ष्य पूरा करने से ध्यान और प्रेरणा बढ़ती है", "बड़े काम को पाँच मिनट के पहले कदम में बाँटना"),
    TopicSeed("सच्चा दोस्त तुम्हें पीछे नहीं, आगे बढ़ता देखना चाहता है", "friendship_relationships", "सही संगत तुम्हारी सोच और आदतें बदल देती है", "उन लोगों की पहचान जो तुम्हें बेहतर बनाते हैं", "empathetic_warm"),
    TopicSeed("एक पुराने बेंच पर मिली दोस्ती (काल्पनिक कहानी)", "fictional_stories", "एक छोटा सहारा किसी की पूरी दिशा बदल सकता है", "काल्पनिक कहानी: लाइब्रेरी में आखिरी नोटबुक", "storytelling_warm"),
    TopicSeed("टूटने के बाद भी खुद को दोबारा खड़ा करने की कहानी", "emotional_storytelling", "कठिन रात के बाद सुबह का धैर्य सबसे बड़ी ताकत है", "एक शांत डायरी प्रविष्टि का अनुभव", "emotional_warm"),
    TopicSeed("समय के साथ जो लोग दूर जाएं, उनसे शिकायत क्यों नहीं", "life_lessons", "हर रिश्ता कुछ न कुछ सिखाकर ही आगे बढ़ता है", "पुरानी कड़वाहट छोड़कर सीख संभालना"),
    TopicSeed("दिमाग थकता क्यों है? डिसीजन फटीग की सरल समझ", "psychology_insights", "बेवजह के छोटे फैसलों से मानसिक ऊर्जा खर्च होती है", "रात में ही कल के कपड़े और काम तय करना"),
    TopicSeed("जब दोस्त गलत रास्ता चुने, तो दोस्ती कैसे निभाएं", "friendship_relationships", "सच्ची दोस्ती में ईमानदारी और सम्मान दोनों होते हैं", "शांत तरीके से सही बात कहना"),
    TopicSeed("ट्रेन की खिड़की वाला वह एक फैसला (काल्पनिक कहानी)", "fictional_stories", "डर को छोड़कर एक छोटा कदम जीवन की दिशा बदलता है", "काल्पनिक कहानी: छोटे शहर से पहली परीक्षा", "storytelling_warm"),
]


class TopicGenerator:
    """Seeds, queries, selects unused topics, and optionally brainstorms via LLMRouter."""

    def __init__(self, db: Database, prompt_manager: Optional[PromptManager] = None):
        self.db = db
        self.prompt_manager = prompt_manager
        self.seed_curated_topics()

    def seed_curated_topics(self) -> int:
        inserted = 0
        now_iso = utc_now_iso()
        for seed in CURATED_TOPICS:
            existing = self.db.fetch_one(
                "SELECT id FROM topics WHERE title = ? AND category = ?",
                (seed.title, seed.category),
            )
            if existing:
                continue
            self.db.execute(
                """
                INSERT INTO topics (
                    id, title, category, target_audience, central_message,
                    suggested_tone, creative_angle, source, use_count, is_active, created_at
                ) VALUES (?, ?, ?, 'Indian students and young adults', ?, ?, ?, 'curated', 0, 1, ?)
                """,
                (new_id("topic"), seed.title, seed.category, seed.central_message, seed.suggested_tone, seed.creative_angle, now_iso),
            )
            inserted += 1
        return inserted

    def list_topics(self, category: Optional[str] = None, limit: int = 100) -> List[dict]:
        if category and category != "all":
            return self.db.fetch_all(
                "SELECT * FROM topics WHERE category = ? AND is_active = 1 ORDER BY use_count ASC, created_at ASC LIMIT ?",
                (category, limit),
            )
        return self.db.fetch_all(
            "SELECT * FROM topics WHERE is_active = 1 ORDER BY use_count ASC, created_at ASC LIMIT ?",
            (limit,),
        )

    def add_topic(
        self,
        title: str,
        category: str,
        central_message: str = "",
        creative_angle: str = "",
        source: str = "user",
    ) -> dict:
        tid = new_id("topic")
        now_iso = utc_now_iso()
        cat = category.strip().lower().replace(" ", "_")
        self.db.execute(
            """
            INSERT INTO topics (
                id, title, category, central_message, creative_angle, source, use_count, is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, 1, ?)
            """,
            (tid, title.strip(), cat, central_message.strip() or title.strip(), creative_angle.strip(), source, now_iso),
        )
        return self.db.fetch_one("SELECT * FROM topics WHERE id = ?", (tid,)) or {}

    def select_next_topic(
        self,
        preferred_categories: Optional[List[str]] = None,
        exclude_categories: Optional[List[str]] = None,
    ) -> dict:
        """Select the least-used active topic, honoring preferred and excluded categories."""
        excl = [c.strip().lower() for c in (exclude_categories or []) if c.strip()]
        excl_clause = f" AND category NOT IN ({','.join('?' for _ in excl)})" if excl else ""

        if preferred_categories:
            cats = [c.strip().lower() for c in preferred_categories if c.strip() and c.strip().lower() not in excl]
            if cats:
                placeholders = ",".join("?" for _ in cats)
                row = self.db.fetch_one(
                    f"""
                    SELECT * FROM topics
                    WHERE is_active = 1 AND category IN ({placeholders})
                    ORDER BY use_count ASC, COALESCE(last_used_at, '') ASC, created_at ASC
                    LIMIT 1
                    """,
                    cats,
                )
                if row:
                    return row

        row = self.db.fetch_one(
            f"""
            SELECT * FROM topics
            WHERE is_active = 1{excl_clause}
            ORDER BY use_count ASC, COALESCE(last_used_at, '') ASC, created_at ASC
            LIMIT 1
            """,
            excl,
        )
        if row:
            return row
        if excl:
            # Fallback if all categories were excluded
            return self.select_next_topic(preferred_categories=preferred_categories, exclude_categories=None)
        self.seed_curated_topics()
        return self.db.fetch_one("SELECT * FROM topics WHERE is_active = 1 LIMIT 1") or {
            "id": new_id("topic"),
            "title": "हर दिन दस मिनट की सच्ची शुरुआत",
            "category": "student_motivation",
            "target_audience": "Indian students and young adults",
        }

    def mark_topic_used(self, topic_id: Optional[str]) -> None:
        if not topic_id:
            return
        self.db.execute(
            "UPDATE topics SET use_count = use_count + 1, last_used_at = ? WHERE id = ?",
            (utc_now_iso(), topic_id),
        )

    def suggest_with_llm(
        self,
        router: LLMRouter,
        category: str = "student_motivation",
        count: int = 5,
        job_id: Optional[str] = None,
    ) -> List[dict]:
        if self.prompt_manager is None:
            raise ValueError("PromptManager required for LLM topic suggestions.")
        recent = self.db.fetch_all(
            "SELECT topic_text AS topic, hook FROM scripts ORDER BY created_at DESC LIMIT 12"
        )
        prompt = self.prompt_manager.build_topic_prompt(
            category=category, count=count, recent_history=recent
        )
        result = router.route(
            LLMRequest(
                operation="topic_generation",
                prompt=prompt,
                system_instruction=DEFAULT_SYSTEM_INSTRUCTION,
                json_schema=get_topic_suggestions_json_schema(),
                metadata={"category": category, "count": count},
            ),
            job_id=job_id,
        )
        topics = (result.response.parsed_json or {}).get("topics", [])
        saved: List[dict] = []
        for item in topics:
            title = str(item.get("title", "")).strip()
            if not title:
                continue
            existing = self.db.fetch_one("SELECT id FROM topics WHERE title = ?", (title,))
            if existing:
                continue
            saved.append(
                self.add_topic(
                    title=title,
                    category=str(item.get("category") or category),
                    central_message=str(item.get("central_message") or ""),
                    creative_angle=str(item.get("creative_angle") or ""),
                    source=result.response.provider,
                )
            )
        return saved
