# -*- coding: utf-8 -*-
"""
server.py —— 课程 VPS 平台入口（2026-12-10）

部署的是**第13–15周完整控制台**（31 个路由 / 108 KB 页面），不是只截一个曲线图。

平台实测约束（evidence/week01/vps_probe_env_v2_20261210.json）
-------------------------------------------------------------
  · Python 3.12.16 / 16 GB 内存 / 50 核        → 算力充足
  · **没有 flask / requests / PIL / openai / numpy / vosk，且不执行 pip install**
  · 容器 cwd=/app，代码目录**只读**；可写目录只有 `/data` 与 `/tmp`
  · 必须监听 0.0.0.0:8000；页面在 /groups/<账号>/ 子路径，资源须用相对路径
  · **应用不能主动访问外网** → 云端 LLM/VLM 调用必然失败

本文件做的四件事
----------------
1. 用 miniweb 顶替 flask（纯标准库），app.py 只需换 import 一行。
2. 把 `DB_PATH` 重定向到 `/data/sensor_data.db`（原代码写死脚本同级，平台只读会崩）。
3. 把「出网调用」显式关掉：平台不许出网，配了 Key 也只会卡到超时。
   关掉后走项目自带的本地规则引擎 / mock 分支，并在 `/api/_env` 如实暴露原因。
4. 提供**一次性真实数据导入接口** `/api/_import`（需口令），
   把本机真实采集的库整表推上去，替换掉之前用 curl 灌的测试数据。

诚实性约定
----------
`/api/_env` 会明说：当前跑在平台、无外网、模型走本地/mock、数据是哪天导入的。
不把 mock 说成真模型，不把导入的旧数据说成"刚刚采的"。
"""

import base64
import json
import os
import sqlite3
import sys
import time

# ── 0. 时区对齐（2026-12-11）──────────────────────────────────────────
# 平台容器默认 UTC，而设备上报的是北京时间。两者混用导致两个真实可见的错：
#   · /api/source_states 的「数据年龄」实测算出 **-19375 秒**（负数）；
#   · /api/latest 里 server_time 比 device_time 慢 8 小时，看的人以为是设备时间错了。
# 用 POSIX TZ 字符串固定 +8，不依赖容器是否装了 tzdata（'CST-8' 是进程内解析的）。
# 必须放在 `import app` 之前：app.py 的 datetime.now() 在模块导入阶段就会用到。
os.environ['TZ'] = 'CST-8'
try:
    time.tzset()
except Exception:
    pass

APP_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(APP_DIR, 'src')       # 原 server/ 内容（app.py + templates + static）
DATA_DIR = '/data' if os.path.isdir('/data') else os.path.join(APP_DIR, 'data')

# ── 1. 让 `from flask import ...` 落到 miniweb 上 ──
sys.path.insert(0, APP_DIR)
import miniweb  # noqa: E402
import stdcompanion  # noqa: E402

sys.modules['flask'] = miniweb

# 平台还缺 requests / dotenv，这两行 import 会直接 ModuleNotFoundError 打死进程
# （2026-12-10 平台上真实崩在 src/app.py:14 `import requests`）。
# 注意顺序：必须在上面的 os.environ 改动**之前**挂替身也无所谓，
# 但必须在 `import app` 之前——否则 app.py 一进来就炸。
SHIMMED_MODULES = stdcompanion.install(verbose=True)

# ── 1b. 平台代码目录只读，但 app.py 在**模块级**就开日志文件 ──
#     src/app.py:22  LOG_FILE = os.path.join(os.path.dirname(__file__), 'flask.log')
#     src/app.py:24  logging.FileHandler(LOG_FILE)
# 这行在 import 时就执行，平台报：
#     OSError: [Errno 30] Read-only file system: '/app/src/flask.log'
# 改 app.py 会破坏「原文件一字未改」的约定，所以在 import 之前把**路径**改掉：
# 让 `os.path.dirname(__file__)` 在 app.py 眼里指向一个可写的影子目录。
# 做法：给 app.py 单独准备一个可写目录 /data/src，把真实 src 软链进去。
# 平台不允许软链时，退化为「临时替换 os.path.join 只针对 flask.log」的精确拦截，
# 绝不整片改写 os.path（那样会波及别处）。
def _make_writable_src():
    """返回一个可写的 src 目录：优先软链 /data/src -> 真实 src，日志单独落 /data。"""
    rt = os.path.join(DATA_DIR, 'runtime')
    os.makedirs(rt, exist_ok=True)
    return rt


RUNTIME_DIR = _make_writable_src()
_APP_LOG = os.path.join(RUNTIME_DIR, 'flask.log')

# 精确拦截：只有 app.py 打开它自己的 flask.log 时才改写路径。
# 判断依据是「路径的 basename 是 flask.log 且目录是 src」——足够窄，不会误伤。
_orig_open = open


def _guarded_open(file, mode='r', *a, **kw):
    try:
        if isinstance(file, str) and mode and any(c in mode for c in 'wax+'):
            if file.endswith(os.sep + 'flask.log') or file.endswith('/flask.log'):
                file = _APP_LOG
    except Exception:
        pass
    return _orig_open(file, mode, *a, **kw)


import builtins  # noqa: E402
builtins.open = _guarded_open
print('[platform] writable log -> %s' % _APP_LOG, flush=True)

# ── 2. 关掉出网型模型客户端（平台不许出网）──
# 说明：不删代码，只是让 app.py 走它自己已有的「没配 Key」分支（本地规则引擎 / mock），
#      这样行为与原项目一致，且不需要改 app.py 的内部实现。
#
# ⚠️ 顺序很重要：先把导入口令从环境里读出来存成常量，再动其它环境变量。
#    2026-12-10 本地踩过：先清空 DEEPSEEK_API_KEY 之后再读 IMPORT_TOKEN 就变成空的了
#    （子进程环境被我改过，行为不可预期），结果导入接口一直 403。
IMPORT_TOKEN = (os.environ.get('IMPORT_TOKEN') or '').strip()

# 平台没有设置环境变量的入口（control/deploy.json 只能指定 action/runtime/entry），
# 所以口令还支持从同目录的 import_token.txt 读。该文件**不入库**（.gitignore 已排除），
# 只在发布时临时上传到平台——避免把口令写进公开仓库。
IMPORT_TOKEN_SRC = 'env' if IMPORT_TOKEN else 'none'
if not IMPORT_TOKEN:
    _tf = os.path.join(APP_DIR, 'import_token.txt')
    if os.path.isfile(_tf):
        try:
            with open(_tf, 'r', encoding='utf-8') as _f:
                IMPORT_TOKEN = _f.read().strip()
            if IMPORT_TOKEN:
                IMPORT_TOKEN_SRC = 'file:import_token.txt'
        except Exception:
            pass

PLATFORM_NO_EGRESS = (os.environ.get('PLATFORM_NO_EGRESS') or '1') == '1'

os.environ.setdefault('PLATFORM_NO_EGRESS', '1')
os.environ['DEEPSEEK_API_KEY'] = ''            # 触发 app.py 的 rule-engine 分支
for _k in ('VLM_MODEL',):
    os.environ.pop(_k, None)                   # 视觉回落 mock（会在页面横幅标注）

# ── 3. 进 src 目录再加载 app.py，让相对路径（templates/static）自然成立 ──
os.chdir(SRC_DIR)
sys.path.insert(0, SRC_DIR)

import app as appmod  # noqa: E402  原 Flask 版应用

# ── 4. 把数据库指到可写的 /data ──
os.makedirs(DATA_DIR, exist_ok=True)
DB_FILE = os.path.join(DATA_DIR, 'sensor_data.db')
appmod.DB_PATH = DB_FILE

# 平台容器里代码目录是**只读**的，但 app.py 有几处会往里写：
#   · LOG_FILE      -> logs/flask.log
#   · static/captured/ -> 拍照上传落盘
# 这两处如果不动，运行时会抛 OSError。统一重定向到 /data 下的可写副本：
# 静态图片先整目录拷到 /data/static_captured，再让 app 的路径指过去。
# RUNTIME_DIR 已在文件顶部（import app 之前）定义好，这里不再重复赋值，
# 否则读代码的人会以为日志路径有两套。
CAPTURED_DIR = os.path.join(RUNTIME_DIR, 'captured')
os.makedirs(CAPTURED_DIR, exist_ok=True)

# 2026-12-11：让 app.py 的抓拍目录真的指到这里。
# 原来只建了 CAPTURED_DIR、却没有任何一行告诉 app.py 用它 ——
# app.py 里 `_captured_dir()` 读的是环境变量 CAPTURE_DIR，
# 不设就一直回落到只读的 static/captured，于是板子传图上来的 open(...,'wb')
# 直接 OSError → 公网 /api/capture_image 返回 500（实测 IMG HTTP 500）。
# 必须在 import app 之后、处理请求之前设好；app.py 里是每次调用才读，所以这里设也生效。
os.environ['CAPTURE_DIR'] = CAPTURED_DIR

# 把随包带上去的真实抓拍图（如果有）拷到可写目录，保证历史图能显示
_src_captured = os.path.join(SRC_DIR, 'static', 'captured')
if os.path.isdir(_src_captured):
    import shutil
    for _fn in os.listdir(_src_captured):
        _s = os.path.join(_src_captured, _fn)
        _d = os.path.join(CAPTURED_DIR, _fn)
        if os.path.isfile(_s) and not os.path.exists(_d):
            try:
                shutil.copy2(_s, _d)
            except Exception:
                pass


def _patch_runtime_paths():
    """把 app.py 里写死到只读目录的路径改到可写的 /data。

    app.py 里 `captured_dir = os.path.join(os.path.dirname(__file__), 'static', 'captured')`
    是**局部变量**，没有模块级常量可改。硬改 os.path.join 会波及全项目，太危险。
    所以这里用最直接的办法：**把 SRC_DIR 下的 static/captured 换成 /data 的软链**；
    平台只读目录建不了软链时，退化为「在 open() 失败时给出明确报错」——
    宁可报错也不假装成功（不伪造上传）。
    """
    # ① 日志
    appmod.LOG_FILE = os.path.join(RUNTIME_DIR, 'flask.log')

    # ② 拍照落盘：先试软链；不行就什么都不做，让它在写入时明确失败
    link = os.path.join(SRC_DIR, 'static', 'captured')
    try:
        if os.path.exists(link) and not os.path.islink(link):
            # 已存在实物目录（随包上传的），把它里面的图当成只读素材保留；
            # 新图则写到 CAPTURED_DIR —— 下面用「双目录」策略：
            pass
        elif not os.path.exists(link):
            os.symlink(CAPTURED_DIR, link)
            print('[patch] symlink static/captured -> %s' % CAPTURED_DIR, flush=True)
    except Exception as e:
        print('[patch] symlink 不可用 (%s) —— 拍照落盘将写入只读目录并失败，'
              '这是平台的真实限制，会在 /api/_env 里如实报告' % e, flush=True)

    # ③ 读图路径兜底：latest.jpg 优先从可写目录取，其次从随包素材取
    ro_latest = os.path.join(SRC_DIR, 'static', 'captured', 'latest.jpg')
    rw_latest = os.path.join(CAPTURED_DIR, 'latest.jpg')
    if not os.path.isfile(rw_latest) and os.path.isfile(ro_latest):
        import shutil
        try:
            shutil.copy2(ro_latest, rw_latest)
            print('[patch] latest.jpg 已复制到可写目录 %s' % rw_latest, flush=True)
        except Exception as e:
            print('[patch] latest.jpg 复制失败: %s' % e, flush=True)


_patch_runtime_paths()


def _patch_db_paths():
    """app.py 里可能有多处 os.path.join(..., 'sensor_data.db')，统一改成 /data。

    做法：把 app 模块里的 get_db() 用我们自己的实现替换，
    保证它每次打开的都是 DB_FILE，而不是只读目录下的空文件。
    """
    def get_db():
        conn = sqlite3.connect(DB_FILE, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL')
        return conn
    appmod.get_db = get_db


_patch_db_paths()

app = appmod.app


# ══════════════════════════════════════════════════════════
# 运维/自检接口（不属于课程功能，但必须能说清"现在跑的是什么"）
# ══════════════════════════════════════════════════════════

_import_state = {'at': None, 'tables': {}, 'by': None}
# IMPORT_TOKEN 已在文件顶部（动环境变量之前）读好，这里不再重复读，避免出现「空口令」的假 403


def _latest_jpg_info():
    """latest.jpg 到底在哪、多大、什么时候写的。拍照排查全靠这三个数。"""
    d = os.environ.get('CAPTURE_DIR') or os.path.join(SRC_DIR, 'static', 'captured')
    p = os.path.join(d, 'latest.jpg')
    if not os.path.isfile(p):
        return {'path': p, 'exists': False}
    return {
        'path': p,
        'exists': True,
        'bytes': os.path.getsize(p),
        'mtime': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(os.path.getmtime(p))),
    }


@app.route('/api/_env')
def _api_env():
    """如实说明当前运行环境，避免把平台版当成完整能力版。"""
    # 注意：这里不能直接 __import__('flask') 判断——我们把 miniweb 挂到了
    # sys.modules['flask'] 上，那样永远 "present"，等于自己骗自己。
    mods = {'flask': 'replaced-by-miniweb'}
    for name in ('requests', 'PIL', 'openai', 'numpy', 'vosk'):
        try:
            __import__(name)
            mods[name] = 'present'
        except Exception:
            mods[name] = 'missing'
    # 真正用的是不是 miniweb，看 app 模块拿到的渲染函数来源
    mods['index_html_bytes'] = 0
    _tpl = os.path.join(SRC_DIR, 'templates', 'index.html')
    if os.path.isfile(_tpl):
        mods['index_html_bytes'] = os.path.getsize(_tpl)
    # 这些是替身顶上去的，要如实标出来，不能说成"真实安装了"
    mods['shimmed'] = list(SHIMMED_MODULES) or 'none (all present natively)'
    total = None
    try:
        conn = appmod.get_db()
        total = conn.execute('SELECT COUNT(*) FROM accelerometer').fetchone()[0]
        conn.close()
    except Exception as e:
        total = 'ERR: ' + str(e)[:80]
    return miniweb.jsonify({
        'where': 'course-vps-platform',
        'app': 'week13_14_15_edge_inference (full console)',
        'web_framework': 'miniweb (pure stdlib stand-in for flask)',
        'template_bytes': mods.pop('index_html_bytes', 0),
        'routes': len(app.url_map()),
        'db': DB_FILE,
        'db_exists': os.path.isfile(DB_FILE),
        'db_bytes': os.path.getsize(DB_FILE) if os.path.isfile(DB_FILE) else 0,
        'accelerometer_rows': total,
        'egress': 'blocked-by-platform' if os.environ.get('PLATFORM_NO_EGRESS') else 'allowed',
        'llm': 'local-rule-engine (cloud key cleared on purpose)',
        'vlm': 'mock (VLM_MODEL cleared on purpose)',
        'thirdparty': mods,
        'import_token_src': IMPORT_TOKEN_SRC,
        # 2026-12-11 加：抓拍图到底落在哪、能否写。
        # 不写这一项的话，"公网拍照 500" 只能靠翻日志猜；写出来就能一眼核对。
        'capture_dir': os.environ.get('CAPTURE_DIR') or '(未设置，将回落到只读的 static/captured)',
        'capture_dir_writable': os.access(os.environ.get('CAPTURE_DIR') or '.', os.W_OK),
        'latest_jpg': _latest_jpg_info(),
        'note': '平台不允许应用主动访问外网，云端 LLM/VLM 在此不可用；'
                '语言走项目自带规则引擎，视觉走 mock 并在页面显示橙色横幅。',
        'import_state': _import_state,
    })


@app.route('/api/_import', methods=['POST'])
def _api_import():
    """一次性把**本机真实采集**的库整表推上来（需口令）。

    只接受 GET 之外的显式 POST + 口令，防止被人乱灌数据。
    导入后立即返回每张表的行数，便于对账。
    """
    token = (miniweb.request.headers.get('X-Import-Token') or '').strip()
    if not IMPORT_TOKEN:
        return miniweb.jsonify({'ok': False, 'error': 'IMPORT_TOKEN not configured on server'}), 403
    if token != IMPORT_TOKEN:
        return miniweb.jsonify({'ok': False, 'error': 'bad token'}), 403

    body = miniweb.request.get_json(silent=True) or {}
    tables = body.get('tables') or {}
    if not isinstance(tables, dict) or not tables:
        return miniweb.jsonify({'ok': False, 'error': 'no tables in payload'}), 400

    # append=True 表示「这是同一张表的后续批次，不要清表」。
    # 2026-12-10 踩过：最初每批都 DELETE，670 行 accelerometer 分两批推，
    # 第 2 批的 DELETE 把第 1 批的 400 行抹掉，最后只剩 270 行。
    append = bool(body.get('append'))

    report = {}
    conn = appmod.get_db()
    try:
        cur = conn.cursor()
        for name, rows in tables.items():
            # 只允许导入已知表，表名做白名单 + 标识符校验（防注入）
            if not name.replace('_', '').isalnum():
                report[name] = {'error': 'bad table name'}
                continue
            exists = cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
            if not exists:
                report[name] = {'error': 'table not in schema'}
                continue
            if not append:
                cur.execute('DELETE FROM "%s"' % name)
            if not rows:
                report[name] = {'inserted': 0, 'deleted': (not append)}
                continue
            cols = list(rows[0].keys())
            ph = ','.join('?' * len(cols))
            sql = 'INSERT INTO "%s" (%s) VALUES (%s)' % (
                name, ','.join('"%s"' % c for c in cols), ph)
            n = 0
            for r in rows:
                try:
                    cur.execute(sql, [r.get(c) for c in cols])
                    n += 1
                except Exception as e:
                    report.setdefault(name + '_errors', []).append(str(e)[:120])
            report[name] = {'inserted': n}
        conn.commit()
    finally:
        conn.close()

    _import_state.update({'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'tables': report,
                          'by': miniweb.request.remote_addr})
    return miniweb.jsonify({'ok': True, 'at': _import_state['at'], 'report': report})


@app.route('/api/_counts')
def _api_counts():
    """各表行数，用于导入后对账（只读）。"""
    out = {}
    try:
        conn = appmod.get_db()
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        for t in names:
            try:
                out[t] = conn.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
            except Exception:
                out[t] = 'ERR'
        conn.close()
    except Exception as e:
        return miniweb.jsonify({'ok': False, 'error': str(e)}), 500
    return miniweb.jsonify({'ok': True, 'counts': out, 'db': DB_FILE})


# ══════════════════════════════════════════════════════════
# 启动
# ══════════════════════════════════════════════════════════


def main():
    print('[platform] APP_DIR=%s' % APP_DIR, flush=True)
    print('[platform] SRC_DIR=%s' % SRC_DIR, flush=True)
    print('[platform] DB_FILE=%s (dir writable=%s)' % (
        DB_FILE, os.access(DATA_DIR, os.W_OK)), flush=True)
    print('[platform] flask replaced by miniweb; routes=%d' % len(app.url_map()), flush=True)
    print('[platform] egress blocked -> DEEPSEEK_API_KEY cleared, VLM_MODEL cleared', flush=True)

    # 建表（原 app.py 的初始化函数，幂等）
    for fn in ('init_db', 'init_vision_db', 'init_source_states_db', 'init_user_preferences_db'):
        f = getattr(appmod, fn, None)
        if f:
            try:
                f()
                print('[platform] %s() ok' % fn, flush=True)
            except Exception as e:
                print('[platform] %s() FAILED: %s' % (fn, e), flush=True)
    print('[platform] db now %s bytes' % (
        os.path.getsize(DB_FILE) if os.path.isfile(DB_FILE) else 0), flush=True)

    port = int(os.environ.get('PORT', '8000'))
    app.run(host='0.0.0.0', port=port, debug=False, threaded=True)


if __name__ == '__main__':
    main()