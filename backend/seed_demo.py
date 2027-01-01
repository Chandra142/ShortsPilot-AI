"""Seeds an isolated, clearly labeled Demo Mode workspace (zero access to prod data/APIs)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.models import (
    AgentDecision,
    AudienceInsight,
    CategoryPerformance,
    PublishingSchedule,
    Video,
    VideoSeries,
    Workspace,
)


def seed_demo_workspace(db: Session) -> Workspace:
    existing = db.query(Workspace).filter(Workspace.mode == "demo").first()
    if existing:
        return existing

    now = datetime.now(timezone.utc)
    ws = Workspace(
        id="ws_demo_public",
        name="ShortsPilot Demo Studio [DEMO DATA]",
        slug="demo-studio",
        mode="demo",
        timezone="Asia/Kolkata",
        audience_phase="optimization",
        winning_category="student_motivation",
        onboarding_completed=True,
        onboarding_step=6,
        agent_active=True,
    )
    db.add(ws)
    db.flush()

    db.add(PublishingSchedule(workspace_id=ws.id, automation_enabled=True))
    ser = VideoSeries(
        id="ser_demo_1",
        workspace_id=ws.id,
        title="[DEMO] परीक्षा के अंतिम 7 दिन",
        category="student_motivation",
        format_type="two_part",
        is_fictional=True,
        planned_total_episodes=2,
        status="ACTIVE",
        is_demo=True,
    )
    db.add(ser)
    db.flush()

    samples = [
        ("vid_demo_1", "[DEMO] सुबह के पहले 10 मिनट का नियम", "student_motivation", 34.2, "PUBLISHED", ser.id, 1, 2, 1),
        ("vid_demo_2", "[DEMO] जब दोस्तों की नौकरी लगे और तुम अभी तैयारी में हो", "career_struggles", 36.8, "PUBLISHED", None, None, None, 2),
        ("vid_demo_3", "[DEMO] फोन स्क्रॉल रोकने का शांत तरीका", "productivity", 32.5, "SCHEDULED", None, None, None, 3),
        ("vid_demo_4", "[DEMO] परीक्षा के अंतिम 7 दिन — Part 2", "student_motivation", 35.0, "READY_FOR_REVIEW", ser.id, 2, 2, 0),
    ]
    for vid, title, cat, dur, st, sid, pnum, tparts, days_ago in samples:
        db.add(
            Video(
                id=vid,
                workspace_id=ws.id,
                topic_text=title,
                category=cat,
                title=title,
                description="Simulated demonstration record for product tour only.",
                status=st,
                quality_status="PASS",
                duration_seconds=dur,
                series_id=sid,
                part_number=pnum,
                total_parts=tparts,
                is_demo=True,
                created_at=now - timedelta(days=days_ago),
            )
        )

    demo_cats = [
        ("student_motivation", 6, 5, 3920.0, 74.2, 86.4, 0.35, "confident"),
        ("career_struggles", 5, 4, 3150.0, 68.5, 72.1, 0.25, "emerging"),
        ("discipline", 4, 3, 2410.0, 64.0, 61.5, 0.20, "emerging"),
        ("productivity", 3, 2, 1890.0, 58.3, 49.0, 0.20, "emerging"),
    ]
    for cat, vc, mc, mv, ret, sc, w, conf in demo_cats:
        db.add(
            CategoryPerformance(
                workspace_id=ws.id,
                category=cat,
                learning_phase="optimization",
                video_count=vc,
                mature_video_count=mc,
                median_views=mv,
                median_engaged_views=round(mv * 0.62, 1),
                median_retention_pct=ret,
                composite_score=sc,
                allocation_weight=w,
                confidence_level=conf,
            )
        )

    db.add(
        AudienceInsight(
            workspace_id=ws.id,
            insight_type="category_ranking",
            summary="[DEMO DATA] Simulated audience retention is strongest on concise 34s Student Motivation stories.",
            source="demo_simulation",
            is_demo=True,
        )
    )
    db.add(
        AgentDecision(
            workspace_id=ws.id,
            decision_type="phase_transition",
            chosen_value="exploration->optimization",
            reason="[DEMO DATA] Optimization (60/40) leaning toward Student Motivation & Career Struggles while exploring.",
        )
    )
    db.commit()
    return ws
