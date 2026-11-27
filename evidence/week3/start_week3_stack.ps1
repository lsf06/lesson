# start_week3_stack.ps1 -- start Week3 Flask + hardened serial capture as
# detached processes whose logs do NOT depend on the parent terminal.
#
# Why: the earlier run used `python app.py 2>&1 | Tee-Object flask_week3.log`,
# so when the shell went away the Flask process was orphaned and its stdout
# (werkzeug access log) stopped being recorded. app.py's own FileHandler
# (week3_key_feedback\server\flask.log) kept working, but the access log did not.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File evidence\week3\start_week3_stack.ps1
#   powershell -ExecutionPolicy Bypass -File evidence\week3\start_week3_stack.ps1 -ComPort COM4

param(
    [string]$ComPort = 'COM4'
)

$ErrorActionPreference = 'Stop'

$root    = 'd:\lesson\xiaolin\lesson-main (1)\lesson-main'
$pyFlask = 'C:\Users\user\AppData\Local\Python310\python.exe'
$pySerial= 'D:\lesson\Download\esp-idf\Espressif\python_env\idf5.4_py3.10_env\Scripts\python.exe'

$serverDir = Join-Path $root 'week3_key_feedback\server'
$capture   = Join-Path $root 'evidence\week3\serial_capture2.py'
$serialLog = Join-Path $root 'evidence\week3\serial_key_cancel3.log'
$outLog    = Join-Path $root 'evidence\week3\flask_stdout.log'
$errLog    = Join-Path $root 'evidence\week3\flask_stderr.log'

Write-Host "root      = $root"
Write-Host "serverDir = $serverDir"
Write-Host "serial    = $ComPort -> $serialLog"

# 1. Flask (detached; stdout/stderr redirected to files, not to a pipeline)
$flask = Start-Process -FilePath $pyFlask `
    -ArgumentList 'app.py' `
    -WorkingDirectory $serverDir `
    -RedirectStandardOutput $outLog `
    -RedirectStandardError  $errLog `
    -WindowStyle Hidden `
    -PassThru
Write-Host "flask pid = $($flask.Id)"

# 2. Serial capture (single instance, bulk reads, gap markers)
$cap = Start-Process -FilePath $pySerial `
    -ArgumentList @("`"$capture`"", $ComPort, "`"$serialLog`"") `
    -WorkingDirectory $root `
    -WindowStyle Hidden `
    -PassThru
Write-Host "capture pid = $($cap.Id)"

Start-Sleep -Seconds 4

# 3. Health check
try {
    $latest = Invoke-RestMethod -Uri 'http://127.0.0.1:5000/api/latest' -TimeoutSec 5
    Write-Host ("/api/latest -> " + ($latest | ConvertTo-Json -Compress))
} catch {
    Write-Host ("/api/latest FAILED: " + $_.Exception.Message)
}

$log = @()
$log += '=== start_week3_stack ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ==='
$log += 'flask pid   = ' + $flask.Id
$log += 'capture pid = ' + $cap.Id
$log += 'serial log  = ' + $serialLog
$log += 'flask stdout= ' + $outLog
$log += 'flask stderr= ' + $errLog
$log += '--- serial tail ---'
$log += (Get-Content $serialLog -Tail 5 -ErrorAction SilentlyContinue)
$log += '--- flask stdout tail ---'
$log += (Get-Content $outLog -Tail 5 -ErrorAction SilentlyContinue)
[IO.File]::WriteAllText((Join-Path $root 'evidence\week3\stack_status.txt'), ($log -join "`r`n"), [Text.Encoding]::UTF8)
Write-Host 'status written to evidence\week3\stack_status.txt'