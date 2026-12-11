# Daftarkan / perbarui task Windows "EA Manual Brief" (docs/manual/TRADING_PLAN.md §7).
# Sen–Jum 06:00, 13:30, 21:00 waktu lokal PC (WIB). Hanya membaca MT5, tidak membuka order.
$ErrorActionPreference = "Stop"
$backend = (Resolve-Path "$PSScriptRoot\..\..").Path
$pyw = "C:\laragon\bin\python\python-3.10\pythonw.exe"
$name = "EA Manual Brief"

$action = New-ScheduledTaskAction -Execute $pyw -Argument "-m tg_signal.manual_brief --notify" -WorkingDirectory $backend
$days = "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"
$triggers = @(
    New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At "06:00"
    New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At "13:30"
    New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At "21:00"
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Principal $principal `
    -Description "Brief trading manual XAUUSD (tg_signal.manual_brief) - hanya baca, tanpa order" -Force | Out-Null
Get-ScheduledTask -TaskName $name | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
