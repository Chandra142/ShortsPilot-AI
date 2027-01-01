"""Schedule — Minimal daily slots, analytics sync, series queue & learning controls."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from core.agent import AutonomousAgent
from core.content_strategy import ContentStrategy
from core.scheduler import (
    get_all_managed_tasks_status,
    set_all_managed_tasks_enabled,
)
from core.series_manager import SeriesManager
from core.topic_generator import CATEGORIES
from core.youtube_uploader import YouTubeUploader
from dashboard.components import friendly_status_badge, get_db, get_settings

settings = get_settings()
db = get_db()
yt = YouTubeUploader(settings, db)
yt_status = yt.get_status()
strategy_eng = ContentStrategy(settings, db)
strategy_snap = strategy_eng.get_current_snapshot()
series_mgr = SeriesManager(db, max_episodes=settings.max_series_episodes)

gen_t1 = db.get_setting("generation_time_1", settings.generation_time_1) or settings.generation_time_1
gen_t2 = db.get_setting("generation_time_2", settings.generation_time_2) or settings.generation_time_2
pub_t1 = db.get_setting("publish_time_1", settings.publish_time_1) or settings.publish_time_1
pub_t2 = db.get_setting("publish_time_2", settings.publish_time_2) or settings.publish_time_2
an_time = db.get_setting("analytics_sync_time", settings.analytics_sync_time) or settings.analytics_sync_time
daily_limit = int(db.get_setting("daily_video_limit", str(settings.daily_video_limit)) or settings.daily_video_limit)
learning_on = (db.get_setting("audience_learning_enabled", str(settings.audience_learning_enabled).lower()) or "true").lower() == "true"
review_req = (db.get_setting("require_review_before_publish", "true") or "true").lower() == "true"
auto_series = (db.get_setting("auto_series_enabled", "true") or "true").lower() == "true"
locked_cat = (db.get_setting("locked_category", "") or "auto").strip().lower() or "auto"

tasks_info = get_all_managed_tasks_status()
any_registered = any(bool(t.get("registered")) for t in tasks_info.values())
tasks_enabled = any(bool(t.get("registered") and t.get("enabled")) for t in tasks_info.values())

# Top live switches
top_l, top_r1, top_r2 = st.columns([2.6, 1, 1], vertical_alignment="center")
with top_l:
    st.caption(
        f"Timezone: **Asia/Kolkata (IST)**  •  Channel: **{yt_status.channel_handle or '@RedditEmo'}**  •  "
        f"Preferred category: **{strategy_snap['best_category_label']}**"
    )
with top_r1:
    new_learn_toggle = st.toggle("Automatic learning", value=learning_on, key="sched_learn_toggle")
    if new_learn_toggle != learning_on:
        db.set_setting("audience_learning_enabled", "true" if new_learn_toggle else "false")
        st.rerun()
with top_r2:
    if any_registered:
        toggle_val = st.toggle("Daily automation", value=tasks_enabled, key="sched_auto_toggle")
        if toggle_val != tasks_enabled:
            ok, msg = set_all_managed_tasks_enabled(toggle_val)
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)
    else:
        st.caption("Tasks not registered")

# Daily schedule cards (exact 2 gen slots + 2 publish slots + analytics time)
with st.container(horizontal=True):
    st.metric("Generate Short 1", gen_t1, "IST daily", border=True, delta_color="off")
    st.metric("Publish slot 1", pub_t1, "IST daily", border=True, delta_color="off")
    st.metric("Generate Short 2", gen_t2, "IST daily", border=True, delta_color="off")
    st.metric("Publish slot 2", pub_t2, "IST daily", border=True, delta_color="off")
    st.metric("Analytics sync", an_time, "IST daily", border=True, delta_color="off")

# Editable schedule preferences
with st.card("Schedule & learning settings", icon=":material/tune:"):
    with st.form("minimal_schedule_form", border=False):
        c1, c2, c3, c4, c5 = st.columns(5)
        with c1:
            in_g1 = st.text_input("Gen 1 (IST)", value=gen_t1)
        with c2:
            in_p1 = st.text_input("Pub 1 (IST)", value=pub_t1)
        with c3:
            in_g2 = st.text_input("Gen 2 (IST)", value=gen_t2)
        with c4:
            in_p2 = st.text_input("Pub 2 (IST)", value=pub_t2)
        with c5:
            in_an = st.text_input("Analyze (IST)", value=an_time)

        sc1, sc2 = st.columns([2, 1], vertical_alignment="bottom")
        cat_opts = ["auto"] + list(CATEGORIES.keys())
        sel_idx = cat_opts.index(locked_cat) if locked_cat in cat_opts else 0
        with sc1:
            new_lock = st.selectbox(
                "Preferred content category",
                cat_opts,
                index=sel_idx,
                format_func=lambda k: "Auto (learn from real audience behavior)" if k == "auto" else CATEGORIES.get(k, k),
            )
        with sc2:
            new_lim = st.number_input("Videos per day", min_value=1, max_value=3, value=daily_limit)

        t1, t2 = st.columns(2)
        with t1:
            new_series = st.toggle("Allow Part 1 / Part 2 / Part 3 series", value=auto_series)
        with t2:
            new_review = st.toggle("Require review before publishing", value=review_req)

        if st.form_submit_button("Save schedule", icon=":material/save:", type="primary"):
            db.set_setting("generation_time_1", in_g1.strip() or "08:00")
            db.set_setting("generation_time_2", in_g2.strip() or "14:00")
            db.set_setting("publish_time_1", in_p1.strip() or "12:30")
            db.set_setting("publish_time_2", in_p2.strip() or "19:00")
            db.set_setting("daily_publish_times", f"{in_p1.strip() or '12:30'},{in_p2.strip() or '19:00'}")
            db.set_setting("analytics_sync_time", in_an.strip() or "22:00")
            db.set_setting("daily_video_limit", str(int(new_lim)))
            db.set_setting("locked_category", "" if new_lock == "auto" else new_lock)
            db.set_setting("auto_series_enabled", "true" if new_series else "false")
            db.set_setting("require_review_before_publish", "true" if new_review else "false")
            st.success("Schedule & strategy saved. Re-run install_scheduler.ps1 if you changed Windows task clock times.")
            st.rerun()

# Windows Task status table (compact)
if any_registered:
    with st.card("Registered Windows tasks", icon=":material/task_alt:"):
        task_rows = []
        for tname, info in tasks_info.items():
            nrt = str(info.get("next_run_time") or "")
            if "T" in nrt:
                nrt = nrt.replace("T", " ")[:19]
            task_rows.append({
                "Task": tname,
                "State": info.get("state", "—"),
                "Next run": nrt or "—",
                "Command": info.get("arguments", "—"),
            })
        st.dataframe(pd.DataFrame(task_rows), hide_index=True, alt="Registered Windows scheduled tasks")

# Upcoming series episodes & Manual actions
col_a, col_b = st.columns([3, 2])
with col_a:
    with st.card("Upcoming series episodes", icon=":material/playlist_play:", height="stretch"):
        upcoming = series_mgr.list_upcoming_episodes(limit=8)
        legacy_p2 = db.fetch_all("SELECT topic_text, category, part_number, total_parts FROM series_queue WHERE status='PENDING' ORDER BY created_at ASC LIMIT 5")
        if upcoming:
            for ep in upcoming:
                fict = " (fictional)" if ep.get("is_fictional") else ""
                st.markdown(
                    f"**Ep {ep['episode_number']}/{ep['planned_total_episodes']}:** {ep['topic_text']}  "
                    f"{friendly_status_badge('DRAFT' if ep['status'] == 'PENDING' else 'READY_FOR_REVIEW')}"
                )
                st.caption(f"Series: {ep['series_title']}{fict}  •  {CATEGORIES.get(ep['category'], ep['category'])}")
        elif legacy_p2:
            for p2 in legacy_p2:
                st.caption(f"Part {p2['part_number']}/{p2['total_parts']}: {p2['topic_text']} ({CATEGORIES.get(p2['category'], p2['category'])})")
        else:
            st.caption("No upcoming multi-part episodes queued yet.")

with col_b:
    with st.card("Run manually", icon=":material/play_circle:", height="stretch"):
        if st.button("Sync views & review strategy", icon=":material/insights:", width="stretch"):
            with st.spinner("Syncing real YouTube stats..."):
                out = AutonomousAgent(settings, db).run_analysis_cycle(allow_gemini_notes=False)
                st.success(f"Phase: {out.get('phase', out['status'])} — {out.get('sync', {}).get('reason', '')}")
                st.rerun()
        if st.button("Reset learning to exploration", icon=":material/restart_alt:", width="stretch"):
            strategy_eng.optimizer.reset_strategy()
            st.info("Strategy reset to balanced exploration.")
            st.rerun()
        st.caption(
            "Note: Local FFmpeg rendering requires this laptop to be powered on at 08:00 and 14:00 IST. "
            "Scheduled publications run on YouTube's servers after upload."
        )

recent_runs = db.fetch_all(
    "SELECT schedule_date AS Date, run_time_local AS Slot, status AS Status, note AS Summary FROM scheduled_jobs ORDER BY created_at DESC LIMIT 10"
)
if recent_runs:
    with st.card("Recent automation results", icon=":material/history:"):
        st.dataframe(pd.DataFrame(recent_runs), hide_index=True, alt="Recent daily automation runs")
