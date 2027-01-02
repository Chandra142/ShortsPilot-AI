"""Pure FFmpeg subprocess video rendering engine (CPU-only, 2 threads, 720x1280 9:16)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable, List, Optional

from PIL import Image, ImageDraw, ImageFont

from config import Settings
from core.scene_planner import SceneSpec


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a Windows or POSIX file path safely for FFmpeg libass/subtitles filter options."""
    resolved = str(Path(path).resolve()).replace("\\", "/")
    # Escape colon after drive letter (C:/ -> C\:/) and single quotes/special chars
    resolved = resolved.replace(":", r"\:")
    resolved = resolved.replace("'", r"\'")
    resolved = resolved.replace(",", r"\,")
    resolved = resolved.replace("[", r"\[").replace("]", r"\]")
    return resolved


def _run_ffmpeg(cmd: List[str], timeout_seconds: int = 180) -> None:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed (exit {proc.returncode}): {proc.stderr[-800:]}")


class VideoEditor:
    """Sequential scene-by-scene FFmpeg editor strictly honoring low-memory constraints."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.ffmpeg = settings.ffmpeg_path
        self.threads = str(max(1, min(4, settings.ffmpeg_threads)))

    def render_image_scene(
        self,
        image_path: Path,
        output_mp4: Path,
        *,
        duration: float,
        scene_number: int = 1,
        width: Optional[int] = None,
        height: Optional[int] = None,
        fps: Optional[int] = None,
    ) -> Path:
        """Render a still background image with subtle smooth Ken Burns zoom/pan and fade."""
        w = width or self.settings.video_width
        h = height or self.settings.video_height
        rate = fps or self.settings.video_fps
        dur = max(0.5, float(duration))
        total_frames = max(12, int(round(dur * rate)))
        output_mp4 = Path(output_mp4)
        output_mp4.parent.mkdir(parents=True, exist_ok=True)

        # 4 distinct cinematic Ken Burns camera motions so scenes never feel like static slides!
        mode = (scene_number - 1) % 4
        if mode == 0:
            # Smooth center push-in
            z_expr = "min(zoom+0.0014,1.16)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif mode == 1:
            # Smooth pull-out reveal
            z_expr = "if(eq(on,1),1.15,max(1.0,zoom-0.0013))"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif mode == 2:
            # Slow horizontal pan left -> right at slight zoom
            z_expr = "1.14"
            x_expr = f"(iw-iw/zoom)*(on/{total_frames})"
            y_expr = "ih/2-(ih/zoom/2)"
        else:
            # Slow horizontal pan right -> left with slight upward drift
            z_expr = "1.14"
            x_expr = f"(iw-iw/zoom)*(1-on/{total_frames})"
            y_expr = f"(ih-ih/zoom)*(0.6-0.25*(on/{total_frames}))"

        fade_out_st = max(0.0, dur - 0.24)
        # Convert JPEG input to broadcast TV-range yuv420p with cinematic grade, vignette & caption scrim!
        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=increase:out_range=tv,"
            f"crop={w}:{h},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={total_frames}:s={w}x{h}:fps={rate},"
            f"eq=contrast=1.10:saturation=1.16:brightness=-0.05,"
            f"colorbalance=rs=0.03:gs=0.01:bs=-0.02:rh=0.04:gh=0.02:bh=-0.03,"
            f"vignette=PI/4.2,"
            f"drawbox=x=0:y=ih*0.58:w=iw:h=ih*0.14:color=black@0.18:t=fill,"
            f"drawbox=x=0:y=ih*0.72:w=iw:h=ih*0.28:color=black@0.42:t=fill,"
            f"fade=t=in:st=0:d=0.22,fade=t=out:st={fade_out_st:.2f}:d=0.24,"
            f"scale=in_range=auto:out_range=tv,format=yuv420p"
        )
        cmd = [
            self.ffmpeg,
            "-y",
            "-loop",
            "1",
            "-i",
            str(image_path),
            "-vf",
            vf,
            "-t",
            f"{dur:.3f}",
            "-r",
            str(rate),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-rc-lookahead",
            "10",
            "-refs",
            "1",
            "-bf",
            "0",
            "-pix_fmt",
            "yuv420p",
            "-an",
            "-threads",
            self.threads,
            str(output_mp4),
        ]
        _run_ffmpeg(cmd, timeout_seconds=180)
        return output_mp4

    def render_video_scene(
        self,
        clip_path: Path,
        output_mp4: Path,
        *,
        duration: float,
        width: Optional[int] = None,
        height: Optional[int] = None,
        fps: Optional[int] = None,
    ) -> Path:
        """Trim/loop and center-crop a stock/local MP4 clip to match target Shorts spec."""
        w = width or self.settings.video_width
        h = height or self.settings.video_height
        rate = fps or self.settings.video_fps
        dur = max(0.5, float(duration))
        fade_out_st = max(0.0, dur - 0.25)
        output_mp4 = Path(output_mp4)
        output_mp4.parent.mkdir(parents=True, exist_ok=True)

        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},"
            f"fps={rate},"
            f"eq=contrast=1.08:saturation=1.14:brightness=-0.04,"
            f"vignette=PI/4.4,"
            f"drawbox=x=0:y=ih*0.58:w=iw:h=ih*0.14:color=black@0.18:t=fill,"
            f"drawbox=x=0:y=ih*0.72:w=iw:h=ih*0.28:color=black@0.40:t=fill,"
            f"fade=t=in:st=0:d=0.20,fade=t=out:st={fade_out_st:.2f}:d=0.20,"
            f"format=yuv420p"
        )
        cmd = [
            self.ffmpeg,
            "-y",
            "-stream_loop",
            "-1",
            "-i",
            str(clip_path),
            "-vf",
            vf,
            "-t",
            f"{dur:.3f}",
            "-r",
            str(rate),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-an",
            "-threads",
            self.threads,
            str(output_mp4),
        ]
        _run_ffmpeg(cmd, timeout_seconds=240)
        return output_mp4

    def concatenate_scenes(self, scene_mp4s: List[Path], output_mp4: Path) -> Path:
        """Concatenate identically-encoded scene clips with stream copy (near-zero RAM!)."""
        output_mp4 = Path(output_mp4)
        output_mp4.parent.mkdir(parents=True, exist_ok=True)
        concat_txt = output_mp4.parent / "concat_list.txt"
        lines = []
        for p in scene_mp4s:
            safe = str(Path(p).resolve()).replace("\\", "/").replace("'", r"'\''")
            lines.append(f"file '{safe}'")
        concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

        cmd = [
            self.ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c",
            "copy",
            str(output_mp4),
        ]
        _run_ffmpeg(cmd, timeout_seconds=120)
        return output_mp4

    def finalize_video(
        self,
        silent_video: Path,
        mixed_audio: Path,
        ass_subtitles: Path,
        final_mp4: Path,
        *,
        fonts_dir: Optional[Path] = None,
        total_duration: Optional[float] = None,
    ) -> Path:
        """Burn Devanagari ASS subtitles via libass, mux AAC audio, and apply faststart."""
        final_mp4 = Path(final_mp4)
        final_mp4.parent.mkdir(parents=True, exist_ok=True)

        ass_escaped = escape_ffmpeg_filter_path(ass_subtitles)
        if fonts_dir is not None and Path(fonts_dir).exists():
            fonts_escaped = escape_ffmpeg_filter_path(fonts_dir)
            vf = f"ass='{ass_escaped}':fontsdir='{fonts_escaped}',scale=in_range=auto:out_range=tv,format=yuv420p"
        else:
            vf = f"ass='{ass_escaped}',scale=in_range=auto:out_range=tv,format=yuv420p"

        cmd = [
            self.ffmpeg,
            "-y",
            "-i",
            str(silent_video),
            "-i",
            str(mixed_audio),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-rc-lookahead",
            "10",
            "-refs",
            "1",
            "-bf",
            "0",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(self.settings.video_fps),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-shortest",
            "-threads",
            self.threads,
        ]
        if total_duration is not None:
            cmd.extend(["-t", f"{total_duration:.3f}"])
        cmd.append(str(final_mp4))
        _run_ffmpeg(cmd, timeout_seconds=300)
        return final_mp4

    def extract_frame(self, video_path: Path, timestamp_sec: float, output_png: Path) -> Path:
        output_png = Path(output_png)
        output_png.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            self.ffmpeg,
            "-y",
            "-ss",
            f"{max(0.0, timestamp_sec):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(output_png),
        ]
        _run_ffmpeg(cmd, timeout_seconds=30)
        return output_png

    def create_cover_image(self, base_frame_png: Path, cover_png: Path, thumbnail_text: str) -> Path:
        """Create a crisp vertical cover PNG with properly shaped Devanagari text via FFmpeg libass."""
        cover_png = Path(cover_png)
        cover_png.parent.mkdir(parents=True, exist_ok=True)
        img = Image.open(base_frame_png).convert("RGBA")
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        w, h = img.size

        # Soft top title card badge
        badge_y = 80
        badge_h = int(h * 0.14)
        draw.rounded_rectangle(
            (44, badge_y, w - 44, badge_y + badge_h),
            radius=24,
            fill=(10, 14, 28, 215),
            outline=(124, 92, 255, 225),
            width=3,
        )
        merged = Image.alpha_composite(img, overlay).convert("RGB")
        tmp_badge = cover_png.with_name("_cover_badge_tmp.png")
        tmp_ass = cover_png.with_name("_cover_text_tmp.ass")
        merged.save(tmp_badge, format="PNG")

        text = (thumbnail_text or "ShortsPilot AI").strip().replace("\n", " ").replace("{", "").replace("}", "")[:42]
        margin_v = badge_y + int(badge_h * 0.30)
        ass_content = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            f"PlayResX: {w}\n"
            f"PlayResY: {h}\n"
            "WrapStyle: 2\n"
            "\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: CoverTitle,Noto Sans Devanagari,46,&H0066D1FF,&H00FFFFFF,&H00140A05,&H80000000,"
            "-1,0,0,0,100,100,0,0,1,3,1,8,56,56," + str(margin_v) + ",1\n"
            "\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            f"Dialogue: 0,0:00:00.00,0:00:05.00,CoverTitle,,0,0,0,,{text}\n"
        )
        try:
            tmp_ass.write_text(ass_content, encoding="utf-8")
            ass_esc = escape_ffmpeg_filter_path(tmp_ass)
            fonts_dir = self.settings.assets_dir / "fonts"
            if fonts_dir.exists():
                fonts_esc = escape_ffmpeg_filter_path(fonts_dir)
                vf = f"ass='{ass_esc}':fontsdir='{fonts_esc}'"
            else:
                vf = f"ass='{ass_esc}'"
            cmd = [
                self.ffmpeg,
                "-y",
                "-i",
                str(tmp_badge),
                "-vf",
                vf,
                "-frames:v",
                "1",
                str(cover_png),
            ]
            _run_ffmpeg(cmd, timeout_seconds=30)
        finally:
            tmp_badge.unlink(missing_ok=True)
            tmp_ass.unlink(missing_ok=True)
        return cover_png

    def render_all_scenes(
        self,
        scenes: List[SceneSpec],
        sources: List[dict],
        work_dir: Path,
        *,
        on_progress: Optional[Callable[[int, int], None]] = None,
        reuse_existing: bool = False,
        preview_mode: bool = False,
    ) -> List[Path]:
        clips_dir = Path(work_dir) / "scene_clips"
        clips_dir.mkdir(parents=True, exist_ok=True)
        src_map = {s["scene_number"]: s for s in sources}
        out_paths: List[Path] = []
        w = 360 if preview_mode else self.settings.video_width
        h = 640 if preview_mode else self.settings.video_height

        for idx, scene in enumerate(scenes, start=1):
            src = src_map.get(scene.scene_number)
            if not src:
                raise RuntimeError(f"Missing visual asset source for scene {scene.scene_number}.")
            out_clip = clips_dir / f"scene_{scene.scene_number:02d}.mp4"
            if reuse_existing and out_clip.exists() and out_clip.stat().st_size > 1000:
                scene.render_path = str(out_clip)
                out_paths.append(out_clip)
            else:
                if on_progress:
                    on_progress(idx - 1, len(scenes))  # allow caller mid-render RAM guard before each scene!
                asset_path = Path(src["local_path"])
                if src["asset_type"] == "video":
                    self.render_video_scene(asset_path, out_clip, duration=scene.duration, width=w, height=h)
                else:
                    self.render_image_scene(
                        asset_path, out_clip, duration=scene.duration, scene_number=scene.scene_number, width=w, height=h
                    )
                scene.render_path = str(out_clip)
                out_paths.append(out_clip)
            if on_progress:
                on_progress(idx, len(scenes))
        return out_paths
