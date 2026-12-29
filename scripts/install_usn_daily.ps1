# install_usn_daily.ps1 - register the two daily USN maintenance tasks.
# Run ONCE from an elevated PowerShell. Pure ASCII (PS 5.1 + GBK).
# Both tasks run at Highest: compact /c and journal maintenance need elevation.
$ErrorActionPreference = 'Stop'

$DiskctlHome = if ($env:DISKCTL_HOME) { $env:DISKCTL_HOME } else { Join-Path $env:USERPROFILE '.diskctl' }
$UsnDir = Join-Path $DiskctlHome 'usn'
$DailyDir = Join-Path $UsnDir 'daily'
$ColdDir = Join-Path $UsnDir 'cold'
foreach ($d in @($UsnDir, $DailyDir, $ColdDir)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }

$Python = (Get-Command python.exe -ErrorAction Stop).Source
$Scripts = $PSScriptRoot
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)

function Register-Daily($name, $hour, $minute, $code, $desc) {
    $runner = Join-Path $UsnDir "$name.ps1"
    Set-Content -Path $runner -Value $code -Encoding UTF8
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
    }
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runner`""
    $trigger = New-ScheduledTaskTrigger -Daily -At "$hour`:$minute"
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger `
        -Principal $Principal -Settings $Settings -Description $desc | Out-Null
    $t = Get-ScheduledTask -TaskName $name
    Write-Host "Registered: $name  at $hour`:$minute  runLevel=$($t.Principal.RunLevel)"
}

# 03:00 - NTFS-compress daily logs, move old files to archive, refresh SQLite index
$rollCode = @"
`$ErrorActionPreference = 'Continue'
`$py = '$Python'
`$log = '$UsnDir\usn-roll-daily.log'
'=== RUN ' + (Get-Date -Format o) + ' ===' | Out-File -FilePath `$log -Append -Encoding utf8
& `$py -I '$Scripts\usn_roll.py' --dir '$DailyDir' --compact --apply --keep-days 7 --json 2>&1 | Out-File -FilePath `$log -Append -Encoding utf8
'EXITCODE=' + `$LASTEXITCODE | Out-File -FilePath `$log -Append -Encoding utf8
'=== INDEX UPDATE ' + (Get-Date -Format o) + ' ===' | Out-File -FilePath `$log -Append -Encoding utf8
& `$py -I '$Scripts\usn_index.py' --update 2>&1 | Out-File -FilePath `$log -Append -Encoding utf8
'INDEX_EXITCODE=' + `$LASTEXITCODE | Out-File -FilePath `$log -Append -Encoding utf8
"@
Register-Daily 'USN-LogRoll' '03' '00' $rollCode 'USN daily log NTFS compression + SQLite index update'

# 03:30 - gzip completed daily logs into cold/ with sha256 verification (lossless)
$coldCode = @"
`$ErrorActionPreference = 'Stop'
`$py = '$Python'
`$log = '$UsnDir\usn-cold-archive.log'
'=== RUN ' + (Get-Date -Format o) + ' ===' | Out-File -FilePath `$log -Append -Encoding utf8
& `$py -I '$Scripts\usn_cold_archive.py' --dir '$DailyDir' --archive '$ColdDir' --keep-days 1 --apply 2>&1 | Out-File -FilePath `$log -Append -Encoding utf8
'EXITCODE=' + `$LASTEXITCODE | Out-File -FilePath `$log -Append -Encoding utf8
"@
Register-Daily 'USN-ColdArchive' '03' '30' $coldCode 'USN lossless gzip cold archival with sha256 verification'

Write-Host "State dir: $UsnDir"
