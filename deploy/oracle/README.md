# Oracle Cloud Always Free Deployment Guide (`VM.Standard.A1.Flex`)

Target zero-additional-cost profile:
- **Shape:** `VM.Standard.A1.Flex` (ARM64 Ampere)
- **Resources:** `2 OCPUs`, `12 GB RAM`, `50 GB` boot volume
- **OS:** Ubuntu 24.04 LTS ARM64
- **Region:** Account home region (`Asia/Kolkata` timezone inside containers)

> **Free-tier check:** Confirm existing tenancy usage before creating the VM. Never upgrade to Pay-As-You-Go automatically or create paid volumes/managed DBs. Oracle may reclaim idle Always Free instances after extended inactivity.

## 1. Create the VM & Firewall Rules
1. In OCI Console → Compute → Create Instance → select `VM.Standard.A1.Flex` (2 OCPU, 12 GB RAM, Ubuntu 24.04 ARM64).
2. Add your SSH public key (never upload or share private keys).
3. In VCN Security List / NSG, allow inbound TCP `22` (restrict to your IP), `80`, and `443` ONLY. Keep `5432`, `8000` closed.

## 2. Prepare Server & Deploy
```bash
ssh ubuntu@<SERVER_IP>
git clone <your-private-repo-url> shortspilot && cd shortspilot
chmod +x deploy/oracle/*.sh
./deploy/oracle/setup.sh
```
Create `.env.production` (`chmod 600 .env.production`) with strong random values for:
- `POSTGRES_PASSWORD`
- `APP_SECRET_KEY` (>= 32 random chars)
- `CREDENTIALS_ENCRYPTION_KEY` (>= 32 random chars)
- `APP_ENV=production`
- `COOKIE_SECURE=true` (once HTTPS cert is installed)
- `PUBLIC_APP_URL=https://<your-domain>`
- `GOOGLE_OAUTH_CLIENT_ID` & `GOOGLE_OAUTH_CLIENT_SECRET` (Web Application OAuth client)

```bash
./deploy/oracle/deploy.sh
docker compose --env-file .env.production exec api python -m backend.bootstrap_admin --email you@domain.com
```

## 3. HTTPS & Domain
Point your domain's DNS A record to `<SERVER_IP>`, obtain a TLS certificate (e.g., Certbot / Caddy), mount certs into `./deploy/nginx/certs/`, and enable the `443 ssl` block + HTTP→HTTPS redirect in `deploy/nginx/nginx.conf`. Until HTTPS is active, access privately via SSH port forwarding (`ssh -L 8080:127.0.0.1:80 ubuntu@<SERVER_IP>`).

## 4. Safe Production Cutover from Windows
1. Keep `global_automation_paused=true` initially in Owner Admin.
2. Transfer `data/backups/pre_saas_migration_*.db` and `output/` securely over `scp`/`rsync`.
3. Run `docker compose --env-file .env.production exec api python -m backend.migrate_sqlite --sqlite /app/data/shortspilot.db`.
4. Verify owner login, video playback, channel identity, AI provider key, and ARM64 FFmpeg Hindi subtitle rendering.
5. Disable Windows tasks (`.\remove_scheduler.ps1`) so Windows and Oracle never run simultaneously.
6. Set `global_automation_paused=false` in Owner Admin.

## 5. Backups & Operations
- Daily backup cron: `0 3 * * * cd ~/shortspilot && ./deploy/oracle/backup.sh`
- Healthcheck: `./deploy/oracle/healthcheck.sh`
- Restore: `./deploy/oracle/restore.sh backups/pg_shortspilot_<ts>.sql.gz`
- Rollback: `./deploy/oracle/rollback.sh`
