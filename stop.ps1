# ShortsPilot AI - Stop only application-owned processes
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFiles = @(
    @{ Name = "FastAPI backend"; Path = (Join-Path $ProjectRoot "logs\api.pid"); Match = "python" },
    @{ Name = "React Studio";    Path = (Join-Path $ProjectRoot "logs\web.pid"); Match = "node|cmd" }
)

foreach ($entry in $PidFiles) {
    if (Test-Path $entry.Path) {
        $TargetPid = (Get-Content $entry.Path -Raw).Trim()
        if ($TargetPid -match "^\d+$") {
            $Proc = Get-Process -Id ([int]$TargetPid) -ErrorAction SilentlyContinue
            if ($Proc -and ($Proc.ProcessName -match $entry.Match)) {
                Stop-Process -Id $Proc.Id -Force
                Write-Host "Stopped $($entry.Name) (PID $TargetPid)." -ForegroundColor Green
            }
        }
        Remove-Item $entry.Path -Force -ErrorAction SilentlyContinue
    }
}
