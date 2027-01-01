# Google Gemini API Setup Guide

ShortsPilot AI uses the **official `google-genai` Python SDK** (Interactions API) as its primary AI intelligence engine while keeping zero-budget defaults (`ALLOW_PAID_API=false`, `MAX_DAILY_API_COST_USD=0`, `MAX_MONTHLY_API_COST_USD=0`).

## 1. Create a Gemini API Key

1. Open [Google AI Studio](https://aistudio.google.com/).
2. Sign in with your Google account and go to **Get API key**.
3. Create a key in a **free-tier (non-billing-enabled)** Google Cloud project.
4. Copy the key locally. **Never** commit it to Git or share it in screenshots/logs.

> **Important honesty note about Google AI Pro:** A Google AI Pro consumer subscription does **not** automatically grant unlimited Gemini API usage. Always verify your project's billing status and quota directly in Google AI Studio.

## 2. Configure `.env`

Copy `.env.example` to `.env` (already done by `setup.ps1`) and configure:

```env
LLM_PRIMARY_PROVIDER=gemini
LLM_FALLBACK_PROVIDERS=groq,template
LLM_AUTO_FALLBACK=true

GEMINI_ENABLED=true
GEMINI_API_KEY=YOUR_KEY_HERE
GEMINI_MODEL=auto
GEMINI_FREE_TIER_CONFIRMED=true

ALLOW_PAID_API=false
MAX_DAILY_API_COST_USD=0
MAX_MONTHLY_API_COST_USD=0
```

Alternatively, enter the key securely inside the dashboard under **AI providers** (passwords masked, saved locally to `.env`).

## 3. Discover Available Models

Do **not** assume models seen in the Gemini consumer app are available through your API key. Run:

```powershell
.\.venv\Scripts\python.exe main.py list-models
```

Or click **Refresh available models** inside **AI providers** in the dashboard. Deprecated models (`gemini-2.5-*`, `gemini-2.0-*`, `gemini-1.5-*`) and paid-only media models (`gemini-nano-banana-3`, `lyria-4`, `genie-4`) are excluded automatically.

## 4. Test Connectivity

```powershell
.\.venv\Scripts\python.exe main.py test-llm --provider gemini
```

## 5. How to Check Official Quotas & Billing

- Quotas & RPM/RPD limits: https://ai.google.dev/gemini-api/docs/rate-limits
- Pricing: https://ai.google.dev/gemini-api/docs/pricing
- Models: https://ai.google.dev/gemini-api/docs/models
- Google AI Studio Dashboard: https://aistudio.google.com/

Because the Gemini API does not programmatically return remaining free-tier quota totals, ShortsPilot AI tracks your **local application-level request cap** separately and never invents provider remaining quotas.

## 6. Avoiding Unexpected Charges

- Keep `ALLOW_PAID_API=false` and `MAX_DAILY_API_COST_USD=0`.
- Leave billing **disabled** on your Google AI Studio project.
- Do not call paid-only models (`gemini-nano-banana-3`, `lyria-4`, `models/genie-4`).
- Note that local software limits **cannot** guarantee an external cloud billing cap if billing is enabled on your Google Cloud project.
