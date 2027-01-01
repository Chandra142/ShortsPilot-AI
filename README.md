# ShortsPilot AI — Create. Publish. Learn. Grow.

An autonomous, cloud-first AI content studio for creating original **Hindi (`hi`)** and **English (`en`)** YouTube Shorts, managing publishing schedules, and learning from real audience behavior.

## Key Features

- **YouTube Studio-Inspired Web Interface (`frontend/`):** React 18, TypeScript, Vite, Tailwind CSS, Lucide icons, TanStack Query, and Recharts.
  - Matte charcoal dark theme (`#0F0F0F` / `#1A1A1A`) and crisp light mode with YouTube Studio blue (`#3EA6FF` / `#065FD4`) controls and restrained `#FF0033` branding accents.
  - Bespoke studio backdrop visuals (`frontend/public/studio-backdrop.jpg`, `frontend/public/shorts-preview.jpg`) with lightweight GPU-friendly CSS animations and automatic `prefers-reduced-motion` support.
  - Public Landing Page (`/`) with live front-page **Plans & Pricing**, dedicated `/pricing` page, sandboxed **Demo Mode** (`/demo` with simulated data clearly labeled), legal pages (`/privacy`, `/terms`, `/contact`), invite-only Auth (`/login`, `/register`), and 6-step Guided Onboarding (`/onboarding`).
  - Minimal 4-page Customer Studio (`/app`: **Home**, **Create**, **Library**, **Schedule** + **Settings**).
  - Protected Owner Admin Console (`/admin`) with workspace plan management.
  - Bottom-right **Ask ShortsPilot** Q&A assistant (`ChatAssistant`) — built-in help guide for public visitors and optional BYOK Gemini answers for signed-in users.
- **Bilingual Creation (`hi` & `en`):** Full-script cloud narration, script validation, metadata, tags, and UI support for both Hindi (Noto Sans Devanagari subtitles) and English.
- **Plans & Pricing (Draft Tier Framework):** Configurable `Starter`, `Creator Pro`, and `Studio Agency` plans with monthly/yearly INR & USD display, upgrade requests, and 1-click Owner Admin tier application. Online payment checkout stays disabled (`checkout_enabled=false`) until live Razorpay/Stripe credentials are configured.
- **Microsoft Excel Export (`.xlsx`):** 5-sheet export (`Workspace`, `Videos`, `Scripts`, `Series`, `Decisions`) from Settings with formula-injection protection and zero secrets exported.
- **Backend API (`backend/`):** FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic migrations, PostgreSQL 16 (production) / SQLite (dev & tests).
  - Argon2id passwords, HttpOnly session cookies, CSRF double-submit header, sliding-window rate limiting, Fernet-encrypted BYOK Gemini keys and OAuth tokens, strict `workspace_id` isolation, and path-traversal-safe media streaming.
- **Background Workers (`workers/`):** Dedicated DB-backed generation worker (`global_concurrency=1`, `FOR UPDATE SKIP LOCKED` on PostgreSQL, heartbeats, stale recovery, graceful shutdown) and persistent UTC scheduler (`08:00` / `14:00` IST generation, `12:30` / `19:00` IST publish slots, `22:00` IST analytics sync).
- **Authoritative AI & Media Engine (`core/`, `providers/`):**
  - Cloud-only AI: Gemini 3.5 Flash-Lite text generation and Gemini 3.8 TTS (`full_script` mode, zero local LLM/GPU/Ollama inference).
  - Keyless licensed visuals via Wikimedia Commons MediaWiki API with attribution manifests (`sources.json`).
  - FFmpeg rendering (`720×1280`, `24 FPS`, H.264/AAC, `yuv420p`, max `2` threads) with 19-point FFprobe & sync quality verification.
  - Official YouTube Data API v3 (`youtube.upload`, `youtube.force-ssl`, `youtube.readonly`) and YouTube Analytics API v2 (`yt-analytics.readonly`) with server-side `publishAt` scheduling and upload idempotency.
  - Audience-learning feedback engine across 12 exploration categories, 4 learning phases, and Part 1–3 multi-episode series continuity.
- **Deployment (`deploy/oracle/`, `docker-compose.yml`):** Nginx reverse proxy, React static container, FastAPI API, PostgreSQL 16, Worker, and Scheduler — ARM64-ready for Oracle Cloud Always Free (`VM.Standard.A1.Flex`, 2 OCPU, 12 GB RAM, 50 GB boot).
- **Legacy Local Streamlit Studio (`app.py`, `dashboard/`):** Preserved locally for rollback and test safety; excluded from Docker production images via `.dockerignore`.

## Architecture

```text
ShortsPilot AI/
├── frontend/          # React 18 + TypeScript + Vite + Tailwind + Recharts
│   └── public/        # Generated studio backdrop & animated Shorts preview art
├── backend/           # FastAPI API, auth, ORM models, security, services
├── core/              # AI pipeline, TTS, FFmpeg, YouTube & audience learning
├── providers/         # Gemini, Groq (optional), Wikimedia Commons providers
├── workers/           # Persistent DB-backed job worker & UTC scheduler
├── migrations/        # Alembic database migrations
├── prompts/           # Hindi & English generation prompt templates
├── deploy/            # Nginx config & Oracle Always Free ARM64 scripts
├── tests/             # Automated backend, pipeline, English & SaaS test suite
└── docs/              # Architecture, security, deployment & setup guides
```

## Zero-Budget & Safety Defaults

- `ALLOW_PAID_API=false` — never switches to paid API billing automatically.
- `OFFLINE_TEMPLATE_ENABLED=false` & `OLLAMA_ENABLED=false` — no silent low-quality fallback or local AI models.
- `ALLOW_PROCEDURAL_FALLBACK=false` — real licensed media only.
- `TTS_GENERATION_MODE=full_script` (`MAX_TTS_REQUESTS_PER_VIDEO=2`, `MAX_TTS_REQUESTS_PER_DAY=10`).
- `FFMPEG_THREADS=2`, `MAX_CONCURRENT_JOBS=1` — tuned for low-RAM CPU-only hosts.
- Credentials, OAuth tokens, `.env`, local SQLite databases, and generated videos are excluded via `.gitignore` and never committed.

## Local Development

### Prerequisites
- Python 3.11+ with virtual environment (`.venv`)
- Node.js 18+ and npm
- FFmpeg with `libass` / Noto Sans Devanagari font support (for rendering)

### Setup & Run (Windows PowerShell)

```powershell
# 1. Configure environment (copy template and fill in your own keys locally)
Copy-Item .env.example .env

# 2. Install Python dependencies (create .venv first if needed)
.\.venv\Scripts\pip.exe install -r requirements.txt -r requirements-saas.txt

# 3. Run Alembic migrations
.\.venv\Scripts\alembic.exe upgrade head

# 4. Optional: non-destructively migrate legacy SQLite records (creates backup first)
.\.venv\Scripts\python.exe -m backend.migrate_sqlite --sqlite data/shortspilot.db

# 5. Initialize or reset the first super-administrator account securely
.\.venv\Scripts\python.exe -m backend.bootstrap_admin --email you@example.com

# 6. Start FastAPI backend (http://127.0.0.1:8000)
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

# 7. Start React frontend (http://127.0.0.1:5173)
Set-Location frontend
npm install
npm run dev

# 8. Optional: start persistent worker & scheduler in separate terminals
.\.venv\Scripts\python.exe -m workers.worker
.\.venv\Scripts\python.exe -m workers.scheduler
```

## Verification Status

Latest verified checks in this repository:
- Frontend (`npm run typecheck && npm run build`): passing (`0` errors, `2245` modules built).
- Backend & pipeline pytest suite: `113/113` passing (`112` batch + `1` isolated rerun).
- SaaS platform tests (`tests/test_saas_platform.py`): `13/13` passing.
- Docker Compose config (`docker compose config --quiet`): valid.

*External items required for public cloud launch (not bundled in this repo):* Oracle Cloud VM & SSH key, domain & TLS certificate, Google Cloud **Web Application** OAuth client (for multi-user browser OAuth), live payment gateway keys (Razorpay/Stripe) if enabling paid checkout, and legal review of Privacy Policy / Terms of Use.

## Documentation

- [Free No-Card Deployment (Neon + Render + Vercel)](docs/FREE_DEPLOY_GUIDE.md)
- [Oracle Cloud Always Free Deployment](deploy/oracle/README.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Security & Data Handling](docs/SECURITY.md)
- [Deployment Guide](docs/DEPLOYMENT.md)
- [Gemini Setup](docs/GEMINI_SETUP.md)
- [YouTube Setup](docs/YOUTUBE_SETUP.md)
- [Buyer Handover Checklist](docs/BUYER_HANDOVER.md)
- [Commercial License Example](docs/COMMERCIAL_LICENSE_EXAMPLE.md)
- [Test Report](docs/TEST_REPORT.md)
- [Resource Report](docs/RESOURCE_REPORT.md)
- [Third-Party Licenses](THIRD_PARTY_LICENSES.md)

## License

See [LICENSE](LICENSE) and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
