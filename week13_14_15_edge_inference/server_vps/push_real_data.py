# -*- coding: utf-8 -*-
"""
push_real_data.py —— 把**本机真实采集**的库推上平台

为什么需要它
------------
平台容器内的 `/data` 与 SFTP 侧的 `data/` **不是同一个目录**（evidence/week01/VPS_LIVE_20261210.md 已记录），
所以没法直接把 .db 文件塞进去。只能通过服务自己的 HTTP 接口写入。

本脚本做两件事：
  1. 从本机真实库按表导出为 JSON（只导出真实数据，不造数据）
  2. POST 到平台上的一次性接口 /api/_import（需口令），逐表覆盖写入

用法：
  python push_real_data.py --src <本机db> --url http://123.58.43.162/groups/linsufan \
      --user linsufan --password *** --import-token ***
  python push_real_data.py ... --dry-run     # 只导出、打印规模，不发请求
"""

import argparse
import base64
import json
import os
import sqlite3
import sys
import urllib.request

# 只推这些业务表；sqlite_sequence 这类内部表跳过
SKIP_TABLES = {'sqlite_sequence'}
# 单批最多推多少行（避免请求体过大）
BATCH = 400


def detect_tables(conn):
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    return [r[0] for r in rows if r[0] not in SKIP_TABLES]


def export_table(conn, table, limit=None):
    sql = 'SELECT * FROM "%s"' % table
    if limit:
        sql += ' LIMIT %d' % limit
    cur = conn.execute(sql)
    cols = [d[0] for d in cur.description]
    out = []
    for r in cur:
        out.append({c: (None if v is None else v) for c, v in zip(cols, r)})
    return out


def post_json(url, payload, headers, timeout=120):
    data = json.dumps(payload, ensure_ascii=False, default=str).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST',
                                 headers={'Content-Type': 'application/json', **headers})
    with urllib.request.urlopen(req, timeout=timeout) as f:
        return f.status, json.loads(f.read().decode('utf-8'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True, help='本机真实库路径')
    ap.add_argument('--url', required=True, help='平台地址，如 http://host/groups/linsufan')
    ap.add_argument('--user', required=True)
    ap.add_argument('--password', required=True)
    ap.add_argument('--import-token', required=True)
    ap.add_argument('--only', help='只推指定表，逗号分隔')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--max-rows', type=int, default=0, help='每表最多导出多少行（0=全部）')
    args = ap.parse_args()

    if not os.path.isfile(args.src):
        print('❌ 源库不存在: %s' % args.src)
        return 2

    auth = base64.b64encode(('%s:%s' % (args.user, args.password)).encode()).decode()
    headers = {'Authorization': 'Basic ' + auth, 'X-Import-Token': args.import_token}

    conn = sqlite3.connect(args.src)
    try:
        tables = detect_tables(conn)
        if args.only:
            want = [t.strip() for t in args.only.split(',') if t.strip()]
            tables = [t for t in tables if t in want]

        plan = {}
        for t in tables:
            rows = export_table(conn, t, args.max_rows or None)
            plan[t] = rows
            print('  %-24s %5d 行' % (t, len(rows)))
        print('合计 %d 表 / %d 行' % (len(plan), sum(len(v) for v in plan.values())))

        if args.dry_run:
            print('\n--dry-run：不发送。抽样前 2 行（确认是真数据）：')
            for t, rows in list(plan.items())[:3]:
                print('  [%s]' % t, json.dumps(rows[:2], ensure_ascii=False)[:300])
            return 0

        # 逐表分批推送（表大就分片，服务端是 DELETE 后 INSERT，重复推同一表会覆盖，安全）
        ok_all = True
        for t, rows in plan.items():
            if not rows:
                print('  %-24s 跳过（0 行）' % t)
                continue
            chunks = [rows[i:i + BATCH] for i in range(0, len(rows), BATCH)]
            sent = 0
            for idx, ch in enumerate(chunks):
                # 第 1 批让服务端清表（保证覆盖旧数据），后续批次 append，否则会自我覆盖。
                # 2026-12-10 实测到过：670 行 accelerometer 分两批，第 2 批的 DELETE
                # 把第 1 批插进去的 400 行抹掉，最后只剩 270 行。
                payload = {'tables': {t: ch}, 'append': idx > 0}
                try:
                    status, body = post_json(args.url.rstrip('/') + '/api/_import',
                                             payload, headers)
                except Exception as e:
                    print('  %-24s ❌ 第%d批失败: %s' % (t, idx + 1, e))
                    ok_all = False
                    break
                if not body.get('ok'):
                    print('  %-24s ❌ 第%d批被拒: %s' % (t, idx + 1, body))
                    ok_all = False
                    break
                sent += len(ch)
                print('  %-24s 第%d/%d批 %d 行 -> %s' % (
                    t, idx + 1, len(chunks), len(ch),
                    body.get('report', {}).get(t, {})))
            print('  %-24s 共推 %d 行' % (t, sent))

        # 对账
        try:
            req = urllib.request.Request(args.url.rstrip('/') + '/api/_counts',
                                         headers={'Authorization': 'Basic ' + auth})
            with urllib.request.urlopen(req, timeout=30) as f:
                counts = json.loads(f.read().decode('utf-8'))
            print('\n=== 平台侧行数（对账）===')
            for t, n in (counts.get('counts') or {}).items():
                if t in SKIP_TABLES:
                    continue          # sqlite_sequence 是内部表，不参与对账
                local_n = len(plan.get(t, []))
                flag = '' if (local_n == 0 or n == local_n) else '  << 不一致'
                print('  %-24s 平台=%-6s 本机=%-6s%s' % (t, n, local_n, flag))
        except Exception as e:
            print('对账失败: %s' % e)

        return 0 if ok_all else 1
    finally:
        conn.close()


if __name__ == '__main__':
    sys.exit(main())