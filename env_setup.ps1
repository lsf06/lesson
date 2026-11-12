# env_setup.ps1 — ESP-IDF 环境变量（本机绝对路径，2026-10-29 批1）
#
# 背景：本机 `idf.py` 不在 PATH，必须先设置 IDF_PATH / IDF_PYTHON_ENV_PATH / IDF_TOOLS_PATH，
#       再用 IDF 自带 python 调用 tools\idf.py。
#
# 用法（在仓库根目录）：
#   本机 PowerShell 默认禁止运行 .ps1（报 UnauthorizedAccess）。两种方式：
#   A) 仅本会话放开（推荐，dot-source 后变量留在当前会话）：
#        Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
#        . .\env_setup.ps1
#        . .\env_setup.ps1 -Check     # 顺便打印 idf.py 版本
#   B) 子进程一次性运行（变量只在子进程有效，适合直接跑命令）：
#        powershell -NoProfile -ExecutionPolicy Bypass -File .\env_setup.ps1 -Check
#
# 烧录/抓日志（week7 等）等价命令（本机 ESP32-S3 原生 USB = COM4，不是 COM5）：
#   Invoke-IdfPy -p COM4 flash
#   Invoke-IdfPy -p COM4 monitor
#   或
#   & (Get-IdfPython) "$env:IDF_PATH\tools\idf.py" -p COM4 flash
#
# 注意：idf.py 依赖 cmake / ninja / xtensa-esp32s3-elf-gcc 在 PATH 上，
#       且必须定义 ESP_ROM_ELF_DIR（写错成 IDF_ROM_ELF_DIR 会报
#       "ESP_ROM_ELF_DIR environment variable is not defined"），本脚本已自动补齐。
param([switch]$Check)

$env:IDF_PATH            = 'D:\lesson\Download\esp-idf\Espressif\frameworks\esp-idf-v5.4.4'
$env:IDF_PYTHON_ENV_PATH = 'D:\lesson\Download\esp-idf\Espressif\python_env\idf5.4_py3.10_env'
$env:IDF_TOOLS_PATH      = 'D:\lesson\Download\esp-idf\Espressif'

foreach ($p in @($env:IDF_PATH, $env:IDF_PYTHON_ENV_PATH, $env:IDF_TOOLS_PATH)) {
    if (-not (Test-Path -LiteralPath $p)) { Write-Warning "路径不存在，请核对：$p" }
}

# ---- 工具链 PATH / ESP_ROM_ELF_DIR ----
# 缺这段 idf.py 会报："cmake" must be available on the PATH to use idf.py
$ToolRoot = $env:IDF_TOOLS_PATH
function Get-ToolDir([string]$name) {
    $d = Get-ChildItem (Join-Path $ToolRoot "tools\$name") -Directory -ErrorAction SilentlyContinue |
         Sort-Object Name -Descending | Select-Object -First 1
    if ($d) { return $d.FullName }
    Write-Warning "工具目录缺失：tools\$name"
    return $null
}

# 变量名必须是 ESP_ROM_ELF_DIR（IDF 不认 IDF_ROM_ELF_DIR）
$env:ESP_ROM_ELF_DIR = Get-ToolDir 'esp-rom-elfs'

$toolPaths = @()
$d = Get-ToolDir 'cmake';           if ($d) { $toolPaths += (Join-Path $d 'bin') }
$d = Get-ToolDir 'ninja';           if ($d) { $toolPaths += $d }
$d = Get-ToolDir 'xtensa-esp-elf';  if ($d) { $toolPaths += (Join-Path $d 'xtensa-esp-elf\bin') }
$d = Get-ToolDir 'riscv32-esp-elf'; if ($d) { $toolPaths += (Join-Path $d 'riscv32-esp-elf\bin') }
$d = Get-ToolDir 'ccache';          if ($d) { $toolPaths += (Get-ChildItem $d -Directory -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName } ) }
$env:PATH = (($toolPaths | Where-Object { Test-Path -LiteralPath $_ }) -join ';') + ';' + $env:PATH

function Get-IdfPython {
    Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts\python.exe'
}

function Invoke-IdfPy {
    & (Get-IdfPython) (Join-Path $env:IDF_PATH 'tools\idf.py') @args
}

Write-Host "IDF_PATH            = $env:IDF_PATH"
Write-Host "IDF_PYTHON_ENV_PATH = $env:IDF_PYTHON_ENV_PATH"
Write-Host "IDF_TOOLS_PATH      = $env:IDF_TOOLS_PATH"
Write-Host "ESP_ROM_ELF_DIR     = $env:ESP_ROM_ELF_DIR"
Write-Host ("cmake               = " + $(if (Get-Command cmake -ErrorAction SilentlyContinue) { (Get-Command cmake).Source } else { 'MISSING' }))
Write-Host ("ninja               = " + $(if (Get-Command ninja -ErrorAction SilentlyContinue) { (Get-Command ninja).Source } else { 'MISSING' }))

if ($Check) {
    Write-Host '--- idf.py --version ---'
    Invoke-IdfPy --version
}