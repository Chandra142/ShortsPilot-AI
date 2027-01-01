# ShortsPilot AI Architecture

## End-to-End Pipeline

```mermaid
flowchart TD
    A["CLI / Dashboard / Daily Scheduler"] --> B["ShortsPipeline (core/pipeline.py)"]
    B --> C["LLMRouter (Gemini -> Groq -> Ollama -> Template)"]
    C --> D["CostGuard + UsageTracker + ResponseValidator (SQLite)"]
    D --> E["Topic & Script Validation + DuplicateDetector"]
    E --> F["ScenePlanner (Devanagari-safe + Hindi->EN keywords)"]
    F --> G["VoiceGenerator (eSpeak NG Hindi / User WAV) + Real Duration"]
    G --> H["FootageManager (Local / Pexels / Procedural Pillow)"]
    H --> I["SubtitleGenerator (UTF-8 SRT + libass ASS)"]
    I --> J["AudioMixer (Narration-first + optional ducking)"]
    J --> K["VideoEditor (FFmpeg libx264, 720x1280, 24fps, 2 threads)"]
    K --> L["QualityChecker (18-point FFprobe + decode + silence)"]
    L --> M["Atomic Output Package + SQLite Review Queue"]
```

## Module Guide (Interview Quick Reference)

- `config.py`: Typed dataclass settings loaded from `.env`, path resolution, validation, and secret masking.
- `database/db.py` & `database/schema.sql`: Thread-safe SQLite with WAL mode, foreign keys, online backups, 16 tables covering video lifecycle + LLM tracking.
- `core/llm_router.py`: Multi-provider strategy pattern enforcing priority chain, caching, retries, cooldowns, request limits, and strict schema validation.
- `core/cost_guard.py`: Strict zero-budget guard blocking paid-only/unverified models and requiring explicit free-tier confirmation.
- `core/model_discovery.py`: Calls `client.models.list()`, strips legacy/non-text models, ranks current text models, persists catalog in SQLite.
- `providers/gemini_provider.py`: Uses current `google-genai` SDK (`client.interactions.create`, unified `response_format`, `store=False`).
- `core/scene_planner.py`: Devanagari grapheme-cluster-safe chunking; ignores AI timing guesses and applies real WAV durations.
- `core/video_editor.py`: Direct FFmpeg subprocess orchestration (never MoviePy, never `shell=True`), sequential scene rendering, stream-copy concat, libass subtitle burn.
- `core/quality_checker.py`: Real FFprobe stream verification, null decode corruption check, `volumedetect` silence guard, asset license verification, preview frames.
- `core/job_manager.py`: Explicit 16-state machine with atomic SQLite job claiming, heartbeat, and stale-job recovery.
- `core/agent.py`: Idempotent daily autonomous cycle with PID lockfile.
- `core/youtube_uploader.py`: Optional official Data API v3 desktop OAuth (`yt-analytics.readonly` included for new authorizations; legacy tokens continue reading Data API v3 safely), playlist linking, strict episode-order guard, explicit `private` default, and upload idempotency.

## Autonomous Audience Learning & Growth Engine (v2)

```mermaid
flowchart LR
    A["Slot 1 (08:00) & Slot 2 (14:00)"] --> B["CategoryOptimizer + SeriesManager"]
    B --> C["FeedbackEngine -> Gemini Prompt"]
    C --> D["Full-Script TTS + Wikimedia + FFmpeg"]
    D --> E["Review Queue -> YouTube Upload (12:30 / 19:00)"]
    E --> F["Nightly Sync (22:00): main.py analyze"]
    F --> G["PerformanceTracker (Data v3 + Analytics v2)"]
    G --> H["AudienceAnalyzer (Medians + 30/25/15/15/10/5)"]
    H --> I["ContentStrategy + Agent Decisions"]
    I --> B
```

- `core/performance_tracker.py`: Snapshot buckets (`6h`, `24h`, `48h`, `7d`, `30d`), NULL-not-zero honesty, excludes private videos from learning cohorts.
- `core/audience_analyzer.py`: Pure Python winsorized medians & age-normalized composite scoring with automatic missing-metric weight redistribution.
- `core/category_optimizer.py`: 4-phase rules (`exploration` -> `optimization` 60/40 -> `niche_development` 80/20 requiring >= 5 mature videos/category -> `continuous_improvement` weekly review & decline detection).
- `core/content_strategy.py`: Strategy history, decision audit trail, optional compact anonymized Gemini notes.
- `core/series_manager.py`: Persistent `video_series` / `series_episodes` (2–3 part stories, fictional flag, continuity recap, strict Part 1→2→3 order).
- `core/trend_researcher.py`: Read-only own-channel comment theme aggregation treated strictly as untrusted data.
- `core/feedback_engine.py`: Compact prompt briefing keeping recent hooks fresh and series continuity intact.
- `core/experiment_manager.py`: Lightweight balanced A/B creative dimension tracker.
