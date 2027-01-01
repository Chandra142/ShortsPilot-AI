"""User-provided narration WAV handler & pure FFmpeg silence-detection alignment.

Note:
- Does NOT clone any person's voice and does NOT misrepresent English OS TTS as Hindi.
- Does NOT load Whisper or any local neural model.
- Uses FFmpeg `silencedetect` to snap scene boundaries to real spoken pauses when available,
  and explicitly labels `timing_source` as `silence_aligned` vs `estimated`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import List, Tuple

from core.security import validate_upload_file
from providers.espeak_provider import measure_wav_duration

ALLOWED_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg"}


def convert_to_pcm_wav(src: Path, dst: Path, ffmpeg_path: str = "ffmpeg", sample_rate: int = 24000) -> float:
    """Convert licensed user narration audio to mono 16-bit PCM WAV using FFmpeg."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_path,
        "-y",
        "-i",
        str(src),
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError(f"Failed converting uploaded audio: {proc.stderr[-300:]}")
    return measure_wav_duration(dst)


def import_user_narration(
    source_path: Path,
    dest_wav: Path,
    *,
    ffmpeg_path: str = "ffmpeg",
    max_mb: int = 250,
) -> float:
    validate_upload_file(source_path.name, source_path.stat().st_size, ALLOWED_AUDIO_EXTS, max_mb)
    if source_path.suffix.lower() == ".wav":
        try:
            dur = measure_wav_duration(source_path)
            dest_wav.parent.mkdir(parents=True, exist_ok=True)
            if source_path.resolve() != dest_wav.resolve():
                shutil.copy2(source_path, dest_wav)
            return dur
        except Exception:
            pass
    return convert_to_pcm_wav(source_path, dest_wav, ffmpeg_path=ffmpeg_path)


def detect_silence_boundaries(
    wav_path: Path,
    *,
    ffmpeg_path: str = "ffmpeg",
    noise_db: int = -32,
    min_silence_sec: float = 0.22,
) -> List[float]:
    """Return sorted midpoint timestamps (seconds) of spoken pauses via FFmpeg silencedetect."""
    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-i",
        str(wav_path),
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence_sec:.2f}",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace")
        output = (proc.stderr or "") + "\n" + (proc.stdout or "")
    except Exception:
        return []

    starts: List[float] = []
    midpoints: List[float] = []
    for line in output.splitlines():
        ms = re.search(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)", line)
        if ms:
            starts.append(float(ms.group(1)))
            continue
        me = re.search(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)", line)
        if me and starts:
            s_t = starts.pop(0)
            e_t = float(me.group(1))
            if e_t > s_t:
                midpoints.append(round((s_t + e_t) / 2.0, 3))
    return sorted(midpoints)


def align_scene_durations_with_silence(
    wav_path: Path,
    total_duration: float,
    scene_texts: List[str],
    *,
    ffmpeg_path: str = "ffmpeg",
) -> Tuple[List[float], str]:
    """Align full-script narration to scenes using detected pauses when possible.

    Returns (durations, timing_source):
    - `silence_aligned`: snapped cleanly to real FFmpeg-detected pauses between sentences.
    - `estimated`: pure proportional text-length split (preview & approval required).
    """
    n = len(scene_texts)
    if n <= 0:
        return [], "estimated"
    if n == 1:
        return [round(max(0.5, total_duration), 3)], "measured"

    weights = [max(1, len((t or "").strip())) for t in scene_texts]
    total_w = float(sum(weights))
    # Expected cumulative split points (n - 1 interior boundaries)
    targets: List[float] = []
    acc = 0.0
    for w in weights[:-1]:
        acc += total_duration * (w / total_w)
        targets.append(acc)

    pauses = detect_silence_boundaries(wav_path, ffmpeg_path=ffmpeg_path)
    # Exclude leading/trailing silence within 0.6s of edges
    usable = [p for p in pauses if 0.6 <= p <= max(0.7, total_duration - 0.6)]

    # Greedy monotonic snapping within ±1.6s of each target (min scene length 1.2s)
    chosen_bounds: List[float] = []
    last_t = 0.0
    window = max(1.4, min(2.2, total_duration / max(3.0, n * 1.6)))
    for idx, tgt in enumerate(targets):
        remaining_scenes = n - 1 - idx
        min_t = last_t + 1.2
        max_t = total_duration - (remaining_scenes * 1.2)
        cands = [p for p in usable if min_t <= p <= max_t and abs(p - tgt) <= window]
        if not cands:
            break
        best = min(cands, key=lambda p: abs(p - tgt))
        chosen_bounds.append(best)
        last_t = best

    if len(chosen_bounds) == n - 1:
        pts = [0.0] + chosen_bounds + [total_duration]
        durs = [round(pts[i + 1] - pts[i], 3) for i in range(n)]
        return durs, "silence_aligned"

    return estimate_scene_durations_from_full_audio(total_duration, scene_texts)


def estimate_scene_durations_from_full_audio(
    total_duration: float,
    scene_texts: List[str],
) -> Tuple[List[float], str]:
    """Proportional split when full-script audio has insufficient pause boundaries.

    Explicitly returns timing_source='estimated' so the UI never claims exact sync.
    """
    n = len(scene_texts)
    if n == 0:
        return [], "estimated"
    weights = [max(1, len((t or "").strip())) for t in scene_texts]
    total_w = sum(weights) or 1
    durations = [round(total_duration * (w / total_w), 3) for w in weights]
    # Keep exact total sum on final scene to prevent rounding drift
    drift = round(total_duration - sum(durations), 3)
    durations[-1] = round(max(0.5, durations[-1] + drift), 3)
    return durations, "estimated"
