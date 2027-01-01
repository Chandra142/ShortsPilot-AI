# Buyer Handover Checklist & Commercial Packaging Notes

## Handover Items Verified
- [ ] Transfer clean repository (EXCLUDE `.env`, `.env.production`, `secrets/`, `data/shortspilot.db`, private `output/`).
- [ ] Confirm buyer creates their own Google Cloud project, Web Application OAuth client, and Gemini API key.
- [ ] Confirm buyer sets strong unique `POSTGRES_PASSWORD`, `APP_SECRET_KEY`, and `CREDENTIALS_ENCRYPTION_KEY`.
- [ ] Run `./deploy/oracle/deploy.sh` and initialize buyer's `super_admin` via `backend.bootstrap_admin`.
- [ ] Verify `/api/health`, demo workspace, login/logout, invite-only registration, onboarding wizard, and test backup/restore.
- [ ] Review Privacy Policy & Terms templates with legal counsel.
- [ ] Select final commercial software license (example structure only in `docs/COMMERCIAL_LICENSE_EXAMPLE.md`; project `LICENSE` remains MIT until owner explicitly approves any change).

## Operating Manuals
- **Customer Onboarding:** Sign up with invite → Guided 6-step wizard → YouTube OAuth → Gemini BYOK → Language & Schedule → Activate.
- **Owner / Admin Manual:** Access `/admin` with `super_admin` account to manage invites, workspaces, storage/daily limits, demo/registration toggles, global automation pause, emergency publish stop, and audit logs.
- **Demo Script (5 min):** Open `/` → click **Explore demo** → review simulated KPIs & category chart → click **Simulate video creation** → show 4-page layout (`Home`, `Create`, `Library`, `Schedule`) + `/login` & `/onboarding`.
- **Known Limitations:**
  - Hindi pipeline is fully verified; English requires end-to-end TTS/subtitle QA before enabling.
  - Google OAuth Testing-mode refresh tokens expire roughly every 7 days until switched to **In production** / verified.
  - Oracle Always Free ARM64 capacity varies by region and may reclaim idle instances.
  - Single concurrent FFmpeg job (`2 threads`) targets 1 owner + small invite-only beta initially.
  - No payment processor or invented pricing is bundled; `UsageLimit` entitlements are ready for future billing integration.
