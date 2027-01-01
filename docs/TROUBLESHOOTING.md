# Troubleshooting Guide

- **eSpeak NG missing:** Verify `tools\espeak-ng\eSpeak NG\espeak-ng.exe` exists or set `ESPEAK_PATH` in `.env`. Run `.\doctor.ps1`.
- **Hindi subtitles show boxes (`□□□`):** Run `.\.venv\Scripts\python.exe scripts\download_assets.py` to fetch Noto Sans Devanagari into `assets/fonts/`. Confirm FFmpeg has `libass` (`ffmpeg -filters | findstr ass`).
- **Low RAM warning:** Close heavy browser tabs/IDEs before rendering; keep `FFMPEG_THREADS=2` and `OLLAMA_ENABLED=false`.
- **Port 8501 already in use:** Run `.\stop.ps1` or pass a different port via `APP_PORT` / Streamlit flags.
- **Temp/cache growing large:** Run `.\.venv\Scripts\python.exe main.py cleanup` or click **Clean temp & enforce cache cap** in **Settings**.
- **Database locked:** Wait a moment for active background jobs to finish; WAL mode and `busy_timeout=10000` handle normal concurrent dashboard reads safely.
- **Gemini API issues:** See [API_TROUBLESHOOTING.md](API_TROUBLESHOOTING.md).
