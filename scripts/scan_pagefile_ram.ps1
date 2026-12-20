<#
scan_pagefile_ram.ps1 - read-only RAM / pagefile pressure snapshot for Windows.
Purpose: measure physical RAM, commit charge, pagefile config + actual allocation,
and top working-set processes. Complements scan_disk.ps1: explains why freed
disk space can be eaten back by a growing pagefile under memory pressure.

No deletion. No writes to system state. Safe for a normal user.
Pure ASCII on purpose: PowerShell 5.1 reads .ps1 as GBK, non-ASCII breaks parsing.

Usage:
  powershell -NoProfile -ExecutionPolicy Bypass -File scan_pagefile_ram.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File scan_pagefile_ram.ps1 -Top 20
  powershell -NoProfile -ExecutionPolicy Bypass -File scan_pagefile_ram.ps1 -Output D:\ram.txt
#>
param(
    [int]$Top = 15,
    [string]$Output = ''
)

$ErrorActionPreference = 'SilentlyContinue'

function Out-Line([string]$s) {
    if ($Output) { Add-Content -Encoding utf8 -Path $Output -Value $s } else { Write-Host $s }
}

function KBToGB([double]$kb) { return ('{0:N2}' -f ($kb * 1024 / 1GB)) }
function MBToGB([double]$mb) { return ('{0:N2}' -f ($mb / 1024)) }

if ($Output) {
    Set-Content -Encoding utf8 -Path $Output -Value ("=== RAM/pagefile snapshot {0} ===" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:sszzz'))
}

Out-Line ("READ_AT={0}" -f (Get-Date -Format 'yyyy-MM-ddTHH:mm:sszzz'))

Out-Line '--- Physical RAM and commit (Win32_OperatingSystem) ---'
$os = Get-CimInstance Win32_OperatingSystem
if ($os) {
    $totalRam = KBToGB $os.TotalVisibleMemorySize
    $freeRam  = KBToGB $os.FreePhysicalMemory
    $totalCmt = KBToGB $os.TotalVirtualMemorySize
    $freeCmt  = KBToGB $os.FreeVirtualMemory
    Out-Line ("RAM_TOTAL_GB={0}  RAM_AVAILABLE_GB={1}" -f $totalRam, $freeRam)
    Out-Line ("COMMIT_TOTAL_GB={0}  COMMIT_AVAILABLE_GB={1}" -f $totalCmt, $freeCmt)
    $pctUsed = 'n/a'
    if ($os.TotalVisibleMemorySize -gt 0) {
        $pctUsed = '{0:N1}' -f (100.0 * (1 - $os.FreePhysicalMemory / $os.TotalVisibleMemorySize))
    }
    Out-Line ("RAM_USED_PCT={0}" -f $pctUsed)
} else {
    Out-Line 'OS memory counters not available'
}

Out-Line '--- Pagefile configuration (Win32_PageFileSetting) ---'
$cs = Get-CimInstance Win32_ComputerSystem
if ($cs) { Out-Line ("AUTO_MANAGED_PAGEFILE={0}" -f $cs.AutomaticManagedPagefile) }
$settings = Get-CimInstance Win32_PageFileSetting
if ($settings) {
    foreach ($s in $settings) {
        Out-Line ("SETTING={0} initialMB={1} maxMB={2}" -f $s.Name, $s.InitialSize, $s.MaximumSize)
    }
} else {
    Out-Line 'No pagefile settings returned'
}

Out-Line '--- Pagefile actual usage (Win32_PageFileUsage) ---'
$usage = Get-CimInstance Win32_PageFileUsage
if ($usage) {
    foreach ($u in $usage) {
        Out-Line ("USAGE={0} allocatedGB={1} currentGB={2} peakGB={3}" -f `
            $u.Name, (MBToGB $u.AllocatedBaseSize), (MBToGB $u.CurrentUsage), (MBToGB $u.PeakUsage))
    }
} else {
    Out-Line 'No pagefile usage returned'
}

Out-Line '--- pagefile.sys direct file size (often NOT_READABLE when locked) ---'
foreach ($f in @('C:\pagefile.sys', 'D:\pagefile.sys')) {
    $i = Get-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
    if ($i) {
        Out-Line ("FILE={0} GB={1:N2} mtime={2:yyyy-MM-ddTHH:mm:ss}" -f $i.FullName, ($i.Length / 1GB), $i.LastWriteTime)
    } else {
        Out-Line ("FILE={0} NOT_READABLE" -f $f)
    }
}

Out-Line ('--- Top {0} processes by working set ---' -f $Top)
Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First $Top | ForEach-Object {
    Out-Line ("{0} pid={1} MB={2:N0}" -f $_.ProcessName, $_.Id, ($_.WorkingSet64 / 1MB))
}

Out-Line '--- Interpretation hints (not measurements) ---'
Out-Line 'If RAM_AVAILABLE is low and pagefile allocatedGB >> currentGB, the pagefile has grown and may eat freed disk space.'
Out-Line 'Peak pagefile allocation on D: is the max observed by the OS; allocatedGB is current reserved size on disk.'
