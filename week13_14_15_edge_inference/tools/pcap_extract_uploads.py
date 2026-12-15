# -*- coding: utf-8 -*-
"""第15周：从 pktmon 抓的 pcapng 里提取真实上行 HTTP 请求（不依赖 tshark/scapy）

为什么要自己解析：
  本机没有 tshark / scapy / pyshark / Npcap，一个都没有；
  pktmon 导出的是 802.11 帧（不是以太网帧），通用工具按以太网解析会全部错位。
  所以这里按 802.11 → LLC/SNAP → IPv4 → TCP 逐层剥，只取需要的字段。

只做一件事：把板子真实发出的 POST /api/upload 请求体原样取出来，
交给 replay_capture.py replay 去重放。payload 不做任何改写——
改了就变成"我编的数据"，不是"真实抓包的包"。
"""
import json
import os
import struct
import sys

LLC_SNAP = b'\xaa\xaa\x03\x00\x00\x00'


def iter_pcapng_packets(path):
    """遍历 pcapng 的 Enhanced Packet Block，产出原始帧字节。"""
    with open(path, 'rb') as f:
        d = f.read()
    off = 0
    while off < len(d) - 8:
        btype, blen = struct.unpack_from('<II', d, off)
        if blen < 12 or off + blen > len(d):
            break
        body = d[off + 8:off + blen - 4]
        if btype == 6:  # EPB
            _iface, _th, _tl, cap_len, _orig = struct.unpack_from('<IIIII', body, 0)
            yield body[20:20 + cap_len]
        off += blen


def parse_tcp_streams(pcap_path):
    """把双向流按 (方向, 端口) 聚合成字节串。

    返回 {port: {'req': bytes, 'resp': bytes}}
    """
    flows = {}
    for pkt in iter_pcapng_packets(pcap_path):
        idx = pkt.find(LLC_SNAP)
        if idx < 0:
            continue
        ip = pkt[idx + 8:]
        if len(ip) < 20 or (ip[0] >> 4) != 4 or ip[9] != 6:
            continue
        ihl = (ip[0] & 0xF) * 4
        tcp = ip[ihl:]
        if len(tcp) < 20:
            continue
        sp, dp = struct.unpack_from('>HH', tcp, 0)
        doff = (tcp[12] >> 4) * 4
        payload = tcp[doff:]
        if not payload:
            continue
        # 以"客户端端口"为流标识：板子侧是随机高位端口，服务端固定 5000
        if sp == 5000:
            port, side = dp, 'resp'
        elif dp == 5000:
            port, side = sp, 'req'
        else:
            continue
        f = flows.setdefault(port, {'req': b'', 'resp': b''})
        f[side] += payload
    return flows


def extract_uploads(pcap_path):
    """从聚合出的流里挑出 POST /api/upload，解析 JSON 体。"""
    out = []
    for port, f in sorted(parse_tcp_streams(pcap_path).items()):
        txt = f['req'].decode('utf-8', 'replace')
        if 'POST /api/upload' not in txt:
            continue
        b = txt.find('{')
        if b < 0:
            continue
        # 花括号配对，避免把后面粘连的下一段请求也算进来
        depth, end = 0, -1
        for i in range(b, len(txt)):
            if txt[i] == '{':
                depth += 1
            elif txt[i] == '}':
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end < 0:
            continue
        body = txt[b:end]
        try:
            obj = json.loads(body)
        except Exception:
            continue
        resp = f['resp'].decode('utf-8', 'replace')
        status = ''
        for line in resp.splitlines():
            if line.startswith('HTTP/'):
                status = line.strip()
                break
        out.append({
            'client_port': port,
            'payload': obj,
            'resp_status': status,
            'req_bytes': len(f['req']),
            'resp_bytes': len(f['resp']),
        })
    return out


def main():
    if len(sys.argv) < 2:
        print('用法: python pcap_extract_uploads.py <pcapng> [--emit 目录]')
        return 2
    pcap = sys.argv[1]
    emit_dir = ''
    if '--emit' in sys.argv:
        emit_dir = sys.argv[sys.argv.index('--emit') + 1]

    if not os.path.exists(pcap):
        print('[FAIL] 文件不存在: %s' % pcap)
        return 2

    ups = extract_uploads(pcap)
    print('文件: %s' % pcap)
    print('提取到 POST /api/upload: %d 条\n' % len(ups))

    for i, u in enumerate(ups, 1):
        p = u['payload']
        print('--- 第 %d 条（客户端端口 %d）---' % (i, u['client_port']))
        print('  device_id     = %s' % p.get('device_id'))
        print('  ax/ay/az      = %s / %s / %s' % (p.get('ax'), p.get('ay'), p.get('az')))
        print('  device_time   = %s' % p.get('device_time'))
        print('  original_ts   = %s   <- 判重身份' % p.get('original_ts'))
        print('  retransmit_ts = %s' % p.get('retransmit_ts'))
        print('  request_id    = %s' % p.get('request_id'))
        print('  响应           = %s' % (u['resp_status'] or '(无)'))

    if emit_dir and ups:
        os.makedirs(emit_dir, exist_ok=True)
        for u in ups:
            name = 'payload_%s_%s.json' % (u['payload'].get('device_id', 'dev'),
                                           u['payload'].get('original_ts', 'na'))
            with open(os.path.join(emit_dir, name), 'w', encoding='utf-8') as f:
                json.dump(u['payload'], f, ensure_ascii=False, indent=1)
        print('\n已导出 %d 个 payload 到 %s' % (len(ups), emit_dir))
    return 0 if ups else 1


if __name__ == '__main__':
    sys.exit(main())