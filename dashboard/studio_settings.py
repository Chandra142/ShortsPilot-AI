"""Settings — All advanced controls cleanly tucked behind collapsible sections."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from config import upsert_env_values
from core.job_manager import JobManager
from core.pipeline import ShortsPipeline
from core.recovery_manager import cleanup_temp_and_cache
from core.resource_monitor import directory_size_mb, get_resource_snapshot
from core.security import mask_key, register_secrets
from core.voice_generator import VoiceGenerator
from core.youtube_uploader import YouTubeUploader
from dashboard.components import (
    friendly_status_badge,
    get_db,
    get_router,
    get_settings,
)
from scripts.backup import create_backup

settings = get_settings()
db = get_db()
router = get_router()
yt = YouTubeUploader(settings, db)
vg = VoiceGenerator(settings, db=db)

st.caption("Advanced configuration, connections, storage, and diagnostics. Credentials are always masked.")

# 1. AI Connection
with st.expander("AI connection", icon=":material/auto_awesome:"):
    gem_ready = bool(settings.gemini_api_key and router.cost_guard.is_gemini_free_tier_confirmed())
    st.markdown(f"**Gemini text & voice:** {friendly_status_badge('CONNECTED' if gem_ready else 'DISCONNECTED')}")
    st.caption(f"Text model: `{settings.gemini_model}`  •  Voice model: `{settings.gemini_tts_model}`  •  Key: `{mask_key(settings.gemini_api_key) or 'missing'}`")
    st.caption(f"Zero-budget guard: **{'On' if not settings.allow_paid_api else 'Off'}**  •  Offline templates: **Off**")
    with st.form("adv_ai_form"):
        new_key = st.text_input("Update Gemini API key (leave blank to keep)", type="password")
        free_ok = st.checkbox("My Google AI Studio project has billing disabled (free tier only)", value=router.cost_guard.is_gemini_free_tier_confirmed())
        if st.form_submit_button("Save AI settings", icon=":material/save:"):
            updates = {"GEMINI_FREE_TIER_CONFIRMED": "true" if free_ok else "false"}
            if new_key.strip():
                updates["GEMINI_API_KEY"] = new_key.strip()
                register_secrets([new_key.strip()])
            upsert_env_values(updates)
            router.cost_guard.set_gemini_free_tier_confirmed(free_ok)
            get_settings(force_reload=True)
            st.success("Saved.")
            st.rerun()

# 2. YouTube Account
with st.expander("YouTube account", icon=":material/smart_display:"):
    yt_status = yt.get_status()
    if yt_status.connected:
        st.markdown(f"**Status:** {friendly_status_badge('CONNECTED')}  •  **{yt_status.channel_title}** (`{yt_status.channel_handle}`)")
        st.caption(
            f"Upload: **On**  •  Schedule existing (`youtube.force-ssl`): **{'On' if yt_status.manage_scope_present else 'Needs reauth'}**  •  "
            f"Analytics v2 (`yt-analytics.readonly`): **{'On' if yt_status.analytics_scope_present else 'Needs reauth'}**"
        )
    elif yt_status.token_expired:
        st.markdown(f"**Status:** {friendly_status_badge('EXPIRED')}")
        st.warning(yt_status.message)
    else:
        st.markdown(f"**Status:** {friendly_status_badge('DISCONNECTED')}")
        st.caption(yt_status.message)

    yc1, yc2 = st.columns(2)
    with yc1:
        needs_reauth = yt_status.token_expired or (
            yt_status.connected and (not yt_status.manage_scope_present or not yt_status.analytics_scope_present)
        )
        btn_lbl = "Reconnect / reauthorize YouTube" if needs_reauth else "Connect YouTube"
        if st.button(btn_lbl, icon=":material/link:", disabled=not (yt_status.library_installed and yt_status.client_secret_present)):
            try:
                info = yt.connect_desktop_oauth(expected_handle="@RedditEmo")
                st.success(f"Connected to {info['channel_title']} ({info['channel_handle']}).")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not connect: {exc}")
    with yc2:
        if st.button("Disconnect YouTube", icon=":material/link_off:", disabled=not yt_status.token_present):
            yt.disconnect()
            st.info("Disconnected.")
            st.rerun()
    st.caption(
        "Note: Google OAuth apps in **Testing** mode expire refresh tokens roughly every **7 days**. "
        "To avoid re-authorizing weekly, switch your OAuth consent screen to **In production** in Google Cloud Console "
        "(personal use stays private and free)."
    )

# 3. API Quotas
with st.expander("API quotas", icon=":material/data_usage:"):
    summary = router.usage_tracker.get_summary_today()
    max_txt = int(db.get_setting("max_llm_requests_per_day") or settings.max_llm_requests_per_day)
    max_tts = int(db.get_setting("max_tts_requests_per_day") or settings.max_tts_requests_per_day)
    qc1, qc2, qc3 = st.columns(3)
    with qc1:
        st.metric("Text requests today", f"{summary['api_requests']} / {max_txt}", border=True)
    with qc2:
        st.metric("Voice requests today", f"{summary['tts_requests']} / {max_tts}", border=True)
    with qc3:
        st.metric("Estimated cost", "$0.00" if not settings.allow_paid_api else "Check billing", border=True)
    tts_models = router.usage_tracker.get_tts_usage_by_model_today()
    if tts_models:
        st.dataframe(pd.DataFrame(tts_models), hide_index=True, alt="Today's TTS usage by model")

# 4. Hardware and Storage
with st.expander("Hardware and storage", icon=":material/memory:"):
    snap = get_resource_snapshot(settings.output_dir)
    hc1, hc2, hc3 = st.columns(3)
    with hc1:
        st.metric("Available RAM", f"{snap.available_ram_mb:.0f} MB", f"{snap.total_ram_mb:.0f} MB total", border=True, delta_color="off")
    with hc2:
        st.metric("CPU", f"{snap.cpu_pct:.1f}%", border=True)
    with hc3:
        st.metric("Free disk", f"{snap.free_disk_mb / 1024:.1f} GB", border=True)
    st.caption(f"Cache: {directory_size_mb(settings.cache_dir):.1f} MB  •  Temp: {directory_size_mb(settings.temp_dir):.1f} MB  •  Output: {directory_size_mb(settings.output_dir):.1f} MB")
    if st.button("Clean temporary files", icon=":material/cleaning_services:"):
        res = cleanup_temp_and_cache(settings, clear_temp_all=True)
        st.success(f"Reclaimed {res['reclaimed_mb']} MB.")

# 5. Backup and Recovery
with st.expander("Backup and recovery", icon=":material/backup:"):
    if st.button("Create database backup", icon=":material/save:", type="primary"):
        bdir = create_backup()
        st.success(f"Backup saved to `{bdir}` (secrets excluded).")
    paused = db.fetch_all("SELECT id, status, topic_text, retry_reason, next_retry_at FROM generation_jobs WHERE status IN ('PAUSED_WAITING_QUOTA','PAUSED_WAITING_API','PAUSED_RESOURCES') ORDER BY updated_at DESC LIMIT 10")
    if paused:
        st.markdown("**Paused drafts**")
        for pj in paused:
            st.caption(f"{pj['topic_text'] or 'Auto topic'} — {friendly_status_badge(pj['status'])}: {pj.get('retry_reason') or 'waiting'}")
            up_wav = st.file_uploader("Upload WAV narration to complete without TTS quota", type=["wav", "mp3", "m4a"], key=f"set_wav_{pj['id']}")
            if up_wav and st.button("Finish with WAV", key=f"set_fw_{pj['id']}"):
                tmp_a = settings.temp_dir / f"wav_{pj['id']}_{up_wav.name}"
                tmp_a.write_bytes(up_wav.getvalue())
                full_j = JobManager(db).get_job(pj["id"])
                res = ShortsPipeline(settings, db).run(mode=full_j["mode"], topic=full_j["topic_text"], category=full_j["category"], user_audio_path=tmp_a, existing_job_id=pj["id"])
                st.success(f"Finished: {res.video_id}")
                st.rerun()

# 6. System Logs
with st.expander("System logs", icon=":material/receipt_long:"):
    rows = db.fetch_all("SELECT created_at AS Time, level AS Level, stage AS Stage, message AS Message FROM generation_events ORDER BY id DESC LIMIT 40")
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, alt="Sanitized recent event logs")
    else:
        st.caption("No events recorded yet.")
