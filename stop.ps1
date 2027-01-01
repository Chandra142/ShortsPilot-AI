# ShortsPilot AI - Stop only application-owned processes
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $ProjectRoot "logs\streamlit.pid"

if (Test-Path $PidFile) {
    $TargetPid = (Get-Content $PidFile -Raw).Trim()
    if ($TargetPid -match "^\d+$") {
        $Proc = Get-Process -Id ([int]$TargetPid) -ErrorAction SilentlyContinue
        if ($Proc -and ($Proc.ProcessName -match "python")) {
            Stop-Process -Id $Proc.Id -Force
            Write-Host "Stopped ShortsPilot AI Streamlit process (PID $TargetPid)." -ForegroundColor Green
        } else {
            Write-Host "Tracked PID $TargetPid is not an active Python process." -ForegroundColor Yellow
        }
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "No logs\streamlit.pid found; nothing stopped." -ForegroundColor Yellow
}
