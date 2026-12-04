<#
Puts the "ChartLab" shortcut on the desktop: it runs scripts\ChartLab.ps1 (the launcher) with no console of its own.
Run once:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1
ASCII-only (Windows PowerShell 5.1).
#>
param([string]$Name = "ChartLab")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$desk = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desk "$Name.lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$(Join-Path $root 'scripts\ChartLab.ps1')`""
$s.WorkingDirectory = $root
$s.WindowStyle = 7                                   # minimized: no console flash
$ico = Join-Path $root "assets\chartlab.ico"
if (Test-Path -LiteralPath $ico) { $s.IconLocation = "$ico,0" }
$s.Description = "ChartLab live: checks the FTMO terminal, starts ChartLab, opens the chart page in Edge"
$s.Save()
Write-Host "Shortcut: $lnk -> $($s.TargetPath) $($s.Arguments)"
