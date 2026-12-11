# -*- coding: utf-8 -*-
"""vps_bridge.py —— 把**公网页面点出来的采集任务**接回本机，投递给板子。

问题是什么
==========
`vps_forward.py` 只解决了「本机 → 公网」这一个方向（数据上行）。
但用户真正在用的是**公网那个页面**（`http://123.58.43.162/groups/linsufan/`），
他在那儿点「采集一次最新数据」时，流程是这样断的：

    公网页面 → POST 公网/api/request_collection → 任务写进**公网的** collection_requests
    板子    → GET  本机/api/pending_request   → 永远问的是**本机**的库
                                              → 本机库里没这个任务 → has_request=false
                                              → 板子继续空转，页面永远转圈

两边库不相通，所以「点了没反应」。这跟板子坏没坏、连没连上**没有关系**。

怎么接
======
本机起一个后台线程，每 0.5s 去公网问一次 `/api/pending_request`：
  · 公网有任务 → 用**原样的 request_id** 写进本机 collection_requests（status=PENDING）
  · 板子下一次轮询（它自己每秒问一次）就能取到
  · 板子采完 → POST 本机 /api/upload（带 request_id）
  · 本机落库后由 vps_forward 转发到公网 /api/upload（同样带 request_id）
  · 公网那边按 request_id 把任务标成 COMPLETED → 页面拿到结果

request_id 全程不变，所以这一圈是闭合的，公网页面上看到的就是板子刚刚采的真实值。

为什么不是「公网直接让板子来连」
================================
板子固件 `main.c:47-48` 把 SERVER_URL 写死成 `http://10.1.41.43:5000`，
它不知道公网存在；而公网 `/api/upload` 还要 Basic 认证（实测无认证 401），
固件里没有带认证头的代码。本机 `idf.py` 不存在、`esp-idf/export.ps1` 也没有，
改固件重烧这条路走不通。所以只能在本机做这个「反向代领」。

如实说明的限制（不粉饰）
========================
· 本机 Flask 必须开着（`tools\\run_week.ps1 -Week 13`）。关掉就没人代领，公网点采集没反应。
· 公网 `/api/pending_request` 一被调用就把任务标成 RECEIVED（平台行为，改不了）。
  所以只能**先领后投**：本机领到就立刻写本地库，中间窗口 <1s。
· 板子若此刻不可达，任务会在本机 20s 后被判 TIMEOUT（`REQUEST_TIMEOUT_S`），
  公网那边 60s 后 EXPIRED（`expire_at`）。两边都会如实标失败，不会假装成功。

配置（和 vps_forward 共用同一组环境变量）
=========================================
    VPS_BRIDGE=1                # 单独开关；不设则跟随 VPS_FORWARD
    VPS_FORWARD=1
    VPS_BASE_URL=http://123.58.43.162/groups/linsufan
    VPS_USER=账号
    VPS_PASSWORD=密码
"""

import base64
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request

FORWARD_ENABLED = os.environ.get('VPS_FORWARD', '0').strip() not in ('0', '', 'false', 'False', 'no')
# 桥接开关默认跟随转发开关：用户开转发，通常也希望公网能点采集
_bridge_raw = os.environ.get('VPS_BRIDGE', '').strip()
if _bridge_raw == '':
    BRIDGE_ENABLED = FORWARD_ENABLED
else:
    BRIDGE_ENABLED = _bridge_raw not in ('0', '', 'false', 'False', 'no')

BASE_URL = (os.environ.get('VPS_BASE_URL') or '').strip().rstrip('/')
USERNAME = (os.environ.get('VPS_USER') or '').strip()
PASSWORD = (os.environ.get('VPS_PASSWORD') or '').strip()
TIMEOUT = float(os.environ.get('VPS_TIMEOUT', '6'))
POLL_INTERVAL = float(os.environ.get('VPS_BRIDGE_INTERVAL', '0.5'))
DEVICE_ID = os.environ.get('VPS_BRIDGE_DEVICE', 'group01_esp32s3eye')

_AUTH = 'Basic ' + base64.b64encode(
    ('%s:%s' % (USERNAME, PASSWORD)).encode()).decode() if (USERNAME and PASSWORD) else ''

_lock = threading.Lock()
_stats = {
    'claimed': 0,        # 从公网领到并写进本机库的任务数
    'duplicate': 0,      # 领到但本机已有同 request_id（重复领，跳过）
    'poll_errors': 0,    # 轮询出错次数
    'last_poll_at': '',
    'last_claim_at': '',
    'last_request_id': '',
    'last_error': '',
}
_started = False
_thread = None
_local_db_path = None
_local_log = None

# 本进程领回来过的 request_id（保留最近 200 个）。
# 用途：板子拍完照上传时，本机要知道「这个任务是不是公网页点出来的」——
# 是的话必须把图片也推一份到公网，否则公网页永远等不到图（实测公网图片停在 12-09）。
# 只放内存：进程重启后历史任务已无意义（原请求早超时了），不写库。
_claimed_ids = []
_claimed_set = set()
_CLAIMED_KEEP = 200


def configured():
    return bool(BRIDGE_ENABLED and BASE_URL and _AUTH)


def _why_not():
    missing = []
    if not BRIDGE_ENABLED:
        missing.append('VPS_BRIDGE / VPS_FORWARD 未开启')
    if not BASE_URL:
        missing.append('VPS_BASE_URL 未设置')
    if not _AUTH:
        missing.append('VPS_USER / VPS_PASSWORD 未设置')
    return '；'.join(missing) if missing else ''


def _get(path):
    """GET 公网接口。返回 (ok, data_or_reason)。绝不抛异常。"""
    req = urllib.request.Request(BASE_URL + path, headers={'Authorization': _AUTH})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        detail = ''
        try:
            detail = e.read().decode('utf-8', 'replace')[:160]
        except Exception:
            pass
        return False, 'HTTP %s %s' % (e.code, detail)
    except Exception as e:
        return False, '%s: %s' % (type(e).__name__, e)
    try:
        return True, json.loads(raw)
    except Exception as e:
        return False, 'JSON 解析失败: %s (%s)' % (e, raw[:120])


def _claim_once():
    """领一次任务。返回领到的 request_id 或 None。"""
    ok, data = _get('/api/pending_request?device_id=' + urllib.request.quote(DEVICE_ID))
    with _lock:
        _stats['last_poll_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
    if not ok:
        with _lock:
            _stats['poll_errors'] += 1
            _stats['last_error'] = data
        return None
    if not isinstance(data, dict) or not data.get('has_request'):
        return None

    request_id = data.get('request_id') or ''
    if not request_id:
        return None
    expire_at = data.get('expire_at') or 0
    action = data.get('action') or 'data'

    # 写进本机库，板子下一轮就能取到。request_id 原样保留 —— 这是闭环的关键。
    now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
    try:
        conn = sqlite3.connect(_local_db_path, timeout=10)
        c = conn.cursor()
        existing = c.execute(
            'SELECT status FROM collection_requests WHERE request_id=?', (request_id,)
        ).fetchone()
        if existing:
            conn.close()
            with _lock:
                _stats['duplicate'] += 1
            return None
        c.execute(
            'INSERT INTO collection_requests (request_id, device_id, status, created_at, expire_at, action) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (request_id, DEVICE_ID, 'PENDING', now_str, expire_at, action)
        )
        conn.commit()
        conn.close()
    except Exception as e:
        with _lock:
            _stats['poll_errors'] += 1
            _stats['last_error'] = '写本机库失败: %s' % e
        if _local_log:
            _local_log.warning('[VPS-BRIDGE] 写入本机任务失败 request_id=%s: %s', request_id, e)
        return None

    with _lock:
        _stats['claimed'] += 1
        _stats['last_claim_at'] = now_str
        _stats['last_request_id'] = request_id
        _stats['last_error'] = ''
        _remember(request_id)
    if _local_log:
        _local_log.info('[VPS-BRIDGE] 领到公网任务 request_id=%s action=%s expire_at=%s → 已投递本机队列',
                        request_id, action, expire_at)
    return request_id


def _remember(request_id):
    """记下这是公网来的任务（调用方已持锁）。"""
    if request_id in _claimed_set:
        return
    _claimed_set.add(request_id)
    _claimed_ids.append(request_id)
    while len(_claimed_ids) > _CLAIMED_KEEP:
        old = _claimed_ids.pop(0)
        _claimed_set.discard(old)


def is_from_vps(request_id):
    """这个 request_id 是不是本进程从公网领回来的？

    拍照上传时用：公网来的任务，图片也必须回推公网，否则公网页等不到图。
    不认识的 request_id 一律返回 False —— 宁可漏推（本机页面仍正常），
    也不要凭空往公网推一张不属于任何公网请求的图。
    """
    if not request_id:
        return False
    with _lock:
        return request_id in _claimed_set


def _loop():
    while True:
        try:
            if configured():
                _claim_once()
        except Exception as e:      # 线程绝不能死
            with _lock:
                _stats['poll_errors'] += 1
                _stats['last_error'] = '%s: %s' % (type(e).__name__, e)
        time.sleep(POLL_INTERVAL)


def start(db_path, logger=None):
    """启动后台代领线程。重复调用安全（只会起一个）。"""
    global _started, _thread, _local_db_path, _local_log
    _local_db_path = db_path
    _local_log = logger
    if _started:
        return False
    if not configured():
        if logger:
            logger.info('[VPS-BRIDGE] 未启用：%s', _why_not())
        return False
    _started = True
    _thread = threading.Thread(target=_loop, name='vps-bridge', daemon=True)
    _thread.start()
    if logger:
        logger.info('[VPS-BRIDGE] 已启动，每 %.1fs 向 %s 代领采集任务（device=%s）',
                    POLL_INTERVAL, BASE_URL, DEVICE_ID)
    return True


def status():
    with _lock:
        s = dict(_stats)
    return {
        'running': bool(_started and _thread and _thread.is_alive()),
        'enabled': bool(BRIDGE_ENABLED),
        'configured': configured(),
        'not_configured_reason': _why_not(),
        'base_url': BASE_URL or '(未设置)',
        'device_id': DEVICE_ID,
        'poll_interval_s': POLL_INTERVAL,
        'claimed': s['claimed'],
        'duplicate': s['duplicate'],
        'poll_errors': s['poll_errors'],
        'last_poll_at': s['last_poll_at'],
        'last_claim_at': s['last_claim_at'],
        'last_request_id': s['last_request_id'],
        'last_error': s['last_error'],
    }