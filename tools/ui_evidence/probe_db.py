# -*- coding: utf-8 -*-
"""
probe_db.py - 只读取证：把各周 SQLite 库里的原始行导出为 JSON，供 evidence/ 归档。

用法：
  python probe_db.py --db week2 --sql "SELECT * FROM collection_requests ORDER BY created_at DESC LIMIT 5"
  python probe_db.py --db week10 --summary
  python probe_db.py --db week10 --exec "UPDATE ..."      # 仅用于测试后还原状态（会打印受影响行数）

说明：--sql 只读；--exec 会写库，只在用例显式调用时使用（各周 *.db 均被 .gitignore 忽略）。
"""
import argparse
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))

DBS = {
    # 2026-12-16：新增第1周用例（停采判据 + 本组设备归属），需要直读 accelerometer.verified
    'week1': 'week1_periodic_upload',
    'week2': 'week2_request_collection',
    # 2026-12-15：新增第3周用例（按键反馈「无远端证据不得宣称已收到」），
    # 需要直读 trigger_events 核对页面显示的事件是否真的入库
    'week3': 'week3_key_feedback',
    'week6': 'week6_voice_interaction',
    'week7': 'week7_image_capture',
    # 2026-12-10：新增第8周用例（人工纠正三方对应），需要直读 vision_results
    'week8': 'week8_vision_feedback',
    # 2026-12-09：新增第9/11周用例（主动询问、三层上下文），需要各自库直读
    'week9': 'week9_proactive_inquiry',
    'week10': 'week10_multi_source_state',
    'week11': 'week11_context_engine',
    'week12': 'week12_feedback_preferences',
    'week1314': 'week13_14_15_edge_inference',
}


def db_path(key):
    return os.path.join(REPO, DBS[key], 'server', 'sensor_data.db')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True, choices=sorted(DBS))
    ap.add_argument('--sql')
    ap.add_argument('--exec', dest='exec_sql')
    ap.add_argument('--summary', action='store_true')
    ap.add_argument('--limit', type=int, default=200)
    args = ap.parse_args()

    p = db_path(args.db)
    out = {'db': args.db, 'path': p, 'exists': os.path.isfile(p), 'at': __import__('datetime').datetime.now().isoformat(timespec='seconds')}
    if not out['exists']:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2

    conn = sqlite3.connect(p, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        if args.summary:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            out['tables'] = {t: conn.execute('SELECT count(*) FROM "%s"' % t).fetchone()[0] for t in tables}
        if args.sql:
            cur = conn.execute(args.sql)
            rows = [dict(r) for r in cur.fetchmany(args.limit)]
            out['sql'] = args.sql
            out['rows'] = rows
            out['row_count'] = len(rows)
        if args.exec_sql:
            cur = conn.execute(args.exec_sql)
            conn.commit()
            out['exec'] = args.exec_sql
            out['rowcount'] = cur.rowcount
    finally:
        conn.close()

    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == '__main__':
    sys.exit(main())
