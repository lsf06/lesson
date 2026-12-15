# 第1周：切到 VPS 直传的构建 + 烧录 + 取证脚本（Windows PowerShell）
#
# 背景：本机原先没有可用的 ESP-IDF（C:\Users\user\esp\esp-idf 只有一个空 .git，
#       idf.py / esptool 全缺），所以 build/flash 这一步必须等 IDF 环境就绪后，
#       用管理员或已 export 的终端跑本脚本。
#
# 用法（在已 export IDF 的 PowerShell 里）：
#   cd "D:\lesson\xiaolin\lesson-main (1)\lesson-main"
#   .\week1_periodic_upload\build_flash_vps.ps1
#
# 参数：
#   -Port COM4          串口号
#   -SkipBuild          只烧不编（用现有 build 产物）
#   -CaptureSeconds 90  烧完抓串口的时长
#
# 注意：刷 week1 固件会覆盖板子上 week13/14/15 + week3 的全部功能。
#       回刷备份在 evidence/week1_vps_backup/week13_flashable/

param(
    [string]$Port = "COM4",
    [switch]$SkipBuild,
    [int]$CaptureSeconds = 90,
    [string]$IdfPath = ""
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $Repo) { $Repo = "D:\lesson\xiaolin\lesson-main (1)\lesson-main" }
$Fw = Join-Path $Repo "week1_periodic_upload\esp32_firmware"
$Out = Join-Path $Repo "evidence\week1_vps"
New-Item -ItemType Directory -Force -Path $Out | Out-Null

Write-Host "=== 第1周 VPS 直传：构建烧录取证 ===" -ForegroundColor Cyan
Write-Host "仓库: $Repo"
Write-Host "固件: $Fw"
Write-Host "串口: $Port"

# ── 1. 确认 IDF 可用 ──
if ($IdfPath -and (Test-Path (Join-Path $IdfPath "export.ps1"))) {
    Write-Host "加载 IDF: $IdfPath" -ForegroundColor Yellow
    & (Join-Path $IdfPath "export.ps1")
}
$idfPy = Get-Command idf.py -ErrorAction SilentlyContinue
if (-not $idfPy) {
    Write-Host "[FAIL] 找不到 idf.py。请先安装 ESP-IDF 并 export，或用 -IdfPath 指定。" -ForegroundColor Red
    Write-Host "       官方安装：https://dl.espressif.com/dl/esp-idf/" -ForegroundColor Gray
    exit 3
}
Write-Host "idf.py: $($idfPy.Source)" -ForegroundColor Green

# ── 2. 记录改了什么（证据：宏已切到 VPS）──
$mainc = Join-Path $Fw "main\main.c"
Write-Host "`n--- 源码确认 ---" -ForegroundColor Cyan
Select-String -Path $mainc -Pattern "define UPLOAD_TARGET\s+UPLOAD_TARGET" | ForEach-Object {
    Write-Host ("  {0}: {1}" -f $_.LineNumber, $_.Line.Trim())
}
$isVps = (Select-String -Path $mainc -Pattern "define UPLOAD_TARGET\s+UPLOAD_TARGET_VPS$")
if (-not $isVps) {
    Write-Host "[FAIL] main.c 的 UPLOAD_TARGET 不是 UPLOAD_TARGET_VPS，拒绝继续。" -ForegroundColor Red
    exit 4
}

# ── 3. 构建 ──
Push-Location $Fw
try {
    if (-not $SkipBuild) {
        Write-Host "`n--- idf.py build ---" -ForegroundColor Cyan
        idf.py build 2>&1 | Tee-Object -FilePath (Join-Path $Out "build_$(Get-Date -f yyyyMMdd_HHmmss).log")
        if ($LASTEXITCODE -ne 0) { throw "build 失败 (exit $LASTEXITCODE)" }
    } else {
        Write-Host "跳过构建（-SkipBuild）" -ForegroundColor Yellow
    }

    # ── 4. 烧录 ──
    Write-Host "`n--- idf.py flash ($Port) ---" -ForegroundColor Cyan
    idf.py -p $Port flash 2>&1 | Tee-Object -FilePath (Join-Path $Out "flash_$(Get-Date -f yyyyMMdd_HHmmss).log")
    if ($LASTEXITCODE -ne 0) { throw "flash 失败 (exit $LASTEXITCODE)" }
} finally {
    Pop-Location
}

# ── 5. 抓串口（证明没有本机 Flask 中转、平台在收）──
Write-Host "`n--- 抓串口 $CaptureSeconds 秒 ---" -ForegroundColor Cyan
$stamp = Get-Date -f yyyyMMdd_HHmmss
$serialTxt = Join-Path $Out "serial_vps_$stamp.txt"

$py = "C:\Users\user\AppData\Local\Python310\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$capScript = Join-Path $Repo "week1_periodic_upload\capture_serial.py"
if (Test-Path $capScript) {
    & $py $capScript --port $Port --seconds $CaptureSeconds --out $serialTxt
} else {
    Write-Host "  (capture_serial.py 不存在，改用直接读串口)" -ForegroundColor Yellow
    $portObj = New-Object System.IO.Ports.SerialPort $Port,115200,None,8,one
    $portObj.Open()
    $sb = New-Object System.Text.StringBuilder
    $deadline = (Get-Date).AddSeconds($CaptureSeconds)
    while ((Get-Date) -lt $deadline) {
        $line = $portObj.ReadLine()
        if ($line) { [void]$sb.AppendLine($line); Write-Host "  $line" }
    }
    $portObj.Close()
    $sb.ToString() | Out-File -FilePath $serialTxt -Encoding utf8
}

# ── 6. 平台侧确认 rows 增长 ──
Write-Host "`n--- 平台 /api/count ---" -ForegroundColor Cyan
# 2026-12-15 改：原来这里明文写着平台口令（linsufan:<口令>），而本仓库是公开的。
# 改为从环境变量读，缺了就直接报错停下，不猜、不用默认值。
#   $env:VPS_USER='linsufan'; $env:VPS_PASS='<口令>'; .\build_flash_vps.ps1
# 注：仓库历史里另有 26 个已跟踪脚本明文带着同一口令（git grep 'bGbGE' 可查）。
# 改代码不等于销密；若仓库对外公开，建议课程结束后更换平台口令。
if (-not $env:VPS_PASS) {
    Write-Host "[中止] 未设置环境变量 VPS_PASS（平台 Basic 认证口令）。" -ForegroundColor Red
    Write-Host "       用法：`$env:VPS_USER='linsufan'; `$env:VPS_PASS='<口令>'; .\build_flash_vps.ps1" -ForegroundColor Yellow
    exit 2
}
$vpsUser = 'linsufan'
if ($env:VPS_USER) { $vpsUser = $env:VPS_USER }
$auth = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("${vpsUser}:$($env:VPS_PASS)"))
$h = @{ Authorization = "Basic $auth" }
$count = Invoke-RestMethod -Uri "http://123.58.43.162/groups/linsufan/api/count" -Headers $h -TimeoutSec 15
Write-Host "  total = $($count.total)"
$count | ConvertTo-Json | Out-File -FilePath (Join-Path $Out "platform_count_$stamp.json") -Encoding utf8

$hist = Invoke-RestMethod -Uri "http://123.58.43.162/groups/linsufan/api/history?count=10" -Headers $h -TimeoutSec 15
$hist.records | Where-Object { $_.device_id -eq "group01_esp32s3eye" } |
    Select-Object -First 5 | ForEach-Object {
        Write-Host ("  id={0} dev={1} ax={2} az={3} recv={4}" -f $_.id, $_.device_id, $_.ax, $_.az, $_.server_time)
    }
$hist | ConvertTo-Json -Depth 5 | Out-File -FilePath (Join-Path $Out "platform_history_$stamp.json") -Encoding utf8

Write-Host "`n=== 完成 ===" -ForegroundColor Green
Write-Host "证据目录: $Out"
Write-Host "串口日志: $serialTxt"
Write-Host ""
Write-Host "判断成功标准（按真实依据，不按 UPLOAD [n]）：" -ForegroundColor Yellow
Write-Host "  ⚠ 注意：main.c:333 的 printf(\"UPLOAD [n]: ...\") 没有 #if 包裹，"
Write-Host "     切到 VPS 后**照样会打印**。它只是'准备上报'的本地日志，不代表本机中转。"
Write-Host "     所以不能用'是否出现 UPLOAD [n]'判断成败。"
Write-Host ""
Write-Host "  正确判据（三条）："
Write-Host "  1) 串口日志里搜不到 '10.1.41.43'（本机 Flask 地址）"
Write-Host "  2) 串口出现 HTTP 200 或 STATS 里 fail=0 持续增长"
Write-Host "  3) 平台 /api/count 的 total 持续增长，最新 device_id=group01_esp32s3eye"
Write-Host ""
Write-Host "  辅助证据：本机 Flask 日志（week13_14_15_edge_inference/server）不再新增"
Write-Host "            UPLOAD 记录 —— 这才能证明中转确实断了。"