#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第15周：查库里「同一事件被记多次」的重复组（默认只看不改）

判据：(device_id, original_ts)。original_ts<=0 的行不参与判重（老固件没有事件时间，识别不了身份）。

用法：
    python week13_14_15_edge_inference/tools/dedup_check.py              # 只报告（dry-run）
    python week13_14_15_edge_inference/tools/dedup_check.py --json out.json
    python week13_14_15_edge_inference/tools/dedup_check.py --apply      # 真删（每组只留 id 最小的那行）

⚠️ --apply 会删数据，不可逆。默认不删；删除前请把输出给人确认。
"""
import argparse
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DEFAULT_DB = os.path.join(ROOT, 'week13_14_15_edge_inference', 'server', 'sensor_data.db')


def connect(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def find_groups(conn):
    rows = conn.execute(
        '''SELECT device_id, original_ts, COUNT(*) AS n,
                  GROUP_CONCAT(id) AS ids, GROUP_CONCAT(data_origin) AS origins,
                  GROUP_CONCAT(ax) AS axs
           FROM accelerometer
           WHERE original_ts IS NOT NULL AND original_ts > 0
           GROUP BY device_id, original_ts
           HAVING n > 1
           ORDER BY n DESC, original_ts DESC'''
    ).fetchall()
    return [dict(r) for r in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=DEFAULT_DB)
    ap.add_argument('--json', default='')
    ap.add_argument('--apply', action='store_true', help='真删（每组保留 id 最小的一行）')
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print('[FATAL] 库不存在: %s' % args.db)
        return 2

    conn = connect(args.db)
    total = conn.execute('SELECT COUNT(*) FROM accelerometer').fetchone()[0]
    groups = find_groups(conn)
    dup_rows = sum(g['n'] - 1 for g in groups)

    print('库: %s' % args.db)
    print('总行数: %d ｜ 重复组: %d ｜ 多出来的行: %d' % (total, len(groups), dup_rows))
    if groups:
        print('%-22s %-12s %-3s %-22s %-22s' % ('device_id', 'original_ts', 'n', 'ids', 'origins'))
        for g in groups:
            print('%-22s %-12s %-3s %-22s %-22s'
                  % (g['device_id'], g['original_ts'], g['n'], g['ids'], g['origins']))
    else:
        print('没有重复组（当前判据下）。')

    out = {
        'db': args.db,
        'total_rows': total,
        'duplicate_groups': groups,
        'extra_rows': dup_rows,
        'mode': 'apply' if args.apply else 'dry-run',
    }

    if args.apply and groups:
        removed = []
        for g in groups:
            ids = sorted(int(x) for x in g['ids'].split(','))
            keep = ids[0]
            for rid in ids[1:]:
                conn.execute('DELETE FROM accelerometer WHERE id=?', (rid,))
                removed.append({'id': rid, 'kept_id': keep, 'device_id': g['device_id'],
                                'original_ts': g['original_ts']})
        conn.commit()
        out['removed'] = removed
        print('已删除 %d 行（每组保留 id 最小的一行）: %s'
              % (len(removed), [r['id'] for r in removed]))

    conn.close()
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print('written:', args.json)
    else:
        print(json.dumps({k: out[k] for k in ('total_rows', 'extra_rows', 'mode')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
