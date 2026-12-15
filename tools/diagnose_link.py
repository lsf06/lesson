#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键体检：开发板 → 本地服务 → 公网，到底哪一段断了。

为什么要有这个文件
------------------
用户看到的现象是「点采集 → 超时」，但超时可能来自三个完全不同的地方：

    ① 开发板根本没连上本地服务（Wi-Fi 没连、IP 变了、没通电）
    ② 本地服务活着，但「本地 → 公网」的转发坏了
    ③ 公网服务本身挂了

这三件事在页面上看起来一模一样，都是「超时」。以前只能靠人猜，
所以出现过「以为服务器坏了，其实是板子三天没上报」这种误判。

这个脚本按链路顺序逐段实测，把结论直接写出来，不用看日志。

用法
----
    python tools/diagnose_link.py
    或双击 tools\体检.bat

只读，不改任何数据。
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

LOCAL = os.environ.get('LOCAL_BASE', 'http://127.0.0.1:5000')
VPS = os.environ.get('VPS_BASE', 'http://123.58.43.162/groups/linsufan')
VPS_USER = os.environ.get('VPS_USER', 'linsufan')
VPS_PASS = os.environ.get('VPS_PASS', 'bGbGECpQIvIhoGsMCMWY7efp')

# 固件写死的地址 —— 2026-12-15 改：不再写死在这里。
# 本机 IP 会随网络环境变（2026-12-14 起 WLAN 是 192.168.31.214，
# 旧的 10.1.41.43 已不可达），把地址抄进诊断脚本等于制造第二个谎话。
# 改为直接从 week13 固件的 main.c 里读，读不到才退回提示。
def _read_firmware_cfg():
    """从 week13_14_15 固件 main.c 读 SSID / SERVER_URL。只读，不改。"""
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    cand = os.path.join(root, 'week13_14_15_edge_inference',
                        'esp32_firmware', 'main', 'main.c')
    ssid = server_url = None
    try:
        with open(cand, 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                s = line.strip()
                if s.startswith('#define WIFI_SSID') and '"' in s:
                    ssid = s.split('"')[1]
                elif s.startswith('#define SERVER_URL') and '"' in s:
                    server_url = s.split('"')[1]
                if ssid and server_url:
                    break
    except OSError:
        pass
    return ssid, server_url


_FW_SSID, _FW_URL = _read_firmware_cfg()
FIRMWARE_TARGET = _FW_URL or '（未能从 main.c 读到 SERVER_URL）'
FIRMWARE_SSID = _FW_SSID or '（未能从 main.c 读到 WIFI_SSID）'

OK = '[ OK ]'
BAD = '[FAIL]'
WARN = '[WARN]'


def _get(url, timeout=8, auth=None):
    req = urllib.request.Request(url)
    if auth:
        req.add_header('Authorization', auth)
    # 显式走系统默认（含环境代理）；这里刻意不禁用代理，
    # 因为本机上能出网靠的就是它，禁用后反而 3 秒才通。
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode('utf-8', 'replace')


def _jget(url, timeout=8, auth=None):
    try:
        st, body = _get(url, timeout, auth)
        return st, json.loads(body)
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception as e:
        return None, {'_err': '%s: %s' % (type(e).__name__, e)}


def _age(ts_str):
    """把 'YYYY-MM-DD HH:MM:SS' 变成秒数。不行就返回 None。"""
    if not ts_str:
        return None
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S'):
        try:
            return max(0, int(time.time() - time.mktime(time.strptime(ts_str[:19], fmt))))
        except Exception:
            continue
    return None


def _human(sec):
    if sec is None:
        return '未知'
    if sec < 60:
        return '%d 秒前' % sec
    if sec < 3600:
        return '%d 分钟前' % (sec // 60)
    if sec < 86400:
        return '%d 小时前' % (sec // 3600)
    return '%d 天前' % (sec // 86400)


def main():
    print('=' * 62)
    print(' EgoLink 链路体检   %s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    print('=' * 62)
    problems = []

    # ── 第 1 段：本地服务活着吗 ──────────────────────────────
    print('\n[1] 本地服务 %s' % LOCAL)
    st, d = _jget(LOCAL + '/api/count', timeout=6)
    if st == 200 and d is not None:
        print('    %s 服务在跑，库里共 %s 条记录' % (OK, d.get('total')))
    else:
        print('    %s 连不上本地服务 —— 先运行 tools\\start_server.ps1' % BAD)
        problems.append('本地服务没启动，后面都不用看了')
        _summary(problems)
        return

    # ── 第 2 段：板子最近有没有上报 ─────────────────────────
    print('\n[2] 开发板 → 本地服务')
    # 只认真机行：补传/回归注入的 data_origin='simulated' 行带的是伪造时间，
    # 混进来会把「板子 3 天没上报」显示成「2 小时前」，让体检结论失真。
    st, d = _jget(LOCAL + '/api/latest?origin=device', timeout=6)
    if st != 200 or not d:
        print('    %s 读不到 /api/latest' % BAD)
        problems.append('本地服务读不到最新数据')
    elif d.get('device_id') == 'waiting':
        print('    %s 数据库里还没有任何真机数据' % BAD)
        problems.append('从未收到过开发板上报')
    else:
        dt = d.get('device_time') or d.get('server_time')
        age = _age(dt)
        print('    真机最近一次上报: %s（%s）' % (dt, _human(age)))
        if age is None:
            print('    %s 没有可解析的时间' % WARN)
            problems.append('数据库里没有可用的时间戳')
        elif age <= 90:
            print('    %s 板子在线（90 秒内有新数据）' % OK)
        elif age <= 3600:
            print('    %s 板子暂时没动静（%s），可能正在按需待命' % (WARN, _human(age)))
        else:
            print('    %s 板子已经 %s 没有上报 —— 它没连到这台机器' % (BAD, _human(age)))
            problems.append('开发板离线（最后一次 %s）' % _human(age))
            print('         常见原因，按顺序查：')
            print('           · 板子通电了吗？串口有没有打印 "WiFi connected"')
            print('           · 固件里的 Wi-Fi 是 SSID "%s"，' % FIRMWARE_SSID)
            print('             现在这台机器连的是这个 Wi-Fi 吗？')
            print('           · 固件要连 %s，本机 IP 还是这个吗？' % FIRMWARE_TARGET)

    # ── 第 3 段：本地 → 公网 转发 ───────────────────────────
    print('\n[3] 本地 → 公网 转发')
    st, d = _jget(LOCAL + '/api/vps_forward_status', timeout=10)
    if st != 200 or not d:
        print('    %s 读不到转发状态' % WARN)
    else:
        br = d.get('bridge') or {}
        print('    转发已发送: %s 条，失败: %s 条' % (d.get('sent'), d.get('failed')))
        if d.get('last_ok_at'):
            print('    最后一次成功: %s' % d.get('last_ok_at'))
        if d.get('last_error'):
            print('    %s 最近错误: %s' % (BAD, str(d.get('last_error'))[:120]))
        if br.get('poll_errors'):
            print('    公网认领轮询错误: %s 次' % br.get('poll_errors'))
        if br.get('last_error'):
            print('    %s 轮询错误: %s' % (BAD, str(br.get('last_error'))[:120]))
        if not d.get('configured'):
            print('    %s 转发未配置: %s' % (WARN, d.get('not_configured_reason')))
        if (d.get('failed') or 0) > 0 and not d.get('last_ok_at'):
            problems.append('本地到公网的转发一直没成功过')

    # ── 第 4 段：公网服务 ──────────────────────────────────
    print('\n[4] 公网服务 %s' % VPS)
    auth = 'Basic ' + base64.b64encode(('%s:%s' % (VPS_USER, VPS_PASS)).encode()).decode()
    t0 = time.time()
    st, d = _jget(VPS + '/api/count', timeout=20, auth=auth)
    dt = time.time() - t0
    if st == 200 and d is not None:
        print('    %s 公网在跑，%s 条记录（往返 %.2fs）' % (OK, d.get('total'), dt))
    else:
        print('    %s 公网连不上（HTTP %s，%.2fs）' % (BAD, st, dt))
        problems.append('公网服务不可达')

    # ── 结论 ──────────────────────────────────────────────
    print('\n' + '-' * 62)
    if problems and any('离线' in p for p in problems):
        print('结论：开发板没有连到本地服务。这是「点采集超时」的直接原因。')
        print('      服务器、公网、转发都不是首要问题。')
    elif problems:
        print('结论：板子在，但链路上有别的断点：')
        for p in problems:
            print('      · ' + p)
    else:
        print('结论：三段链路都通。现在点「采集一次最新数据」应该能拿到新观测。')
    _summary(problems)


def _summary(problems):
    print('-' * 62)
    if not problems:
        print('（本次体检没有发现断点）')
    print()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
