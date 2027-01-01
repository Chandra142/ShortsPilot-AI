# ShortsPilot AI - Cloud-First Setup Script (Windows PowerShell 5.1+)
# Does NOT install Ollama, local LLMs, local image models, or offline AI weights.
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

Write-Host "=== ShortsPilot AI Cloud-First Setup ===" -ForegroundColor Cyan

$dirs = @("data", "data\backups", "cache", "cache\pexels", "output", "temp", "logs", "secrets", "assets\fonts", "assets\footage", "assets\music", "assets\backgrounds", "assets\manifests")
foreach ($d in $dirs) { New-Item -ItemType Directory -Force -Path $d | Out-Null }

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[OK] Created .env from .env.example (cloud-first defaults)" -ForegroundColor Green
} else {
    Write-Host "[SKIP] Existing .env preserved" -ForegroundColor Yellow
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3.11 -m venv .venv } else { python -m venv .venv }
    Write-Host "[OK] Created virtual environment .venv" -ForegroundColor Green
}

& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
& ".\.venv\Scripts\python.exe" "scripts\download_assets.py"
& ".\.venv\Scripts\python.exe" -c "from config import load_settings; from database.db import Database; s = load_settings(); s.ensure_directories(); Database(s.database_path).close_thread_conn(); print('SQLite initialized at', s.database_path)"
& ".\.venv\Scripts\python.exe" "main.py" doctor
& ".\.venv\Scripts\python.exe" "scripts\smoke_test.py"
Write-Host "Setup complete. No local AI models were downloaded or enabled." -ForegroundColor Cyan
