<#
cleanup_admin.ps1 - Windows disk cleanup. RUN AS ADMINISTRATOR.
Purpose: clear C/D recycle bins, run silent Disk Cleanup, DISM WinSxS cleanup.
Destructive by design: requires typing YES. Pure ASCII on purpose
(PowerShell 5.1 reads .ps1 as GBK; non-ASCII breaks parsing).

Usage:
  Right-click -> "Run with PowerShell (Administrator)", or from an admin shell:
  powershell -NoProfile -ExecutionPolicy Bypass -File cleanup_admin.ps1
#>

$ErrorActionPreference = 'SilentlyContinue'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host 'ERROR: not running as Administrator.'
    Write-Host 'Right-click the file -> "Run with PowerShell (Administrator)", or open an admin PowerShell and run it again.'
    exit 1
}

function FreeGB([string]$d) {
    $drv = Get-PSDrive -Name $d -ErrorAction SilentlyContinue
    if ($drv) { return ('{0:N2}' -f ([double]$drv.Free / 1GB)) } else { return 'n/a' }
}

$cBefore = FreeGB 'C'
$dBefore = FreeGB 'D'
Write-Host ("C free before: {0} GB" -f $cBefore)
Write-Host ("D free before: {0} GB" -f $dBefore)
$ans = Read-Host 'Type YES to clear recycle bins (C,D) + run Disk Cleanup + DISM'
if ($ans -ne 'YES') { Write-Host 'Aborted.'; exit }

Write-Host '--- Clearing recycle bins (C, D) ---'
Clear-RecycleBin -DriveLetter C -Force -ErrorAction SilentlyContinue
Clear-RecycleBin -DriveLetter D -Force -ErrorAction SilentlyContinue
Write-Host 'Recycle bins cleared.'

Write-Host '--- Silent Disk Cleanup ---'
try {
    $key = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\VolumeCaches'
    Get-ChildItem -Path $key -ErrorAction SilentlyContinue | ForEach-Object {
        New-ItemProperty -Path $_.PSPath -Name 'StateFlags0099' -Value 2 -PropertyType DWord -Force -ErrorAction SilentlyContinue | Out-Null
    }
    Start-Process -FilePath 'cleanmgr.exe' -ArgumentList '/sagerun:99' -Wait -WindowStyle Hidden -ErrorAction SilentlyContinue
    Write-Host 'Disk Cleanup done.'
} catch {
    Write-Host 'Disk Cleanup skipped.'
}

Write-Host '--- DISM WinSxS cleanup ---'
try {
    $p = Start-Process -FilePath 'DISM.exe' -ArgumentList '/Online', '/Cleanup-Image', '/StartComponentCleanup' -Wait -PassThru -WindowStyle Hidden -ErrorAction SilentlyContinue
    Write-Host ("DISM exit code: {0}" -f $p.ExitCode)
} catch {
    Write-Host 'DISM skipped.'
}

Write-Host '==================='
Write-Host ("C free after:  {0} GB (was {1})" -f (FreeGB 'C'), $cBefore)
Write-Host ("D free after:  {0} GB (was {1})" -f (FreeGB 'D'), $dBefore)
Write-Host 'Done. Locked temp files may remain; reboot then delete, or close the locking app first.'
