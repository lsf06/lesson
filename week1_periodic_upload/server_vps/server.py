#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第1周 传感采集 → Web 展示：VPS 零依赖部署版。

为什么要有这个文件
------------------
课程 VPS 平台（123.58.43.162）实测环境（evidence/week01/vps_probe_env_v2_20261210.json）：
  · Python 3.12.16，容器 cwd=/app，代码运行时只读
  · **没有 flask / requests / PIL / numpy / openai**，且服务器「不会执行 pip install」
  · 数据目录是 **/data**（不是 /workspace/data）
  · 必须监听 0.0.0.0:8000（平台注入 PORT=8000）
  · 内存 384 MiB、CPU 0.25 核
所以原 week1_periodic_upload/server/app.py（Flask）在平台上**跑不起来**。
本文件用**纯标准库**（http.server + sqlite3）实现同一套接口，行为与原 Flask 版一致，
便于在平台上直接运行，也方便对照。

与 Flask 版的行为一致性
----------------------
| 接口 | Flask 版 | 本文件 |
|---|---|---|
| POST /api/upload | 写库，返回 {status:ok, server_time} | 同 |
| GET  /api/latest | 最新一条；无数据返回 waiting 默认值 | 同 |
| GET  /api/history?count=100 | 最近 N 条，反转成时间正序 | 同（上限 500） |
| GET  /api/count | {total: N} | 同 |
| GET  / | 渲染页面 | 同（静态 index.html） |

路径前缀处理
------------
平台会把 /groups/<账号>/ 前缀**去掉**再转给程序（官方文档），所以路由里不要写前缀。
前端页面里的资源与 API 必须用**相对路径**（本文件在 HTML 里注入 <base> 兜底）。

数据目录
--------
优先 /data（容器内），本地跑时退化为脚本同级目录，便于本机验证。
"""
import base64
import html
import json
import os
import posixpath
import sqlite3
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

APP_DIR = os.path.dirname(os.path.abspath(__file__))

# ─── 数据目录：容器内用 /data，本地跑退化到脚本目录 ───────────────
def _pick_data_dir():
    """按优先级挑一个**真的可写**的目录。

    注意（2026-12-10 本地实测踩到的坑）：Windows 下 '/data' 会被解析成当前盘符的
    D:\\data，即写到磁盘根目录。所以只有在 POSIX 上才考虑 '/data'；
    本机调试用环境变量 W1_DATA_DIR 指定，默认落到脚本同级的 data/ 子目录。
    """
    cands = []
    env = os.environ.get('W1_DATA_DIR')
    if env:
        cands.append(env)
    if os.name != 'nt':
        cands.append('/data')
    cands.append(os.path.join(APP_DIR, 'data'))
    for cand in cands:
        try:
            os.makedirs(cand, exist_ok=True)
            probe = os.path.join(cand, '.__w')
            with open(probe, 'w') as f:
                f.write('x')
            os.remove(probe)
            return cand
        except Exception:
            continue
    return os.path.join(APP_DIR, 'data')


DATA_DIR = _pick_data_dir()
DB_PATH = os.path.join(DATA_DIR, 'sensor_data.db')
TEMPLATE = os.path.join(APP_DIR, 'index.html')

_db_lock = threading.Lock()


def log(msg):
    sys.stderr.write('[week1] %s %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg))


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute('''CREATE TABLE IF NOT EXISTS accelerometer (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        device_id TEXT NOT NULL,
                        ax REAL,
                        ay REAL,
                        az REAL,
                        device_time TEXT,
                        server_time TEXT
                    )''')
    conn.commit()
    conn.close()
    log('Database initialized: %s' % DB_PATH)


# ─── 业务逻辑（与 Flask 版逐条对应）───────────────────────────
def do_upload(payload):
    device_id = payload.get('device_id', 'unknown')
    ax = payload.get('ax', 0)
    ay = payload.get('ay', 0)
    az = payload.get('az', 0)
    device_time = payload.get('device_time', '')
    server_time = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
    with _db_lock:
        conn = get_db()
        conn.execute(
            'INSERT INTO accelerometer (device_id, ax, ay, az, device_time, server_time) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (device_id, ax, ay, az, device_time, server_time)
        )
        conn.commit()
        conn.close()
    log('Upload: device=%s ax=%s ay=%s az=%s' % (device_id, ax, ay, az))
    return 200, {'status': 'ok', 'server_time': server_time}


def do_latest():
    conn = get_db()
    row = conn.execute(
        'SELECT device_id, ax, ay, az, device_time, server_time '
        'FROM accelerometer ORDER BY id DESC LIMIT 1'
    ).fetchone()
    conn.close()
    if row:
        return 200, {
            'device_id': row['device_id'], 'ax': row['ax'], 'ay': row['ay'], 'az': row['az'],
            'device_time': row['device_time'], 'server_time': row['server_time'],
        }
    return 200, {
        'device_id': 'waiting', 'ax': 0, 'ay': 0, 'az': 0,
        'device_time': '', 'server_time': '',
    }


def do_history(count):
    count = max(1, min(int(count or 100), 500))
    conn = get_db()
    rows = conn.execute(
        'SELECT device_id, ax, ay, az, device_time, server_time '
        'FROM accelerometer ORDER BY id DESC LIMIT ?', (count,)
    ).fetchall()
    conn.close()
    recs = [{
        'device_id': r['device_id'], 'ax': r['ax'], 'ay': r['ay'], 'az': r['az'],
        'device_time': r['device_time'], 'server_time': r['server_time'],
    } for r in rows]
    recs.reverse()  # oldest first，与 Flask 版一致
    return 200, {'records': recs}


def do_count():
    conn = get_db()
    total = conn.execute('SELECT COUNT(*) AS c FROM accelerometer').fetchone()['c']
    conn.close()
    return 200, {'total': total}


# ─── HTTP 层 ──────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    server_version = 'week1-zerodep/1.0'

    # ---- 工具 ----
    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, code, data, ctype):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except Exception:
            n = 0
        raw = self.rfile.read(n) if n > 0 else b''
        if not raw:
            return None, 'empty body'
        try:
            return json.loads(raw.decode('utf-8')), None
        except Exception as e:
            return None, str(e)

    def _path(self):
        p = urlparse(self.path).path
        # 平台会去掉前缀；本地直连若带前缀也容错
        if p.startswith('/groups/'):
            parts = p.split('/', 3)
            p = '/' + (parts[3] if len(parts) > 3 else '')
        return p or '/'

    # ---- 路由 ----
    def do_GET(self):
        try:
            path = self._path()
            qs = parse_qs(urlparse(self.path).query)

            if path in ('/', '/index.html'):
                return self._serve_index()
            if path == '/api/latest':
                code, obj = do_latest()
                return self._json(code, obj)
            if path == '/api/history':
                code, obj = do_history(qs.get('count', ['100'])[0])
                return self._json(code, obj)
            if path == '/api/count':
                code, obj = do_count()
                return self._json(code, obj)
            if path == '/api/health':
                return self._json(200, {'ok': True, 'data_dir': DATA_DIR, 'db': DB_PATH})
            if path.startswith('/static/'):
                return self._serve_static(path[len('/static/'):])
            if path == '/favicon.ico':
                return self._bytes(204, b'', 'image/x-icon')

            self._json(404, {'status': 'error', 'message': 'not found', 'path': path})
        except Exception:
            log('GET error: ' + traceback.format_exc()[-800:])
            self._json(500, {'status': 'error', 'message': 'internal error'})

    def do_POST(self):
        try:
            path = self._path()
            if path == '/api/upload':
                payload, err = self._read_json()
                if err:
                    return self._json(400, {'status': 'error', 'message': err})
                code, obj = do_upload(payload or {})
                return self._json(code, obj)
            self._json(404, {'status': 'error', 'message': 'not found', 'path': path})
        except Exception:
            log('POST error: ' + traceback.format_exc()[-800:])
            self._json(500, {'status': 'error', 'message': 'internal error'})

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Allow', 'GET,POST,OPTIONS')
        self.send_header('Content-Length', '0')
        self.end_headers()

    # ---- 静态 ----
    def _serve_index(self):
        if not os.path.isfile(TEMPLATE):
            return self._json(500, {'status': 'error', 'message': 'index.html missing'})
        with open(TEMPLATE, 'r', encoding='utf-8') as f:
            page = f.read()
        # 页面里原本是 {{ url_for('static', ...) }}，零依赖环境没 Jinja，
        # 直接替换成相对路径（官方要求前端用相对路径，不能写死 /api 或 /static）
        page = page.replace("{{ url_for('static', filename='echarts.min.js') }}", 'static/echarts.min.js')
        page = page.replace("{{ url_for('static', filename=\"echarts.min.js\") }}", 'static/echarts.min.js')
        data = page.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, rel):
        rel = posixpath.normpath(rel).lstrip('/')
        if rel.startswith('..') or os.path.isabs(rel):
            return self._json(403, {'status': 'error', 'message': 'forbidden'})
        fp = os.path.join(APP_DIR, 'static', rel)
        if not os.path.isfile(fp):
            return self._json(404, {'status': 'error', 'message': 'no such file'})
        ctype = 'application/octet-stream'
        low = rel.lower()
        if low.endswith('.js'):
            ctype = 'application/javascript; charset=utf-8'
        elif low.endswith('.css'):
            ctype = 'text/css; charset=utf-8'
        elif low.endswith('.png'):
            ctype = 'image/png'
        elif low.endswith('.jpg') or low.endswith('.jpeg'):
            ctype = 'image/jpeg'
        elif low.endswith('.html'):
            ctype = 'text/html; charset=utf-8'
        with open(fp, 'rb') as f:
            data = f.read()
        self._bytes(200, data, ctype)

    def log_message(self, fmt, *args):
        # 压掉逐请求日志，避免把 /status/runtime.log 占满
        return


def main():
    init_db()
    port = int(os.environ.get('PORT', '8000'))
    log('data_dir=%s' % DATA_DIR)
    log('listening on 0.0.0.0:%d' % port)
    srv = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    srv.daemon_threads = True
    srv.serve_forever()


if __name__ == '__main__':
    main()