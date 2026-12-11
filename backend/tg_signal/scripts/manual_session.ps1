# Sesi trading manual otomatis (docs/manual/TRADING_PLAN.md §7):
# brief + notifikasi -> Claude Code headless menganalisa (layer plan + layer diskresi) -> pasang watcher bila valid.
# Dijalankan task Windows "EA Manual Session" (Sen-Jum 06:00 / 13:30 / 21:00 WIB). Manual: .\manual_session.ps1 [-Session London]
param([string]$Session)
$backend = (Resolve-Path "$PSScriptRoot\..\..").Path
Set-Location $backend
$py = "C:\laragon\bin\python\python-3.10\python.exe"
$claude = "$env:USERPROFILE\.local\bin\claude.exe"
$utf8 = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = $utf8
[Console]::OutputEncoding = $utf8
$env:PYTHONIOENCODING = "utf-8"

$now = Get-Date
if (-not $Session) {
    if ($now.Hour -lt 12) { $Session = "Asia" } elseif ($now.Hour -lt 18) { $Session = "London" } else { $Session = "NY" }
}
$win = @{ Asia = @("06:00", "11:59"); London = @("14:00", "19:29"); NY = @("21:00", "23:59") }[$Session]

$logdir = "$backend\tg_signal\data\sessions"
New-Item -ItemType Directory -Force $logdir | Out-Null
$log = "$logdir\session_$($now.ToString('yyyyMMdd_HHmm'))_$Session.log"

& $py -m tg_signal.manual_brief --notify *> $null

$prompt = (Get-Content "$PSScriptRoot\manual_session_prompt.md" -Raw -Encoding UTF8).
    Replace("{{SESSION}}", $Session).Replace("{{NOW}}", $now.ToString("ddd dd MMM yyyy HH:mm")).
    Replace("{{START}}", $win[0]).Replace("{{UNTIL}}", $win[1])

$out = $prompt | & $claude -p --allowedTools "Bash(./manual.sh:*)" "Read" 2>&1 | ForEach-Object { "$_" }
[System.IO.File]::WriteAllLines($log, [string[]]$out, $utf8)

$sum = ($out | Select-String "RINGKASAN:" | Select-Object -Last 1)
$sum = if ($sum) { $sum.Line.Trim() } else { "sesi selesai tanpa ringkasan - lihat data\sessions\" + (Split-Path $log -Leaf) }
& $py -c "import sys; from tg_signal.manual_brief import notify; notify(sys.argv[1], sys.argv[2])" "Sesi $Session - Claude" $sum
