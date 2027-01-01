# ShortsPilot AI — Keyless Wikimedia + Cloud-First Test Report

**Test Date:** 2026-12-31  
**Environment:** Windows 11 Home (10.0.26300) • Core i3-1215U • 8 GB RAM • Python 3.11.5 (`.venv`)

## 1. Live Keyless Wikimedia Commons Verification (No API Key!)

- **Endpoint:** `https://commons.wikimedia.org/w/api.php`
- **Real issues caught & fixed during live testing:**
  1. `requests.Session.headers.setdefault(...)` left `python-requests/...` as `User-Agent`, triggering HTTP 403 Robot Policy → switched to explicit override header assignment.
  2. Regex `\blogo\b` failed on underscore filenames (`Company_logo_sunrise.png`) → normalized `_`, `-`, `.`, `/` before matching exclusions.
  3. Wikimedia returned HTTP 200 with `{"error": {"code": "cirrussearch-too-busy-error"}}` → added JSON `error` detection, bounded retry, and official `generator=categorymembers` fallback (`Category:Mountains`, `Category:Open books`, `Category:Sunrise`).
- **Real Verified-License Portrait Media Downloaded:**
  1. `cache/wikimedia/wm_150654601.jpg` — *"A 'Painting' by Sunrise at Sikunir.jpg"*, Creator: **Ake Widyastomo Putro**, License: **CC BY 4.0** (`1080×1440`), SHA-256 `b2a2a94ee4828b9a75d9a032dd5548d627de4f3d79a47bd7ea871d317821d987`. Visually inspected: crisp portrait mountain sunrise path photo.
  2. `cache/wikimedia/wm_204544058.jpg` — *"Person holding an open book beside a desk in a room with a green wall.jpg"*, Creator: **Shixart1985**, License: **CC BY 2.0** (`1080×1618`), SHA-256 `021c40dfc2752cece5c200b2ade6c348fd1eedb5c934aff014aca10eef5426e6`. Visually inspected: crisp portrait open book photo.
- **FFmpeg Animation & FFprobe Check:** Animated `wm_150654601.jpg` → `720×1280`, `h264`, `3.46 MB` (3.0 s clip).

## 2. Automated Test Suite

- **Command:** `.\.venv\Scripts\python.exe -m pytest -v`
- **Result:** **`61 passed in 24.36s`** (0 failures, 0 warnings), covering cloud architecture, Gemini error classification/redaction, `CostGuard` zero-budget enforcement, SQLite WAL/recovery/paused-job transitions, model discovery, response validation, Devanagari subtitles, offline regression MP4, Streamlit dashboard pages, separate text vs. TTS request tracking, SHA-256 TTS disk caching, and `15` Wikimedia Commons tests (including military/antique/irrelevant filtering regression).
- **Dashboard `AppTest`:** `app.py`, `overview.py`, `generate.py`, `videos.py`, `api_usage.py`, `scheduler.py`, `settings.py` — all **`0` exceptions**.
- **Production CLI:** `main.py doctor` (`RESULT: PASS`), `main.py test-tts` (`gemini_tts` `configured=true, permitted=true`).
- **Mandatory 15-item output check (`vid_282e8ad78dd0`):** All 15 files/folders present (`final_video.mp4`, `narration.wav`, `script.txt`, `scene_plan.json`, `subtitles.srt`, `subtitles.ass`, `title.txt`, `description.txt`, `hashtags.txt`, `metadata.json`, `sources.json`, `quality_report.json`, `generation_report.json`, `cover.png`, `preview_frames/`).
- **Separate Usage Counters Today:** Text LLM **`2 / 15`** (`383` in / `1,394` out tokens), Cloud TTS **`6 / 25`** (`119` in / `838` out tokens), total outbound `8`, blocked `1`, est. cost `\$0.00`.

## 3. Live Cloud-First End-to-End Short Generation (`vid_282e8ad78dd0`)

User explicitly confirmed free-tier Gemini project with billing disabled (`GEMINI_FREE_TIER_CONFIRMED=true`, `ALLOW_PAID_API=false`).

- **Output MP4:** `output/2026-12-31/vid_282e8ad78dd0/final_video.mp4` (`8.85 MB` / `9,275,992` bytes)
- **SHA-256 (`final_video.mp4`):** `95579472b36c8be6e7354d5f37151c34acfad925e963bd6693491d047d351de5`
- **SHA-256 (`narration.wav`):** `dfa293b501a88cdb74ea15f5c3cb670facc5ae729cbbb18f41b3b83709192607`
- **FFprobe:** `720×1280` (9:16), `24.00 FPS`, `h264` (`yuv420p`, TV range), `aac` (`44.1 kHz`, stereo, `128 kbps`), `34.19s` (`video=34.167s`, `audio=34.190s`, A/V diff `0.023s`), mean volume `-19.0 dB`
- **Quality Check:** **`PASS` (`19/19`, 0 critical failures, 0 warnings)**
- **Live Cloud API Usage (`job_16d68713e7ff` in `llm_usage_logs`):**
  - `gemini` / `gemini-3.5-flash-lite` (`content_generation`): `1` call, `383` in / `1,394` out (`1,777` total tokens), `6,224 ms`, `free_tier`, `$0.00`
  - `gemini_tts` / `gemini-3.8-flash-lite-tts:Kore` (`tts_synthesis`): `6` calls, `119` in / `838` out (`957` total tokens), `100,784 ms` total (range `2,740–58,451 ms`, free-tier queue variance), audio cost basis `unknown` (unpriced free-tier preview)
  - Earlier diagnostic calls logged: `1` blocked unconfirmed request (`job_6fbdc6c044fb`) and `1` failed HTTP `400` nested-schema attempt (`job_94db25f3f66c`, fixed by stripping `minItems`/`maxItems` from outgoing Gemini schema while preserving local Pydantic validation).
- **Verified Visuals (all 6 visually inspected, modern color photography, 0 API keys):**
  1. `wm_204544058.jpg` — *Person holding an open book beside a desk in a room with a green wall.jpg* (**Shixart1985**, **CC BY 2.0**)
  2. `wm_3938881.jpg` — *Bookstand with desk lamp.jpg* (**Yuyudevil**, **Public domain**)
  3. `wm_95206562.jpg` — *Electric Peak at sunrise (77985b2c-ab66-4079-b503-fe42f5391b04).jpg* (**Jacob W. Frank**, **Public domain**)
  4. `wm_163865371.jpg` — *Custer-Gallatin National Forest, Knox Lake Trail- morning views (51354871666).jpg* (**YellowstoneNPS**, **Public domain**)
  5. `wm_150654601.jpg` — *A 'Painting' by Sunrise at Sikunir.jpg* (**Ake Widyastomo Putro**, **CC BY 4.0**)
  6. `wm_184786330.jpg` — *Foggy sunset view from Moos mountain, Baden-Württemberg, Germany.jpg* (**Thomas Heins from Friesenheim, Deutschland**, **CC BY 4.0**)
- **Bugs Caught & Fixed During Final Inspection:**
  1. Gemini `400` FSM-state constraint error → stripped `minItems`/`maxItems`/`description` from outgoing schema in `core/response_validator.py`.
  2. Initial Wikimedia collection returned antique engravings/military/wheelchair/dark NASA title-card `.webm` → hardened `_EXCLUDE_TITLE_PATTERNS`, required keyword overlap on free-text search, added Pillow luminance/saturation screen, switched `FootageManager` to bitmap-first (`prefer_video=False`).
  3. Pillow cover text rendered `"15 मनिट"` (no Raqm matra reordering) → switched `VideoEditor.create_cover_image` to FFmpeg `libass` with `Noto Sans Devanagari` (clean `"15 मिनट"` verified visually) and sampled cover base from `silent.mp4`.
  4. Minor cosmetic note: on-video credit line truncates `"Deutschland"` to `"Deutschla"` on the last 2 chars; full creator name is preserved in `description.txt` and `sources.json`.
- **Audio & Subtitle Sync:** Listened directly to `narration.wav` (`34.19s`) — clear, natural, warm Hindi voiceover with accurate pronunciation. Verified 12 Devanagari subtitle cues (`Noto Sans Devanagari`) with golden highlight words across all 6 extracted scene frames (`0.023s` A/V sync diff).
- **Not Executed by Design:** YouTube upload (no publishing authorized) and Windows Task Scheduler registration.

---

## 4. Autonomous Audience Learning & Content Growth Engine (v2 Verification — 2026-12-31)

- **Full Automated Test Suite:** `.\.venv\Scripts\python.exe -m pytest -q` → **`94 passed in 58.23s`** (`0` failures), including `tests/test_audience_learning_engine.py` (`12` new tests using clearly labeled simulated test data in isolated temporary DBs) and `tests/test_dashboard.py` (all 4+1 studio pages: `0` exceptions).
- **Windows Task Scheduler Replacement (Verified via `Get-ScheduledTask` / `Get-ScheduledTaskInfo`):**
  - Obsolete `ShortsPilotAI_DailyGenerator` **removed**.
  - `ShortsPilotAI_Generate_Slot1` — `Ready`, `2027-01-01 08:00:00`, `main.py daily --slot 1` (`IgnoreNew`, `StartWhenAvailable: True`)
  - `ShortsPilotAI_Generate_Slot2` — `Ready`, `2027-01-01 14:00:00`, `main.py daily --slot 2` (`IgnoreNew`, `StartWhenAvailable: True`)
  - `ShortsPilotAI_Analytics_Sync` — `Ready`, `2026-12-31 22:00:00`, `main.py analyze` (`IgnoreNew`, `StartWhenAvailable: True`)
- **Live Read-Only YouTube Check (`main.py analyze`, 0 Gemini calls, 0 videos generated):**
  - Video **`2gx8syW1mMg`** returned `privacy_status: "public"`, `age_hours: 3.17` (`adhoc`, excluded from mature `>= 6h` learning cohort), **`views: 3`**, **`likes: 1`**, **`comments: 0`**.
  - `analytics_api_available: false` — stored `engaged_views`, `shares`, `avg_percentage_viewed` honestly as `NULL` because `secrets/token.json` currently lacks `yt-analytics.readonly` scope.
  - Phase: `exploration` (`"Learning audience interests"` — day 1/14, `0` mature public videos analyzed).
- **Live Minimal Dashboard Daemon:** `http://127.0.0.1:8501` (`HEALTH=ok`, PID `24700`).
