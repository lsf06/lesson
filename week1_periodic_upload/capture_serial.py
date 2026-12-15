# -*- coding: utf-8 -*-
"""第1周 VPS 直传：串口取证（抓原始输出 + 判定是否还有本机中转）

为什么要单独一个脚本：
  idf.py monitor 是交互式的，抓完不好落盘、也不好自动判定；
  而这次要证明的恰恰是"串口里有没有出现本机地址"这种可以被机器判定的东西。

判定依据（重要）：
  main.c:333 的 printf("UPLOAD [n]: ...") **没有 #if 包裹**，切到 VPS 后照样打印。
  它只是"准备上报"的本地日志，不是"本机中转"的标志。
  真正的判据是：
    - 串口里有没有出现 '10.1.41.43'（本机 Flask 地址）→ 有就是还在走中转
    - 有没有成功的 HTTP 上报、STATS 是否 fail=0
  所以本脚本统计的是地址出现次数，不是 UPLOAD 行数。

用法：
  python week1_periodic_upload/capture_serial.py --port COM4 --seconds 90 --out out.txt
  python week1_periodic_upload/capture_serial.py --port COM4 --seconds 90 --expect vps
"""
import argparse
import datetime
import json
import os
import sys
import time

try:
    import serial
except ImportError:
    print('缺少 pyserial：pip install pyserial', file=sys.stderr)
    sys.exit(2)

LOCAL_MARK = '10.1.41.43'          # 本机 Flask 地址（中转的特征）
VPS_MARK = '123.58.43.162'         # 课程平台公网入口


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', default='COM4')
    ap.add_argument('--baud', type=int, default=115200)
    ap.add_argument('--seconds', type=int, default=90)
    ap.add_argument('--out', default='')
    ap.add_argument('--expect', default='vps', choices=['vps', 'local'],
                    help='期望的上报目标，用于给出 PASS/FAIL')
    ap.add_argument('--reset', action='store_true',
                    help='抓之前先复位板子（DTR/RTS），确保看到从启动开始的完整输出')
    args = ap.parse_args()

    try:
        ser = serial.Serial(args.port, args.baud, timeout=1)
    except Exception as e:
        print('打不开串口 %s: %s' % (args.port, e), file=sys.stderr)
        print('（是否被 ESP-IDF monitor / 串口助手占用？）', file=sys.stderr)
        return 3

    if args.reset:
        # EN 拉低复位；很多 USB-Serial/JTAG 板子有效
        ser.setDTR(False)
        ser.setRTS(True)
        time.sleep(0.15)
        ser.setRTS(False)
        time.sleep(0.05)

    print('[%s] 开始抓 %s，%d 秒...' % (
        datetime.datetime.now().strftime('%H:%M:%S'), args.port, args.seconds))

    t0 = time.time()
    lines = []
    try:
        while time.time() - t0 < args.seconds:
            raw = ser.read(4096)
            if not raw:
                continue
            text = raw.decode('utf-8', 'replace')
            for ln in text.splitlines():
                if ln.strip():
                    lines.append(ln)
                    print('  ' + ln)
    except KeyboardInterrupt:
        print('\n[手动中断]')
    finally:
        ser.close()

    text_all = '\n'.join(lines)
    stats = {
        'port': args.port,
        'baud': args.baud,
        'seconds': round(time.time() - t0, 1),
        'started_at': datetime.datetime.fromtimestamp(t0).strftime('%Y-%m-%d %H:%M:%S'),
        'lines': len(lines),
        'local_addr_hits': text_all.count(LOCAL_MARK),
        'vps_addr_hits': text_all.count(VPS_MARK),
        'upload_printf': text_all.count('UPLOAD ['),
        'http_200': text_all.count('HTTP 200'),
        'http_non200': text_all.count('non-200'),
        'upload_failed': text_all.count('HTTP upload failed'),
        'wifi_got_ip': 'Got IP' in text_all,
        'sntp_synced': 'SNTP synced' in text_all or 'time synced' in text_all,
    }

    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(text_all)
        meta = os.path.splitext(args.out)[0] + '.json'
        with open(meta, 'w', encoding='utf-8') as f:
            json.dump(stats, f, ensure_ascii=False, indent=1)
        print('\n已保存: %s' % args.out)
        print('      %s' % meta)

    print('\n' + '=' * 58)
    print('统计：')
    for k, v in stats.items():
        if k in ('port', 'baud', 'started_at'):
            continue
        print('  %-16s %s' % (k, v))

    # ── 判定 ──
    print('\n判定（期望 = %s）：' % args.expect)
    ok = True
    if args.expect == 'vps':
        # 前置条件：板子必须真的连上网并上报过。
        # 否则"没出现本机地址"毫无意义——板子根本没发数据，自然搜不到。
        # 2026-12-15 踩过：WiFi 连不上（reason=201），零条上报，
        # local_addr_hits=0 让脚本报了 PASS，那是假 PASS。
        no_traffic = (stats['upload_printf'] == 0 and stats['http_200'] == 0)
        if no_traffic:
            print('  [FAIL] 板子没有产生任何上报记录（UPLOAD=0 且 HTTP 200=0）。')
            print('         这种情况下"没有本机地址"不能证明直传——板子压根没上网。')
            print('         先检查 WiFi 是否连上（串口搜 reason=201 / Got IP）。')
            ok = False
        elif not stats['wifi_got_ip']:
            print('  [WARN] 未看到 "Got IP"，但已有上报记录，判定仅供参考')

        if stats['local_addr_hits'] > 0:
            print('  [FAIL] 串口仍出现 %s 共 %d 次 —— 还在走本机中转'
                  % (LOCAL_MARK, stats['local_addr_hits']))
            ok = False
        elif not no_traffic:
            print('  [OK]   串口未出现 %s —— 本机中转已断' % LOCAL_MARK)

        if stats['http_non200'] > 0 or stats['upload_failed'] > 0:
            print('  [WARN] 有失败上报: non-200=%d, failed=%d —— 平台侧可能有问题'
                  % (stats['http_non200'], stats['upload_failed']))
    else:
        if stats['local_addr_hits'] == 0:
            print('  [WARN] 期望本机目标，但没看到 %s' % LOCAL_MARK)

    # 提醒：不要用 UPLOAD 行数判定
    if stats['upload_printf'] > 0:
        print('\n  说明：UPLOAD [n] 出现 %d 次，但该 printf 无 #if 包裹，'
              % stats['upload_printf'])
        print('       两种模式下都会打印，**不能**作为"是否中转"的依据。')

    print('\n最终: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())