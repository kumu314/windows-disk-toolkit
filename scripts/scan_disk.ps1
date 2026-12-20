<#
scan_disk.ps1 - read-only Windows disk space scanner.
Purpose: report drive free space, recycle bin size, and known space hogs.
No deletion. Safe to run as a normal user. Pure ASCII on purpose
(PowerShell 5.1 reads .ps1 as GBK; non-ASCII breaks parsing).

Usage:
  powershell -NoProfile -ExecutionPolicy Bypass -File scan_disk.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File scan_disk.ps1 -Drives C,D -Top 15 -Output D:\report.txt
  powershell -NoProfile -ExecutionPolicy Bypass -File scan_disk.ps1 -TopDirs
#>
param(
    [string[]]$Drives = @('C', 'D'),
    [int]$Top = 15,
    [string]$Output = '',
    [switch]$TopDirs
)

$ErrorActionPreference = 'SilentlyContinue'

function Out-Line([string]$s) {
    if ($Output) { Add-Content -Encoding utf8 -Path $Output -Value $s } else { Write-Host $s }
}

function Get-DirSize([string]$p) {
    if (-not (Test-Path -LiteralPath $p)) { return -1 }
    try {
        $sum = (Get-ChildItem -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue |
            Measure-Object -Property Length -Sum).Sum
        if ($null -eq $sum) { return 0 }
        return [double]$sum
    } catch {
        # A single unreadable/locked subtree must not abort the whole scan.
        return -1
    }
}

function ToGB([double]$b) {
    if ($b -lt 0) { return 'n/a' }
    return ('{0:N2}' -f ($b / 1GB))
}

if ($Output) {
    Set-Content -Encoding utf8 -Path $Output -Value ("=== disk scan {0} ===" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
}

Out-Line '--- Drives ---'
foreach ($d in $Drives) {
    $psd = Get-PSDrive -Name $d -ErrorAction SilentlyContinue
    if ($psd) {
        $free = [double]$psd.Free
        $used = [double]$psd.Used
        $total = $free + $used
        $pct = 'n/a'
        if ($total -gt 0) { $pct = '{0:N1}' -f (100.0 * $used / $total) }
        Out-Line ("{0}: free {1} GB / total {2} GB (used {3}%)" -f $d, (ToGB $free), (ToGB $total), $pct)
    } else {
        Out-Line ("{0}: not found" -f $d)
    }
}

Out-Line '--- Recycle Bins ---'
foreach ($d in $Drives) {
    $rb = ('{0}:\$RECYCLE.BIN' -f $d)
    if (Test-Path -LiteralPath $rb) {
        $s = Get-DirSize $rb
        Out-Line ("{0}: recycle bin {1} GB" -f $d, (ToGB $s))
    } else {
        Out-Line ("{0}: recycle bin 0.00 GB" -f $d)
    }
}

Out-Line '--- Known space hogs ---'
$hogs = @(
    @{ Name = 'Windows Update Download'; Path = (Join-Path $env:SystemRoot 'SoftwareDistribution\Download') },
    @{ Name = 'Windows Temp';            Path = (Join-Path $env:SystemRoot 'Temp') },
    @{ Name = 'User Temp';               Path = $env:TEMP },
    @{ Name = 'User LocalAppData';       Path = $env:LOCALAPPDATA }
)
foreach ($h in $hogs) {
    $s = Get-DirSize $h.Path
    if ($s -ge 0) {
        Out-Line ("{0}: {1} GB  [{2}]" -f $h.Name, (ToGB $s), $h.Path)
    }
}
Out-Line 'WinSxS: not scanned here (hardlinks make raw size misleading). Use DISM /Online /Cleanup-Image /AnalyzeComponentStore, then /StartComponentCleanup.'

$updRoot = $env:LOCALAPPDATA
$updDirs = @()
if ($updRoot -and (Test-Path -LiteralPath $updRoot)) {
    $updDirs = Get-ChildItem -LiteralPath $updRoot -Directory -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match 'updater' }
}
$updTotal = 0.0
$updNames = @()
foreach ($u in $updDirs) {
    $sz = Get-DirSize $u.FullName
    if ($sz -ge 0) { $updTotal += $sz }
    $updNames += $u.Name
}
Out-Line ("AppData *-updater: {0} GB across {1} dirs" -f (ToGB $updTotal), $updDirs.Count)
if ($updNames.Count -gt 0) { Out-Line ('  ' + ($updNames -join ', ')) }

if ($TopDirs) {
    Out-Line '--- Top-level dirs (may be slow) ---'
    foreach ($d in $Drives) {
        $root = ('{0}:\' -f $d)
        if (-not (Test-Path -LiteralPath $root)) { continue }
        $items = Get-ChildItem -LiteralPath $root -Directory -Force -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -notin @('$RECYCLE.BIN', 'System Volume Information') }
        $sized = foreach ($it in $items) {
            [pscustomobject]@{ Path = $it.FullName; Size = (Get-DirSize $it.FullName) }
        }
        $sorted = $sized | Where-Object { $_.Size -ge 0 } | Sort-Object Size -Descending | Select-Object -First $Top
        Out-Line ("[{0}:] top {1}:" -f $d, $Top)
        foreach ($row in $sorted) {
            Out-Line ("  {0} GB  {1}" -f (ToGB $row.Size), $row.Path)
        }
    }
}

Out-Line '--- done ---'
