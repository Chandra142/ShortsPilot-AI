# ShortsPilot AI — Final Verified Feature Checklist

Status legend:
- **`VERIFIED LIVE`**: Executed and verified with real output evidence on this machine.
- **`VERIFIED WITH MOCKS`**: Verified via automated unit/mock tests; live execution not run during development.
- **`IMPLEMENTED BUT NOT VERIFIED`**: Code implemented; live end-to-end execution pending.
- **`BLOCKED BY EXTERNAL AUTHORIZATION`**: Intentionally gated pending explicit user credentials, packages, or approval.
- **`NOT IMPLEMENTED`**: Not built.

| Feature | Status | Evidence |
|---|---|---|
| Python 3.11 `.venv` + deps (`streamlit 1.69.0`, `google-genai 3.12.0`, `pydantic 2.14.4`, `Pillow 13.0.0`, `psutil 7.2.2`) | **VERIFIED LIVE** | `main.py doctor` (`RESULT: PASS`) |
| FFmpeg 9.0.1 (`libx264`, `libass`), FFprobe, Noto Sans Devanagari Regular & Bold (OFL 1.1) | **VERIFIED LIVE** | `main.py doctor` + visual inspection of all 6 scenes + `cover.png` |
| Stabilized Gemini config (`gemini-3.5-flash-lite`, `gemini-3.8-flash-lite-tts`, `TTS_PROVIDER=gemini_tts`, `GEMINI_TTS_TIMEOUT_SECONDS=90`, `retry_options: attempts=1`, no Helium fallback) | **VERIFIED LIVE** | `.env`, `.env.example`, `config.py`, `providers/gemini_provider.py`, `providers/cloud_tts_provider.py` |
| Separate Text LLM vs. Cloud TTS request budgets + SHA-256 disk TTS audio cache (`cache/tts/`) | **VERIFIED LIVE** (SQLite counters) / **VERIFIED WITH MOCKS** (disk cache) | Text `2/15`, TTS `6/25`, `tests/test_usage_tracker.py` |
| SQLite WAL DB, foreign keys, 16 tables, FIFO job claiming, stale/paused recovery, online backup | **VERIFIED LIVE** | `tests/test_database.py` + `data/backups/backup_20261231_155510` |
| Cloud-first LLM router (`Gemini -> Groq`, NO Ollama, NO silent template fallback) | **VERIFIED LIVE** (Gemini) / **VERIFIED WITH MOCKS** (Groq) | `job_16d68713e7ff` + `tests/test_provider_fallback.py` |
| Gemini `google-genai` Interactions API, structured JSON, schema sanitization, model discovery, error handling, secret redaction | **VERIFIED LIVE** | `v1` (34 models), `v1beta` (75 models), `gemini-3.5-flash-lite` (`6.22s`, `383/1,394` tokens), `tests/test_gemini_provider.py` |
| Zero-budget `CostGuard` (`ALLOW_PAID_API=false`, `\$0` caps, blocks paid-only & GCP TTS) | **VERIFIED LIVE** | Blocked `job_6fbdc6c044fb` pre-confirmation, `tests/test_cost_guard.py` |
| Cloud Hindi TTS (`gemini-3.8-flash-lite-tts:Kore`, Azure F0 optional, GCP TTS billing-gated) | **VERIFIED LIVE** (`gemini_tts`) / **VERIFIED WITH MOCKS** (Azure) | 6 Hindi scene WAVs (`34.19s`, listened directly), `main.py test-tts` |
| Keyless Wikimedia Commons visual provider (User-Agent, 429/`Retry-After`, `categorymembers`, PD/CC0/CC BY, antique/military/luminance filters, streaming cache, attribution) | **VERIFIED LIVE** | 6 visually inspected modern photos (`15/15` tests) |
| Pexels & Pixabay disabled optional providers (`PEXELS_ENABLED=false`, `PIXABAY_ENABLED=false`) | **VERIFIED LIVE** | `main.py doctor`, `tests/test_wikimedia_provider.py` |
| 4-mode cinematic Ken Burns motion + grading + TV-range `yuv420p` JPEG fix + fade transitions | **VERIFIED LIVE** | FFprobe (`720×1280`, `24 FPS`, `yuv420p`) + all 6 scene frames |
| Devanagari subtitles (SRT + `libass` ASS) + `libass` cover badge + golden highlights + CC BY credit line (`[:60]` untruncated fix) + modification credits | **VERIFIED LIVE** | All 6 scenes + `cover.png` (`"15 मिनट"`), `description.txt`, `sources.json` |
| Complete live cloud-generated MP4 (`vid_282e8ad78dd0`, all 15 mandatory files, `19/19 PASS`) | **VERIFIED LIVE** | `output/2026-12-31/vid_282e8ad78dd0/final_video.mp4` (`34.19s`, `8.85 MB`) |
| Complete offline regression MP4 (`vid_6fdfb12f794c`, `37.625s`, `19/19 PASS`) | **VERIFIED LIVE** | `output/2026-12-31/vid_6fdfb12f794c/final_video.mp4` |
| Continuous mid-pipeline RAM/disk safety guard (`PAUSED_RESOURCES`) & FFmpeg 2-thread tuning | **VERIFIED LIVE** | `docs/RESOURCE_REPORT.md`, `tests/test_cloud_architecture.py` |
| Full automated test suite | **VERIFIED LIVE** | `.\.venv\Scripts\python.exe -m pytest -q` (`94 passed in 58.23s`, 0 failures) |
| Autonomous daily agent (`main.py daily --slot 1/2`, `main.py analyze`, idempotency, PID lock, duplicate script detection) | **VERIFIED LIVE** (scheduler + `analyze` sync) / **VERIFIED WITH MOCKS** (slot orchestration) | `core/agent.py`, `tests/test_audience_learning_engine.py` |
| 8 Audience Learning Core Modules + 8 SQLite v2 Tables (12 categories, age-normalized medians, 30/25/15/15/10/5 weights, 4 phases, outlier/small-sample protection, Part 1–3 series, untrusted comment sanitizer, experiments) | **VERIFIED WITH MOCKS** (simulated test data isolated in pytest) | `tests/test_audience_learning_engine.py` (`12/12` pass) |
| Minimal Streamlit 1.69 dark studio UI (`Home` + expandable `Audience insights`, `Create`, `Library`, `Schedule`, `Settings`) | **VERIFIED LIVE** (daemon + `AppTest`) | `http://127.0.0.1:8501` (`PID 24700`, `HEALTH=ok`), `5/5` pages `0` exceptions |
| PowerShell lifecycle scripts (`setup.ps1`, `run.ps1`, `stop.ps1`, `doctor.ps1`, `backup.ps1`, `install_scheduler.ps1`, `remove_scheduler.ps1`, `uninstall.ps1`) | **VERIFIED LIVE** | All 3 tasks registered & verified via `Get-ScheduledTask` |
| YouTube Data API v3 desktop OAuth, verified channel `@RedditEmo`, private upload (`2gx8syW1mMg`), read-only live stats sync | **VERIFIED LIVE** | `main.py analyze` synced `2gx8syW1mMg` (`views: 3`, `likes: 1`, `comments: 0`, `privacy: public`) |
| YouTube Analytics API v2 (`yt-analytics.readonly` — retention, engaged views, shares, traffic sources, demographics) | **BLOCKED BY EXTERNAL AUTHORIZATION** | Code ready & tested with mocks; existing `secrets/token.json` needs user browser reauthorization to add `yt-analytics.readonly` |
| Windows Task Scheduler registration (3 daily tasks: `08:00`, `14:00`, `22:00` IST) | **VERIFIED LIVE** | Legacy `ShortsPilotAI_DailyGenerator` removed; `Slot1`, `Slot2`, `Analytics_Sync` all `Ready` |
