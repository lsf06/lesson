# start_server.ps1 -- Launch EgoLink DevBench server silently in background.
#
# WHY pythonw.exe (not python.exe):
#   python.exe is a console app -- it pops a black window. Closing that window
#   kills the server, and then the board "cannot connect" again. pythonw.exe is
#   the windowless build; the process survives with no visible window.
#
# WHY this file is ASCII-only:
#   Windows PowerShell 5.1 reads .ps1 as ANSI unless it has a BOM. Non-ASCII
#   comments get mojibake'd and can break parsing. A .bat with Chinese comments
#   failed exactly this way (GBK/UTF-8 mismatch). Keep this file pure ASCII.
#
# USAGE:
#   powershell -ExecutionPolicy Bypass -File tools\start_server.ps1
#   ... -Force      # kill existing listener on port 5000 first, then start
#
# LOG:
#   server\flask.log       -- the app's own log (written by logging module)
#   server\_autostart.log  -- this launcher's own log (start attempts, errors)

param(
    [switch]$Force,
    [int]$Port = 5000
)

$ErrorActionPreference = 'Stop'

$PYW = 'C:\Users\user\AppData\Local\Python310\pythonw.exe'
$REPO = Split-Path -Parent $PSScriptRoot
$SRV = Join-Path $REPO 'week13_14_15_edge_inference\server'
$APP = Join-Path $SRV 'app.py'
$LOG = Join-Path $SRV '_autostart.log'

function Write-LaunchLog([string]$msg) {
    $line = '[' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '] ' + $msg
    try { Add-Content -Path $LOG -Value $line -Encoding UTF8 } catch { }
}

function Test-PortListening([int]$p) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    return [bool]$c
}

# --- Preconditions ---------------------------------------------------------
if (-not (Test-Path $PYW)) {
    Write-LaunchLog "FAIL: pythonw.exe not found at $PYW"
    Write-Error "pythonw.exe not found: $PYW"
    exit 1
}
if (-not (Test-Path $APP)) {
    Write-LaunchLog "FAIL: app.py not found at $APP"
    Write-Error "app.py not found: $APP"
    exit 1
}

# --- Already running? ------------------------------------------------------
if (Test-PortListening $Port) {
    $owner = (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
              Select-Object -First 1).OwningProcess
    if ($Force) {
        Write-LaunchLog "Port $Port busy (PID $owner), -Force given -> stopping it"
        try { Stop-Process -Id $owner -Force -ErrorAction Stop } catch {
            Write-LaunchLog "WARN: failed to stop PID $owner : $_"
        }
        Start-Sleep -Seconds 2
    } else {
        Write-LaunchLog "SKIP: port $Port already listening (PID $owner)"
        Write-Host "Already running on port $Port (PID $owner). Use -Force to restart."
        exit 0
    }
}

# --- Launch ----------------------------------------------------------------
# WorkingDirectory matters: app.py resolves sensor_data.db / flask.log relative
# to __file__, but some relative static paths assume cwd == server dir.
Write-LaunchLog "Launching app.py on port $Port"
try {
    $env:PORT = "$Port"
    Start-Process -FilePath $PYW `
                  -ArgumentList "`"$APP`"" `
                  -WorkingDirectory $SRV `
                  -WindowStyle Hidden
} catch {
    Write-LaunchLog "FAIL: Start-Process threw: $_"
    Write-Error "Failed to launch: $_"
    exit 1
}

# --- Verify it actually came up -------------------------------------------
# Give Flask a moment; poll up to ~20s. A silent failure here is the worst
# case -- the user would think it started but nothing listens.
$deadline = (Get-Date).AddSeconds(20)
$up = $false
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 800
    if (Test-PortListening $Port) { $up = $true; break }
}

if ($up) {
    $owner = (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
              Select-Object -First 1).OwningProcess
    Write-LaunchLog "OK: listening on $Port (PID $owner)"
    Write-Host "Server is up: http://127.0.0.1:$Port  (PID $owner)"
    exit 0
} else {
    Write-LaunchLog "FAIL: port $Port not listening after 20s -- check server\flask.log"
    Write-Error "Server did not come up within 20s. Check: $SRV\flask.log"
    exit 1
}