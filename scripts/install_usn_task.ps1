# install_usn_task.ps1 - register USN-FileMonitor scheduled task.
# Run this ONCE from an elevated PowerShell. Pure ASCII by design (PS 5.1 + GBK).
$ErrorActionPreference = 'Stop'

$TaskName = 'USN-FileMonitor'
$DiskctlHome = if ($env:DISKCTL_HOME) { $env:DISKCTL_HOME } else { Join-Path $env:USERPROFILE '.diskctl' }
$UsnDir = Join-Path $DiskctlHome 'usn'
New-Item -ItemType Directory -Force -Path $UsnDir | Out-Null

$Daemon = Join-Path $PSScriptRoot 'usn_daemon.py'
if (-not (Test-Path $Daemon)) { throw "usn_daemon.py not found next to this script: $Daemon" }

$Python = (Get-Command python.exe -ErrorAction Stop).Source
$Launcher = Join-Path $UsnDir 'usn_daemon_start.ps1'
$LauncherBody = @"
`$ErrorActionPreference = 'Continue'
& '$Python' -I '$Daemon' 20 *>&1 | Out-File -FilePath '$UsnDir\daemon-stdout.log' -Append -Encoding utf8
"@
Set-Content -Path $Launcher -Value $LauncherBody -Encoding UTF8

# USN journal sizing: 32MB holds roughly one day of activity on a busy machine.
# 256MB gives ~7 days of headroom and survives a multi-day shutdown without gaps.
Write-Host 'Note: for journal resizing, run: fsutil usn deletejournal /D C: (wait for error 1179), then fsutil usn createjournal C: m=268435456 a=33554432'
Write-Host '      deletejournal is ASYNCHRONOUS - do not call createjournal immediately (error 1178).'

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

$Action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Launcher`""
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger `
    -Principal $Principal -Settings $Settings `
    -Description 'USN journal monitor: log file creates/renames/deletes from logon to shutdown' | Out-Null

$t = Get-ScheduledTask -TaskName $TaskName
Write-Host "Registered: $TaskName  state=$($t.State)  runLevel=$($t.Principal.RunLevel)"
Write-Host "State dir: $UsnDir"
