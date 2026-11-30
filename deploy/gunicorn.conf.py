# -*- coding: utf-8 -*-
"""Gunicorn 生产运行配置：第13/14/15周 边缘推理 Web 控制台（egolink）。

启动方式（systemd 里就是这一条，等价于手动执行）：
    /opt/egolink/venv/bin/gunicorn --config /opt/egolink/deploy/gunicorn.conf.py wsgi:application

参数为什么这么定（结论优先，逐条可核）：
  * bind = 127.0.0.1:8000
    只监听回环地址；公网流量一律由 Nginx 终结 TLS 后再反代进来。8000 不对公网暴露，
    避免有人绕过 Nginx 的 8m 体积限制/超时/日志直连 Flask。
  * worker_class = gthread（不是 sync）
    本服务是 I/O 密集型：调云端 LLM/VLM（单次 20~45s）、读 SQLite、读 JPEG。
    sync worker 一个进程同时只能处理一个请求，一次 VLM 调用会把其它所有请求（包括
    ESP32 的 /api/upload 心跳）堵死；gthread 用 8 条线程分摊，长请求不阻塞短请求。
    （没用 gevent：app.py 里有 threading.Lock + 同步 sqlite3，猴子补丁会改变其语义，风险大于收益。）
  * timeout = 120s
    gunicorn 的 timeout 含义是「worker 静默超过 N 秒没有心跳就被杀」。VLM 单次超时是
    .env 里的 VLM_TIMEOUT（默认 45s，现场可能调到 60s），加上网络抖动/重试余量，
    杀早了会把正在等 VLM 的请求变成半截 502。Nginx 侧 proxy_read_timeout=90s 先向客户端
    放弃（客户端拿到明确 504），gunicorn 120s 作为后台兜底，两者刻意不相等，避免同一瞬间
    两头同时放弃、日志里分不清是谁断的。
  * preload_app = False
    app.py 在模块级创建 SQLite 路径、threading.Lock、logging.FileHandler、LLM client。
    fork 前预加载会让多个 worker 共享同一批文件句柄/连接，容易出现 database is locked
    与日志串写，因此每个 worker 各自 import 一次。
  * max_requests = 1000 (+jitter 100)
    opencv-python 处理大图有内存毛刺，定期回收 worker 比等 OOM 更稳，回收是平滑的
    （gunicorn 先起新 worker 再退旧的）。
  * 日志全部输出到 stdout/stderr（'-'）
    由 systemd-journald 统一收集，可用 journalctl -u egolink -f 查看；不做文件轮转，
    避免 app 自己的 flask.log 与 gunicorn 日志两套轮转策略打架。

所有参数都可用环境变量覆盖，改配置不需要改文件（systemd unit 里可直接 Environment=）。
"""

import multiprocessing
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


def _env_int(name, default):
    """读整数型环境变量，非法值回退默认值（部署脚本/运维手滑不该让服务起不来）。"""
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


# ── 监听地址 ────────────────────────────────────────────────────────────────
bind = os.environ.get("GUNICORN_BIND", "127.0.0.1:8000")
backlog = _env_int("GUNICORN_BACKLOG", 512)

# gunicorn 会先 chdir 到本文件所在目录，再按 "wsgi:application" 导入应用。
# 这样无论 systemd 的 WorkingDirectory 是什么，都能找到 deploy/wsgi.py。
chdir = _HERE
wsgi_app = "wsgi:application"

# ── 并发模型 ────────────────────────────────────────────────────────────────
worker_class = "gthread"
_cpu = multiprocessing.cpu_count() or 2
# 课程 VPS 通常 2~4 核；2*cpu+1 会超配（每个 worker 都要 import opencv/numpy，常驻 150MB+），
# 这里封顶 4，避免小内存机器被 OOM killer 打。
workers = _env_int("GUNICORN_WORKERS", min(2 * _cpu + 1, 4))
threads = _env_int("GUNICORN_THREADS", 8)

# ── 超时（关键：对齐 VLM 长请求）────────────────────────────────────────────
timeout = _env_int("GUNICORN_TIMEOUT", 120)
graceful_timeout = _env_int("GUNICORN_GRACEFUL_TIMEOUT", 35)
keepalive = _env_int("GUNICORN_KEEPALIVE", 5)

# ── worker 生命周期 ─────────────────────────────────────────────────────────
max_requests = _env_int("GUNICORN_MAX_REQUESTS", 1000)
max_requests_jitter = _env_int("GUNICORN_MAX_REQUESTS_JITTER", 100)
preload_app = False

# ── 日志：交给 journald ────────────────────────────────────────────────────
accesslog = os.environ.get("GUNICORN_ACCESS_LOG", "-")
errorlog = os.environ.get("GUNICORN_ERROR_LOG", "-")
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
# 优先记录 Nginx 传下来的 X-Forwarded-For，否则所有访问看起来都来自 127.0.0.1
access_log_format = (
    '%({x-forwarded-for}i)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s '
    '"%(f)s" "%(a)s" %(L)s'
)
capture_output = True  # app 里 print() 的杂输出也收进 errorlog，别污染访问日志

# ── 进程名 / pidfile ───────────────────────────────────────────────────────
proc_name = "egolink"
_pidfile = os.environ.get("GUNICORN_PIDFILE", "/run/egolink/gunicorn.pid")
# systemd 用 RuntimeDirectory=egolink 创建 /run/egolink；
# 本地（Windows）验证时该目录不存在，此时不设 pidfile，否则 gunicorn 启动即失败。
if sys.platform != "win32" and _pidfile and os.path.isdir(os.path.dirname(_pidfile)):
    pidfile = _pidfile

# heartbeat 文件默认落在 /tmp；部分机器 /tmp 慢或带 nosuid，有 /dev/shm 就放那儿。
if sys.platform != "win32" and os.path.isdir("/dev/shm"):
    worker_tmp_dir = "/dev/shm"

# 请求行/请求头长度沿用 gunicorn 默认（4094/8190）：图片走 JSON base64，上限由 Nginx 的
# client_max_body_size 8m 把关，这里不放大，避免给慢速请求攻击留口子。
