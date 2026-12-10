# -*- coding: utf-8 -*-
"""stdcompanion.py —— 平台缺失第三方库时的纯标准库替身

为什么需要这个文件
------------------
平台实测（evidence/week01/vps_probe_env_v2_20261210.json）：Python 3.12.16，
`flask / requests / dotenv / PIL / openai / numpy / vosk` **全部 MISSING**，
且官方明确「不在服务器执行 pip install」。

`miniweb.py` 解决了 flask；但原 `app.py` 里还有两行 import 会直接抛
`ModuleNotFoundError` 把进程打死（2026-12-10 在平台上真的崩在这里）：

    src/app.py:14   import requests
    src/app.py:29   from dotenv import load_dotenv

本文件提供这两个模块的**最小可用替身**，只实现 app.py 真正用到的部分：
  · requests   —— app.py 里**一次都没调用**（grep 只有第 14 行那个 import）。
                 真要用时走标准库 urllib，行为等价，不假装成功。
  · dotenv     —— load_dotenv() 在平台上是**空操作**：平台没有 .env 文件，
                 所有配置都来自环境变量。这一点必须在日志里说清楚，
                 不能让读者以为读到了某个配置文件。

PIL / openai / numpy / vosk 不用替身：
  · PIL     app.py:1434 是函数内 `from PIL import Image` + `try/except`，
            缺了只会打一条 warning 并按原图发送，功能降级但不崩。
  · openai  app.py:46 是 `try/except` 包住的，缺了就走既有规则引擎分支。
  · numpy/vosk 本文件的 app.py 里根本没用。
硬造替身反而会把「没有」伪装成「有」，所以这里不做。
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


# ══════════════════════════════════════════════════════════
# requests 替身
# ══════════════════════════════════════════════════════════


class _Resp:
    """对齐 requests.Response 最常用的几个属性。"""

    def __init__(self, status_code, content, headers, url):
        self.status_code = status_code
        self.content = content
        self.headers = headers
        self.url = url
        self.encoding = 'utf-8'
        self.reason = ''

    @property
    def text(self):
        return self.content.decode(self.encoding, 'replace')

    @property
    def ok(self):
        return self.status_code < 400

    def json(self, **kw):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError('HTTP %d for %s' % (self.status_code, self.url))

    def __repr__(self):
        return '<Response [%d]>' % self.status_code


def _request(method, url, params=None, data=None, headers=None,
             timeout=30, **kw):
    """requests 的调用约定里 body 参数叫 `json=`，但 `json` 是本模块的模块名，
    不能直接当形参（会遮蔽）。所以从 **kw 里取，别名 json_body 也一并支持。
    2026-12-10 踩过：形参写成 json_body，调用方写 json=... 会被 **kw 吞掉，
    服务端收到的 body 是空的——测试一眼看不出，只有断言 JSON 内容时才暴露。
    """
    json_payload = kw.pop('json_body', None)
    if 'json' in kw:
        json_payload = kw.pop('json')
    _request.last_ignored = kw      # 保留未识别参数，便于排查，不静默丢弃给个句柄
    if params:
        sep = '&' if urllib.parse.urlparse(url).query else '?'
        url = url + sep + urllib.parse.urlencode(params, doseq=True)
    body = None
    hdrs = dict(headers or {})
    if json_payload is not None:
        body = json.dumps(json_payload).encode('utf-8')
        hdrs['Content-Type'] = 'application/json'
    elif data is not None:
        if isinstance(data, dict):
            body = urllib.parse.urlencode(data).encode('utf-8')
            hdrs.setdefault('Content-Type', 'application/x-www-form-urlencoded')
        elif isinstance(data, str):
            body = data.encode('utf-8')
        else:
            body = data
    req = urllib.request.Request(url, data=body, method=method.upper(), headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            return _Resp(f.status, f.read(), dict(f.headers), url)
    except urllib.error.HTTPError as e:
        # 4xx/5xx 在 requests 里不算异常（除了 raise_for_status），这里保持一致
        return _Resp(e.code, e.read() or b'', dict(e.headers or {}), url)


def get(url, **kw):
    return _request('GET', url, **kw)


def post(url, **kw):
    return _request('POST', url, **kw)


def put(url, **kw):
    return _request('PUT', url, **kw)


def delete(url, **kw):
    return _request('DELETE', url, **kw)


def request(method, url, **kw):
    return _request(method, url, **kw)


# ══════════════════════════════════════════════════════════
# dotenv 替身
# ══════════════════════════════════════════════════════════


def load_dotenv(dotenv_path=None, **_ignored):
    """平台没有 .env 文件，这里如实返回 False（一个变量都没加载）。

    Windows 本机跑原版 Flask 时是真 dotenv，会读到 .env；
    这个替身只在平台/无 dotenv 环境里生效，行为差异会打印出来，不静默。
    """
    if dotenv_path and os.path.isfile(dotenv_path):
        n = 0
        with open(dotenv_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
                    n += 1
        return n > 0
    return False


def find_dotenv(**_ignored):
    return ''


def dotenv_values(dotenv_path=None, **_ignored):
    return {}


# ══════════════════════════════════════════════════════════
# 安装
# ══════════════════════════════════════════════════════════


def install(verbose=True):
    """把替身挂进 sys.modules，仅当原模块真的缺失时才挂。"""
    installed = []

    if 'requests' not in sys.modules:
        try:
            import requests  # noqa: F401
        except Exception:
            mod = type(sys)('requests')
            for _n in ('get', 'post', 'put', 'delete', 'request'):
                setattr(mod, _n, globals()[_n])
            # requests.Response 这个名字在大项目里常见，给个别名省得调用方踩空
            mod.Response = _Resp
            mod.exceptions = type(sys)('requests.exceptions')
            mod.exceptions.RequestException = Exception
            mod.exceptions.ConnectionError = ConnectionError
            mod.exceptions.Timeout = TimeoutError
            sys.modules['requests'] = mod
            installed.append('requests')

    if 'dotenv' not in sys.modules:
        try:
            import dotenv  # noqa: F401
        except Exception:
            mod = type(sys)('dotenv')
            mod.load_dotenv = load_dotenv
            mod.find_dotenv = find_dotenv
            mod.dotenv_values = dotenv_values
            sys.modules['dotenv'] = mod
            installed.append('dotenv')

    if verbose and installed:
        print('[stdcompanion] 平台缺依赖，已挂标准库替身: %s' % ', '.join(installed),
              flush=True)
        if 'dotenv' in installed:
            print('[stdcompanion] load_dotenv() 在平台上为空操作——平台没有 .env 文件，'
                  '全部配置来自环境变量', flush=True)
    return installed