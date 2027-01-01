"""18-point automated video quality validator with FFprobe, decode check, silence check, and preview frames."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import Settings
from core.footage_manager import probe_media_metadata
from core.subtitle_generator import CaptionEvent
from core.video_editor import VideoEditor


@dataclass
class QualityCheck:
    name: str
    status: str  # PASS, WARNING, FAIL
    detail: str


@dataclass
class QualityReport:
    overall_status: str  # PASS, WARNING, FAIL
    checks: List[QualityCheck] = field(default_factory=list)
    ffprobe_summary: Dict[str, Any] = field(default_factory=dict)
    preview_frames: List[str] = field(default_factory=list)
    critical_failures: int = 0
    warnings: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "overall_status": self.overall_status,
            "critical_failures": self.critical_failures,
            "warnings": self.warnings,
            "checks": [asdict(c) for c in self.checks],
            "ffprobe_summary": self.ffprobe_summary,
            "preview_frames": self.preview_frames,
        }


def _detect_mean_volume_db(video_path: Path, ffmpeg_path: str) -> Optional[float]:
    cmd = [
        ffmpeg_path,
        "-i",
        str(video_path),
        "-af",
        "volumedetect",
        "-vn",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
        match = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", proc.stderr)
        if match:
            return float(match.group(1))
    except Exception:
        return None
    return None


def _run_decode_check(video_path: Path, ffmpeg_path: str) -> tuple[bool, str]:
    cmd = [
        ffmpeg_path,
        "-v",
        "error",
        "-i",
        str(video_path),
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
        if proc.returncode == 0 and not proc.stderr.strip():
            return True, "Full FFmpeg decode completed with zero errors."
        return False, (proc.stderr.strip()[:300] or f"Exit code {proc.returncode}")
    except Exception as exc:
        return False, str(exc)


def _parse_fps(rate_str: str) -> float:
    if not rate_str or "/" not in rate_str:
        try:
            return float(rate_str)
        except (TypeError, ValueError):
            return 0.0
    num, den = rate_str.split("/", 1)
    try:
        d = float(den)
        return float(num) / d if d > 0 else 0.0
    except ValueError:
        return 0.0


class QualityChecker:
    """Runs real FFprobe, FFmpeg decode, audio volume, subtitle, license, and duplicate checks."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.editor = VideoEditor(settings)

    def validate(
        self,
        video_path: Path,
        *,
        caption_events: Optional[List[CaptionEvent]] = None,
        sources: Optional[List[Dict[str, Any]]] = None,
        duplicate_flagged: bool = False,
        preview_dir: Optional[Path] = None,
    ) -> QualityReport:
        checks: List[QualityCheck] = []
        vp = Path(video_path)

        # 1. File exists
        if not vp.exists():
            checks.append(QualityCheck("file_exists", "FAIL", f"Missing file: {vp}"))
            return self._finalize(checks, {}, [])
        checks.append(QualityCheck("file_exists", "PASS", f"Found {vp.name}"))

        # 2. File non-empty
        size_bytes = vp.stat().st_size
        if size_bytes <= 1024:
            checks.append(QualityCheck("file_non_empty", "FAIL", f"File too small ({size_bytes} bytes)."))
            return self._finalize(checks, {"size_bytes": size_bytes}, [])
        checks.append(QualityCheck("file_non_empty", "PASS", f"{size_bytes / (1024 * 1024):.2f} MB"))

        # 3. FFprobe readable
        info = probe_media_metadata(vp, self.settings.ffprobe_path)
        if not info:
            checks.append(QualityCheck("ffprobe_readable", "FAIL", "FFprobe could not parse the output container."))
            return self._finalize(checks, {"size_bytes": size_bytes}, [])
        checks.append(QualityCheck("ffprobe_readable", "PASS", "Container metadata parsed successfully."))

        streams = info.get("streams") or []
        fmt = info.get("format") or {}
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

        # 4. Video stream
        checks.append(
            QualityCheck("video_stream", "PASS", v_stream.get("codec_name", ""))
            if v_stream
            else QualityCheck("video_stream", "FAIL", "No video stream found.")
        )
        # 5. Audio stream
        checks.append(
            QualityCheck("audio_stream", "PASS", a_stream.get("codec_name", ""))
            if a_stream
            else QualityCheck("audio_stream", "FAIL", "No audio stream found.")
        )
        if not v_stream or not a_stream:
            return self._finalize(checks, {"size_bytes": size_bytes}, [])

        width = int(v_stream.get("width") or 0)
        height = int(v_stream.get("height") or 0)
        fps = _parse_fps(str(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "0"))
        v_codec = str(v_stream.get("codec_name") or "").lower()
        a_codec = str(a_stream.get("codec_name") or "").lower()
        pix_fmt = str(v_stream.get("pix_fmt") or "").lower()
        total_dur = float(fmt.get("duration") or 0.0)
        v_dur = float(v_stream.get("duration") or total_dur)
        a_dur = float(a_stream.get("duration") or total_dur)

        # 6. Resolution
        if width == self.settings.video_width and height == self.settings.video_height:
            checks.append(QualityCheck("resolution", "PASS", f"{width}x{height}"))
        else:
            checks.append(
                QualityCheck(
                    "resolution",
                    "FAIL",
                    f"Expected {self.settings.video_width}x{self.settings.video_height}, got {width}x{height}.",
                )
            )

        # 7. Aspect ratio (9:16)
        ratio = width / float(height) if height > 0 else 0.0
        target_ratio = 9.0 / 16.0
        if abs(ratio - target_ratio) <= 0.02:
            checks.append(QualityCheck("aspect_ratio", "PASS", f"9:16 ({ratio:.3f})"))
        else:
            checks.append(QualityCheck("aspect_ratio", "FAIL", f"Unexpected aspect ratio {ratio:.3f}."))

        # 8. Codecs
        codec_ok = (v_codec == "h264" and a_codec == "aac")
        checks.append(
            QualityCheck("codecs", "PASS" if codec_ok else "FAIL", f"video={v_codec}, audio={a_codec}")
        )

        # 9. Pixel format
        checks.append(
            QualityCheck(
                "pixel_format",
                "PASS" if pix_fmt == "yuv420p" else "FAIL",
                f"pix_fmt={pix_fmt}",
            )
        )

        # 10. Frame rate
        if abs(fps - self.settings.video_fps) <= 0.5:
            checks.append(QualityCheck("frame_rate", "PASS", f"{fps:.2f} FPS"))
        else:
            checks.append(QualityCheck("frame_rate", "WARNING", f"Expected {self.settings.video_fps} FPS, got {fps:.2f}."))

        # 11. Duration tolerance (warn outside 30-45s target; fail if <5s or >62s for Shorts)
        if total_dur < 5.0 or total_dur > 62.0:
            checks.append(QualityCheck("duration_target", "FAIL", f"Duration {total_dur:.2f}s outside valid Shorts range (5-62s)."))
        elif self.settings.video_min_seconds - 5 <= total_dur <= self.settings.video_max_seconds + 5:
            checks.append(QualityCheck("duration_target", "PASS", f"{total_dur:.2f}s (target {self.settings.video_min_seconds}-{self.settings.video_max_seconds}s)"))
        else:
            checks.append(
                QualityCheck(
                    "duration_target",
                    "WARNING",
                    f"{total_dur:.2f}s deviates from target {self.settings.video_min_seconds}-{self.settings.video_max_seconds}s.",
                )
            )

        # 12. Audio/Video duration sync
        av_diff = abs(v_dur - a_dur)
        if av_diff <= 0.6:
            checks.append(QualityCheck("av_sync", "PASS", f"diff={av_diff:.3f}s"))
        elif av_diff <= 1.5:
            checks.append(QualityCheck("av_sync", "WARNING", f"Minor A/V duration diff={av_diff:.3f}s"))
        else:
            checks.append(QualityCheck("av_sync", "FAIL", f"A/V duration mismatch diff={av_diff:.3f}s"))

        # 13. Narration not silent
        mean_db = _detect_mean_volume_db(vp, self.settings.ffmpeg_path)
        if mean_db is None:
            checks.append(QualityCheck("audio_not_silent", "WARNING", "Could not measure mean volume."))
        elif mean_db <= -55.0:
            checks.append(QualityCheck("audio_not_silent", "FAIL", f"Audio appears silent (mean {mean_db:.1f} dB)."))
        else:
            checks.append(QualityCheck("audio_not_silent", "PASS", f"Mean volume {mean_db:.1f} dB"))

        # 14 & 15. Subtitle timestamps validity and bounds
        if caption_events is None:
            checks.append(QualityCheck("subtitles_valid", "WARNING", "Caption events not provided for verification."))
            checks.append(QualityCheck("subtitles_within_duration", "WARNING", "Skipped (no events provided)."))
        else:
            bad_order = [e for e in caption_events if e.end <= e.start or e.start < 0]
            out_of_bounds = [e for e in caption_events if e.end > total_dur + 0.8]
            checks.append(
                QualityCheck("subtitles_valid", "PASS" if not bad_order and caption_events else "FAIL", f"{len(caption_events)} cues, {len(bad_order)} invalid")
            )
            checks.append(
                QualityCheck(
                    "subtitles_within_duration",
                    "PASS" if not out_of_bounds else "FAIL",
                    "All cues within video duration." if not out_of_bounds else f"{len(out_of_bounds)} cues exceed {total_dur:.2f}s",
                )
            )

        # 16 & 17. Asset manifest & licensing
        if sources is None:
            checks.append(QualityCheck("asset_manifest_complete", "WARNING", "Asset manifest missing."))
            checks.append(QualityCheck("asset_licenses_verified", "WARNING", "License check skipped."))
        else:
            checks.append(
                QualityCheck("asset_manifest_complete", "PASS" if len(sources) > 0 else "FAIL", f"{len(sources)} scene assets recorded.")
            )
            unverified = [s for s in sources if not s.get("license_verified")]
            checks.append(
                QualityCheck(
                    "asset_licenses_verified",
                    "PASS" if not unverified else "FAIL",
                    "All assets have verified licenses." if not unverified else f"{len(unverified)} asset(s) have unverified licenses.",
                )
            )

        # 18. Duplicate detection
        checks.append(
            QualityCheck(
                "duplicate_check",
                "WARNING" if duplicate_flagged else "PASS",
                "Script flagged as similar to an earlier script; review before publishing."
                if duplicate_flagged
                else "No duplicate detected.",
            )
        )

        # Full FFmpeg decode validation
        dec_ok, dec_msg = _run_decode_check(vp, self.settings.ffmpeg_path)
        checks.append(QualityCheck("decode_integrity", "PASS" if dec_ok else "FAIL", dec_msg))

        # Preview frames (beginning, middle, end)
        frames: List[str] = []
        if preview_dir is not None and total_dur > 0.5:
            pdir = Path(preview_dir)
            pdir.mkdir(parents=True, exist_ok=True)
            points = [
                ("start", min(1.0, total_dur * 0.12)),
                ("middle", total_dur * 0.50),
                ("end", max(0.2, total_dur - min(1.2, total_dur * 0.12))),
            ]
            for label, ts in points:
                out_png = pdir / f"frame_{label}.png"
                try:
                    self.editor.extract_frame(vp, ts, out_png)
                    frames.append(str(out_png))
                except Exception:
                    pass

        summary = {
            "size_bytes": size_bytes,
            "width": width,
            "height": height,
            "fps": round(fps, 2),
            "video_codec": v_codec,
            "audio_codec": a_codec,
            "pix_fmt": pix_fmt,
            "duration_seconds": round(total_dur, 3),
            "video_duration_seconds": round(v_dur, 3),
            "audio_duration_seconds": round(a_dur, 3),
            "mean_volume_db": mean_db,
        }
        return self._finalize(checks, summary, frames)

    @staticmethod
    def _finalize(checks: List[QualityCheck], summary: Dict[str, Any], frames: List[str]) -> QualityReport:
        fails = sum(1 for c in checks if c.status == "FAIL")
        warns = sum(1 for c in checks if c.status == "WARNING")
        overall = "FAIL" if fails > 0 else ("WARNING" if warns > 0 else "PASS")
        return QualityReport(
            overall_status=overall,
            checks=checks,
            ffprobe_summary=summary,
            preview_frames=frames,
            critical_failures=fails,
            warnings=warns,
        )

    @staticmethod
    def write_report(report: QualityReport, path: Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path
