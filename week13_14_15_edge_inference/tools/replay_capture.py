# -*- coding: utf-8 -*-
"""第15周：真实链路抓包（pktmon）+ 同一事件 HTTP 重放取证

为什么不用 tcpreplay：
  板子上行走的是已建立的 TCP 连接（源 192.168.31.137 → 192.168.31.214:5000）。
  tcpreplay 把旧包原样注入，序列号/ACK/时间戳都对不上当前连接，
  内核会直接 RST 或丢弃，包**根本到不了 Flask 应用层**。
  那样 dedup_check 前后都是 0 新增，但这是"包没进去"，不是"去重生效"——
  拿这个当证据是假的。所以本工具分两件事，各自证明各自的东西：
    ① pktmon 抓真实上行包 → 证明"这个请求真的存在于链路"
    ② 用抓到的真实 payload 走 HTTP 重放 → 证明"同一个事件进应用层多次只落一行"

抓包需要管理员权限：
  pktmon 启动/停止/导出都需要提权。普通权限会报"拒绝访问"。
  因此 --capture 阶段必须用管理员 PowerShell 运行，或用 --print-cmds
  打印出命令让操作者自己粘到管理员窗口执行。

用法：
  # 1) 抓包（管理员）
  python week13_14_15_edge_inference/tools/replay_capture.py capture --seconds 45
  # 2) 查看抓到了什么（普通权限即可）
  python week13_14_15_edge_inference/tools/replay_capture.py inspect --pcap xxx.pcapng
  # 3) 重放（普通权限，默认 dry-run 只报告不写库）
  python week13_14_15_edge_inference/tools/replay_capture.py replay --payload xxx.json --times 3
  # 4) 打印管理员命令（不方便提权时）
  python week13_14_15_edge_inference/tools/replay_capture.py print-cmds
"""
import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(REPO, 'evidence', 'week15')
DB = os.path.join(REPO, 'week13_14_15_edge_inference', 'server', 'sensor_data.db')
BASE = 'http://127.0.0.1:5000'


def now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def ts_name():
    return datetime.datetime.now().strftime('%Y%m%d_%H%M%S')


def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# ─────────────────────────── 抓包 ───────────────────────────
def cmd_capture(args):
    """pktmon 抓本机与板子之间的 5000 端口流量。

    只抓 5000：噪声小，且能精确定位到 Flask 的上行接口。
    注意 pktmon 的过滤器作用于"进出本机的包"，所以板子→本机也包含在内。
    """
    if not is_admin():
        print('[FAIL] 需要管理员权限。当前非管理员，pktmon 会报"拒绝访问"。')
        print('       两个办法：')
        print('       a) 用管理员身份的 PowerShell 重跑本命令')
        print('       b) 先跑一次： python %s print-cmds' % os.path.basename(__file__))
        print('          把打印出来的命令粘到管理员窗口执行')
        return 3

    os.makedirs(OUT, exist_ok=True)
    tag = ts_name()
    etl = os.path.join(OUT, 'replay_capture_%s.etl' % tag)
    pcap = os.path.join(OUT, 'replay_capture_%s.pcapng' % tag)

    def run(c, check=False):
        print('  $ ' + ' '.join(c))
        r = subprocess.run(c, capture_output=True, text=True)
        if r.stdout.strip():
            print('    ' + r.stdout.strip().replace('\n', '\n    '))
        if r.stderr.strip():
            print('    [stderr] ' + r.stderr.strip().replace('\n', '\n    '))
        if check and r.returncode != 0:
            raise RuntimeError('命令失败: %s' % ' '.join(c))
        return r

    try:
        print('[%s] 重置 pktmon 过滤器与组件...' % now())
        run(['pktmon', 'filter', 'remove'])
        run(['pktmon', 'stop'])
        # 只留 5000 端口：板子上行 + 服务端响应
        run(['pktmon', 'filter', 'add', 'w15', '-p', '5000'], check=True)

        print('\n[%s] 开始抓包，%d 秒...' % (now(), args.seconds))
        run(['pktmon', 'start', '--capture', '--comp', 'nics', '--pkt-size', '0'], check=True)
        t0 = time.time()
        while time.time() - t0 < args.seconds:
            left = int(args.seconds - (time.time() - t0))
            print('  抓包中... 剩余 %ds' % left, end='\r')
            time.sleep(1)
        print()
        run(['pktmon', 'stop'], check=True)

        print('[%s] 导出 etl → pcapng...' % now())
        run(['pktmon', 'etl2pcap', etl, '--out', pcap], check=True)

        size = os.path.getsize(pcap) if os.path.exists(pcap) else 0
        info = {
            'at': now(),
            'seconds': args.seconds,
            'filter': 'port 5000',
            'etl': os.path.relpath(etl, REPO).replace('\\', '/'),
            'pcap': os.path.relpath(pcap, REPO).replace('\\', '/'),
            'pcap_bytes': size,
            'admin': True,
        }
        with open(os.path.join(OUT, 'replay_capture_%s.json' % tag), 'w', encoding='utf-8') as f:
            json.dump(info, f, ensure_ascii=False, indent=1)
        print('\n已保存:')
        print('  ' + info['pcap'] + '  (%d bytes)' % size)
        print('  ' + info['etl'])
        if size == 0:
            print('\n[WARN] pcap 为 0 字节：抓包期间可能没有任何 5000 端口流量。')
            print('       验收要求至少一次真实上行，请确认板子在线、并在抓包期间保持轮询。')
        return 0
    except Exception as e:
        print('[FAIL] %s' % e)
        run(['pktmon', 'stop'])
        return 4


def cmd_print_cmds(args):
    """把管理员命令打印出来，方便手动执行。"""
    tag = '<时间戳>'
    print('# 在【管理员 PowerShell】里依次执行（把 <时间戳> 换成实际时间）：\n')
    print('cd "%s"' % OUT)
    print('pktmon filter remove')
    print('pktmon stop')
    print('pktmon filter add w15 -p 5000')
    print('pktmon start --capture --comp nics --pkt-size 0')
    print('# ... 等 45 秒，确保板子至少上行一次 ...')
    print('pktmon stop')
    print('pktmon etl2pcap replay_capture_%s.etl --out replay_capture_%s.pcapng' % (tag, tag))
    print('\n# 然后用普通权限检查：')
    print('python week13_14_15_edge_inference/tools/replay_capture.py inspect --pcap <导出的 pcapng>')
    return 0


# ─────────────────────────── 解析 pcap ───────────────────────────
def parse_pcap_for_uploads(path):
    """不依赖 tshark：直接从 pcap/pcapng 里搜 HTTP 请求体。

    做法：pcap 里 TCP 载荷是明文 ASCII JSON（板子不做压缩/加密），
    直接扫字节找 'POST /api/upload' 和紧随其后的 JSON。
    这比引第三方库可靠——机器上 scapy/pyshark/tshark 全都没有。
    """
    with open(path, 'rb') as f:
        raw = f.read()

    hits = []
    # 找 "POST /api/upload"
    for m in re.finditer(rb'POST\s+/api/upload[^\r\n]*\r\n', raw):
        start = m.end()
        # 往后找空行后的 JSON 体
        seg = raw[start:start + 4096]
        hdr_end = seg.find(b'\r\n\r\n')
        if hdr_end < 0:
            continue
        body = seg[hdr_end + 4:]
        # JSON 体以 { 开头，取到配对的 }
        b = body.find(b'{')
        if b < 0:
            continue
        depth = 0
        end = -1
        for i in range(b, min(len(body), b + 2048)):
            if body[i:i + 1] == b'{':
                depth += 1
            elif body[i:i + 1] == b'}':
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end < 0:
            continue
        try:
            obj = json.loads(body[b:end].decode('utf-8', 'replace'))
        except Exception:
            continue
        hits.append({
            'offset': m.start(),
            'request_line': m.group(0).decode('ascii', 'replace').strip(),
            'payload': obj,
        })
    return hits


def cmd_inspect(args):
    """查看抓到的包里有几次真实上行、payload 长什么样。"""
    p = args.pcap
    if not os.path.exists(p):
        print('[FAIL] 文件不存在: %s' % p)
        return 2
    hits = parse_pcap_for_uploads(p)
    print('文件: %s (%d bytes)' % (p, os.path.getsize(p)))
    print('解析到 /api/upload 请求: %d 次' % len(hits))
    for i, h in enumerate(hits, 1):
        d = h['payload']
        print('\n--- 第 %d 次 ---' % i)
        print('  device_id   = %s' % d.get('device_id'))
        print('  ax/ay/az    = %s / %s / %s' % (d.get('ax'), d.get('ay'), d.get('az')))
        print('  device_time = %s' % d.get('device_time'))
        print('  original_ts = %s' % d.get('original_ts'))
        print('  retransmit_ts = %s' % d.get('retransmit_ts'))
        print('  request_id  = %s' % d.get('request_id'))

    if args.emit:
        # 取最后一条真实上行作为重放样本（最新、必然已入库）
        if not hits:
            print('\n[FAIL] 没有可用 payload，无法生成样本')
            return 3
        sample = hits[-1]['payload']
        with open(args.emit, 'w', encoding='utf-8') as f:
            json.dump(sample, f, ensure_ascii=False, indent=1)
        print('\n已把最后一条真实上行写成重放样本: %s' % args.emit)
        print('  original_ts = %s（这就是"同一事件"的身份）' % sample.get('original_ts'))
    return 0


# ─────────────────────────── 重放 ───────────────────────────
def dedup_state():
    """内联一份与 dedup_check.py 同判据的统计，便于前后对照。"""
    import sqlite3
    conn = sqlite3.connect(DB)
    total = conn.execute('SELECT COUNT(*) FROM accelerometer').fetchone()[0]
    groups = conn.execute(
        '''SELECT COUNT(*) FROM (
             SELECT device_id, original_ts FROM accelerometer
             WHERE original_ts IS NOT NULL AND original_ts > 0
             GROUP BY device_id, original_ts HAVING COUNT(*) > 1)'''
    ).fetchone()[0]
    conn.close()
    return {'total_rows': total, 'duplicate_groups': groups}


def cmd_replay(args):
    """用真实 payload 走 HTTP 重放，验证同一事件多次只落一行。"""
    if not os.path.exists(args.payload):
        print('[FAIL] payload 文件不存在: %s' % args.payload)
        return 2
    with open(args.payload, 'r', encoding='utf-8') as f:
        payload = json.load(f)

    print('重放样本: %s' % args.payload)
    print('  device_id   = %s' % payload.get('device_id'))
    print('  original_ts = %s  ← 判重身份' % payload.get('original_ts'))
    print('  ax/ay/az    = %s/%s/%s' % (payload.get('ax'), payload.get('ay'), payload.get('az')))

    before = dedup_state()
    print('\n重放前: 总行数 %d ｜ 重复组 %d' % (before['total_rows'], before['duplicate_groups']))

    if args.dry_run:
        print('\n[dry-run] 未发送任何请求。确认无误后去掉 --dry-run。')
        return 0

    results = []
    import urllib.request
    for i in range(1, args.times + 1):
        req = urllib.request.Request(
            BASE + '/api/upload',
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST')
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                body = r.read().decode('utf-8', 'replace')
                results.append({'n': i, 'http': r.status, 'body': body})
                print('  第 %d 次: HTTP %d  %s' % (i, r.status, body.strip()[:160]))
        except Exception as e:
            results.append({'n': i, 'error': str(e)})
            print('  第 %d 次: 失败 %s' % (i, e))
        time.sleep(0.4)

    after = dedup_state()
    print('\n重放后: 总行数 %d ｜ 重复组 %d' % (after['total_rows'], after['duplicate_groups']))

    # 关键：必须先确认请求真的进了服务端，否则"0 新增"毫无意义——
    # 请求全失败时库也不会变，那不是去重生效，是包压根没进去。
    # 之前踩过：服务挂了，12 次重放全 WinError 10061，脚本却报 PASS。
    ok_resp = [r for r in results if r.get('http') == 200]
    failed = [r for r in results if 'error' in r]
    if not ok_resp:
        print('\n结论: INVALID（不可作证据）')
        print('  成功送达 0/%d 次，全部失败。库未变化是因为请求没进去，' % args.times)
        print('  不能据此判断去重逻辑。请先确认 5000 服务在线再重跑。')
        verdict = 'INVALID'
        delta = after['total_rows'] - before['total_rows']
        new_groups = after['duplicate_groups'] - before['duplicate_groups']
    else:
        delta = after['total_rows'] - before['total_rows']
        new_groups = after['duplicate_groups'] - before['duplicate_groups']

        # 关键：全库总行数会被板子实时上行污染。
        # 板子每秒轮询、几秒上报一次，重放的几秒里它可能刚好又入库 1~2 行，
        # 那种"新增"是板子的真实数据，不是重放造成的。
        # 真正该看的是：我们重放的这个 original_ts，库内是否仍然只有 1 行。
        import sqlite3 as _sq
        _c = _sq.connect(DB)
        _n = _c.execute('SELECT COUNT(*) FROM accelerometer WHERE device_id=? AND original_ts=?',
                        (payload.get('device_id'), payload.get('original_ts'))).fetchone()[0]
        _c.close()
        rows_for_ts = _n

        verdict = 'PASS' if (rows_for_ts == 1 and new_groups == 0) else 'FAIL'
        print('\n结论: %s' % verdict)
        print('  成功送达 %d/%d 次' % (len(ok_resp), args.times))
        print('  该 original_ts 在库内行数 = %d（期望 1，重放不应增加）' % rows_for_ts)
        print('  全库总行数变化 = %+d' % delta)
        if delta != 0:
            print('    [说明] 全库增量受板子实时上行影响，不等于重放造成；以上面"+该 ts 行数"为准')
        print('  新增重复组 = %d（期望 0）' % new_groups)
        if failed:
            print('  [注意] 有 %d 次请求失败，结论仅基于成功的 %d 次' % (len(failed), len(ok_resp)))

    rec = {
        'at': now(),
        'payload_file': os.path.relpath(args.payload, REPO).replace('\\', '/'),
        'device_id': payload.get('device_id'),
        'original_ts': payload.get('original_ts'),
        'times': args.times,
        'delivered_ok': len(ok_resp),
        'delivered_failed': len(failed),
        'before': before,
        'after': after,
        'delta_rows': delta,
        'delta_groups': new_groups,
        'rows_for_replayed_ts': rows_for_ts,
        'verdict': verdict,
        'responses': results,
    }
    outp = os.path.join(OUT, 'replay_http_%s.json' % ts_name())
    os.makedirs(OUT, exist_ok=True)
    with open(outp, 'w', encoding='utf-8') as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    print('\n已保存: %s' % os.path.relpath(outp, REPO).replace('\\', '/'))
    return 0 if verdict == 'PASS' else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)

    c = sub.add_parser('capture', help='pktmon 抓包（需管理员）')
    c.add_argument('--seconds', type=int, default=45)
    c.set_defaults(func=cmd_capture)

    p = sub.add_parser('print-cmds', help='打印管理员命令')
    p.set_defaults(func=cmd_print_cmds)

    i = sub.add_parser('inspect', help='解析 pcap 里的上行请求')
    i.add_argument('--pcap', required=True)
    i.add_argument('--emit', default='', help='把最后一条真实上行导出成重放样本')
    i.set_defaults(func=cmd_inspect)

    r = sub.add_parser('replay', help='HTTP 重放同一事件')
    r.add_argument('--payload', required=True)
    r.add_argument('--times', type=int, default=3)
    r.add_argument('--dry-run', action='store_true', default=False)
    r.set_defaults(func=cmd_replay)

    args = ap.parse_args()
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())