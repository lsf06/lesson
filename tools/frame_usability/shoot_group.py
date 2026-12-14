# -*- coding: utf-8 -*-
"""
第8周负样本批量采集：按组连拍 N 张，逐张调 /api/capture_image 并落盘 + 记录 DB 行。

用法（仓库根目录，服务已起在 127.0.0.1:5000，板子在线）：
    python tools/frame_usability/shoot_group.py --group A --n 10
    python tools/frame_usability/shoot_group.py --group E --n 10

设计原则：
- 每张都走真实的 capture_image（建 PENDING → 板子取 → 上传），不是读缓存。
- 只要拿到图，就原样记录：request_id / filename / sha256 / 时间戳 / DB 行。
- 拿不到就如实记 fail，不重试掩盖。
- 输出 JSONL 追加到 evidence/week08/negatives_20261214/raw.jsonl，便于后续统计。
"""
import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
import urllib.request

BASE = 'http://127.0.0.1:5000'
DB = 'week13_14_15_edge_inference/server/sensor_data.db'
CAPDIR = 'week13_14_15_edge_inference/server/static/captured'
OUTDIR = 'evidence/week08/negatives_20261214'


def post(path, payload, timeout=90):
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    t0 = time.time()
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read().decode('utf-8', 'replace')
            return r.status, body, round(time.time() - t0, 2)
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'replace')
        return e.code, body, round(time.time() - t0, 2)
    except Exception as e:
        return None, json.dumps({'exception': str(e)[:200]}), round(time.time() - t0, 2)


def db_rows(since_id):
    if not os.path.isfile(DB):
        return []
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(
        'SELECT id, filename, source, created_at FROM captured_images WHERE id>? ORDER BY id',
        (since_id,))]
    c.close()
    return rows


def max_img_id():
    if not os.path.isfile(DB):
        return 0
    c = sqlite3.connect(DB)
    v = c.execute('SELECT COALESCE(MAX(id),0) FROM captured_images').fetchone()[0]
    c.close()
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--group', required=True, help='组标签，如 A/B/C/D/E')
    ap.add_argument('--n', type=int, default=10)
    ap.add_argument('--interval', type=float, default=2.0,
                    help='两张之间的间隔秒数（协议要求 2s）')
    args = ap.parse_args()

    os.makedirs(OUTDIR, exist_ok=True)
    out_jsonl = os.path.join(OUTDIR, 'raw.jsonl')

    print(f'=== 组 {args.group}：计划 {args.n} 张，间隔 {args.interval}s ===')
    ok = fail = 0
    for i in range(1, args.n + 1):
        before = max_img_id()
        t_start = time.strftime('%Y-%m-%d %H:%M:%S')
        status, body, elapsed = post('/api/capture_image', {})
        rec = {'group': args.group, 'seq': i, 'request_started': t_start,
               'http': status, 'elapsed_s': elapsed,
               'max_img_id_before': before}

        row = None
        new_rows = db_rows(before)
        if new_rows:
            row = new_rows[-1]
        rec['db_row'] = row

        # 找刚写出的文件
        fn = row['filename'] if row else None
        path = os.path.join(CAPDIR, fn) if fn else None
        if path and os.path.isfile(path):
            raw = open(path, 'rb').read()
            rec['file'] = fn
            rec['bytes'] = len(raw)
            rec['sha256'] = hashlib.sha256(raw).hexdigest()
            ok += 1
            tag = 'OK '
        else:
            rec['file'] = None
            fail += 1
            tag = 'FAIL'

        # 记录响应里是否明确说成功
        try:
            j = json.loads(body)
            rec['resp_success'] = j.get('success')
            rec['resp_source'] = j.get('source')
            rec['resp_error'] = j.get('error')
        except Exception:
            rec['resp_raw'] = body[:300]

        print(f'  [{i:2d}/{args.n}] {tag} http={status} {elapsed:5.2f}s '
              f'file={fn} {(rec.get("bytes") or 0)}B')

        with open(out_jsonl, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')

        if i < args.n:
            time.sleep(args.interval)

    print(f'=== 组 {args.group} 完成：成功 {ok} / 失败 {fail} ===')
    return 0 if fail == 0 else 1


if __name__ == '__main__':
    sys.exit(main())