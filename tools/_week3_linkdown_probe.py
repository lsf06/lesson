"""第3周第二轮「无远端证据」取证。

思路（不改产品代码、不刷固件）：
  板子的 trigger 目标是 192.168.31.214:5000/api/trigger（写死在固件里）。
  做「远端收不到」最干净的办法是让 5000 上没人监听，但页面由 Flask 提供，
  Flask 停了页面也打不开，就没法看"本地确认是否仍显示"。

  所以分两段：
    段1（远端正向）: Flask 在 5000 正常运行，按键 → 应显示「远端已确认」
    段2（远端断开）: Flask 移到 5001 提供页面，5000 空着 → 板子 POST 必然失败
                     → 页面应停在「本地触发/等待确认」，不得出现「远端已确认」

  这样两段用的是同一份页面代码、同一块板子、同一个按键，
  唯一的变量是「板子→Flask 的 5000 端口通不通」，归因是干净的。

用法：
  python tools/_week3_linkdown_probe.py --phase before   # 先看当前状态
  python tools/_week3_linkdown_probe.py --phase after
"""
import argparse
import json
import os
import sqlite3
import time

DB = r'D:\lesson\xiaolin\lesson-main (1)\lesson-main\week3_key_feedback\server\sensor_data.db'


def db_state(port_desc):
    """直接读库：远端到底有没有这条事件，以库为准，不信页面。"""
    if not os.path.isfile(DB):
        return {'error': 'db not found', 'db': DB}
    conn = sqlite3.connect(DB, timeout=5)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        'SELECT event_id, status, created_at, acknowledged_at '
        'FROM trigger_events ORDER BY created_at DESC, rowid DESC LIMIT 5'
    ).fetchall()
    conn.close()
    return {
        'at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'port_desc': port_desc,
        'latest_5': [dict(r) for r in rows],
        'total': len(rows),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--phase', default='before')
    ap.add_argument('--port', type=int, default=5000, help='当前 Flask 端口')
    args = ap.parse_args()

    out = {'phase': args.phase, 'flask_port': args.port}
    # 探 Flask 当前是否可达
    import urllib.request
    try:
        with urllib.request.urlopen('http://127.0.0.1:%d/api/trigger_status' % args.port, timeout=4) as r:
            out['flask_reachable'] = True
            out['flask_status_json'] = json.loads(r.read().decode('utf-8'))
    except Exception as e:
        out['flask_reachable'] = False
        out['flask_error'] = str(e)

    # 探 5000 是否在监听（段2 应为 False）
    import socket
    s = socket.socket()
    s.settimeout(1)
    try:
        s.connect(('127.0.0.1', 5000))
        out['port_5000_listening'] = True
    except Exception:
        out['port_5000_listening'] = False
    finally:
        s.close()

    out['db'] = db_state('flask@%d' % args.port)

    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()