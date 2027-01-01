# ShortsPilot AI - Safe Uninstall (stops app, removes scheduler task; keeps data/output/secrets unless confirmed)
param([switch]$RemoveData)
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
& (Join-Path $ProjectRoot "stop.ps1")
& (Join-Path $ProjectRoot "remove_scheduler.ps1")
if (Test-Path (Join-Path $ProjectRoot ".venv")) {
    Remove-Item (Join-Path $ProjectRoot ".venv") -Recurse -Force
    Write-Host "Removed .venv" -ForegroundColor Green
}
if ($RemoveData) {
    Write-Host "RemoveData specified: remove data/, output/, cache/, temp/ manually to avoid accidental loss." -ForegroundColor Yellow
}
Write-Host "Uninstall complete. User data, generated videos, .env, and secrets/ were preserved." -ForegroundColor Cyan
