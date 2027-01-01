# Free No-Card Deployment Guide (Neon + Render + Vercel)

Deploy **ShortsPilot AI** online for **$0 with no credit card** directly from GitHub.

> **Important scope note:** On this free stack, the entire web platform runs online (Landing Page, Pricing, YouTube Studio UI, Auth, Onboarding, Demo Mode, Ask ShortsPilot chatbot, Settings, Excel export, and Admin Console). Heavy **FFmpeg video rendering** and persistent `.mp4` storage should stay on your **Windows laptop** (via existing Windows Task Scheduler) because Render's free web tier has `512 MB RAM`, ephemeral disk, and spins down after ~15 minutes of inactivity.

---

## Step 1 — Create Free PostgreSQL on Neon
1. Sign up at https://neon.tech (GitHub login works, no card).
2. Create a project (e.g. `shortspilot-ai`), choose a nearby region (e.g. Singapore).
3. Copy the **Connection String** (looks like `postgresql://user:pass@ep-xxxx.neon.tech/neondb?sslmode=require`).
   - Keep this private — never commit or share it.
   - `backend/config.py` automatically converts `postgres://` and `postgresql://` to `postgresql+psycopg://` for SQLAlchemy + Alembic.

---

## Step 2 — Deploy FastAPI Backend on Render
1. Sign up at https://render.com (GitHub login works, no card).
2. Click **New +** → **Blueprint** → select `Chandra142/ShortsPilot-AI`.
   - Render detects [`render.yaml`](../render.yaml) automatically.
3. Fill in the prompted environment variables:
   - `DATABASE_URL` → your Neon connection string from Step 1
   - `PUBLIC_APP_URL` → `https://your-app.vercel.app` (you can update this right after Step 3)
   - `CORS_ORIGINS` → `https://your-app.vercel.app`
   - Leave `GOOGLE_OAUTH_*` blank initially if you aren't connecting browser Web OAuth yet.
4. Click **Apply**. Render installs `requirements-saas.txt`, runs `alembic upgrade head`, starts FastAPI on `/api/health`, and gives you a live URL like:
   `https://shortspilot-api.onrender.com`
5. Verify health: open `https://shortspilot-api.onrender.com/api/health` → expect `{"status":"ok","service":"shortspilot-api","database":"connected"}`.
   *(First load after inactivity takes ~30–60s on Render's free tier.)*

---

## Step 3 — Connect Render URL & Deploy Frontend on Vercel
1. Edit [`frontend/vercel.json`](../frontend/vercel.json) line 5 and replace `YOUR-RENDER-SERVICE.onrender.com` with your actual Render hostname (for example `shortspilot-api.onrender.com`).
2. Commit and push that 1-line change to GitHub (`main`).
3. Sign up at https://vercel.com (GitHub login works, no card).
4. Click **Add New…** → **Project** → import `Chandra142/ShortsPilot-AI`.
5. Set **Root Directory** to `frontend` (leave Build Command `npm run build` and Output Directory `dist`).
6. Click **Deploy**. You get a live HTTPS URL like `https://shortspilot-ai.vercel.app`.
7. Go back to Render → `shortspilot-api` → **Environment** and confirm:
   - `PUBLIC_APP_URL=https://shortspilot-ai.vercel.app`
   - `CORS_ORIGINS=https://shortspilot-ai.vercel.app`

Because `frontend/vercel.json` proxies `/api/*` same-origin through Vercel, `HttpOnly` login cookies and CSRF protection work cleanly with `COOKIE_SAMESITE=lax` and `COOKIE_SECURE=true`.

---

## Step 4 — Create Your Owner Admin Account
Run this **once** (either inside your Render Shell, or locally pointing `DATABASE_URL` to your Neon DB for just that command):
```bash
python -m backend.bootstrap_admin --email you@yourdomain.com
```
You'll be prompted twice for a strong password (minimum 10 characters, hidden input). Sign in at `https://your-app.vercel.app/login`.

---

## Optional: Verify YouTube Web OAuth Later
To connect YouTube channels from the cloud website (not required for Demo/UI showcase):
1. Create a **Web application** OAuth client in Google Cloud Console.
2. Add Authorized Redirect URI: `https://your-app.vercel.app/api/settings/youtube/callback`.
3. Set `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, and `GOOGLE_OAUTH_REDIRECT_URI` on Render.
