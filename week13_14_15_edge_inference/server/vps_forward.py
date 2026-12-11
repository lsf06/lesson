# -*- coding: utf-8 -*-
"""vps_forward.py —— 把本机收到并已落库的**真实**传感器数据，转发到课程公网平台。

为什么需要这个文件
==================
板子固件（`main.c:47-48`）把服务器地址写死成 `http://10.1.41.43:5000/api/upload`，
它只会连本机这一台。因此公网控制台（`http://123.58.43.162/groups/linsufan/`）
**永远收不到实时数据** —— 那边的数是我导入的快照，板子再采也不会变。

用户要求"我要连接真实的"。能走的路只有两条：
  A. 改固件把 SERVER_URL 指向公网 —— 需要 ESP-IDF 编译并重新烧录。
     本机实测 `idf.py` 不存在、`esp-idf/export.ps1` 也没有，**这条路走不通**。
     而且公网 `/api/upload` 要 Basic 认证（实测无认证 → 401），固件也没有带认证头的代码。
  B. 本机 Flask 收到真实数据后，**顺手转发一份到公网** —— 本文件就是干这个的。
     这正是第 1 周「数据上云」做的事，只是接口换了（换成本平台的 /groups/<账号>/api/upload）。

设计约束（都踩过）
==================
1. **必须异步**。板子 HTTP 超时只有 3s（`HTTP_TIMEOUT_MS`），一次公网往返若同步等待，
   超时就判上传失败 → 板子把数据塞本地缓存 → 看起来"采集失败"。所以走后台线程。
2. **失败不能影响主链路**。公网挂了、认证错了、超时了，都只记日志，本地照常落库。
3. **默认关闭**。未经配置时不得凭空往外发数据，也不得伪造成功。
4. **如实标注**。转发过去的 `data_origin` 仍是 `device`，因为数据确实来自真实设备；
   但如果是补传数据（`recovered`），`delivery_status` 会一起带过去，不掩盖。

配置方式（在 `week13_14_15_edge_inference/server/.env` 里写）
===========================================================
    VPS_FORWARD=1
    VPS_BASE_URL=http://123.58.43.162/groups/linsufan
    VPS_USER=账号
    VPS_PASSWORD=密码

用 `status()` 可以查当前是否生效、成功/失败各多少条。
"""

import base64
import json
import os
import threading
import time
import urllib.error
import urllib.request

# ── 配置（全部从环境变量读，代码里不留口令）──────────────────────
FORWARD_ENABLED = os.environ.get('VPS_FORWARD', '0').strip() not in ('0', '', 'false', 'False', 'no')
BASE_URL = (os.environ.get('VPS_BASE_URL') or '').strip().rstrip('/')
USERNAME = (os.environ.get('VPS_USER') or '').strip()
PASSWORD = (os.environ.get('VPS_PASSWORD') or '').strip()
TIMEOUT = float(os.environ.get('VPS_TIMEOUT', '6'))
# 平台限流 300 条/分钟，留余量。超出则本条不转发并计数，不静默丢弃。
RATE_LIMIT_PER_MIN = int(os.environ.get('VPS_RATE_LIMIT', '260'))

_AUTH = 'Basic ' + base64.b64encode(
    ('%s:%s' % (USERNAME, PASSWORD)).encode()).decode() if (USERNAME and PASSWORD) else ''

_lock = threading.Lock()
_stats = {
    'sent': 0,
    'failed': 0,
    'skipped_rate': 0,
    'image_sent': 0,      # 成功转发到公网的图片张数
    'image_failed': 0,    # 图片转发失败次数
    'last_ok_at': '',
    'last_error': '',
    'last_status': None,
}
# 滑动窗口，只留最近 60 秒的发送时刻，用来算限流
_recent_ts = []


def configured():
    """是否具备转发条件。缺任何一项都返回 False，并可用 status() 看缺什么。"""
    return bool(FORWARD_ENABLED and BASE_URL and _AUTH)


def _why_not():
    missing = []
    if not FORWARD_ENABLED:
        missing.append('VPS_FORWARD 未开启')
    if not BASE_URL:
        missing.append('VPS_BASE_URL 未设置')
    if not _AUTH:
        missing.append('VPS_USER / VPS_PASSWORD 未设置')
    return '；'.join(missing) if missing else ''


def _rate_ok():
    """滑动窗口限流。返回 True 表示现在可以发。"""
    now = time.time()
    with _lock:
        while _recent_ts and now - _recent_ts[0] > 60:
            _recent_ts.pop(0)
        if len(_recent_ts) >= RATE_LIMIT_PER_MIN:
            return False
        _recent_ts.append(now)
        return True


def _post(payload):
    """真正发一条。返回 (ok, 说明)。绝不抛异常。"""
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE_URL + '/api/upload', data=body, method='POST',
        headers={'Content-Type': 'application/json', 'Authorization': _AUTH})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read().decode('utf-8', 'replace')
            status = r.status
    except urllib.error.HTTPError as e:
        # 401/403 说明口令错；404 说明路径不对。都要如实记下来，不能当成"成功"。
        detail = ''
        try:
            detail = e.read().decode('utf-8', 'replace')[:160]
        except Exception:
            pass
        with _lock:
            _stats['failed'] += 1
            _stats['last_status'] = e.code
            _stats['last_error'] = 'HTTP %s %s' % (e.code, detail)
        return False, 'HTTP %s' % e.code
    except Exception as e:
        with _lock:
            _stats['failed'] += 1
            _stats['last_error'] = '%s: %s' % (type(e).__name__, e)
        return False, type(e).__name__

    if 200 <= status < 300:
        with _lock:
            _stats['sent'] += 1
            _stats['last_status'] = status
            _stats['last_ok_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
            _stats['last_error'] = ''
        return True, raw[:120]
    with _lock:
        _stats['failed'] += 1
        _stats['last_status'] = status
        _stats['last_error'] = 'HTTP %s %s' % (status, raw[:160])
    return False, 'HTTP %s' % status


def forward_async(payload, logger=None):
    """后台线程转发一条。立刻返回，不阻塞调用方（板子的 3s 超时等不起）。

    payload 至少要含：device_id / ax / ay / az / device_time
    可选：original_ts / retransmit_ts / request_id
    """
    if not configured():
        return False
    if not _rate_ok():
        with _lock:
            _stats['skipped_rate'] += 1
        return False

    def _worker():
        ok, info = _post(payload)
        if logger:
            if ok:
                logger.info('[VPS] 已转发真实数据 ax=%s ay=%s az=%s -> %s',
                            payload.get('ax'), payload.get('ay'), payload.get('az'), info)
            else:
                logger.warning('[VPS] 转发失败（本地不受影响）：%s', info)

    threading.Thread(target=_worker, name='vps-forward', daemon=True).start()
    return True


def forward_image_async(jpeg_bytes, request_id='', logger=None):
    """把板子刚拍的 **真实 JPEG** 转发到公网 /api/capture_image。

    为什么需要这个函数（2026-12-11 补）：
      原来只有传感器数据转发，图片没有。于是出现一个很怪的现象——
      本机页面拍照正常，公网页面拍照必然等满 45s 报超时，公网 image_history
      永远停在 12-09。因为板子只把图 POST 给本机，公网那份 static/captured/latest.jpg
      从来没有被写过。这不是阈值问题，是**图根本没到公网**。

    约束：
      · 异步 —— 板子 HTTP 超时只有 3s，不能让它等公网往返；
      · 带 request_id —— 公网靠它把对应的 capture 请求标 COMPLETED；
      · 失败只记日志 —— 本地图片已经落盘，公网推失败不影响本机页面；
      · 内容类型是 image/jpeg 原始字节，不是 base64（与固件发给本机的方式一致）。
    """
    if not configured() or not jpeg_bytes:
        return False
    if not _rate_ok():
        with _lock:
            _stats['skipped_rate'] += 1
        return False

    def _worker():
        url = BASE_URL + '/api/capture_image'
        if request_id:
            url += '?request_id=' + urllib.request.quote(request_id)
        req = urllib.request.Request(
            url, data=jpeg_bytes, method='POST',
            headers={'Content-Type': 'image/jpeg', 'Authorization': _AUTH})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                status = r.status
                raw = r.read().decode('utf-8', 'replace')
            ok = 200 <= status < 300
        except urllib.error.HTTPError as e:
            detail = ''
            try:
                detail = e.read().decode('utf-8', 'replace')[:160]
            except Exception:
                pass
            with _lock:
                _stats['failed'] += 1
                _stats['image_failed'] += 1
                _stats['last_status'] = e.code
                _stats['last_error'] = 'IMG HTTP %s %s' % (e.code, detail)
            if logger:
                logger.warning('[VPS] 图片转发失败（本地不受影响）：HTTP %s %s', e.code, detail)
            return
        except Exception as e:
            with _lock:
                _stats['failed'] += 1
                _stats['image_failed'] += 1
                _stats['last_error'] = 'IMG %s: %s' % (type(e).__name__, e)
            if logger:
                logger.warning('[VPS] 图片转发失败（本地不受影响）：%s: %s', type(e).__name__, e)
            return

        with _lock:
            still_ok = ok
            if ok:
                _stats['image_sent'] += 1
                _stats['sent'] += 1
                _stats['last_status'] = status
                _stats['last_ok_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
                _stats['last_error'] = ''
            else:
                _stats['failed'] += 1
                _stats['image_failed'] += 1
                _stats['last_status'] = status
                _stats['last_error'] = 'IMG HTTP %s %s' % (status, raw[:160])
        if logger:
            if still_ok:
                logger.info('[VPS] 已转发真实图片 %d B request_id=%s -> %s',
                            len(jpeg_bytes), request_id or '(无)', raw[:100])
            else:
                logger.warning('[VPS] 图片转发失败（本地不受影响）：HTTP %s %s', status, raw[:160])

    threading.Thread(target=_worker, name='vps-forward-img', daemon=True).start()
    return True


def status():
    """给页面/接口用：如实报告当前是否在转发、成功失败多少。"""
    with _lock:
        s = dict(_stats)
    return {
        'enabled': bool(FORWARD_ENABLED),
        'configured': configured(),
        'not_configured_reason': _why_not(),
        'base_url': BASE_URL or '(未设置)',
        'user': (USERNAME[:3] + '***') if USERNAME else '(未设置)',
        'rate_limit_per_min': RATE_LIMIT_PER_MIN,
        'window_used': len(_recent_ts),
        'sent': s['sent'],
        'failed': s['failed'],
        'skipped_rate': s['skipped_rate'],
        'image_sent': s['image_sent'],
        'image_failed': s['image_failed'],
        'last_ok_at': s['last_ok_at'],
        'last_status': s['last_status'],
        'last_error': s['last_error'],
    }