# ShortsPilot AI - Local Launch Script (starts Streamlit bound to 127.0.0.1)
param([switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "Virtual environment missing. Run .\setup.ps1 first."
    exit 1
}

# Ensure DB exists
& $Python -c "from config import load_settings; from database.db import Database; s = load_settings(); s.ensure_directories(); Database(s.database_path).close_thread_conn()"

$Port = 8501
$HostAddr = "127.0.0.1"
$PidFile = Join-Path $ProjectRoot "logs\streamlit.pid"

# Check if already listening
$PortBusy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($PortBusy) {
    Write-Host "Port $Port is already in use. Dashboard may already be running at http://$HostAddr`:$Port" -ForegroundColor Yellow
    if (-not $NoBrowser) { Start-Process "http://$HostAddr`:$Port" }
    exit 0
}

$OutLog = Join-Path $ProjectRoot "logs\streamlit_stdout.log"
$ErrLog = Join-Path $ProjectRoot "logs\streamlit_stderr.log"

$Proc = Start-Process -FilePath $Python `
    -ArgumentList "-m", "streamlit", "run", "app.py", "--server.address", $HostAddr, "--server.port", "$Port", "--server.headless", "true" `
    -WorkingDirectory $ProjectRoot `
    -RedirectStandardOutput $OutLog `
    -RedirectStandardError $ErrLog `
    -PassThru

$Proc.Id | Set-Content -Path $PidFile -Encoding ascii
Write-Host "ShortsPilot AI started (PID $($Proc.Id)) at http://$HostAddr`:$Port" -ForegroundColor Green
Start-Sleep -Seconds 2
if (-not $NoBrowser) {
    Start-Process "http://$HostAddr`:$Port"
}
