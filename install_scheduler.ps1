# ShortsPilot AI - Register Autonomous Daily Generation & Analytics Tasks
# Replaces obsolete single-task 'ShortsPilotAI_DailyGenerator' safely with 3 non-overlapping tasks:
#   - ShortsPilotAI_Generate_Slot1 (08:00 IST -> main.py daily --slot 1)
#   - ShortsPilotAI_Generate_Slot2 (14:00 IST -> main.py daily --slot 2)
#   - ShortsPilotAI_Analytics_Sync (22:00 IST -> main.py analyze)
param(
    [string]$Slot1Time = "08:00",
    [string]$Slot2Time = "14:00",
    [string]$AnalyticsTime = "22:00"
)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { Write-Error "Virtual environment missing. Run .\setup.ps1 first."; exit 1 }
foreach ($t in @($Slot1Time, $Slot2Time, $AnalyticsTime)) {
    if ($t -notmatch "^\d{2}:\d{2}$") { Write-Error "Invalid time format '$t'. Use HH:mm (e.g. 08:00)."; exit 1 }
}

# Remove obsolete legacy single-daily task if present (no duplicates!)
$LegacyTask = Get-ScheduledTask -TaskName "ShortsPilotAI_DailyGenerator" -ErrorAction SilentlyContinue
if ($LegacyTask) {
    Unregister-ScheduledTask -TaskName "ShortsPilotAI_DailyGenerator" -Confirm:$false
    Write-Host "Removed obsolete task 'ShortsPilotAI_DailyGenerator'." -ForegroundColor Yellow
}

$CommonSettings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1)

$TaskDefs = @(
    @{ Name = "ShortsPilotAI_Generate_Slot1"; Time = $Slot1Time; Args = "main.py daily --slot 1"; Desc = "ShortsPilot AI Daily Short 1 Generator (Asia/Kolkata)" },
    @{ Name = "ShortsPilotAI_Generate_Slot2"; Time = $Slot2Time; Args = "main.py daily --slot 2"; Desc = "ShortsPilot AI Daily Short 2 Generator (Asia/Kolkata)" },
    @{ Name = "ShortsPilotAI_Analytics_Sync"; Time = $AnalyticsTime; Args = "main.py analyze"; Desc = "ShortsPilot AI Daily Performance Sync & Strategy Review" }
)

foreach ($def in $TaskDefs) {
    $Action = New-ScheduledTaskAction -Execute $Python -Argument $def.Args -WorkingDirectory $ProjectRoot
    $Trigger = New-ScheduledTaskTrigger -Daily -At $def.Time
    Register-ScheduledTask -TaskName $def.Name -Action $Action -Trigger $Trigger -Settings $CommonSettings -Description $def.Desc -Force | Out-Null
    Write-Host "Registered '$($def.Name)' daily at $($def.Time) -> $($def.Args)" -ForegroundColor Green
}

Write-Host "`nVerification:" -ForegroundColor Cyan
foreach ($def in $TaskDefs) {
    $t = Get-ScheduledTask -TaskName $def.Name
    $i = Get-ScheduledTaskInfo -TaskName $def.Name
    $a = $t.Actions | Select-Object -First 1
    [PSCustomObject]@{
        TaskName     = $t.TaskName
        State        = $t.State
        NextRunTime  = $i.NextRunTime
        Arguments    = $a.Arguments
        WorkingDir   = $a.WorkingDirectory
    }
}
Write-Host "Note: Your laptop must be powered on/available for local FFmpeg generation to run." -ForegroundColor Yellow
