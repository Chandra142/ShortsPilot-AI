"""Optional licensed background music mixer with narration-first ducking and clipping guard."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Optional

from providers.espeak_provider import measure_wav_duration


def find_verified_music_track(music_dir: Path, preferred: Optional[Path] = None) -> Optional[Path]:
    if preferred is not None and Path(preferred).exists():
        return Path(preferred)
    if not music_dir.exists():
        return None
    for ext in ("*.mp3", "*.wav", "*.m4a", "*.ogg"):
        matches = sorted(music_dir.glob(ext))
        if matches:
            return matches[0]
    return None


def mix_narration_and_music(
    narration_wav: Path,
    output_audio: Path,
    *,
    music_path: Optional[Path] = None,
    music_volume: float = 0.12,
    ffmpeg_path: str = "ffmpeg",
    use_ducking: bool = True,
) -> tuple[Path, bool]:
    """Mix narration with optional looping music (fades, sidechain ducking, limiter).

    Returns (output_path, music_was_mixed). Never fails when music is absent.
    """
    narration_wav = Path(narration_wav)
    output_audio = Path(output_audio)
    output_audio.parent.mkdir(parents=True, exist_ok=True)
    duration = measure_wav_duration(narration_wav)

    if music_path is None or not Path(music_path).exists():
        cmd = [
            ffmpeg_path,
            "-y",
            "-i",
            str(narration_wav),
            "-af",
            "alimiter=limit=0.95",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(output_audio),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"Audio encode failed: {proc.stderr[-300:]}")
        return output_audio, False

    fade_out_start = max(0.0, duration - 1.5)
    vol = max(0.02, min(0.45, float(music_volume)))
    if use_ducking:
        filter_complex = (
            f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,asplit=2[narr][sc];"
            f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={vol:.3f},"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_start:.2f}:d=1.5,atrim=0:{duration:.3f}[bgm];"
            f"[bgm][sc]sidechaincompress=threshold=0.03:ratio=5:attack=40:release=300[ducked];"
            f"[narr][ducked]amix=inputs=2:duration=first:dropout_transition=2,alimiter=limit=0.95[out]"
        )
    else:
        filter_complex = (
            f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo[narr];"
            f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={vol:.3f},"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_start:.2f}:d=1.5,atrim=0:{duration:.3f}[bgm];"
            f"[narr][bgm]amix=inputs=2:duration=first:dropout_transition=2,alimiter=limit=0.95[out]"
        )

    cmd = [
        ffmpeg_path,
        "-y",
        "-i",
        str(narration_wav),
        "-stream_loop",
        "-1",
        "-i",
        str(music_path),
        "-filter_complex",
        filter_complex,
        "-map",
        "[out]",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-t",
        f"{duration:.3f}",
        str(output_audio),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        # Graceful fallback to narration-only rather than failing the whole video pipeline.
        return mix_narration_and_music(
            narration_wav, output_audio, music_path=None, ffmpeg_path=ffmpeg_path
        )
    return output_audio, True
