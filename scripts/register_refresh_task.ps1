# Register (or update) the weekly Windows task "hfd data refresh", which runs scripts/run_refresh.ps1.
#
#   powershell -ExecutionPolicy Bypass -File scripts\register_refresh_task.ps1             # Thursdays 06:40
#   powershell -ExecutionPolicy Bypass -File scripts\register_refresh_task.ps1 -Day Monday -At 07:15
#
# Weekly fits the sources: Treasury yields and the EIA spot price update daily, the Fed GSW curve about
# weekly, the Ken French library and EIA-861M monthly. Settings: runs on battery, priority 4 (the default
# 7 is throttled on battery), starts late if the laptop was off or asleep, one hour limit, no overlap.
# Remove it with: Unregister-ScheduledTask -TaskName "hfd data refresh"
param([string]$Day = "Thursday", [string]$At = "06:40")
$root = Split-Path -Parent $PSScriptRoot
$ps1 = Join-Path $root "scripts\run_refresh.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$ps1`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 4 `
    -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "hfd data refresh" -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force `
    -Description "Hidden Factor Detector: download public data, rebuild data/processed, re-export web/data, publish it when every check passes (docs/web_publish_rule.md; log: logs/refresh.log)" |
    Select-Object TaskName, State
