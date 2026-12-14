#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第15周：同一事件重放不重复入库 —— 前后对照实测

测什么：
    同一个 (device_id, original_ts) 连续上报 3 次（其中 1 次数值不同），
    看 accelerometer 表里到底落几行、落的值是哪一次。

怎么测才不算造假：
    · 用真实的上传端点 POST /api/upload（Flask test_client，不伪造响应）
    · 数据库指向临时文件，**不碰仓库 evidence 用的库**
    · 关闭 vps_forward / vps_bridge（测试数据绝不出网）
    · 跑两次：修之前一次（--label before）、改完代码再一次（--label after），两份结果都留着

用法：
    python week13_14_15_edge_inference/tools/test_replay_dedup.py --label before
    python week13_14_15_edge_inference/tools/test_replay_dedup.py --label after
"""
import argparse
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SERVER_DIR = os.path.join(ROOT, 'week13_14_15_edge_inference', 'server')
sys.path.insert(0, SERVER_DIR)

import app as W  # noqa: E402

TMP_DIR = tempfile.mkdtemp(prefix='w15_replay_')
W.DB_PATH = os.path.join(TMP_DIR, 'sensor_data.db')
W.vps_forward = None          # 测试数据绝不出网
W.vps_bridge = None
W.init_db()
W.init_vision_db()
W.init_source_states_db()

client = W.app.test_client()
DEV = 'TEST_REPLAY_W15'
TS0 = 1765000000              # 设备侧的原始事件时间（重放时不变）
TS1 = TS0 + 10000


def post(ax, original_ts, note):
    payload = {
        'device_id': DEV,
        'ax': ax, 'ay': 0.4, 'az': -1.05,
        'device_time': '2026-12-14 17:00:00',
        'original_ts': original_ts,
        'retransmit_ts': 0,
        'data_origin': 'simulated',     # 标记：测试注入，不是真机
    }
    r = client.post('/api/upload', json=payload)
    body = r.get_json(silent=True)
    return {'step': note, 'http': r.status_code, 'resp': body}


def count_rows():
    conn = sqlite3.connect(W.DB_PATH)
    conn.row_factory = sqlite3.Row
    n = conn.execute('SELECT COUNT(*) c FROM accelerometer WHERE device_id=?', (DEV,)).fetchone()['c']
    rows = conn.execute(
        'SELECT id, ax, ay, az, original_ts, delivery_status FROM accelerometer '
        'WHERE device_id=? ORDER BY id', (DEV,)).fetchall()
    conn.close()
    return n, [dict(r) for r in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--label', default='run', help='before / after / run')
    args = ap.parse_args()

    steps = []
    steps.append(post(-0.75, TS0, '① 首次上报（原始事件）'))
    n1, rows1 = count_rows()

    steps.append(post(-0.75, TS0, '② 原样重放（同 original_ts、同数值）'))
    n2, rows2 = count_rows()

    steps.append(post(0.11, TS0, '③ 同 original_ts 但数值被改（迟到覆盖的典型形态）'))
    n3, rows3 = count_rows()

    steps.append(post(0.33, TS1, '④ 新事件（original_ts 不同）'))
    n4, rows4 = count_rows()

    doc = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'label': args.label,
        'endpoint': 'POST /api/upload（Flask test_client）',
        'db': '临时 sqlite（tmpdir），非仓库证据库',
        'device_id': DEV,
        'original_ts': {'first_event': TS0, 'second_event': TS1},
        'steps': steps,
        'rows_after_each_step': {'①': n1, '②': n2, '③': n3, '④': n4},
        'final_rows': rows4,
        'verdict': {
            'replay_inserted_extra_rows': (n2 - n1) + (n3 - n2),
            'new_event_inserted': n4 - n3,
            'first_value_kept': next((r['ax'] for r in rows4 if r['original_ts'] == TS0), None),
        },
    }
    out_dir = os.path.join(ROOT, 'evidence', 'week15')
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, 'replay_dedup_20261214_%s.json' % args.label)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)

    print('label=%s' % args.label)
    for k, v in doc['rows_after_each_step'].items():
        print('  %s -> %d 行' % (k, v))
    print('  重放多插入的行数: %d' % doc['verdict']['replay_inserted_extra_rows'])
    print('  新事件插入行数  : %d' % doc['verdict']['new_event_inserted'])
    print('  TS0 最终保存的 ax: %s' % doc['verdict']['first_value_kept'])
    print('  written:', out)


if __name__ == '__main__':
    main()
