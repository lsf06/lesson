<#
.SYNOPSIS
  一键切换"本周服务"到 5000 端口（板端固件 SERVER_URL 必须指向本机同一地址；
  2026-12-14 起固件写的是 192.168.31.214:5000，旧文档里的 10.1.41.43 已作废）；
  第16/17/18周没有 Web 服务，改为直接运行对应的工具脚本。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -List
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 4
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 1 -Vps      # 第1周 VPS 转发版
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 13 -NoKill
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 17          # 跑单测+前后对照
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 18          # 现场验收（需真机在线）
  powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 16 -Args '--analyze'
#>
param(
  [int]$Week = 0,
  [switch]$Vps,
  [switch]$List,
  [switch]$NoKill,
  [string]$Args = ''
)

# ── 有 Web 服务的周（起 Flask 到 5000）──────────────────────────────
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
  14 = 'week13_14_15_edge_inference'   # 第13/14/15 周共用同一合并工程
  15 = 'week13_14_15_edge_inference'
}

# ── 没有 Web 服务、只有工具脚本的周（直接跑脚本，不起端口）───────────
# 这三周的大纲要求是"体验测试/迁移/验收"，产物是脚本与报告，不是 Web 页面。
$scripts = @{
  16 = @{ file = 'week16_usability_test\session_tool.py';      hint = '记录一次可用性测试会话；加 -Args "--analyze" 输出指标表' }
  17 = @{ file = 'week17_migration\regression.py';             hint = '跑 8 条单测 + 旧规则/新模块前后对照' }
  18 = @{ file = 'week18_acceptance\acceptance_runner.py';     hint = '现场验收 3 个用例（需板子在线且 5000 端口有服务）' }
}

if ($List -or $Week -eq 0) {
  Write-Host '有 Web 服务的周次（起 Flask 到 5000）：'
  $map.GetEnumerator() | Sort-Object Name | ForEach-Object {
    Write-Host ("  -Week {0,-2} -> {1}" -f $_.Name, $_.Value)
  }
  Write-Host '  加 -Vps 表示第1周的 VPS 转发版 (week1_vps_upload)'
  Write-Host ' '
  Write-Host ' '
  Write-Host '只有工具脚本的周次（不起端口，直接运行脚本）：'
  $scripts.GetEnumerator() | Sort-Object Name | ForEach-Object {
    Write-Host ("  -Week {0,-2} -> {1}" -f $_.Name, $_.Value.file)
    Write-Host ("             {0}" -f $_.Value.hint)
  }
  Write-Host ' '
  Write-Host ' '
  Write-Host '注意：第17周另有一个早期目录 week17_migration_and_fix（心率仿真，无 MAX30102 实物），'
  Write-Host '      不属于本脚本的默认可跑路径；需要时自行 python week17_migration_and_fix\heart_rate_simulator.py'
  exit 0
}

$repo = Split-Path -Parent $PSScriptRoot

# 选 python（优先用本机固定路径，避免 PATH 里是别的解释器）
$py = if (Test-Path 'C:\Users\user\AppData\Local\Python310\python.exe') {
  'C:\Users\user\AppData\Local\Python310\python.exe'
} else { 'python' }

# ── 分支 1：工具脚本周（16/17/18）──────────────────────────────────
if ($scripts.ContainsKey($Week)) {
  $item = $scripts[$Week]
  $sp = Join-Path $repo $item.file
  if (-not (Test-Path $sp)) { Write-Error "脚本不存在：$sp"; exit 1 }
  Write-Host ' '
  Write-Host ("第 {0} 周没有 Web 服务，直接运行脚本：" -f $Week)
  Write-Host ("脚本：{0}" -f $sp)
  Write-Host ("用途：{0}" -f $item.hint)
  Write-Host ' '
  $argv = @($sp)
  if ($Args -ne '') { $argv += ($Args -split '\s+') }
  & $py @argv
  exit $LASTEXITCODE
}

# ── 分支 2：Web 服务周（1-15）─────────────────────────────────────
if (-not $map.ContainsKey($Week)) {
  Write-Error ("没有第 $Week 周的服务端（可用：1-18）。1-15 起 Flask；16-18 跑脚本。用 -List 查看。")
  exit 1
}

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

# 2026-12-15 改：原来这里把 10.1.41.43 写死在提示里。本机 IP 随网络环境变
# （2026-12-14 起 WLAN 是 192.168.31.214），写死的地址会直接误导人。
# 改为运行时取本机非回环 IPv4，取不到就只说 localhost。
$lanIp = $null
try {
  $lanIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
            Where-Object { $_.IPAddress -notlike '127.*' -and
                           $_.IPAddress -notlike '169.254.*' -and
                           $_.InterfaceAlias -notlike '*Loopback*' } |
            Select-Object -First 1 -ExpandProperty IPAddress)
} catch { }

$hostHint = if ($lanIp) { $lanIp } else { '127.0.0.1' }

Write-Host ""
Write-Host ("启动：第 {0} 周  ->  {1}" -f $Week, $dir)
Write-Host ("目录：{0}" -f $srv)
Write-Host ("浏览器：http://{0}:5000/    （本机网卡地址；固件 main.c 的 SERVER_URL 必须指向同一地址）" -f $hostHint)
Write-Host "提示：板子要在线（串口 'Got IP' 看板端 IP）；第4/8/9/13周需要 server/.env 里的模型 Key。"
Write-Host "      固件里的 Wi-Fi 与服务地址见各周 esp32_firmware/main/main.c 顶部宏（当前 Xiaomi_037C / 192.168.31.214）。"
Write-Host ""

Set-Location $srv
& $py app.py