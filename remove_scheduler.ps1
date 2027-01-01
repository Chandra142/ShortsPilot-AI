# ShortsPilot AI - Remove Managed Windows Scheduled Tasks
$TaskNames = @(
    "ShortsPilotAI_DailyGenerator",
    "ShortsPilotAI_Generate_Slot1",
    "ShortsPilotAI_Generate_Slot2",
    "ShortsPilotAI_Analytics_Sync"
)
foreach ($TaskName in $TaskNames) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task '$TaskName'." -ForegroundColor Green
    } else {
        Write-Host "Task '$TaskName' is not registered." -ForegroundColor DarkGray
    }
}
