# API Usage & Quota Optimization

ShortsPilot AI targets **1–3 LLM requests per completed video** by generating the full content package (topic, hook, Hindi script, takeaway, ending, scenes, visual keywords, caption chunks, highlight words, and YouTube metadata) in a **single structured JSON response**.

## Optimizations Implemented

- **Single-shot structured output** via Gemini Interactions API `response_format={"type": "text", "mime_type": "application/json", "schema": ...}`.
- **Compact prompt templates** in `prompts/` (schema is enforced via API, not duplicated inside prompt text).
- **Input token budgeting** (`LLM_INPUT_TOKEN_BUDGET=4000`, conservative Devanagari-aware estimation).
- **Output cap** (`GEMINI_MAX_OUTPUT_TOKENS=4096`).
- **SQLite response caching** (`llm_cache`, TTL `LLM_CACHE_TTL_HOURS=168`).
- **Persistent tracking** (`llm_usage_logs`) for every outbound attempt, cache hit, failure, and retry.
- **Honest token accounting:** actual `total_input_tokens`, `total_output_tokens`, `total_thought_tokens`, `total_cached_tokens` are recorded when returned by the API, and stored as `NULL` when unreported (never fabricated).
- **Retry counting:** retry attempts count toward `MAX_LLM_REQUESTS_PER_VIDEO` and `MAX_LLM_REQUESTS_PER_DAY`.
- **Provider cooldowns:** auth/forbidden/quota/billing errors put the provider in temporary cooldown (`LLM_COOLDOWN_SECONDS=300`) so subsequent jobs fail over immediately to Groq or the offline Template Engine.

## Fallback Priority

```text
Google Gemini API (primary)
        ↓
Groq API (optional backup)
        ↓
Ollama (optional local, disabled by default on 8 GB RAM)
        ↓
Offline Template Engine (permanently available, $0)
```

Manual script input always works without any API keys.
