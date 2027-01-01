"""Create — Clean, one-click Hindi Short studio with automatic or series format."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from core.series_manager import SeriesManager
from core.topic_generator import CATEGORIES, EXPLORATION_CATEGORIES
from dashboard.components import (
    friendly_status_badge,
    get_db,
    get_settings,
    launch_generation_thread,
    safe_read_bytes,
)

settings = get_settings()
db = get_db()

st.caption("Leave topic empty and choose Automatic category to let ShortsPilot pick an unused idea from its learning rotation.")

SIMPLE_STEPS = [
    ("Preparing script", 25),
    ("Creating voiceover", 50),
    ("Collecting visuals", 65),
    ("Editing video", 88),
    ("Checking quality", 95),
    ("Ready", 100),
]

with st.card("New Short", icon=":material/auto_awesome:"):
    with st.form("studio_create_form", border=False):
        topic_in = st.text_input(
            "Topic (optional)",
            placeholder="e.g. दस मिनट की शुरुआत — or leave empty for an automatic topic",
        )
        c_cat, c_fmt = st.columns(2, vertical_alignment="bottom")
        with c_cat:
            cat_opts = ["auto"] + EXPLORATION_CATEGORIES + [k for k in CATEGORIES.keys() if k not in EXPLORATION_CATEGORIES]
            category_choice = st.selectbox(
                "Category",
                cat_opts,
                index=0,
                format_func=lambda k: "Automatic (learning rotation)" if k == "auto" else CATEGORIES.get(k, k),
            )
        with c_fmt:
            format_choice = st.segmented_control(
                "Format",
                ["Standalone", "Auto series", "2-part", "3-part"],
                default="Standalone",
                required=True,
                key="create_format_choice",
            )

        # Collapsed Advanced Options (zero clutter by default!)
        manual_script = ""
        use_music = bool(settings.background_music_enabled)
        tts_choice = settings.tts_provider or "gemini_tts"
        visual_src = settings.visual_provider or "wikimedia"
        allow_proc = False
        preview_mode = False
        is_fictional = False
        with st.expander("Advanced options", icon=":material/tune:"):
            is_fictional = st.checkbox(
                "Label as fictional story (काल्पनिक कहानी)",
                value=False,
            )
            manual_script = st.text_area(
                "Custom Hindi script (optional)",
                placeholder="Paste your own Hindi script here to skip automatic writing.",
                height=120,
            )
            ac1, ac2 = st.columns(2)
            with ac1:
                tts_choice = st.selectbox(
                    "Voiceover",
                    ["gemini_tts", "auto_cloud", "azure_tts", "espeak"],
                    index=0,
                    format_func=lambda x: {
                        "gemini_tts": "Gemini Hindi voice (default)",
                        "auto_cloud": "Auto cloud Hindi voice",
                        "azure_tts": "Azure Hindi voice",
                        "espeak": "Legacy offline voice",
                    }.get(x, x),
                )
                use_music = st.checkbox("Include background music (if licensed track exists)", value=use_music)
            with ac2:
                visual_src = st.selectbox(
                    "Visual source",
                    ["wikimedia", "auto", "local", "procedural"],
                    index=0,
                    format_func=lambda x: {
                        "wikimedia": "Wikimedia Commons (default)",
                        "auto": "Auto verified visuals",
                        "local": "Local footage folder",
                        "procedural": "Minimal gradient backdrop",
                    }.get(x, x),
                )
                preview_mode = st.checkbox("Fast low-res preview", value=False)
                allow_proc = st.checkbox("Use minimal backdrop if no photo matches", value=False)

        submitted = st.form_submit_button(
            "Generate Video",
            icon=":material/movie_creation:",
            type="primary",
            width="stretch",
        )

if submitted:
    from core.topic_generator import TopicGenerator

    has_manual = bool(manual_script.strip())
    has_topic = bool(topic_in.strip())
    if category_choice == "auto":
        picked = TopicGenerator(db).select_next_topic()
        resolved_cat = picked["category"]
        resolved_topic = topic_in.strip() or picked["title"]
    else:
        resolved_cat = category_choice
        resolved_topic = topic_in.strip()

    mode_val = "manual" if has_manual else ("semi_auto" if has_topic else "autonomous")
    s_id = None
    part_num = None
    total_parts = None
    if not has_manual and format_choice in {"2-part", "3-part"}:
        total_parts = 3 if format_choice == "3-part" else 2
        part_num = 1
        title_base = resolved_topic or CATEGORIES.get(resolved_cat, resolved_cat)
        ep_topics = [f"{title_base} — Part {i}" for i in range(1, total_parts + 1)]
        created_ser = SeriesManager(db, max_episodes=settings.max_series_episodes).create_series(
            title=title_base,
            category=resolved_cat,
            episode_topics=ep_topics,
            format_type="three_part" if total_parts == 3 else "two_part",
            is_fictional=True if is_fictional else None,
            voice_config=settings.tts_voice,
        )
        s_id = created_ser["id"]

    job_id = launch_generation_thread(
        {
            "mode": mode_val,
            "topic": "" if (mode_val == "autonomous" and not s_id and category_choice == "auto") else resolved_topic,
            "category": resolved_cat,
            "manual_script": manual_script.strip() if has_manual else None,
            "preferred_provider": "auto",
            "tts_provider": tts_choice,
            "visual_source": visual_src,
            "allow_procedural_fallback": bool(allow_proc),
            "use_music": bool(use_music),
            "preview_mode": bool(preview_mode),
            "series_id": s_id,
            "part_number": part_num,
            "total_parts": total_parts,
        }
    )
    st.session_state["studio_active_job_id"] = job_id
    st.success("Started creating your video. You can watch live progress below.")


@st.fragment(run_every="2s")
def _studio_progress() -> None:
    jid = st.session_state.get("studio_active_job_id")
    if not jid:
        return
    job = db.fetch_one("SELECT * FROM generation_jobs WHERE id = ?", (jid,))
    if not job:
        return

    status = job["status"]
    pct = float(job.get("progress_pct") or 0.0)
    with st.card("Creation progress", icon=":material/hourglass_top:"):
        top_l, top_r = st.columns([4, 1], vertical_alignment="center")
        with top_l:
            step_lbl = "Ready" if status == "READY_FOR_REVIEW" else (
                "Paused" if status in {"PAUSED_WAITING_QUOTA", "PAUSED_WAITING_API", "PAUSED_RESOURCES"} else (
                    "Failed" if status == "FAILED" else "Preparing script"
                )
            )
            if status not in {"READY_FOR_REVIEW", "FAILED", "PAUSED_WAITING_QUOTA", "PAUSED_WAITING_API", "PAUSED_RESOURCES"}:
                for label, thresh in SIMPLE_STEPS:
                    if pct <= thresh:
                        step_lbl = label
                        break
            st.markdown(f"**{step_lbl}**  {friendly_status_badge(status)}")
        with top_r:
            if status in {"QUEUED", "GENERATING_SCRIPT", "PLANNING_SCENES", "GENERATING_VOICE", "COLLECTING_VISUALS", "RENDERING", "CHECKING_QUALITY"}:
                if st.button("Cancel", icon=":material/close:", key=f"c_cancel_{jid}"):
                    from core.job_manager import JobManager
                    JobManager(db).request_cancel(jid)
                    st.info("Stopping generation...")

        st.progress(min(1.0, max(0.0, pct / 100.0)))
        st.caption("Preparing script → Creating voiceover → Collecting visuals → Editing video → Checking quality → Ready")

        if status == "PAUSED_WAITING_QUOTA":
            retry_str = ""
            nra = job.get("next_retry_at") or ""
            if nra:
                try:
                    dt = datetime.fromisoformat(nra.replace("Z", "+00:00")).astimezone(ZoneInfo(settings.timezone))
                    retry_str = f" Next available retry: **{dt.strftime('%d %b, %I:%M %p IST')}**."
                except ValueError:
                    pass
            st.warning(
                f"Daily free voice quota has been reached for this model. Your script is saved safely.{retry_str}",
                title="Paused until quota resets",
                icon=":material/schedule:",
            )
        elif status in {"PAUSED_WAITING_API", "PAUSED_RESOURCES"}:
            st.warning(
                "Generation paused safely because a cloud service or memory limit needed a break. Your work is saved.",
                title="Paused safely",
                icon=":material/pause_circle:",
            )
        elif status == "FAILED":
            st.error(
                "Something interrupted this video. Please try again or check Settings → System logs for details.",
                title="Generation interrupted",
            )

        if job.get("video_id"):
            vid = db.fetch_one("SELECT * FROM videos WHERE id = ?", (job["video_id"],))
            if vid:
                vc1, vc2 = st.columns([1, 2], vertical_alignment="center")
                v_bytes = safe_read_bytes(vid.get("video_path"))
                with vc1:
                    if v_bytes:
                        st.video(v_bytes)
                with vc2:
                    st.markdown(f"**{vid['title']}**")
                    st.caption(f"{vid['duration_seconds']:.0f}s  •  Ready for review")
                    if v_bytes:
                        st.download_button(
                            "Download MP4",
                            data=v_bytes,
                            file_name="shortspilot_video.mp4",
                            mime="video/mp4",
                            icon=":material/download:",
                            key=f"c_dl_{vid['id']}",
                        )
                    if st.button("Open in Library", icon=":material/video_library:", key=f"c_lib_{vid['id']}"):
                        st.switch_page("dashboard/library.py")


_studio_progress()
