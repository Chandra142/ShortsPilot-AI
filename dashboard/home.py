"""Home — Calm, minimal studio overview with compact Audience Insights."""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from core.content_strategy import ContentStrategy
from core.performance_tracker import PerformanceTracker
from core.scheduler import compute_next_managed_activity, get_all_managed_tasks_status
from core.topic_generator import CATEGORIES
from core.youtube_uploader import YouTubeUploader
from dashboard.components import (
    friendly_status_badge,
    get_db,
    get_settings,
    safe_read_bytes,
)

settings = get_settings()
db = get_db()
yt = YouTubeUploader(settings, db)
yt_status = yt.get_status()
stats = db.get_overview_stats()
tracker = PerformanceTracker(db, yt)
strategy_snap = ContentStrategy(settings, db).get_current_snapshot()

# Today's generation count (IST date)
tz_ist = ZoneInfo(settings.timezone)
today_ist = datetime.now(tz_ist).strftime("%Y-%m-%d")
daily_limit = int(db.get_setting("daily_video_limit", str(settings.daily_video_limit)) or settings.daily_video_limit)
done_today = db.fetch_one(
    "SELECT COUNT(*) AS c FROM scheduled_jobs WHERE schedule_date = ? AND status IN ('COMPLETED','READY_FOR_REVIEW')",
    (today_ist,),
)["c"]
gen_today_label = f"{min(done_today, daily_limit)}/{daily_limit}"
published_count = stats["published"]
views_summary = tracker.get_channel_views_summary(days=30)
views_display = f"{views_summary['total_views']:,}" if views_summary["total_views"] is not None else "—"

# Agent state
latest_job = db.fetch_one(
    "SELECT status, topic_text, retry_reason, next_retry_at FROM generation_jobs ORDER BY updated_at DESC LIMIT 1"
)
if stats["active_jobs"] > 0:
    agent_status = "RUNNING"
elif latest_job and latest_job["status"] in {"PAUSED_WAITING_QUOTA", "PAUSED_WAITING_API", "PAUSED_RESOURCES"}:
    agent_status = "PAUSED"
elif latest_job and latest_job["status"] == "FAILED":
    agent_status = "FAILED"
else:
    agent_status = "READY"

# Brand & status strip
h1, h2 = st.columns([3, 1], vertical_alignment="center")
with h1:
    channel_label = (
        f"{yt_status.channel_handle or yt_status.channel_title} {friendly_status_badge('CONNECTED')}"
        if yt_status.connected
        else (
            f"YouTube {friendly_status_badge('EXPIRED')}"
            if yt_status.token_expired
            else f"YouTube {friendly_status_badge('DISCONNECTED')}"
        )
    )
    st.caption(f"ShortsPilot AI  •  {channel_label}  •  Studio {friendly_status_badge(agent_status)}")
with h2:
    if st.button("Generate a Short", icon=":material/add_circle:", type="primary", width="stretch"):
        st.switch_page("dashboard/create.py")

# Action-required alerts ONLY when needed
if yt_status.token_expired:
    c_warn, c_btn = st.columns([4, 1], vertical_alignment="center")
    with c_warn:
        st.warning(yt_status.message, title="YouTube reconnect needed", icon=":material/link_off:")
    with c_btn:
        if st.button("Open Settings", width="stretch"):
            st.switch_page("dashboard/studio_settings.py")
elif yt_status.connected and (not yt_status.analytics_scope_present or not yt_status.manage_scope_present):
    st.info(
        yt_status.message + " Open Settings → YouTube account to reauthorize once.",
        title="YouTube permissions update recommended",
        icon=":material/analytics:",
    )
elif agent_status == "PAUSED" and latest_job:
    nra = latest_job.get("next_retry_at") or ""
    retry_note = ""
    if nra:
        try:
            dt = datetime.fromisoformat(nra.replace("Z", "+00:00")).astimezone(tz_ist)
            retry_note = f" Next retry: {dt.strftime('%d %b, %I:%M %p IST')}."
        except ValueError:
            pass
    st.warning(
        f"A recent draft is paused.{retry_note} Ready videos remain available in Library.",
        title="Action needed",
        icon=":material/pause_circle:",
    )

# Minimal KPI row (consistent parts across cards)
phase_map = {
    "exploration": "Exploration",
    "optimization": "Optimization",
    "niche_development": "Niche focus",
    "continuous_improvement": "Improving",
}
phase_label = phase_map.get(strategy_snap["phase"], "Exploration")
best_cat_label = strategy_snap["best_category_label"]

with st.container(horizontal=True):
    st.metric("Today's videos", gen_today_label, border=True)
    st.metric("Published videos", published_count, border=True)
    st.metric("Channel views (30d public)", views_display, border=True, help=views_summary["period_label"])
    st.metric("Learning phase", phase_label, border=True, help=f"Leading category: {best_cat_label}")

# Latest video & next scheduled activity side by side
latest_vid = db.fetch_one(
    "SELECT id, title, category, cover_path, duration_seconds, status, part_number, total_parts, created_at FROM videos ORDER BY created_at DESC LIMIT 1"
)
gen_t1 = db.get_setting("generation_time_1", settings.generation_time_1) or settings.generation_time_1
gen_t2 = db.get_setting("generation_time_2", settings.generation_time_2) or settings.generation_time_2
pub_t1 = db.get_setting("publish_time_1", settings.publish_time_1) or settings.publish_time_1
pub_t2 = db.get_setting("publish_time_2", settings.publish_time_2) or settings.publish_time_2
an_time = db.get_setting("analytics_sync_time", settings.analytics_sync_time) or settings.analytics_sync_time
next_act = compute_next_managed_activity(gen_t1, gen_t2, pub_t1, pub_t2, an_time, settings.timezone)
task_map = get_all_managed_tasks_status()
auto_on = any(bool(t.get("registered") and t.get("enabled")) for t in task_map.values())

col_left, col_right = st.columns([3, 2])
with col_left:
    with st.card("Latest video", icon=":material/smart_display:", height="stretch"):
        if latest_vid:
            img_col, meta_col = st.columns([1, 2], vertical_alignment="center")
            with img_col:
                cover_bytes = safe_read_bytes(latest_vid.get("cover_path"))
                if cover_bytes:
                    st.image(cover_bytes, alt=f"Cover for {latest_vid['title']}", width=140)
            with meta_col:
                st.markdown(f"**{latest_vid['title']}**")
                date_label = str(latest_vid.get("created_at") or "")[:10]
                cat_lbl = CATEGORIES.get(latest_vid.get("category") or "", latest_vid.get("category") or "")
                part_str = f"  •  Part {latest_vid['part_number']}/{latest_vid['total_parts']}" if latest_vid.get("part_number") else ""
                st.caption(f"{cat_lbl}{part_str}  •  {latest_vid['duration_seconds']:.0f}s  •  {date_label}")
                st.markdown(friendly_status_badge(latest_vid["status"]))
                if st.button("Open Library", icon=":material/video_library:", key="home_open_lib"):
                    st.switch_page("dashboard/library.py")
        else:
            st.caption("No videos yet. Click **Generate a Short** to create your first Hindi Short.")

with col_right:
    with st.card("Next scheduled activity", icon=":material/schedule:", height="stretch"):
        st.markdown(
            f"**Daily automation:** {':green-badge[On]' if auto_on else ':gray-badge[Off]'}"
        )
        st.markdown(f"**{next_act['label']}**  \n{next_act['ist_label']}")
        st.caption(f"Best category: **{best_cat_label}**")
        if st.button("Manage schedule", icon=":material/tune:", key="home_open_sched"):
            st.switch_page("dashboard/schedule.py")

# Compact expandable Audience Insights (NO separate primary nav page!)
ai_exp = st.expander(
    f"Audience insights — {best_cat_label}",
    icon=":material/insights:",
    on_change="rerun",
    key="home_audience_insights",
)
with ai_exp:
    if ai_exp.open:
        if not strategy_snap["has_signal"]:
            st.info(
                "Learning audience interests. Not enough public video analytics exist yet — "
                "the agent rotates across two different categories daily and updates rankings once videos are public.",
                title="Learning audience interests",
                icon=":material/school:",
            )
        rankings = strategy_snap.get("rankings") or []
        if rankings:
            df_rank = pd.DataFrame([
                {
                    "Category": CATEGORIES.get(r["category"], r["category"]),
                    "Videos": r["video_count"],
                    "Mature public": r["mature_video_count"],
                    "Median views": r["median_views"] if r["median_views"] is not None else "—",
                    "Retention %": f"{r['median_retention_pct']:.1f}%" if r["median_retention_pct"] is not None else "—",
                    "Score": f"{r['composite_score']:.1f}" if r["composite_score"] is not None else "—",
                }
                for r in rankings[:8]
            ])
            st.dataframe(
                df_rank,
                hide_index=True,
                alt="Audience learning category rankings from real public YouTube snapshots",
            )
        latest_strat = strategy_snap.get("latest_strategy")
        if latest_strat:
            st.caption(f"**Latest decision:** {latest_strat.get('reason', '')}")
            try:
                alloc = json.loads(latest_strat.get("allocation_json") or "{}")
                if alloc and len(alloc) <= 4:
                    alloc_txt = ", ".join(f"{k.replace('_', ' ').title()}: {int(v * 100)}%" for k, v in alloc.items())
                    st.caption(f"**Allocation:** {alloc_txt}")
            except Exception:
                pass
            if latest_strat.get("gemini_notes"):
                st.markdown(f"**Pattern summary:** {latest_strat['gemini_notes']}")
        insights = strategy_snap.get("insights") or []
        if insights:
            st.markdown("**Recent feedback & recommended themes**")
            for ins in insights[:3]:
                st.caption(f"• {ins['summary']}")
