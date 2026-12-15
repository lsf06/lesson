# watchdog_server.ps1 -- keep the EgoLink server on port 5000 alive.
#
# WHY THIS EXISTS:
#   The server has died 4 times on 2026-12-14 with no traceback and no
#   Application-error event in the Windows event log -- i.e. it was terminated
#   from outside (parent shell/job cleanup), not a crash. Every time it dies the
#   board silently goes "offline" and "collect once" reports a timeout, which
#   looks like a firmware problem but is not.
#
#   This script is meant to be run by Task Scheduler once a minute. Task
#   Scheduler owns the process tree, so a dying terminal/job cannot take the
#   server with it, and if anything still kills it the next tick restarts it.
#
# ASCII only on purpose: Windows PowerShell 5.1 reads .ps1 as ANSI without a BOM.

$ErrorActionPreference = 'SilentlyContinue'

# 2026-12-15 改：原来这两行写死本机绝对路径
#     $PYW = 'C:\Users\user\AppData\Local\Python310\pythonw.exe'
#     $SRV = 'D:\lesson\xiaolin\lesson-main (1)\lesson-main\week13_14_15_edge_inference\server'
# 别人 clone 下来跑不了；本机换个目录也要改脚本。改为：
#   · SRV 按本脚本所在位置推导（tools/ 的上一级 + week13_14_15_edge_inference/server）；
#   · PYW 先按 PATH 找 pythonw，找不到再退回本机那个绝对路径，最后才报错。
# 保留原绝对路径是因为这台机器上 python 不在 PATH 里，直接删掉会让脚本在本机失效。
$SRV = Join-Path (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)) 'week13_14_15_edge_inference\server'

$PYW = $null
$cand = Get-Command pythonw.exe -ErrorAction SilentlyContinue
if ($cand) { $PYW = $cand.Source }
if (-not $PYW) {
    $fallback = 'C:\Users\user\AppData\Local\Python310\pythonw.exe'
    if (Test-Path $fallback) { $PYW = $fallback }
}
if (-not $PYW) { $PYW = 'pythonw.exe' }   # 交给下面的 Test-Path 报错，不静默失败

$APP = Join-Path $SRV 'app.py'
$LOG = Join-Path $SRV '_watchdog.log'
$PORT = 5000

function Write-WLog([string]$m) {
    $line = '[' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '] ' + $m
    try { Add-Content -Path $LOG -Value $line -Encoding UTF8 } catch { }
}

function Test-Up {
    $c = Get-NetTCPConnection -LocalPort $PORT -State Listen -ErrorAction SilentlyContinue
    return [bool]$c
}

# --- already healthy? ------------------------------------------------------
if (Test-Up) { exit 0 }

# --- throttle: do not hammer if a launch attempt just failed ---------------
$marker = Join-Path $env:TEMP 'egolink_watchdog_last_try.txt'
$now = Get-Date
if (Test-Path $marker) {
    $last = Get-Item $marker | Select-Object -ExpandProperty LastWriteTime
    if (($now - $last).TotalSeconds -lt 45) {
        Write-WLog ('port down but last attempt was ' + [int]($now - $last).TotalSeconds + 's ago -> waiting')
        exit 0
    }
}
Set-Content -Path $marker -Value $now.ToString('o') -Encoding ASCII

if (-not (Test-Path $PYW)) { Write-WLog "FAIL: pythonw.exe missing: $PYW"; exit 1 }
if (-not (Test-Path $APP)) { Write-WLog "FAIL: app.py missing: $APP"; exit 1 }

Write-WLog 'port 5000 not listening -> launching app.py'
$env:PORT = "$PORT"
Start-Process -FilePath $PYW -ArgumentList ('"' + $APP + '"') -WorkingDirectory $SRV -WindowStyle Hidden

# --- verify ---------------------------------------------------------------
$deadline = (Get-Date).AddSeconds(20)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 700
    if (Test-Up) {
        $owner = (Get-NetTCPConnection -LocalPort $PORT -State Listen |
                  Select-Object -First 1).OwningProcess
        Write-WLog "OK: listening on $PORT (PID $owner)"
        exit 0
    }
}
Write-WLog 'FAIL: still not listening after 20s -- check server\flask.log'
exit 1
