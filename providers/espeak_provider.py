"""Safe subprocess wrapper for eSpeak NG offline Hindi TTS."""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path
from typing import Optional


def measure_wav_duration(wav_path: Path) -> float:
    """Measure exact duration of a PCM WAV file using stdlib wave module."""
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        if rate <= 0:
            raise ValueError(f"Invalid WAV sample rate in {wav_path}")
        return frames / float(rate)


class EspeakNGProvider:
    """Lightweight offline Hindi TTS using eSpeak NG (GPLv3).

    Clearly discloses that eSpeak NG produces synthetic formant speech.
    """

    name = "espeak"

    def __init__(self, binary_path: str = "espeak-ng", language: str = "hi", speed: int = 150, pitch: int = 50, volume: int = 100):
        self.binary_path = binary_path or "espeak-ng"
        self.language = language or "hi"
        self.speed = max(80, min(300, int(speed)))
        self.pitch = max(0, min(99, int(pitch)))
        self.volume = max(10, min(200, int(volume)))

    def resolve_binary(self) -> Optional[str]:
        p = Path(self.binary_path)
        if p.exists():
            return str(p)
        return shutil.which(self.binary_path) or shutil.which("espeak-ng") or shutil.which("espeak")

    def _data_path_args(self, exe: str) -> list[str]:
        # Portable MSI unpack stores espeak-ng-data next to espeak-ng.exe
        candidate = Path(exe).resolve().parent / "espeak-ng-data"
        if candidate.is_dir():
            return ["--path", str(Path(exe).resolve().parent)]
        return []

    def is_available(self) -> bool:
        return self.resolve_binary() is not None

    def supports_hindi(self) -> bool:
        exe = self.resolve_binary()
        if not exe:
            return False
        cmd = [exe, *self._data_path_args(exe), "--voices=hi"]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace"
            )
            return proc.returncode == 0 and ("hi" in proc.stdout.lower() or "hindi" in proc.stdout.lower())
        except Exception:
            return False

    def synthesize(
        self,
        text: str,
        output_wav: Path,
        *,
        speed: Optional[int] = None,
        pitch: Optional[int] = None,
        volume: Optional[int] = None,
        timeout_seconds: int = 30,
    ) -> float:
        exe = self.resolve_binary()
        if not exe:
            raise RuntimeError(
                "eSpeak NG binary not found. Run setup.ps1 or install eSpeak NG and set ESPEAK_PATH."
            )
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Cannot synthesize empty narration text.")

        output_wav = Path(output_wav)
        output_wav.parent.mkdir(parents=True, exist_ok=True)

        # Write text via stdin (UTF-8) to avoid Windows CLI escaping & Unicode path glitches!
        cmd = [
            exe,
            *self._data_path_args(exe),
            "-v",
            self.language,
            "-s",
            str(max(80, min(300, int(speed if speed is not None else self.speed)))),
            "-p",
            str(max(0, min(99, int(pitch if pitch is not None else self.pitch)))),
            "-a",
            str(max(10, min(200, int(volume if volume is not None else self.volume)))),
            "-w",
            str(output_wav),
            "--stdin",
        ]
        proc = subprocess.run(
            cmd,
            input=clean_text.encode("utf-8"),
            capture_output=True,
            timeout=timeout_seconds,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"eSpeak NG failed (exit {proc.returncode}): {err}")
        if not output_wav.exists() or output_wav.stat().st_size < 100:
            raise RuntimeError(f"eSpeak NG produced empty audio file: {output_wav}")
        return measure_wav_duration(output_wav)
