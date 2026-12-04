<#
ChartLab launcher (owner, 2026-12-04). The desktop shortcut "ChartLab" runs it (scripts\make_shortcut.ps1 makes it).

 1. ChartLab already running on the port -> only opens a new Edge tab on it.
 2. The FTMO terminal is not open -> a warning on top of every window:
      Yes    = open the FTMO terminal now (it joins your desktop session; closing ChartLab never closes it)
      No     = start ChartLab anyway (live charts and alerts start by themselves when you open the terminal)
      Cancel = do nothing
 3. Starts "python run.py serve --live" in a minimized window titled "ChartLab live" (close it to stop ChartLab).
 4. Waits until the page answers, then opens it in a new Edge tab; a popup says why if ChartLab does not start.

While ChartLab runs, a terminal that closes brings ChartLab's own popup (terminal.py: Yes opens it again) and a banner
on the page; ChartLab keeps running and carries on by itself when the terminal is back. Nothing of this script stays.

Switches (tests): -Answer Yes|No|Cancel answers the dialog without showing it, -NoBrowser prints the URL instead of
opening Edge, -Port, -Workspace (a scratch folder keeps the owner's alerts and channels out of a test), -Terminal.
Kept ASCII-only: Windows PowerShell 5.1 reads a file without a BOM as the ANSI code page.
#>
param(
    [int]$Port = 8765,
    [string]$Workspace = "",
    [string]$Terminal = "C:\Program Files\FTMO Global Markets MT5 Terminal\terminal64.exe",
    [string]$Answer = "",
    [switch]$NoBrowser,
    [int]$WaitSeconds = 120
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$url = "http://127.0.0.1:$Port/"
$logDir = if ($Workspace) { $Workspace } else { Join-Path $root "workspace" }
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "launcher.log"
Add-Type -AssemblyName System.Windows.Forms

function Write-Log([string]$msg) {
    $line = (Get-Date -Format "yyyy-MM-dd HH:mm:ss") + "  " + $msg
    Add-Content -Path $log -Value $line
    Write-Host $line
}

function Show-Box([string]$text, [string]$buttons, [string]$icon) {
    if ($Answer) { Write-Log "[dialog] $($text -replace "`n", ' ') -> $Answer"; return $Answer }
    $owner = New-Object System.Windows.Forms.Form
    $owner.TopMost = $true
    try { return [string][System.Windows.Forms.MessageBox]::Show($owner, $text, "ChartLab", $buttons, $icon) }
    finally { $owner.Dispose() }
}

function Test-ChartLab {
    try { $j = Invoke-RestMethod -Uri ($url + "api/info") -TimeoutSec 2; return [bool]$j.version } catch { return $false }
}

function Test-Terminal {
    $want = [IO.Path]::GetFullPath($Terminal)
    foreach ($p in @(Get-Process terminal64 -ErrorAction SilentlyContinue)) {
        try { if ($p.Path -and ([IO.Path]::GetFullPath($p.Path) -ieq $want)) { return $true } } catch { }
    }
    return $false
}

function Open-Page {
    if ($NoBrowser) { Write-Log "[browser] $url"; return }
    Write-Log "opening $url in Edge"
    try { Start-Process "msedge.exe" $url } catch { Start-Process $url }
}

Write-Log "launcher: port $Port, workspace $(if ($Workspace) { $Workspace } else { 'chartlab\workspace' })"

# 1. already running: only the tab
if (Test-ChartLab) { Write-Log "ChartLab already answers on $url"; Open-Page; exit 0 }

# 2. the FTMO terminal
if (-not (Test-Terminal)) {
    $a = Show-Box ("The FTMO terminal is not open.`n`nChartLab's live charts and alerts read it.`n`n" +
                   "Yes  =  open the FTMO terminal now`n" +
                   "No  =  start ChartLab anyway (live starts by itself when you open the terminal)`n" +
                   "Cancel  =  do nothing") "YesNoCancel" "Warning"
    if ($a -eq "Cancel") { Write-Log "cancelled"; exit 1 }
    if ($a -eq "Yes") {
        if (-not (Test-Path -LiteralPath $Terminal)) {
            Show-Box "The FTMO terminal was not found:`n$Terminal" "OK" "Error" | Out-Null
            exit 2
        }
        Write-Log "starting the FTMO terminal"
        Start-Process -FilePath $Terminal -WorkingDirectory (Split-Path -Parent $Terminal)
    }
} else { Write-Log "the FTMO terminal is open" }

# 3. ChartLab in a minimized window ("|| pause" keeps it open with the reason when it stops on an error)
$py = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $py) { Show-Box "Python was not found (python on PATH)." "OK" "Error" | Out-Null; exit 3 }
$serve = "-u run.py serve --live --port $Port"
if ($Workspace) { $serve += " --workspace `"$Workspace`"" }
$cmd = "/c title ChartLab live - close this window to stop ChartLab & `"$($py.Source)`" $serve || pause"
Write-Log "starting: cmd.exe $cmd"
$proc = Start-Process -FilePath "cmd.exe" -ArgumentList $cmd -WorkingDirectory $root -WindowStyle Minimized -PassThru

# 4. wait for the page, then the tab
$t0 = Get-Date
while (((Get-Date) - $t0).TotalSeconds -lt $WaitSeconds) {
    if (Test-ChartLab) {
        Write-Log ("ChartLab answers after {0:N1} s" -f ((Get-Date) - $t0).TotalSeconds)
        Open-Page
        exit 0
    }
    if ($proc.HasExited) { break }
    if (((Get-Date) - $t0).TotalSeconds -gt 5) {
        $kids = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($proc.Id) AND Name='python.exe'" -ErrorAction SilentlyContinue)
        if ($kids.Count -eq 0) { break }                     # python stopped; the window waits with the reason
    }
    Start-Sleep -Milliseconds 500
}
Write-Log "ChartLab did not start"
Show-Box ("ChartLab did not start.`n`nThe 'ChartLab live' window on the taskbar shows why " +
          "(for example another ChartLab or priceData live writer already running).`n`nLog: $log") "OK" "Error" | Out-Null
exit 4
