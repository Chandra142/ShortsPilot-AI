"""Library — Clean gallery showing category, series episode, status, and real views."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import streamlit as st

from core.audio_mixer import mix_narration_and_music
from core.metadata_generator import build_metadata, write_metadata_files
from core.performance_tracker import PerformanceTracker
from core.quality_checker import QualityChecker
from core.scene_planner import SceneSpec
from core.scheduler import next_available_publish_slot_from_list_utc, utc_iso_to_ist_label
from core.series_manager import SeriesManager
from core.subtitle_generator import generate_subtitles
from core.topic_generator import CATEGORIES
from core.video_editor import VideoEditor
from core.youtube_uploader import YouTubeUploader
from dashboard.components import (
    friendly_status_badge,
    friendly_status_label,
    get_db,
    get_settings,
    safe_read_bytes,
)
from database.db import utc_now_iso

db = get_db()
settings = get_settings()
yt = YouTubeUploader(settings, db)
yt_status = yt.get_status()
views_map = PerformanceTracker(db, yt).get_latest_views_map()
series_mgr = SeriesManager(db, max_episodes=settings.max_series_episodes)

# Clean filter bar
filter_choice = st.segmented_control(
    "Show",
    ["All", "Ready", "Approved", "Uploaded", "Scheduled", "Published", "Draft"],
    default="All",
    required=True,
    key="lib_filter",
)

status_map = {
    "Ready": ["READY_FOR_REVIEW"],
    "Approved": ["APPROVED"],
    "Uploaded": ["UPLOADED_PRIVATE"],
    "Scheduled": ["SCHEDULED"],
    "Published": ["PUBLISHED"],
    "Draft": ["REJECTED", "CANCELLED"],
}

if filter_choice == "All":
    videos = db.fetch_all("SELECT * FROM videos ORDER BY created_at DESC LIMIT 60")
else:
    sts = status_map[filter_choice]
    videos = db.fetch_all(
        f"SELECT * FROM videos WHERE status IN ({','.join('?' for _ in sts)}) ORDER BY created_at DESC LIMIT 60",
        sts,
    )

if not videos:
    st.info("No videos match this filter yet. Create a Short from **Create**.", icon=":material/video_library:")
    st.stop()


@st.dialog("Preview video", width="small")
def _watch_dialog(video_row: dict) -> None:
    st.markdown(f"**{video_row['title']}**")
    v_bytes = safe_read_bytes(video_row.get("video_path"))
    if v_bytes:
        st.video(v_bytes)
    else:
        st.warning("Video file is missing on disk.")
    st.caption(f"{video_row['duration_seconds']:.0f}s  •  {friendly_status_label(video_row['status'])}")


def _swap_scene_or_retune(vid: dict, scene_num: int, new_asset: dict) -> str:
    """Replace one scene visual or re-burn updated timings without calling Gemini API."""
    out_dir = Path(vid["output_dir"])
    narration_wav = out_dir / "narration.wav"
    sources = json.loads(vid.get("sources_json") or "[]")
    sc_rows = db.fetch_all("SELECT * FROM scenes WHERE script_id = ? ORDER BY scene_number", (vid["script_id"],))
    if not narration_wav.exists() or not sc_rows or not sources:
        raise RuntimeError("Missing audio or scene assets for re-render.")
    scenes = [
        SceneSpec(
            scene_id=sr["id"], scene_number=int(sr["scene_number"]), narration_hindi=sr["narration_hindi"],
            visual_keywords=json.loads(sr["visual_keywords_json"]), visual_description=sr["visual_description"],
            visual_style=sr["visual_style"], mood=sr["mood"],
            caption_chunks=json.loads(sr["caption_chunks_json"]), highlight_words=json.loads(sr["highlight_words_json"]),
            start_time=float(sr["start_time"]), end_time=float(sr["end_time"]),
            duration=float(sr["duration_seconds"]), timing_source=sr["timing_source"],
            asset_id=sr["asset_id"], audio_path=sr["audio_path"],
        )
        for sr in sc_rows
    ]
    lic_name = new_asset["license_name"]
    attr_req = "cc by" in lic_name.lower() and "cc0" not in lic_name.lower()
    lic_url = (
        "https://creativecommons.org/licenses/by/4.0" if "4.0" in lic_name.lower()
        else ("https://creativecommons.org/licenses/by/2.0" if "2.0" in lic_name.lower() else "")
    )
    updated_sources = []
    for s in sources:
        if int(s["scene_number"]) == int(scene_num):
            s = dict(s)
            s.update({
                "asset_id": new_asset["id"], "asset_type": new_asset["asset_type"],
                "source_provider": new_asset["source_provider"], "local_path": new_asset["local_path"],
                "file_hash": new_asset.get("file_hash", ""), "title": new_asset.get("title", ""),
                "creator_name": new_asset.get("creator_name", ""), "source_url": new_asset.get("source_url", ""),
                "license_name": lic_name, "license_url": lic_url,
                "attribution_required": attr_req, "license_verified": True,
            })
        updated_sources.append(s)

    work_dir = settings.temp_dir / f"lib_regen_{vid['id']}"
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        total_dur = float(vid["duration_seconds"])
        _, ass_path, captions, _ = generate_subtitles(
            scenes, out_dir,
            video_width=settings.video_width, video_height=settings.video_height,
            fonts_dir=settings.assets_dir / "fonts", preferred_font_name=settings.subtitle_font_name,
            max_total_duration=total_dur, sources=updated_sources,
        )
        mixed = work_dir / "mixed.m4a"
        mix_narration_and_music(narration_wav, mixed, music_path=None, ffmpeg_path=settings.ffmpeg_path)
        editor = VideoEditor(settings)
        clips = editor.render_all_scenes(scenes, updated_sources, work_dir, reuse_existing=False)
        silent = editor.concatenate_scenes(clips, work_dir / "silent.mp4")
        final_mp4 = out_dir / "final_video.mp4"
        editor.finalize_video(silent, mixed, ass_path, final_mp4, fonts_dir=settings.assets_dir / "fonts", total_duration=total_dur)
        scr = db.fetch_one("SELECT * FROM scripts WHERE id = ?", (vid["script_id"],))
        pkg = json.loads(scr["content_package_json"]) if scr and scr.get("content_package_json") else {}
        yt_src = pkg.get("youtube_metadata") or {}
        cover_base = work_dir / "cover_base.png"
        editor.extract_frame(silent, min(2.0, max(0.3, total_dur * 0.1)), cover_base)
        editor.create_cover_image(cover_base, out_dir / "cover.png", yt_src.get("thumbnail_text", vid["title"][:24]))
        meta = build_metadata(
            topic=vid["topic_text"], category=vid["category"],
            script_hindi=scr["body"] if scr else "", llm_metadata=yt_src,
            sources=updated_sources, tts_provider=vid["tts_provider"], script_provider=vid["script_provider"],
        )
        write_metadata_files(meta, out_dir)
        (out_dir / "sources.json").write_text(json.dumps(updated_sources, ensure_ascii=False, indent=2), encoding="utf-8")
        report = QualityChecker(settings).validate(final_mp4, caption_events=captions, sources=updated_sources, preview_dir=out_dir / "preview_frames")
        QualityChecker.write_report(report, out_dir / "quality_report.json")
        db.execute(
            "UPDATE videos SET description=?, file_size_bytes=?, quality_status=?, quality_report_json=?, sources_json=?, updated_at=? WHERE id=?",
            (meta["description"], final_mp4.stat().st_size, report.overall_status, json.dumps(report.to_dict(), ensure_ascii=False), json.dumps(updated_sources, ensure_ascii=False), utc_now_iso(), vid["id"]),
        )
        db.execute("UPDATE scenes SET asset_id=?, updated_at=? WHERE script_id=? AND scene_number=?", (new_asset["id"], utc_now_iso(), vid["script_id"], int(scene_num)))
        return report.overall_status
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


pub_t1 = db.get_setting("publish_time_1", settings.publish_time_1) or settings.publish_time_1
pub_t2 = db.get_setting("publish_time_2", settings.publish_time_2) or settings.publish_time_2
pub_times = [pub_t1, pub_t2]
occupied_rows = db.fetch_all("SELECT scheduled_publish_at_utc FROM upload_records WHERE scheduled_publish_at_utc IS NOT NULL AND status = 'SCHEDULED'")
occupied_set = {r["scheduled_publish_at_utc"] for r in occupied_rows if r.get("scheduled_publish_at_utc")}

for vid in videos:
    vid_id = vid["id"]
    is_offline_demo = vid["script_provider"] == "manual" and vid["tts_provider"] == "espeak"
    date_label = str(vid.get("created_at") or "")[:10]
    cat_label = CATEGORIES.get(vid.get("category") or "", vid.get("category") or "")
    snap = views_map.get(vid_id)
    if snap and snap.get("views") is not None and snap.get("privacy_status") == "public":
        views_txt = f"{int(snap['views']):,} views"
    elif snap and snap.get("privacy_status") == "private":
        views_txt = "Private"
    else:
        views_txt = "—"

    with st.card(vid["title"][:60], icon=":material/movie:"):
        c_img, c_body = st.columns([1, 3], vertical_alignment="top")
        with c_img:
            cov = safe_read_bytes(vid.get("cover_path"))
            if cov:
                st.image(cov, alt=f"Cover image for {vid['title']}", width=160)
            else:
                st.caption("No cover")

        with c_body:
            part_tag = (
                f"  •  :violet-badge[Part {vid['part_number']}/{vid['total_parts']}]"
                if vid.get("part_number") and vid.get("total_parts")
                else ""
            )
            st.markdown(
                f"{friendly_status_badge(vid['status'])}  •  {cat_label}  •  {vid['duration_seconds']:.0f}s  •  {views_txt}  •  {date_label}"
                + part_tag
                + ("  •  :gray-badge[Offline demo]" if is_offline_demo else "")
            )
            ok_order, order_msg = series_mgr.can_publish_episode(vid.get("series_id"), vid.get("part_number"))
            if not ok_order:
                st.caption(order_msg)

            v_bytes = safe_read_bytes(vid.get("video_path"))
            a1, a2, a3, a4, a5 = st.columns(5)
            with a1:
                if st.button("Watch", icon=":material/play_arrow:", key=f"lib_watch_{vid_id}", width="stretch"):
                    _watch_dialog(vid)
            with a2:
                if v_bytes:
                    st.download_button(
                        "Download",
                        data=v_bytes,
                        file_name=f"{vid['category']}_{date_label}.mp4",
                        mime="video/mp4",
                        icon=":material/download:",
                        key=f"lib_dl_{vid_id}",
                        width="stretch",
                    )
            with a3:
                can_approve = vid["quality_status"] != "FAIL" and vid["status"] in {"READY_FOR_REVIEW", "REJECTED"}
                if st.button("Approve", icon=":material/check:", disabled=not can_approve, key=f"lib_app_{vid_id}", width="stretch"):
                    db.execute("UPDATE videos SET status='APPROVED', approved_at=?, updated_at=? WHERE id=?", (utc_now_iso(), utc_now_iso(), vid_id))
                    st.success("Approved.")
                    st.rerun()
            with a4:
                can_up = (
                    yt_status.connected
                    and vid["status"] == "APPROVED"
                    and vid["quality_status"] != "FAIL"
                    and not is_offline_demo
                    and ok_order
                )
                with st.popover("Upload", icon=":material/cloud_upload:", disabled=not can_up, width="stretch"):
                    st.caption(f"Upload privately to **{yt_status.channel_handle or '@RedditEmo'}**.")
                    ok_up = st.checkbox("Confirm private upload", key=f"lib_okup_{vid_id}")
                    if st.button("Upload privately", type="primary", disabled=not ok_up, key=f"lib_doup_{vid_id}"):
                        try:
                            res = yt.upload_video(vid_id, visibility="private", explicit_user_approval=True, altered_content_disclosure=True, made_for_kids=False)
                            st.success(f"Uploaded privately ({res['status']}).")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Upload failed: {exc}")
            with a5:
                can_sched = can_up
                with st.popover("Schedule", icon=":material/event:", disabled=not can_sched, width="stretch"):
                    next_slot_utc = next_available_publish_slot_from_list_utc(pub_times, settings.timezone, occupied_utc_isos=occupied_set)
                    st.caption(f"Next slot: **{utc_iso_to_ist_label(next_slot_utc, settings.timezone)}**")
                    ok_sc = st.checkbox("Confirm scheduled upload", key=f"lib_oksc_{vid_id}")
                    if st.button("Schedule upload", type="primary", disabled=not ok_sc, key=f"lib_dosc_{vid_id}"):
                        try:
                            res = yt.upload_video(
                                vid_id, visibility="private", scheduled_publish_at_utc=next_slot_utc,
                                explicit_user_approval=True, altered_content_disclosure=True, made_for_kids=False,
                            )
                            st.success(f"Scheduled for {utc_iso_to_ist_label(next_slot_utc, settings.timezone)}.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Scheduling failed: {exc}")

            det = st.expander("Details", icon=":material/more_horiz:", on_change="rerun", key=f"lib_det_{vid_id}")
            with det:
                if det.open:
                    aud = safe_read_bytes(vid.get("narration_path"))
                    if aud:
                        st.markdown("**Voiceover**")
                        st.audio(aud, format="audio/wav")

                    st.markdown("**Title & description**")
                    new_t = st.text_input("Title", value=vid["title"], key=f"lib_t_{vid_id}")
                    new_d = st.text_area("Description", value=vid["description"], height=100, key=f"lib_d_{vid_id}")
                    if st.button("Save text", icon=":material/save:", key=f"lib_save_{vid_id}"):
                        db.execute("UPDATE videos SET title=?, description=?, updated_at=? WHERE id=?", (new_t, new_d, utc_now_iso(), vid_id))
                        st.success("Saved.")

                    sf = Path(vid.get("output_dir") or "") / "script.txt"
                    if sf.exists():
                        st.markdown("**Hindi script**")
                        st.text(sf.read_text(encoding="utf-8").strip())

                    srcs = json.loads(vid.get("sources_json") or "[]")
                    if srcs:
                        st.markdown("**Scene visuals & credits**")
                        for s in srcs:
                            st.caption(f"Scene {s['scene_number']}: {s.get('creator_name', '')} — {s.get('license_name', '')}")
                        verified = [
                            a for a in db.fetch_all("SELECT * FROM assets WHERE license_verified=1 AND source_provider='wikimedia' ORDER BY created_at DESC LIMIT 25")
                            if a.get("local_path") and Path(a["local_path"]).exists()
                        ]
                        if verified:
                            rc1, rc2, rc3 = st.columns([1, 2, 1], vertical_alignment="bottom")
                            with rc1:
                                rep_sn = st.selectbox("Scene", [int(s["scene_number"]) for s in srcs], key=f"lib_rsn_{vid_id}")
                            with rc2:
                                amap = {f"{a['title'][:36]} ({a['license_name']})": a for a in verified}
                                chosen = st.selectbox("New visual", list(amap.keys()), key=f"lib_ra_{vid_id}")
                            with rc3:
                                if st.button("Replace", key=f"lib_rep_{vid_id}", width="stretch"):
                                    with st.spinner("Updating scene..."):
                                        _swap_scene_or_retune(vid, rep_sn, amap[chosen])
                                        st.success("Updated.")
                                        st.rerun()

                    sc_rows = db.fetch_all("SELECT id, scene_number, duration_seconds, timing_source FROM scenes WHERE script_id=? ORDER BY scene_number", (vid["script_id"],))
                    if sc_rows:
                        st.markdown("**Caption timing**")
                        ts_lbl = sc_rows[0].get("timing_source", "estimated")
                        if ts_lbl in {"estimated", "silence_aligned"}:
                            st.caption(f"Timing mode: `{ts_lbl}` — review once with sound before publishing.")
                        tc = st.columns(min(4, len(sc_rows)))
                        new_durs = {}
                        for i, sr in enumerate(sc_rows):
                            with tc[i % len(tc)]:
                                new_durs[sr["scene_number"]] = st.number_input(
                                    f"S{sr['scene_number']}s", min_value=0.5, max_value=25.0,
                                    value=float(sr["duration_seconds"]), step=0.1, key=f"lib_td_{vid_id}_{sr['scene_number']}",
                                )
                        if st.button("Update timing", key=f"lib_utd_{vid_id}"):
                            cur = 0.0
                            for sr in sc_rows:
                                d = float(new_durs[sr["scene_number"]])
                                db.execute("UPDATE scenes SET start_time=?, end_time=?, duration_seconds=?, timing_source='user_provided', updated_at=? WHERE id=?", (round(cur, 3), round(cur + d, 3), round(d, 3), utc_now_iso(), sr["id"]))
                                cur += d
                            if srcs:
                                fa = db.fetch_one("SELECT * FROM assets WHERE id=?", (srcs[0]["asset_id"],))
                                if fa:
                                    _swap_scene_or_retune(vid, int(srcs[0]["scene_number"]), fa)
                                    st.success("Timing updated.")
                                    st.rerun()

                    qr = json.loads(vid.get("quality_report_json") or "{}")
                    if qr:
                        passed_n = sum(1 for c in qr.get("checks", []) if c.get("status") == "PASS")
                        total_n = len(qr.get("checks", []))
                        st.caption(f"Quality check: **{qr.get('overall_status', 'PENDING')}** ({passed_n}/{total_n} passed)")

                    cdel = st.checkbox("Confirm delete", key=f"lib_cdel_{vid_id}")
                    if st.button("Delete video", icon=":material/delete:", disabled=not cdel, key=f"lib_del_{vid_id}"):
                        out_p = Path(vid.get("output_dir") or "")
                        if out_p.exists():
                            shutil.rmtree(out_p, ignore_errors=True)
                        db.execute("DELETE FROM videos WHERE id=?", (vid_id,))
                        st.warning("Video deleted.")
                        st.rerun()
