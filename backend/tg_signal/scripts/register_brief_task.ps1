# Daftarkan / perbarui task Windows "EA Manual Session" (docs/manual/TRADING_PLAN.md §7).
# Sen-Jum 06:00, 13:30, 21:00 waktu lokal PC (WIB): brief + notifikasi, lalu Claude Code headless
# menganalisa dan memasang watcher Entry Manual (demo) bila rencana lolos TRADING_PLAN.
# Task lama "EA Manual Brief" (brief saja) dihapus karena sudah termasuk di sesi.
$ErrorActionPreference = "Stop"
$script = (Resolve-Path "$PSScriptRoot\manual_session.ps1").Path
$name = "EA Manual Session"

if (Get-ScheduledTask -TaskName "EA Manual Brief" -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName "EA Manual Brief" -Confirm:$false
}
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$days = "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"
$triggers = @(
    New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At "06:00"
    New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At "13:30"
    New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At "21:00"
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Principal $principal `
    -Description "Sesi trading manual XAUUSD: brief + analisa Claude + watcher Entry Manual (demo)" -Force | Out-Null
Get-ScheduledTask -TaskName $name | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
