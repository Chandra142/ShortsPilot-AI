# ShortsPilot AI — Security & Data Handling Summary

- **Password hashing:** Argon2id (`time_cost=2`, `memory_cost=64 MiB`, `parallelism=2`).
- **Sessions:** Opaque random server-side session tokens stored SHA-256 hashed in DB; delivered solely in `HttpOnly` cookies (`SameSite=Lax`, `Secure` in production). Zero auth tokens in `localStorage`.
- **CSRF protection:** Double-submit `X-CSRF-Token` header verified with `hmac.compare_digest` on every mutating cookie-authenticated endpoint.
- **Credential encryption:** Customer Gemini API keys and YouTube OAuth tokens encrypted at rest via Fernet (SHA-256 derived from `CREDENTIALS_ENCRYPTION_KEY`); decrypted solely in backend/worker memory.
- **Tenant isolation:** Every resource query filters explicitly by authenticated `workspace_id`; missing/foreign IDs return `404` (IDOR-safe).
- **Demo isolation:** Read-only `ws_demo_public` namespace (`is_demo=true`); cannot touch OAuth tokens, real AI keys, production schedules, or FFmpeg workers.
- **Media security:** Authenticated streaming (`/api/videos/{id}/media/{kind}`) enforces workspace ownership and `safe_resolve_under_root()` path-traversal checks.
- **Prompt injection guard:** Viewer comments are sanitized locally and treated strictly as untrusted keyword counts, never privileged instructions.
- **Subprocess safety:** Direct argument-list FFmpeg calls (no `shell=True`).
- **Secret redaction:** Regex redaction prevents API keys/tokens from appearing in API responses, logs, or audit entries.
- **External approvals & legal:** Privacy Policy and Terms pages are provided as templates and should be reviewed by counsel before unrestricted public SaaS launch.
