# Gemini & LLM API Troubleshooting

| Error / Category | Meaning | What ShortsPilot AI Does | What You Should Do |
|---|---|---|---|
| `auth_error` (HTTP 401) | Invalid or revoked API key | No retry; enters cooldown; falls back cleanly | Verify `GEMINI_API_KEY` in Google AI Studio and update `.env` |
| `forbidden` (HTTP 403) | Key lacks permission or region restriction | No retry; enters cooldown; falls back | Check API restrictions on the key |
| `billing_restricted` (HTTP 402/403) | Model/region requires billing | Blocked; enters cooldown; falls back | Keep `ALLOW_PAID_API=false` and choose a free-tier model |
| `not_found` (HTTP 404) | Unsupported or retired model ID | No retry; falls back | Run `main.py list-models` and select an available model |
| `rate_limit` (HTTP 429) | Per-minute limit exceeded | Bounded exponential backoff retry, then fallback | Wait briefly or lower generation frequency |
| `quota_exhausted` (HTTP 429 daily) | Daily free quota spent | No retry; enters cooldown; falls back to Groq/Template | Wait for daily reset; offline template keeps pipeline running |
| `server_error` (500/503) | Transient Google server error | Bounded retry, then fallback | Automatic recovery |
| `timeout` / `network_error` | Slow/disconnected internet | Bounded retry, then fallback | Check connection or raise `GEMINI_TIMEOUT_SECONDS` |
| `empty_response` / `invalid_json` | Malformed output | Rejected by strict Pydantic validator; falls back | Review `prompts/` or switch model |
| `truncated_response` | Output hit `max_output_tokens` | Rejected; falls back | Raise `GEMINI_MAX_OUTPUT_TOKENS` |
| `safety_block` | Content policy block | No retry; falls back | Adjust topic wording |
| `budget_exceeded` | Zero-budget guard blocked call | Logged as `blocked`; falls back | Confirm non-billing free tier in **AI providers** if eligible |
