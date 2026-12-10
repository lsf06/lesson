# -*- coding: utf-8 -*-
"""selftest_shims.py —— 在「假装什么都没装」的环境里验证替身确实能顶住

为什么要这么测
--------------
本机（Python310）装有 flask / requests / dotenv / PIL，直接跑 server.py
永远走不到替身分支——那等于没测。所以这里用 `sys.modules` 屏蔽原模块、
再用 `-S` 式的干净 import 环境模拟平台：Python 3.12 只有标准库。

测的是三件事：
  1. 平台式缺依赖下，`import app` 里那两条 import 不再抛 ModuleNotFoundError；
  2. dotenv 替身如实返回 False（不假装读到了 .env）；
  3. requests 替身能真的发 HTTP（用本地 miniweb 起一个服务当靶子）。
"""

import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

fail = []
ok = []


def chk(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(('  OK  ' if cond else '  FAIL') + '  ' + name +
          ('' if cond else '  << ' + str(detail)[:200]))


# ── 0. 先故意把原模块从能见范围里摘掉，模拟平台 ──
for _m in ('requests', 'dotenv', 'dotenv.main'):
    sys.modules.pop(_m, None)

# 用一个假的 meta_path 拦掉真实 import，让 import requests 真的失败
import importlib.abc
import importlib.machinery


class _BlockReal(importlib.abc.MetaPathFinder):
    BLOCK = {'requests', 'dotenv'}

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in self.BLOCK:
            raise ImportError('blocked by selftest: %s' % fullname)
        return None


_blocker = _BlockReal()
sys.meta_path.insert(0, _blocker)

import stdcompanion  # noqa: E402

shimmed = stdcompanion.install(verbose=True)
chk('缺依赖时 install() 报告装了替身', set(shimmed) == {'requests', 'dotenv'}, shimmed)

# 替身挂上后必须能从 sys.modules 拿到（meta_path 已经拦不住，因为不再走 import 流程）
import requests as _rq  # noqa: E402
import dotenv as _de  # noqa: E402

chk('requests 替身已就位', hasattr(_rq, 'get') and hasattr(_rq, 'post'))
chk('dotenv 替身已就位', hasattr(_de, 'load_dotenv'))

# ── 1. dotenv 必须如实说"什么都没读到" ──
res = _de.load_dotenv()
chk('load_dotenv() 在无 .env 时返回 False（不假装）', res is False, res)
chk('dotenv_values() 返回空 dict', _de.dotenv_values() == {})

# ── 2. requests 替身真的能发 HTTP ──
sys.path.insert(0, HERE)
import miniweb  # noqa: E402

app = miniweb.Flask(__name__)


@app.route('/ping')
def _ping():
    return miniweb.jsonify({'ok': True, 'msg': '你好'})


@app.route('/echo', methods=['POST'])
def _echo():
    data = miniweb.request.get_json(silent=True) or {}
    return miniweb.jsonify({'got': data})


srv = miniweb.ThreadingHTTPServer(('127.0.0.1', 0), miniweb._make_handler(app))
port = srv.server_address[1]
th = threading.Thread(target=srv.serve_forever, daemon=True)
th.start()
time.sleep(0.4)

try:
    r = _rq.get('http://127.0.0.1:%d/ping' % port, timeout=5)
    chk('替身 GET 拿到 200', r.status_code == 200, r.status_code)
    chk('替身 .json() 能解析', r.json().get('ok') is True, r.text[:120])
    chk('替身中文不乱码', '你好' in r.text, r.text[:120])

    r2 = _rq.post('http://127.0.0.1:%d/echo' % port, json={'a': 1}, timeout=5)
    chk('替身 POST json= 能发出去', r2.json().get('got') == {'a': 1}, r2.text[:160])

    r3 = _rq.get('http://127.0.0.1:%d/nope' % port, timeout=5)
    chk('替身 4xx 不抛异常（与 requests 一致）', r3.status_code == 404, r3.status_code)
finally:
    srv.shutdown()

# ── 3. 关键：在缺依赖环境里真能 import app.py ──
# 注意：必须和 server.py 一样先把 flask 换成 miniweb，否则会用到本机真实 flask，
# 测出来的 url_map 等行为与平台不一致（本机 flask 的 url_map 是属性，miniweb 是方法）。
sys.modules['flask'] = miniweb
src = os.path.join(HERE, 'src')
saved_cwd = os.getcwd()
os.chdir(src)
sys.path.insert(0, src)
try:
    import app as appmod  # noqa: E402
    chk('src/app.py 能 import（不再 ModuleNotFoundError）', True)
    chk('app 对象已创建', hasattr(appmod, 'app'))
    _n = len(appmod.app.url_map())
    chk('路由数 >= 30', _n >= 30, _n)
finally:
    os.chdir(saved_cwd)

print()
print('通过 %d 项，失败 %d 项' % (len(ok), len(fail)))
sys.exit(1 if fail else 0)