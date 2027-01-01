# Cloud Hindi Text-to-Speech Provider Research (Verified Dec 2026)

| Provider | Hindi (`hi-IN`) | Auth Method | Free Tier & Billing Requirement | Commercial / YouTube Use | Decision |
|---|---|---|---|---|---|
| **Gemini 3.8 Flash-Lite TTS** (`gemini-3.8-flash-lite-tts`) | **Yes** (101 languages incl. Hindi, auto-detect, `audio/wav` 24 kHz mono) | API key (`GEMINI_API_KEY` via `google-genai` `v1beta` Interactions API) | Free tier available in Google AI Studio (no credit card on non-billing project; rate-limited). Paid intro: `$0.50/1M` input, `$6.00/1M` audio output (standard doubles). | Governed by Gemini API Terms; disclose synthetic media. | **PRIMARY DEFAULT** (`auto_cloud`) |
| **Gemini 3.8 Flash TTS** (`gemini-3.8-flash-tts`) | **Yes** (130 languages incl. Hindi) | Same `GEMINI_API_KEY` | Same free tier availability; paid intro: `$0.50/1M` input, `$9.00/1M` audio output (standard doubles). | Same | Optional high-fidelity override |
| **Azure AI Speech (F0)** | **Yes** (`hi-IN-MadhurNeural`, `hi-IN-SwaraNeural`) | `AZURE_SPEECH_KEY` **+** `AZURE_SPEECH_REGION` (not single generic key!) | 500,000 chars/month free on F0 tier; **card required for Azure identity verification**. | Yes (Microsoft Terms) | Optional secondary cloud provider |
| **Google Cloud Text-to-Speech** | **Yes** (`hi-IN-WaveNet-*`, `hi-IN-Neural2-*`) | `GOOGLE_TTS_API_KEY` or Service Account | 1M chars/month free each, **BUT Cloud Billing account is mandatory** even inside free tier. | Yes (Google Cloud Terms) | Blocked unless `ALLOW_PAID_API=true` |
| **Sarvam AI Bulbul TTS** | **Yes** (Hindi/Hinglish) | API key | One-time signup credits only (`₹100–₹1,000`), then ₹2/1k chars. | Verify terms | Not integrated as zero-cost default |
| **ElevenLabs Free Tier** | Yes | API key | Free tier explicitly **prohibits commercial use / YouTube monetization** (requires paid Starter+ plan). | **NO** | **REJECTED** |
| **Unofficial Edge-TTS wrappers** | Yes | None | Reverse-engineered unofficial endpoint; violates service terms. | **NO** | **REJECTED** |

## Optional Cloud AI Image Generation Note

- `gemini-nano-banana-3` is **paid tier only** per official Gemini API docs and is strictly blocked while `ALLOW_PAID_API=false`.
- Therefore, **Pexels API** (official free API key, licensed vertical HD footage with creator attribution) is the primary cloud visual provider. Procedural backgrounds remain strictly opt-in (`ALLOW_PROCEDURAL_FALLBACK=true` or explicit mode).
