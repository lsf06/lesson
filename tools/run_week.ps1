<#
.SYNOPSIS
  一键切换"本周服务"到 5000 端口（板端固件写死 10.1.41.43:5000）。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -List
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 4
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 1 -Vps    # 第1周 VPS 转发版
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 13 -NoKill
#>
param(
  [int]$Week = 0,
  [switch]$Vps,
  [switch]$List,
  [switch]$NoKill
)

$map = @{
  1  = 'week1_periodic_upload'
  2  = 'week2_request_collection'
  3  = 'week3_key_feedback'
  4  = 'week4_nlp_agent'
  5  = 'week5_voice_agent'
  6  = 'week6_voice_interaction'
  7  = 'week7_image_capture'
  8  = 'week8_vision_feedback'
  9  = 'week9_proactive_inquiry'
  10 = 'week10_multi_source_state'
  11 = 'week11_context_engine'
  12 = 'week12_feedback_preferences'
  13 = 'week13_14_15_edge_inference'
}

if ($List -or $Week -eq 0) {
  Write-Host '可用周次：'
  $map.GetEnumerator() | Sort-Object Name | ForEach-Object {
    Write-Host ("  -Week {0,-2} -> {1}" -f $_.Name, $_.Value)
  }
  Write-Host '  加 -Vps 表示第1周的 VPS 转发版 (week1_vps_upload)'
  exit 0
}

if (-not $map.ContainsKey($Week)) {
  Write-Error ("没有第 $Week 周的服务端（可用：1-13）。第16/17/18周只有文档。")
  exit 1
}

$repo = Split-Path -Parent $PSScriptRoot
$dir  = if ($Vps) { 'week1_vps_upload' } else { $map[$Week] }
$srv  = Join-Path $repo (Join-Path $dir 'server')

if (-not (Test-Path $srv)) { Write-Error "目录不存在：$srv"; exit 1 }

# 1) 停掉占用 5000 的旧进程（板端只认 5000，同时只能跑一个）
if (-not $NoKill) {
  $conns = Get-NetTCPConnection -State Listen -LocalPort 5000 -ErrorAction SilentlyContinue
  foreach ($c in $conns) {
    try {
      Write-Host ("停止占用 5000 的进程 PID={0}" -f $c.OwningProcess)
      Stop-Process -Id $c.OwningProcess -Force -ErrorAction Stop
    } catch { Write-Warning ("停止 PID {0} 失败：{1}" -f $c.OwningProcess, $_.Exception.Message) }
  }
  Start-Sleep -Milliseconds 500
}

# 2) 选 python（优先用本机固定路径，避免 PATH 里是别的解释器）
$py = if (Test-Path 'C:\Users\user\AppData\Local\Python310\python.exe') {
  'C:\Users\user\AppData\Local\Python310\python.exe'
} else { 'python' }

Write-Host ""
Write-Host ("启动：第 {0} 周  ->  {1}" -f $Week, $dir)
Write-Host ("目录：{0}" -f $srv)
Write-Host "浏览器：http://10.1.41.43:5000/    （板端固件写死这个地址）"
Write-Host "提示：板子要在线（ping 10.1.41.175）；第4/8/9/13周需要 server/.env 里的模型 Key。"
Write-Host ""

Set-Location $srv
& $py app.py
