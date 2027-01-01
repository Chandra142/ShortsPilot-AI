# ShortsPilot AI - Local Launch Script (FastAPI backend :8000 + React Studio :5173)
param([switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "Virtual environment missing. Run .\setup.ps1 first."
    exit 1
}

New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "logs") | Out-Null

# Start FastAPI backend on 127.0.0.1:8000
$ApiPidFile = Join-Path $ProjectRoot "logs\api.pid"
if (-not (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)) {
    $ApiProc = Start-Process -FilePath $Python `
        -ArgumentList "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput (Join-Path $ProjectRoot "logs\api_stdout.log") `
        -RedirectStandardError (Join-Path $ProjectRoot "logs\api_stderr.log") `
        -PassThru
    $ApiProc.Id | Set-Content -Path $ApiPidFile -Encoding ascii
    Write-Host "FastAPI backend started (PID $($ApiProc.Id)) at http://127.0.0.1:8000" -ForegroundColor Green
} else {
    Write-Host "Port 8000 already listening; reusing running backend." -ForegroundColor Yellow
}

# Start React Vite frontend on 127.0.0.1:5173
$WebPidFile = Join-Path $ProjectRoot "logs\web.pid"
$FrontendDir = Join-Path $ProjectRoot "frontend"
if (-not (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue)) {
    $NpmCmd = if (Get-Command npm.cmd -ErrorAction SilentlyContinue) { "npm.cmd" } else { "npm" }
    $WebProc = Start-Process -FilePath $NpmCmd `
        -ArgumentList "run", "dev" `
        -WorkingDirectory $FrontendDir `
        -RedirectStandardOutput (Join-Path $ProjectRoot "logs\web_stdout.log") `
        -RedirectStandardError (Join-Path $ProjectRoot "logs\web_stderr.log") `
        -PassThru
    $WebProc.Id | Set-Content -Path $WebPidFile -Encoding ascii
    Write-Host "React Studio started (PID $($WebProc.Id)) at http://127.0.0.1:5173" -ForegroundColor Green
} else {
    Write-Host "Port 5173 already listening; reusing running frontend." -ForegroundColor Yellow
}

Start-Sleep -Seconds 2
if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:5173"
}
