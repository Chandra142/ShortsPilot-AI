#!/usr/bin/env bash
# Oracle Cloud Ubuntu 24.04 ARM64 Always Free setup (idempotent, zero paid resources)
set -euo pipefail

echo "=== ShortsPilot AI — Oracle ARM64 Server Setup ==="
sudo apt-get update -y
sudo apt-get install -y ca-certificates curl gnupg ufw fail2ban tzdata

sudo timedatectl set-timezone Asia/Kolkata

# Install official Docker Engine + Compose plugin if missing
if ! command -v docker >/dev/null 2>&1; then
  sudo install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  sudo usermod -aG docker "$USER" || true
fi

# Firewall: allow SSH + HTTP/HTTPS ONLY (PostgreSQL/API/Worker stay strictly private!)
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable

mkdir -p ./backups ./deploy/nginx/certs
chmod 700 ./backups
echo "Setup complete. Re-login if Docker group was just added, then run ./deploy/oracle/deploy.sh."
