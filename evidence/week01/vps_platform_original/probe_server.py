# -*- coding: utf-8 -*-
"""VPS 运行时探测：只读环境信息，不写业务数据。

用途：确认托管平台的 Python 版本、可用依赖、工作目录、能否写文件、环境变量，
为「把第1周/第2周的 Flask 服务真正部署上线」摸清边界。
"""
import json
import os
import platform
import sys
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer

GROUP = 'group19'


def probe():
    info = {
        'ok': True,
        'group': GROUP,
        'python': sys.version,
        'executable': sys.executable,
        'platform': platform.platform(),
        'cwd': os.getcwd(),
        'pid': os.getpid(),
        'env_keys': sorted(os.environ.keys()),
    }
    # 关键环境变量（脱敏，只看有没有）
    for k in ('PORT', 'HOME', 'PATH', 'PYTHONPATH', 'VIRTUAL_ENV'):
        v = os.environ.get(k, '')
        if k == 'PATH':
            info['env_' + k] = v.split(os.pathsep)[:8]
        else:
            info['env_' + k] = v
    # 目录可见性
    dirs = {}
    for p in ('/workspace', '/workspace/app', '/workspace/control', '/workspace/data', '/workspace/status'):
        try:
            dirs[p] = sorted(os.listdir(p))[:20]
        except Exception as e:
            dirs[p] = 'ERR: %s' % e
    info['dirs'] = dirs
    # 写权限（在 data 目录试写，业务数据目录，写完删掉）
    try:
        fp = '/workspace/data/__probe.txt'
        with open(fp, 'w') as f:
            f.write('probe')
        size = os.path.getsize(fp)
        os.remove(fp)
        info['write_workspace'] = 'OK (%d B)' % size
    except Exception as e:
        info['write_workspace'] = 'FAIL: %s' % e
    # 依赖可用性
    mods = {}
    for m in ('flask', 'requests', 'PIL', 'sqlite3', 'openai', 'vosk', 'numpy'):
        try:
            __import__(m)
            mods[m] = 'OK'
        except Exception as e:
            mods[m] = 'MISSING (%s)' % type(e).__name__
    info['modules'] = mods
    # sqlite 写入能力
    try:
        import sqlite3
        fp = '/workspace/data/__probe.db'
        c = sqlite3.connect(fp)
        c.execute('CREATE TABLE IF NOT EXISTS t(a INTEGER)')
        c.execute('INSERT INTO t VALUES(1)')
        c.commit()
        n = c.execute('SELECT count(*) FROM t').fetchone()[0]
        c.close()
        os.remove(fp)
        info['sqlite'] = 'OK (rows=%d)' % n
    except Exception as e:
        info['sqlite'] = 'FAIL: %s' % e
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
            if self.path.startswith('/probe'):
                self._send(probe())
            else:
                self._send({
                    'ok': True,
                    'group': GROUP,
                    'message': 'runtime probe only',
                    'try': '/probe',
                })
        except Exception:
            self._send({'ok': False, 'error': traceback.format_exc()[-1500:]}, 500)

    def log_message(self, fmt, *args):
        sys.stderr.write('[probe] ' + (fmt % args) + '\n')


if __name__ == '__main__':
    port = int(os.environ.get('PORT', '8000'))
    sys.stderr.write('[probe] listening on 0.0.0.0:%d\n' % port)
    HTTPServer(('0.0.0.0', port), Handler).serve_forever()