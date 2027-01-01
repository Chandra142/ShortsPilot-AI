# Installation Guide (Windows 10/11, 8 GB RAM, CPU-only)

## Prerequisites

- **OS:** Windows 10 or Windows 11
- **Python:** 3.11 (recommended)
- **FFmpeg & FFprobe:** Gyan full build (must include `libx264` and `libass`)
- **eSpeak NG:** Offline Hindi TTS (portable zero-admin extraction supported inside `tools/espeak-ng/`)

## Automated Setup

```powershell
.\setup.ps1
```

`setup.ps1`:
1. Creates required directories (`data/`, `output/`, `temp/`, `cache/`, `logs/`, `secrets/`, `assets/`).
2. Creates `.env` from `.env.example` (never overwrites an existing `.env`).
3. Creates `.venv` with Python 3.11 and installs `requirements.txt`.
4. Downloads verified Noto Sans Devanagari Regular & Bold fonts (OFL 1.1).
5. Initializes SQLite database.
6. Runs `doctor` and `smoke_test.py`.
7. Does **not** register any Windows scheduled tasks automatically.

## Verify Environment

```powershell
.\doctor.ps1
```

## Optional: YouTube Data API v3 Libraries

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-optional.txt
```
