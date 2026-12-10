# -*- coding: utf-8 -*-
"""
miniweb.py —— 纯标准库实现的「Flask 最小兼容层」

为什么存在
----------
课程 VPS 平台实测（evidence/week01/vps_probe_env_v2_20261210.json）：
  · 有 Python 3.12.16、16 GB 内存、50 核 —— 跑完整控制台完全够
  · 但 **没有 flask / requests / PIL / openai / vosk / numpy**，而且**不执行 pip install**
  · 应用**不能主动访问外网**

所以「整个网页上不去」的真正原因不是算力，而是**缺 flask**。
本文件用 `http.server` + `json` 把 Flask 用到的那一小撮 API 补出来，
让 `app.py` **几乎不用改**就能原样跑起来：

    from miniweb import Flask, request, jsonify, render_template, send_from_directory

覆盖范围（只实现 app.py 真正用到的，不做通用框架）：
  路由：@app.route(path, methods=[...])，支持 <name> 与 <converter:name>（int/float/path/string）
  请求：request.args / get_json(silent=) / get_data() / headers / content_type /
        method / path / remote_addr / form / files
  响应：jsonify()（含中文不转义）、字符串、dict/list、bytes、
        (body, code) / (body, code, headers)，以及 Response 对象
  模板：render_template()（本项目模板只有 1 处 url_for，按相对路径替换）
  静态：send_from_directory() 与 /static/<path> 自动映射

刻意**不实现**：session、blueprint、before_request、Jinja 循环/条件（用不到）。
"""

import json
import mimetypes
import os
import posixpath
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

__all__ = ['Flask', 'request', 'jsonify', 'render_template', 'send_from_directory',
           'Response', 'abort', 'redirect']

# ══════════════════════════════════════════════════════════
# 响应对象
# ══════════════════════════════════════════════════════════


class Response:
    """最小的响应封装。app.py 里没有直接 new Response，但保留给返回值统一化用。"""

    def __init__(self, body=b'', status=200, headers=None, mimetype=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.body = body if isinstance(body, (bytes, bytearray)) else str(body).encode('utf-8')
        self.status = status
        self.headers = dict(headers or {})
        if mimetype:
            self.headers.setdefault('Content-Type', mimetype + '; charset=utf-8')
        else:
            self.headers.setdefault('Content-Type', 'text/html; charset=utf-8')


class _HTTPException(Exception):
    def __init__(self, code, description=''):
        self.code = code
        self.description = description
        super().__init__(description or str(code))


def abort(code, description=''):
    raise _HTTPException(code, description)


def redirect(location, code=302):
    return Response(b'', code, {'Location': location})


# ══════════════════════════════════════════════════════════
# 请求对象（线程内单例，靠 threading.local 隔离并发）
# ══════════════════════════════════════════════════════════


class MultiDict(dict):
    """模拟 werkzeug 的 MultiDict —— 只需要 app.py 用到的那点行为。

    2026-12-10 踩过：`request.args` 原先直接给的是普通 dict，结果
    `app.py:544  count = request.args.get('count', 100, type=int)`
    抛 `TypeError: dict.get() takes no keyword arguments`，`/api/history` 直接 500。
    普通 dict 的 get() 不接受 `type=` 这个关键字，必须自己实现。
    """

    def __init__(self, mapping=None):
        super().__init__()
        self._lists = {}
        if mapping:
            for k, v in dict(mapping).items():
                self[k] = v

    def __setitem__(self, key, value):
        self._lists[key] = value if isinstance(value, list) else [value]
        super().__setitem__(key, value[0] if isinstance(value, list) and value else value)

    def get(self, key, default=None, type=None):
        value = dict.get(self, key, None)
        if value is None:
            return default
        if type is None:
            return value
        try:
            return type(value)
        except (ValueError, TypeError):
            # Flask/werkzeug 的行为：类型转换失败时返回 default，不抛异常
            return default

    def getlist(self, key):
        return list(self._lists.get(key, []))


class _Request:
    def __init__(self):
        self._reset()

    def _reset(self):
        self.method = 'GET'
        self.path = '/'
        self.args = MultiDict()
        self.headers = {}
        self.remote_addr = ''
        self.content_type = ''
        self.query_string = b''
        self._raw_body = b''
        self._json = None
        self._json_parsed = False
        self._form = None
        self._files = None

    # —— 以下是 app.py 用到的 API ——
    def get_data(self, cache=True):
        return self._raw_body

    def get_json(self, silent=False, force=False):
        if not self._json_parsed:
            self._json_parsed = True
            try:
                if self._raw_body:
                    self._json = json.loads(self._raw_body.decode('utf-8', 'replace'))
                else:
                    self._json = None
            except Exception:
                self._json = None
                if not silent:
                    raise
        return self._json

    @property
    def form(self):
        """仅解析 application/x-www-form-urlencoded；multipart 不解析（用不到）。"""
        if self._form is None:
            self._form = MultiDict()
            if 'application/x-www-form-urlencoded' in (self.content_type or ''):
                raw = self._raw_body.decode('utf-8', 'replace')
                for k, v in parse_qs(raw, keep_blank_values=True).items():
                    self._form[k] = v[0] if len(v) == 1 else v
        return self._form

    @property
    def files(self):
        # app.py 上传图片走的是 request.get_data()（Content-Type: image/jpeg），不用 files
        if self._files is None:
            self._files = {}
        return self._files


_tls = threading.local()


class _EmptyRequest(_Request):
    def __init__(self):
        self._reset()


_EMPTY_REQ = _EmptyRequest()


class _RequestProxy:
    """`request` 在 Flask 里是个"随上下文变化"的代理对象。

    2026-12-10 踩过的坑：一开始把 `request` 写成模块级单例，`_dispatch` 里另建一个
    `_Request()` 塞进 threading.local —— 结果 `app.py` 里 `request.headers.get(...)`
    读的仍是那个**从未被赋值**的单例，`headers` 永远为空，导入接口一直报 "bad token"。
    现在改成代理：所有属性访问都转发到当前线程的 `_tls.req`。
    """

    def _cur(self):
        rq = getattr(_tls, 'req', None)
        if rq is None:
            # 没有请求上下文时（如路由外的调用）给一个空对象，避免 AttributeError
            return _EMPTY_REQ
        return rq

    def __getattr__(self, item):
        return getattr(self._cur(), item)

    def __setattr__(self, key, value):
        setattr(self._cur(), key, value)

    def __bool__(self):
        return getattr(_tls, 'req', None) is not None


request = _RequestProxy()


# ══════════════════════════════════════════════════════════
# jsonify：中文不转义（与 Flask 默认不同，但更适合本项目的日志/调试阅读）
# ══════════════════════════════════════════════════════════


def jsonify(*args, **kwargs):
    if args and kwargs:
        raise TypeError('jsonify() 不能同时接受位置参数和关键字参数')
    if len(args) == 1:
        payload = args[0]
    elif len(args) > 1:
        payload = list(args)
    else:
        payload = kwargs
    body = json.dumps(payload, ensure_ascii=False, default=str)
    return Response(body, 200, {'Content-Type': 'application/json; charset=utf-8'})


# ══════════════════════════════════════════════════════════
# 路由编译：<int:rid> / <rid> 等
# ══════════════════════════════════════════════════════════

_CONVERTERS = {
    'int': (r'-?\d+', int),
    'float': (r'-?\d+\.\d+', float),
    'path': (r'[^/].*?', str),
    'string': (r'[^/]+', str),
    'default': (r'[^/]+', str),
}


def _compile_rule(rule):
    """把 /api/request_status/<request_id> 变成 (regex, [names, converters])。"""
    import re
    names, convs = [], []
    out = ['^']
    i = 0
    while i < len(rule):
        ch = rule[i]
        if ch == '<':
            j = rule.index('>', i)
            token = rule[i + 1:j]
            if ':' in token:
                cname, var = token.split(':', 1)
            else:
                cname, var = 'default', token
            pattern, conv = _CONVERTERS.get(cname, _CONVERTERS['default'])
            out.append('(' + pattern + ')')
            names.append(var)
            convs.append(conv)
            i = j + 1
        else:
            out.append(re.escape(ch))
            i += 1
    out.append('/?$')
    return re.compile(''.join(out)), names, convs


# ══════════════════════════════════════════════════════════
# Flask 替身
# ══════════════════════════════════════════════════════════


class Flask:
    def __init__(self, import_name, static_folder='static', static_url_path='/static',
                 template_folder='templates'):
        # import_name 是模块名（如 '__main__'），转成该模块所在目录
        import sys
        mod = sys.modules.get(import_name)
        base = os.path.dirname(os.path.abspath(getattr(mod, '__file__', '.'))) if mod else os.getcwd()
        self.root_path = base
        self.static_folder = os.path.join(base, static_folder)
        self.static_url_path = (static_url_path or '/static').rstrip('/')
        self.template_folder = os.path.join(base, template_folder)
        self._routes = []          # [(methods_set, regex, names, convs, view, rule)]
        self._before = []
        self._after = []
        self._lock = threading.RLock()

    # —— 钩子（app.py 用了 before_request 做访问日志、after_request 占位）——
    def before_request(self, fn):
        self._before.append(fn)
        return fn

    def after_request(self, fn):
        self._after.append(fn)
        return fn

    def teardown_request(self, fn):
        return fn

    def context_processor(self, fn):
        return fn

    def errorhandler(self, *_a, **_k):
        def deco(fn):
            return fn
        return deco

    # —— 路由注册 ——
    def route(self, rule, methods=None, **_ignored):
        def deco(fn):
            self.add_url_rule(rule, methods=methods, view_func=fn)
            return fn
        return deco

    def add_url_rule(self, rule, methods=None, view_func=None, **_ignored):
        methods = set(m.upper() for m in (methods or ['GET']))
        if 'GET' in methods:
            methods.add('HEAD')
        regex, names, convs = _compile_rule(rule)
        with self._lock:
            # 静态目录自动挂载一次即可
            self._routes.append((methods, regex, names, convs, view_func, rule))

    # —— 匹配 ——
    def _match(self, method, path):
        path_matched_but_wrong_method = False
        for methods, regex, names, convs, view, rule in self._routes:
            m = regex.match(path)
            if not m:
                continue
            if method not in methods:
                path_matched_but_wrong_method = True
                continue
            kwargs = {}
            for idx, (nm, conv) in enumerate(zip(names, convs)):
                raw = unquote(m.group(idx + 1))
                try:
                    kwargs[nm] = conv(raw)
                except Exception:
                    kwargs[nm] = raw
            return view, kwargs
        if path_matched_but_wrong_method:
            raise _HTTPException(405, 'Method Not Allowed')
        return None, None

    # —— 静态文件 ——
    def _serve_static(self, path):
        rel = path[len(self.static_url_path):].lstrip('/')
        return send_from_directory(self.static_folder, rel)

    # —— 分发 ——
    def _dispatch(self, method, raw_path, environ):
        parsed = urlparse(raw_path)
        path = parsed.path or '/'
        qs = parse_qs(parsed.query, keep_blank_values=True)

        rq = _Request()
        rq.method = method
        rq.path = path
        rq.args = MultiDict({k: (v[0] if len(v) == 1 else v) for k, v in qs.items()})
        rq.headers = {k: v for k, v in environ.get('headers', {}).items()}
        rq.remote_addr = environ.get('client', '')
        rq.content_type = rq.headers.get('Content-Type', '') or rq.headers.get('content-type', '')
        rq._raw_body = environ.get('body', b'')
        rq.query_string = (parsed.query or '').encode('utf-8')
        _tls.req = rq

        # before_request 钩子（app.py 用它打访问日志）
        try:
            for fn in list(self._before):
                try:
                    fn()
                except Exception:
                    # 钩子挂了不该把整个请求打死，但要留痕
                    print('[miniweb] before_request hook error:\n' + traceback.format_exc(), flush=True)
        except Exception:
            pass

        try:
            if path.startswith(self.static_url_path + '/'):
                resp = self._serve_static(path)
            else:
                view, kwargs = self._match(method, path)
                if view is None:
                    resp = Response('404 Not Found: ' + path, 404,
                                    {'Content-Type': 'text/plain; charset=utf-8'})
                else:
                    resp = _normalize(view(**kwargs))

            # after_request 钩子（原样返回 response 即可）
            for fn in list(self._after):
                try:
                    out = fn(resp)
                    if isinstance(out, Response):
                        resp = out
                except Exception:
                    print('[miniweb] after_request hook error:\n' + traceback.format_exc(), flush=True)
            return resp
        except _HTTPException as e:
            return Response('%d %s' % (e.code, e.description or ''), e.code,
                            {'Content-Type': 'text/plain; charset=utf-8'})
        except Exception:
            tb = traceback.format_exc()
            try:
                print('[miniweb] 500 on %s %s\n%s' % (method, path, tb), flush=True)
            except Exception:
                pass
            return Response('500 Internal Server Error\n' + tb, 500,
                            {'Content-Type': 'text/plain; charset=utf-8'})
        finally:
            _tls.req = None

    # —— 与 Flask 同名，便于 app.py 末尾原样调用 ——
    def run(self, host='0.0.0.0', port=5000, debug=False, threaded=True, **_ignored):
        handler = _make_handler(self)
        httpd = ThreadingHTTPServer((host, int(port)), handler)
        httpd.daemon_threads = True
        print('[miniweb] serving on http://%s:%d  (routes=%d)' % (host, int(port), len(self._routes)),
              flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
        return httpd

    # 便于自检
    def url_map(self):
        return [(sorted(m), r) for m, _rx, _n, _c, _v, r in self._routes]


def _normalize(result):
    """把视图返回值统一成 Response。"""
    if isinstance(result, Response):
        return result
    if isinstance(result, tuple):
        body = result[0]
        status = result[1] if len(result) > 1 else 200
        headers = result[2] if len(result) > 2 else None
        r = _normalize(body)
        r.status = int(status)
        if headers:
            r.headers.update(dict(headers))
        return r
    if isinstance(result, (dict, list)):
        return jsonify(result)
    if isinstance(result, bytes):
        return Response(result, 200, {'Content-Type': 'application/octet-stream'})
    if result is None:
        return Response(b'', 204)
    return Response(str(result), 200, {'Content-Type': 'text/html; charset=utf-8'})


def _make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        server_version = 'miniweb/1.0'

        def log_message(self, fmt, *a):
            # 平台日志里保留访问记录，格式与 werkzeug 接近，便于和 Flask 版对照
            try:
                print('[miniweb] %s - %s' % (self.address_string(), fmt % a), flush=True)
            except Exception:
                pass

        def _handle(self, method):
            length = int(self.headers.get('Content-Length') or 0)
            body = self.rfile.read(length) if length else b''
            environ = {
                'headers': {k: v for k, v in self.headers.items()},
                'body': body,
                'client': self.client_address[0] if self.client_address else '',
            }
            resp = app._dispatch(method, self.path, environ)
            self.send_response(resp.status)
            sent_len = False
            for k, v in resp.headers.items():
                if k.lower() == 'content-length':
                    sent_len = True
                self.send_header(k, v)
            if not sent_len:
                self.send_header('Content-Length', str(len(resp.body)))
            self.end_headers()
            if method != 'HEAD':
                try:
                    self.wfile.write(resp.body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def do_GET(self):
            self._handle('GET')

        def do_HEAD(self):
            self._handle('HEAD')

        def do_POST(self):
            self._handle('POST')

        def do_PUT(self):
            self._handle('PUT')

        def do_DELETE(self):
            self._handle('DELETE')

        def do_OPTIONS(self):
            self._handle('OPTIONS')

    return Handler


# ══════════════════════════════════════════════════════════
# 模板 / 静态文件
# ══════════════════════════════════════════════════════════


def render_template(template_name, **context):
    """本项目模板是纯静态 HTML，唯一动态点是 {{ url_for('static', filename='x') }}。

    平台硬约束要求用**相对路径**（页面在 /groups/<账号>/ 子路径下），
    所以这里直接把 url_for('static', filename=...) 换成 'static/...'。
    """
    import re
    import sys
    # 找到调用方模块所在目录的 templates/
    caller = sys._getframe(1)
    base = os.path.dirname(os.path.abspath(caller.f_globals.get('__file__', '.')))
    path = os.path.join(base, 'templates', template_name)
    with open(path, 'r', encoding='utf-8') as f:
        html = f.read()

    def _url_for_static(m):
        return 'static/' + m.group(1).lstrip('/')

    html = re.sub(r"\{\{\s*url_for\(\s*['\"]static['\"]\s*,\s*filename\s*=\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}",
                  _url_for_static, html)

    # ② 前端代码里的 '/api/xxx' 是**以 / 开头的绝对路径**，部署到
    #    /groups/linsufan/ 之后会打到平台根 http://123.58.43.162/api/xxx → 404。
    #    平台官方要求「资源和 API 使用相对路径，不能直接写 /api/...」。
    #    2026-12-10 实测：页面骨架能出来，但 25 个 fetch 全 404/401，图表一片空白。
    #    这里只改「引号紧跟 /api/」这种字面量，不碰注释和其它绝对路径，改动可控。
    html = re.sub(r"(['\"`])/api/", r"\1api/", html)

    # 兜底：还有别的 {{ ... }} 就按 context 简单替换，替换不了则原样留下（便于发现）
    for k, v in context.items():
        html = html.replace('{{ ' + k + ' }}', str(v)).replace('{{' + k + '}}', str(v))
    return Response(html, 200, {'Content-Type': 'text/html; charset=utf-8'})


def send_from_directory(directory, filename, **_ignored):
    # 防目录穿越
    safe = posixpath.normpath('/' + str(filename)).lstrip('/')
    full = os.path.join(directory, safe)
    real_dir = os.path.abspath(directory)
    real_full = os.path.abspath(full)
    if not real_full.startswith(real_dir + os.sep) and real_full != real_dir:
        raise _HTTPException(404, 'Not Found')
    if not os.path.isfile(real_full):
        raise _HTTPException(404, 'Not Found: ' + safe)
    mime, _ = mimetypes.guess_type(real_full)
    with open(real_full, 'rb') as f:
        data = f.read()
    return Response(data, 200, {
        'Content-Type': (mime or 'application/octet-stream') + ('; charset=utf-8' if (mime or '').startswith('text/') else ''),
        'Cache-Control': 'public, max-age=3600',
    })