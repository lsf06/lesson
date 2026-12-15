# -*- coding: utf-8 -*-
"""第13/第3周「只断外网、保留局域网」实验的串口抓取器

用途：
  在操作者关掉路由器 WAN（或拔上行网线）前后，抓 COM4 上板子的原始串口输出，
  作为「设备端推理仍可用」「按键本地确认仍可用」的一手证据。

为什么要这个脚本而不是终端里肉眼看：
  1) 串口是一次性读取，必须同时落盘，不能事后补；
  2) 需要精确标出「关 WAN 的那一刻」，否则日志里分不清哪段是断网后；
  3) 需要同时记录外网/局域网的可达性，证明「只断了外网」这个前提成立。

用法：
  python week18_acceptance/serial_offline_probe.py --phase baseline --seconds 60
  python week18_acceptance/serial_offline_probe.py --phase offline  --seconds 120
  python tools/... --port COM4 --baud 115200
输出：
  evidence/week18/serial_<phase>_<时间戳>.txt    原始文本
  evidence/week18/serial_<phase>_<时间戳>.json   元信息（含网络可达性快照）
"""
import argparse
import datetime
import json
import os
import socket
import subprocess
import sys
import time

try:
    import serial
except ImportError:
    print('缺少 pyserial，请先安装：pip install pyserial', file=sys.stderr)
    sys.exit(2)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, 'evidence', 'week18')


def now_str():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def probe_tcp(host, port, timeout=4):
    """TCP 连通性：比 ping 更能代表「这个服务能不能连」。"""
    t0 = time.time()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {'ok': True, 'ms': int((time.time() - t0) * 1000)}
    except Exception as e:
        return {'ok': False, 'err': type(e).__name__, 'ms': int((time.time() - t0) * 1000)}


def probe_http(url, timeout=6):
    """用 curl（Windows 自带）做一次 HTTP 探测，避免引第三方库。"""
    try:
        r = subprocess.run(['curl', '-s', '-o', '/dev/null', '-w', '%{http_code}',
                            '--max-time', str(timeout), url],
                           capture_output=True, text=True, timeout=timeout + 3)
        code = (r.stdout or '').strip()
        return {'ok': code.isdigit() and int(code) > 0 and int(code) != 0, 'code': code}
    except Exception as e:
        return {'ok': False, 'err': type(e).__name__}


def net_snapshot():
    """记录三类可达性：外网(公网) / 局域网(路由器) / 本机服务。
    这是证明「只断外网、保留局域网」的关键证据，必须与串口同一时刻采。"""
    return {
        'at': now_str(),
        'wan_baidu_443': probe_tcp('www.baidu.com', 443),
        'wan_aliyun_443': probe_tcp('www.aliyun.com', 443),
        'lan_router_80': probe_tcp('192.168.31.1', 80),
        'lan_service_5000': probe_tcp('192.168.31.214', 5000),
        'local_service_5000': probe_http('http://127.0.0.1:5000/api/offline_status'),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', default='COM4')
    ap.add_argument('--baud', type=int, default=115200)
    ap.add_argument('--seconds', type=int, default=60, help='抓取时长')
    ap.add_argument('--phase', default='baseline', help='baseline / offline')
    ap.add_argument('--note', default='', help='本次抓取的说明')
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    txt_path = os.path.join(OUT, 'serial_%s_%s.txt' % (args.phase, ts))
    json_path = os.path.join(OUT, 'serial_%s_%s.json' % (args.phase, ts))

    # 开始前先拍一次网络快照
    net_before = net_snapshot()
    print('[' + now_str() + '] 网络快照（开始前）:')
    for k, v in net_before.items():
        print('   %-22s %s' % (k, v))

    try:
        ser = serial.Serial(args.port, args.baud, timeout=1)
    except Exception as e:
        print('打不开串口 %s: %s' % (args.port, e), file=sys.stderr)
        print('（端口是否被 ESP-IDF monitor 或 Arduino 串口监视器占用？）', file=sys.stderr)
        return 2

    print('\n[' + now_str() + '] 开始抓取 %s，%d 秒...（Ctrl+C 提前结束）' % (args.port, args.seconds))
    chunks = []
    t0 = time.time()
    net_mid = None
    try:
        while time.time() - t0 < args.seconds:
            d = ser.read(4096)
            if d:
                chunks.append(d)
                # 每读到内容就实时回显，操作者能看到板子在干什么
                text = d.decode('utf-8', 'replace')
                for line in text.splitlines():
                    if line.strip():
                        print('  ' + line)
            # 一半时再拍一次快照，用于捕捉「抓取途中 WAN 被关掉」的时刻
            if net_mid is None and (time.time() - t0) > args.seconds / 2:
                net_mid = net_snapshot()
                print('\n[' + now_str() + '] 网络快照（中途）:')
                for k, v in net_mid.items():
                    print('   %-22s %s' % (k, v))
                print()
    except KeyboardInterrupt:
        print('\n[' + now_str() + '] 手动中断')
    finally:
        ser.close()

    raw = b''.join(chunks)
    net_after = net_snapshot()

    with open(txt_path, 'wb') as f:
        f.write(raw)

    # 关键标记统计：这些是本次实验要证明的东西
    text_all = raw.decode('utf-8', 'replace')
    def cnt(pat):
        return text_all.count(pat)

    summary = {
        'phase': args.phase,
        'note': args.note,
        'port': args.port,
        'baud': args.baud,
        'started_at': datetime.datetime.fromtimestamp(t0).strftime('%Y-%m-%d %H:%M:%S'),
        'seconds': round(time.time() - t0, 1),
        'bytes': len(raw),
        'markers': {
            'DEV_INFER_ok': cnt('DEV_INFER: label='),
            'DEV_INFER_failed': cnt('DEV_INFER: failed'),
            'LOCAL_TRIGGERED': cnt('LOCAL_TRIGGERED'),
            'CANCEL_TRIGGERED': cnt('CANCEL_TRIGGERED'),
            'REMOTE_ACKED': cnt('REMOTE_ACKED'),
            'server_unreachable': cnt('Server unreachable'),
            'poll_http_fail': cnt('Poll: HTTP open failed'),
            'retransmit_ok': cnt('RETRANSMIT record'),
            'upload_ok': cnt('UPLOAD OK'),
            'esp_tls_timeout': cnt('esp-tls: [sock='),
        },
        'net_before': net_before,
        'net_mid': net_mid,
        'net_after': net_after,
        'txt_file': os.path.relpath(txt_path, BASE).replace('\\', '/'),
    }
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print('\n' + '=' * 60)
    print('抓取结束：%d 字节，%.1f 秒' % (len(raw), summary['seconds']))
    print('关键标记计数：')
    for k, v in summary['markers'].items():
        flag = '  ' if v == 0 else ' *'
        print('  %s %-20s %d' % (flag, k, v))
    print('\n网络快照（结束后）:')
    for k, v in net_after.items():
        print('   %-22s %s' % (k, v))
    print('\n已保存：')
    print('  ' + txt_path)
    print('  ' + json_path)
    return 0


if __name__ == '__main__':
    sys.exit(main())