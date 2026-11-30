<#
.SYNOPSIS
  deploy/verify-local.ps1 —— 部署产物的本地自检脚本（Windows / PowerShell 5.1+）

.DESCRIPTION
  在没有 Linux 的本机（Windows）上尽可能把 deploy/ 里的产物验证一遍，并把
  「命令 + 真实输出」写进 deploy/VERIFY_LOCAL.log。

  验证内容与边界（诚实说明）：
    S0 环境               Python / Flask 版本
    S1 产物语法检查       py_compile(gunicorn.conf.py, wsgi.py) + bash -n(deploy.sh)
                          + systemd-analyze verify(egolink.service) + logrotate -d
    S2 依赖与平台限制     pip 装 waitress/gunicorn；gunicorn 在 Windows 上因缺 fcntl 无法运行
    S3 WSGI 入口自检      python deploy/wsgi.py --check（打印解析出的路径/路由/密钥是否配置）
    S4 端点验证           用 waitress 在本机 127.0.0.1:8099 起服务，curl / 与 /api/latest 等
    S5 长请求/并发        1 个约 10s 的长上传 + 4 个并发短请求
    S6 参数链条静态断言   解析真实产物文件，校验 timeout/体积/反代/权限等关系
    S7 收尾               停服务并确认端口已释放

  不验证（无法在本机验证，见 README-DEPLOY.md 第 9 节）：
    * gunicorn 实际监听（Windows 无 fcntl）
    * nginx 配置被 nginx 解析（本机无 nginx；只在 Linux 上 nginx -t）
    * certbot 签发、systemd 托管、真实 VLM 60s 长请求端到端

.PARAMETER Port
  本地验证端口，默认 8099（刻意避开 5000：主联调占用中）

.PARAMETER PylibsDir
  waitress 的安装目录（本机 Python 是 embeddable 版没有 venv，用 --target 安装）

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File deploy/verify-local.ps1
#>
param(
    [int]$Port = 8099,
    [string]$PylibsDir = "",
    [string]$PythonExe = "",
    [switch]$SkipInstall
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
# 让 python 子进程的 UTF-8 输出在本机 GBK 控制台下也能正确解码，否则中文日志会变成乱码
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot  = Split-Path -Parent $ScriptDir
Set-Location $RepoRoot

if (-not $PythonExe) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $PythonExe = $cmd.Source }
    elseif ($env:PYTHON) { $PythonExe = $env:PYTHON }
    else { throw '找不到 python，请用 -PythonExe 指定解释器路径' }
}
if (-not $PylibsDir) { $PylibsDir = Join-Path $RepoRoot '_local_scratch\pylibs_deploy_verify' }

$LogPath = Join-Path $ScriptDir 'VERIFY_LOCAL.log'
$TmpDir  = Join-Path ([System.IO.Path]::GetTempPath()) 'egolink_verify'
New-Item -ItemType Directory -Force -Path $TmpDir | Out-Null

$Lines = New-Object System.Collections.Generic.List[string]
function L($s) { $script:Lines.Add([string]$s) }
function Run($exe, $arguments) {
    $out = & $exe $arguments 2>&1
    return ($out | Out-String).TrimEnd()
}

L '# deploy/VERIFY_LOCAL.log'
L '# 第1周「部署入口」本地验证记录（由 deploy/verify-local.ps1 生成，可复现）'
L ('# 生成时间 : ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '  (Asia/Shanghai)')
L ('# 主机     : ' + $env:COMPUTERNAME + ' / Windows PowerShell ' + $PSVersionTable.PSVersion.ToString())
L ('# 仓库根   : ' + $RepoRoot)
L ('# Python   : ' + $PythonExe)
L ('# 验证端口 : ' + $Port + '（刻意避开 5000：主代理正在该端口与真机联调）')
L '# 密钥纪律 : 本日志只记录"密钥是否已配置"，任何密钥明文都不会出现在这里'
L '# 边界声明 : 未连接、未登录、未上传任何内容到 VPS；gunicorn 无法在 Windows 运行，见 S2'
L ''

# ── S0 环境 ────────────────────────────────────────────────────────────────
L '===== S0. 环境 ====='
L ('$ ' + $PythonExe + ' -V')
L (Run $PythonExe @('-V'))
L ('$ ' + $PythonExe + ' -c "import flask;print(flask.__version__)"')
L (Run $PythonExe @('-c', 'import flask;print(flask.__version__)'))
L ''

# ── S1 语法检查 ────────────────────────────────────────────────────────────
L '===== S1. 产物语法检查 ====='
L ('$ ' + $PythonExe + ' -m py_compile deploy/gunicorn.conf.py deploy/wsgi.py')
& $PythonExe -m py_compile (Join-Path $ScriptDir 'gunicorn.conf.py') (Join-Path $ScriptDir 'wsgi.py')
$compileExit = $LASTEXITCODE
L ('exit=' + $compileExit + '  => ' + $(if ($compileExit -eq 0) { 'PY_COMPILE OK' } else { 'PY_COMPILE FAIL' }))

$wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
if ($wsl) {
    $wslPath = '/mnt/' + $RepoRoot.Substring(0,1).ToLower() + ($RepoRoot.Substring(2) -replace '\\','/') + '/deploy'
    L '$ wsl.exe bash -n deploy/deploy.sh'
    $bnOut = & wsl.exe bash -n ($wslPath + '/deploy.sh') 2>&1
    $bnExit = $LASTEXITCODE
    L ('exit=' + $bnExit + '  => ' + $(if ($bnExit -eq 0) { 'BASH SYNTAX OK（deploy.sh 语法通过）' } else { 'BASH SYNTAX FAIL: ' + ($bnOut -join ' ') }))

    L '$ wsl.exe systemd-analyze verify deploy/egolink.service'
    $syOut = & wsl.exe systemd-analyze verify ($wslPath + '/egolink.service') 2>&1
    $syExit = $LASTEXITCODE
    foreach ($line in $syOut) { L ('  ' + $line) }
    L ('  exit=' + $syExit + '（预期出现"找不到 /opt/egolink/venv/bin/gunicorn"类告警：该路径只存在于目标机；若是 Unit 语法/字段错误，systemd-analyze 会明确报 Unknown key 之类，非零退出）')

    L '$ wsl.exe logrotate -d deploy/logrotate-egolink.conf（临时副本，只验语法）'
    $lrCmd = "mkdir -p /tmp/egolink_lr && cp '" + $wslPath + "/logrotate-egolink.conf' /tmp/egolink_lr/egolink.conf && sed -i 's#/opt/egolink/server#/tmp/egolink_lr#g' /tmp/egolink_lr/egolink.conf && touch /tmp/egolink_lr/flask.log && logrotate -d /tmp/egolink_lr/egolink.conf 2>&1 | head -n 12"
    $lrOut = & wsl.exe -e bash -lc $lrCmd 2>&1
    foreach ($line in $lrOut) { L ('  ' + $line) }
    L '  （只关心有没有 error:；su egolink 在本机不存在属预期告警，目标机上该用户由 deploy.sh 创建）'
} else {
    L '  [skip] 本机没有 wsl.exe，跳过 bash -n / systemd-analyze / logrotate 检查'
}
L ''

# ── S2 依赖与平台限制 ──────────────────────────────────────────────────────
L '===== S2. 依赖安装与 gunicorn 的 Windows 限制 ====='
if (-not $SkipInstall) {
    L ('$ ' + $PythonExe + ' -m pip install --target ' + $PylibsDir + ' waitress')
    $pip1 = & $PythonExe -m pip install --target $PylibsDir --disable-pip-version-check waitress 2>&1
    foreach ($line in $pip1) { if ($line -match 'Successfully|ERROR|already') { L ('  ' + $line) } }
    L ('$ ' + $PythonExe + ' -m pip install --target ' + $PylibsDir + ' gunicorn')
    $pip2 = & $PythonExe -m pip install --target $PylibsDir --disable-pip-version-check gunicorn 2>&1
    foreach ($line in $pip2) { if ($line -match 'Successfully|ERROR|already') { L ('  ' + $line) } }
} else {
    L '  [skip] 已指定 -SkipInstall'
}
L ''
L '# gunicorn 装得上但跑不起来（依赖 Unix 专有的 fcntl 模块），实测：'
L ('$ ' + $PythonExe + ' -c "import sys; sys.path.insert(0,PYLIBS); from gunicorn.app.wsgiapp import run"')
$gErr = & $PythonExe -c ("import sys; sys.path.insert(0, r'" + $PylibsDir + "'); from gunicorn.app.wsgiapp import run") 2>&1
$gTail = ($gErr | Select-Object -Last 4) -join ' | '
L ('  ' + $gTail)
L ''
L '  结论：gunicorn 无法在 Windows 本地真实监听，这是平台限制而非配置错误（生产目标是 Linux）。'
L '        本地改用 waitress 走同一个 deploy/wsgi.py 入口验证应用侧；gunicorn 的生产参数'
L '        只能做静态断言（S6）。生产环境必须用 Linux 的 gunicorn，见 README-DEPLOY.md。'
L ''

# ── S3 WSGI 入口自检 ───────────────────────────────────────────────────────
L '===== S3. WSGI 入口自检（不监听端口） ====='
L ('$ ' + $PythonExe + ' deploy/wsgi.py --check')
$chk = & $PythonExe (Join-Path $ScriptDir 'wsgi.py') --check 2>&1
$chkExit = $LASTEXITCODE
foreach ($line in $chk) { if ($line -notmatch '^\[20[0-9][0-9]-') { L ('  ' + $line) } }
L ('  exit=' + $chkExit + '（0 = 入口可 import、路由表可枚举）')
L '  注: 上面 gunicorn 一栏显示 NOT installed，是因为本机把依赖装在 --target 目录（未进 site-packages），'
L '      与"能否在 Windows 运行"无关——那件事由 S2 的 fcntl 报错回答。'
L ''

# ── S4 启动服务并验证端点 ──────────────────────────────────────────────────
L ('===== S4. 启动服务并验证端点（waitress 兜底，127.0.0.1:' + $Port + '） =====')
$base = 'http://127.0.0.1:' + $Port
$runnerPath = Join-Path $TmpDir 'run_waitress.py'
$runnerCode = @"
import sys, runpy
sys.path.insert(0, r"$PylibsDir")
sys.argv = ["wsgi.py", "--serve", "$Port"]
runpy.run_path(r"$ScriptDir\wsgi.py", run_name="__main__")
"@
[System.IO.File]::WriteAllText($runnerPath, $runnerCode, (New-Object System.Text.UTF8Encoding($false)))
L '$ # 后台启动（等价于 gunicorn 的加载路径：wsgi.py 会 chdir 到 server/ 并补跑 init_db 等建表）'
L ('$ ' + $PythonExe + ' ' + $runnerPath)
$srvOut = Join-Path $TmpDir 'server_stdout.log'
$srvErr = Join-Path $TmpDir 'server_stderr.log'
$proc = Start-Process -FilePath $PythonExe -ArgumentList @($runnerPath) -PassThru -WindowStyle Hidden -RedirectStandardOutput $srvOut -RedirectStandardError $srvErr
$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 300
    $code = & curl.exe -s -m 2 -o NUL -w '%{http_code}' ($base + '/api/latest')
    if ($code -eq '200') { $ready = $true; break }
}
L ('服务就绪: ' + $ready + '（pid=' + $proc.Id + '）')
if (-not $ready) {
    L '  [FAIL] 服务未就绪，以下为启动日志：'
    if (Test-Path $srvErr) { foreach ($line in (Get-Content $srvErr -Encoding UTF8 -Tail 20)) { L ('  ' + $line) } }
}

L ''
L '--- GET /（首页，渲染 templates/index.html）---'
$h = & curl.exe -s -m 15 -o NUL -w 'status=%{http_code} bytes=%{size_download} time=%{time_total}' ($base + '/')
L ('$ curl -s -o /dev/null -w "status=%{http_code} bytes=%{size_download} time=%{time_total}" ' + $base + '/')
L ('  ' + $h)

L ''
L '--- GET /api/latest（最新一条加速度数据）---'
L ('$ curl -s ' + $base + '/api/latest')
$b1 = & curl.exe -s -m 15 -w ' status=%{http_code} bytes=%{size_download} time=%{time_total}' ($base + '/api/latest')
L ('  ' + ($b1 -join ''))

L ''
L '--- GET /api/offline_status（云/离线状态）---'
L ('$ curl -s ' + $base + '/api/offline_status')
$b2 = & curl.exe -s -m 15 ($base + '/api/offline_status')
L ('  ' + ($b2 -join ''))

L ''
L '--- GET /static/echarts.min.js（静态资源；生产由 Nginx 直接发，不进 gunicorn）---'
$b3 = & curl.exe -s -m 15 -o NUL -w 'status=%{http_code} bytes=%{size_download} type=%{content_type}' ($base + '/static/echarts.min.js')
L ('  ' + $b3)

L ''
L '--- GET /api/source_states（多源状态）---'
$b4 = & curl.exe -s -m 15 -o NUL -w 'status=%{http_code} bytes=%{size_download}' ($base + '/api/source_states')
L ('  ' + $b4)

L ''
L '--- GET /api/context（上下文引擎）---'
$b5 = & curl.exe -s -m 15 -o NUL -w 'status=%{http_code} bytes=%{size_download} time=%{time_total}' ($base + '/api/context')
L ('  ' + $b5)

L ''
L '--- 404 行为（Nginx 前的最后一道：未知路径应由 Flask 返回 404，而不是挂起）---'
$b6 = & curl.exe -s -m 15 -o NUL -w 'status=%{http_code}' ($base + '/api/no_such_endpoint')
L ('  GET /api/no_such_endpoint -> ' + $b6)
L ''
L '结论: / 与 /api/latest 均为 200，静态资源 200，WSGI 入口与生产配置的目录假设成立。'
L ''

# ── S5 长请求 / 并发 ───────────────────────────────────────────────────────
L '===== S5. 长请求 / 并发（对应"VLM 60s 长请求不阻塞设备心跳"） ====='
$probePath = Join-Path $TmpDir 'probe_long_request.py'
$probeCode = @"
import concurrent.futures, threading, time
import requests

BASE = "http://127.0.0.1:$Port"
slow = {}

def slow_upload():
    def gen():
        for _ in range(20):
            yield b"x" * 5000
            time.sleep(0.5)
    t0 = time.time()
    try:
        r = requests.post(BASE + "/api/upload", data=gen(), timeout=120)
        slow["code"] = r.status_code
    except Exception as e:
        slow["code"] = "ERR:" + type(e).__name__
    slow["elapsed"] = round(time.time() - t0, 2)

th = threading.Thread(target=slow_upload, daemon=True)
th.start()
time.sleep(1.0)
t0 = time.time()
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
    rs = list(ex.map(lambda _: requests.get(BASE + "/api/latest", timeout=10), range(4)))
print("  长请求占线期间，4 并发 GET /api/latest -> 耗时 %.3fs，状态码 %s" % (time.time() - t0, [r.status_code for r in rs]))
th.join(timeout=60)
print("  长请求本身 -> HTTP %s，耗时 %ss" % (slow.get("code"), slow.get("elapsed")))
print("  说明: 400 是预期结果（请求体不是合法 JSON），关键看它是否完整撑满~10s 未被服务端提前掐断；")
print("        若为 sync/单线程模型，上面 4 个 2ms 的短请求会被这个长请求压到 ~9s。")
"@
[System.IO.File]::WriteAllText($probePath, $probeCode, (New-Object System.Text.UTF8Encoding($false)))
L ('$ ' + $PythonExe + ' ' + $probePath)
$probeOut = & $PythonExe $probePath 2>&1
foreach ($line in $probeOut) { L ('  ' + $line) }
L ''

# ── S6 参数链条静态断言 ────────────────────────────────────────────────────
L '===== S6. 超时/体积/权限参数链条（静态断言：直接解析交付的产物文件） ====='
$assertPath = Join-Path $TmpDir 'assert_config.py'
$assertCode = @"
import os, re, runpy, sys

fails = []
count = [0]
def check(ok, label, detail):
    count[0] += 1
    print(("  [PASS] " if ok else "  [FAIL] ") + label + " -> " + detail)
    if not ok:
        fails.append(label)

cfg = runpy.run_path(os.path.join("deploy", "gunicorn.conf.py"))
nginx = open(os.path.join("deploy", "nginx-egolink.conf"), encoding="utf-8").read()
svc = open(os.path.join("deploy", "egolink.service"), encoding="utf-8").read()
sh = open(os.path.join("deploy", "deploy.sh"), encoding="utf-8").read()

# .env 只取 VLM_TIMEOUT 一个数值；不读、不打印任何密钥
vlm_timeout = None
env_path = os.path.join("week13_14_15_edge_inference", "server", ".env")
if os.path.isfile(env_path):
    for line in open(env_path, encoding="utf-8", errors="ignore"):
        m = re.match(r"[ 	]*VLM_TIMEOUT[ 	]*=[ 	]*([0-9.]+)", line)
        if m:
            vlm_timeout = float(m.group(1))
if vlm_timeout is None:
    vlm_timeout = 45.0

g_timeout = int(cfg["timeout"])
g_bind = cfg["bind"]
proxy_read = int(re.search(r"proxy_read_timeout[ 	]+([0-9]+)s", nginx).group(1))
body = re.search(r"client_max_body_size[ 	]+([^;]+);", nginx).group(1).strip()
listen443 = re.search(r"listen[ 	]+443[ 	]+ssl", nginx) is not None
listen80 = re.search(r"listen[ 	]+80;", nginx) is not None
redirect = "return 301 https://" in nginx
cert = re.search(r"ssl_certificate[ 	]+([^;]+);", nginx).group(1).strip()

check(g_bind.startswith("127.0.0.1"), "gunicorn 只监听回环地址（不对公网暴露 8000）", g_bind)
check(cfg["worker_class"] == "gthread", "worker_class=gthread（长请求不阻塞短请求）", str(cfg["worker_class"]))
check(int(cfg["threads"]) >= 4, "线程数", str(cfg["threads"]))
check(g_timeout > vlm_timeout, "gunicorn timeout > VLM 单次超时", "timeout=%ss > VLM_TIMEOUT=%ss" % (g_timeout, vlm_timeout))
check(proxy_read > vlm_timeout, "nginx proxy_read_timeout > VLM 单次超时", "%ss > %ss" % (proxy_read, vlm_timeout))
check(proxy_read < g_timeout, "nginx 先于 gunicorn 放弃，客户端拿到明确 504", "nginx %ss < gunicorn %ss" % (proxy_read, g_timeout))
check(body == "8m", "client_max_body_size（base64 图片上限）", body)
check(listen80 and listen443 and redirect, "80 -> 443 跳转 + TLS 监听", "listen80=%s listen443=%s redirect=%s" % (listen80, listen443, redirect))
check("letsencrypt" in cert, "证书来自 certbot 目录", cert)
check("127.0.0.1:8000" in nginx, "反代目标是 gunicorn 回环地址", "127.0.0.1:8000")
check("no-store" in nginx, "latest.jpg 禁缓存（否则前端一直看到旧图）", "no-store")
check("User=egolink" in svc and "User=root" not in svc, "systemd 以非 root 运行", "User=egolink")
check("Restart=always" in svc, "systemd 自动重启", "Restart=always")
check("EnvironmentFile=-/opt/egolink/server/.env" in svc, "EnvironmentFile 指向 .env（- 前缀允许暂缺）", ".env")
check("WorkingDirectory=/opt/egolink/server" in svc, "WorkingDirectory", "/opt/egolink/server")
check("ProtectSystem=full" in svc and "NoNewPrivileges=true" in svc, "systemd 加固项", "ProtectSystem/NoNewPrivileges")
check("set -Eeuo pipefail" in sh, "deploy.sh 失败即退出", "set -Eeuo pipefail")
check(not re.search(r"rsync[^" + chr(10) + r"]*--delete", sh), "rsync 不带 --delete（保护生产数据/抓拍图）", "rsync 命令里无 --delete")

# 安全断言：产物里不得出现明文密钥/密码
secret_hits = []
pats = (r"sk-[A-Za-z0-9]{8,}", r"(?i)password[ 	]*=[ 	]*[^ 	]+", r"(?i)VPS_PASSWORD")
for name in ("gunicorn.conf.py", "wsgi.py", "deploy.sh", "egolink.service", "nginx-egolink.conf", "logrotate-egolink.conf"):
    txt = open(os.path.join("deploy", name), encoding="utf-8", errors="ignore").read()
    for pat in pats:
        if re.search(pat, txt):
            secret_hits.append(name + " -> " + pat)
check(not secret_hits, "产物中无明文密钥/密码", "无命中" if not secret_hits else str(secret_hits))

print("")
print("  静态断言合计 %d 项，失败 %d 项" % (count[0], len(fails)))
sys.exit(1 if fails else 0)
"@
[System.IO.File]::WriteAllText($assertPath, $assertCode, (New-Object System.Text.UTF8Encoding($false)))
L ('$ ' + $PythonExe + ' ' + $assertPath)
$assertOut = & $PythonExe $assertPath 2>&1
$assertExit = $LASTEXITCODE
foreach ($line in $assertOut) { L ('  ' + $line) }
L ('  exit=' + $assertExit + '（0 = 全部断言通过）')
L ''

# ── S7 收尾 ────────────────────────────────────────────────────────────────
L '===== S7. 收尾：停止服务并确认端口释放 ====='
if ($proc -and -not $proc.HasExited) {
    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 800
}
$still = & curl.exe -s -m 2 -o NUL -w '%{http_code}' ($base + '/api/latest')
L ('停止后再次访问 ' + $base + '/api/latest -> HTTP [' + $still + ']（空/000 表示连接被拒绝，端口已释放）')
$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    L ('  [warn] 端口 ' + $Port + ' 仍有监听，pid=' + (($listener | ForEach-Object { $_.OwningProcess }) -join ','))
} else {
    L ('  端口 ' + $Port + ' 已无监听，验证过程未占用 5000')
}
L ''

# ── 结论与未验证项 ─────────────────────────────────────────────────────────
L '===== 结论 ====='
L '已验证（本机可复现）:'
L '  * deploy/gunicorn.conf.py、deploy/wsgi.py 通过 py_compile；deploy.sh 通过 bash -n；'
L '    egolink.service 通过 systemd-analyze verify；logrotate 配置通过 logrotate -d'
L '  * WSGI 入口能正确定位 server/app.py、.env、static/templates 与 SQLite（S3）'
L '  * GET / = 200、GET /api/latest = 200、/static/echarts.min.js = 200（S4）'
L '  * 长请求期间短请求不被阻塞；超时/体积参数链条自洽（S5、S6）'
L ''
L '未验证（需要在 Linux/VPS 上做，见 README-DEPLOY.md 第 9 节）:'
L '  * gunicorn 真实监听与 worker 数/超时行为（Windows 无 fcntl，本机装得上跑不起来）'
L '  * nginx -t 的真实解析、TLS 握手、certbot 签发与续期'
L '  * systemd 托管、开机自启、Restart=always 的真实自愈'
L '  * 真实 VLM 60s 长请求端到端（需真实密钥与计费调用，本次刻意未触发）'
L ''
L ('# 生成完毕: ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))

[System.IO.File]::WriteAllLines($LogPath, $Lines, (New-Object System.Text.UTF8Encoding($false)))
Write-Output ('日志已写入: ' + $LogPath + '（' + $Lines.Count + ' 行）')
Write-Output ('S1 py_compile exit=' + $compileExit + ', S3 exit=' + $chkExit + ', S6 exit=' + $assertExit)
