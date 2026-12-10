# -*- coding: utf-8 -*-
"""VPS 运行时探测 v2：确认 /data 可写性、可用标准库、容器内目录结构。

v1 的教训：容器内 cwd=/app，/workspace 不存在；数据目录是 /data（官方文档已说明），
第三方包全部缺失（flask/PIL/numpy 都没有，服务器不执行 pip install）。
"""
import json
import os
import platform
import sys
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer


def probe():
    info = {
        'ok': True,
        'python': sys.version,
        'executable': sys.executable,
        'cwd': os.getcwd(),
        'platform': platform.platform(),
        'env_PORT': os.environ.get('PORT', ''),
        'env_HOME': os.environ.get('HOME', ''),
    }

    # 容器内真实目录结构
    info['root_listing'] = sorted(os.listdir('/'))[:30]

    # /data 可写性（官方文档：程序内路径是 /data）
    checks = {}
    for p in ('/data', '/app', '/tmp'):
        try:
            checks[p] = {'exists': os.path.isdir(p), 'writable': os.access(p, os.W_OK)}
            if os.path.isdir(p):
                checks[p]['entries'] = sorted(os.listdir(p))[:15]
        except Exception as e:
            checks[p] = 'ERR: %s' % e
    info['dirs'] = checks

    # /data 真实写测试
    try:
        fp = '/data/__probe.txt'
        with open(fp, 'w') as f:
            f.write('probe-v2')
        info['write_data'] = 'OK (%d B)' % os.path.getsize(fp)
        os.remove(fp)
    except Exception as e:
        info['write_data'] = 'FAIL: %s' % e

    # sqlite 在 /data 落盘
    try:
        import sqlite3
        fp = '/data/__probe.db'
        c = sqlite3.connect(fp)
        c.execute('CREATE TABLE IF NOT EXISTS t(a INTEGER)')
        c.execute('INSERT INTO t VALUES(1)')
        c.commit()
        n = c.execute('SELECT count(*) FROM t').fetchone()[0]
        c.close()
        info['sqlite_in_data'] = 'OK (rows=%d)' % n
        os.remove(fp)
    except Exception as e:
        info['sqlite_in_data'] = 'FAIL: %s' % e

    # 标准库能力（不依赖第三方包也能跑的）
    std = {}
    for m in ('sqlite3', 'http.server', 'json', 'urllib.request', 'base64',
              'hashlib', 'threading', 'socketserver', 'wsgiref.simple_server', 'shutil',
              'html', 'mimetypes', 'datetime', 'uuid'):
        try:
            __import__(m)
            std[m] = 'OK'
        except Exception as e:
            std[m] = 'MISSING (%s)' % type(e).__name__
    info['stdlib'] = std

    # 第三方包（预期全缺）
    third = {}
    for m in ('flask', 'requests', 'PIL', 'numpy', 'openai', 'vosk'):
        try:
            __import__(m)
            third[m] = 'OK'
        except Exception as e:
            third[m] = 'MISSING (%s)' % type(e).__name__
    info['thirdparty'] = third

    # 资源限制
    try:
        import resource
        info['limits'] = {
            'maxrss_mb': resource.getrlimit(resource.RLIMIT_AS)[0] // (1024 * 1024)
            if resource.getrlimit(resource.RLIMIT_AS)[0] > 0 else 'unlimited',
            'nproc': resource.getrlimit(resource.RLIMIT_NPROC)[0],
        }
    except Exception as e:
        info['limits'] = 'ERR: %s' % e

    # 内存
    try:
        with open('/proc/meminfo') as f:
            for line in f:
                if line.startswith('MemTotal'):
                    info['memtotal'] = line.strip()
                    break
    except Exception:
        pass

    return info


class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False, indent=2).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            if self.path.rstrip('/').endswith('probe'):
                self._send(probe())
            else:
                self._send({'ok': True, 'hint': 'GET probe'})
        except Exception:
            self._send({'ok': False, 'error': traceback.format_exc()[-1200:]}, 500)

    def log_message(self, fmt, *args):
        sys.stderr.write('[probe2] ' + (fmt % args) + '\n')


if __name__ == '__main__':
    port = int(os.environ.get('PORT', '8000'))
    sys.stderr.write('[probe2] 0.0.0.0:%d\n' % port)
    HTTPServer(('0.0.0.0', port), Handler).serve_forever()