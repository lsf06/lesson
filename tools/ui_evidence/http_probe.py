# -*- coding: utf-8 -*-
"""
http_probe.py - 用本地 HTTP 客户端测 /api/nlp 的真实往返耗时（含服务端处理）。

用法：
  python http_probe.py --url http://127.0.0.1:5006 --text "查看最新数据" --n 3
输出：每行一个 JSON（elapsed_ms / status / task_state / reply 前 60 字）。
"""
import argparse
import json
import sys
import time
import urllib.request
import urllib.error

sys.stdout.reconfigure(encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', required=True)
    ap.add_argument('--text', default='查看最新数据')
    ap.add_argument('--n', type=int, default=3)
    ap.add_argument('--timeout', type=float, default=60.0)
    args = ap.parse_args()

    out = []
    for i in range(args.n):
        body = json.dumps({'text': args.text}).encode('utf-8')
        req = urllib.request.Request(args.url.rstrip('/') + '/api/nlp', data=body, method='POST',
                                     headers={'Content-Type': 'application/json'})
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=args.timeout) as resp:
                raw = resp.read().decode('utf-8', 'replace')
                dt = (time.perf_counter() - t0) * 1000.0
                try:
                    js = json.loads(raw)
                except Exception:
                    js = {}
                rec = {'i': i, 'elapsed_ms': round(dt, 2), 'status': resp.status,
                       'task_state': js.get('task_state'), 'tool_used': js.get('tool_used'),
                       'reply_head': (js.get('reply') or '')[:60], 'success': js.get('success')}
        except Exception as e:
            dt = (time.perf_counter() - t0) * 1000.0
            rec = {'i': i, 'elapsed_ms': round(dt, 2), 'error': str(e)}
        out.append(rec)
        print(json.dumps(rec, ensure_ascii=False))
        sys.stdout.flush()
    print(json.dumps({'summary': out}, ensure_ascii=False))


if __name__ == '__main__':
    main()
