# -*- coding: utf-8 -*-
"""精确清理公网库里的探针数据，只保留 group01_esp32s3eye 的真实采集。

背景（2026-12-10）：
  排查「采集不了数据」时，我为验证公网 /api/upload 是否可用，用它推了 1 条
  device_id=probe_from_local 的探针数据。结果 /api/latest 是按 id DESC LIMIT 1 取的，
  这条探针成了页面「最新数据」的主显示 —— 等于用假数据盖住了真实数据。
  必须清掉。

做法：
  /api/_import 只能「整表覆盖」，不能按 id 删除。所以按「剔除探针后重新整表覆盖」
  来实现。只保留 device_id=group01_esp32s3eye 的行，
  同时把 data_origin 不是 device 的行也剔掉（那些是本机回归测试注入的样例，
  不该冒充真实采集上公网）。

用法：
  python clean_vps_probe.py --dry-run     # 只看会推多少行
  python clean_vps_probe.py               # 真的推
"""
import argparse
import base64
import json
import os
import sqlite3
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_DB = os.path.abspath(os.path.join(HERE, '..', 'server', 'sensor_data.db'))
VPS_BASE = 'http://123.58.43.162/groups/linsufan'
VPS_USER = 'linsufan'
VPS_PASS = 'bGbGECpQIvIhoGsMCMWY7efp'
KEEP_DEVICE = 'group01_esp32s3eye'
SKIP_TABLES = {'sqlite_sequence'}
BATCH = 400


def auth_header():
    raw = ('%s:%s' % (VPS_USER, VPS_PASS)).encode()
    return 'Basic ' + base64.b64encode(raw).decode()


def read_token():
    p = os.path.join(HERE, 'import_token.txt')
    if os.path.isfile(p):
        return open(p, 'r', encoding='utf-8').read().strip()
    return os.environ.get('IMPORT_TOKEN', '').strip()


def post(path, body, headers):
    data = json.dumps(body).encode()
    h = dict(headers)
    h['Content-Type'] = 'application/json'
    req = urllib.request.Request(VPS_BASE + path, data=data, headers=h, method='POST')
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def get(path, headers):
    req = urllib.request.Request(VPS_BASE + path, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    token = read_token()
    if not token:
        print('没有 import_token.txt，无法清理'); return 2

    conn = sqlite3.connect(LOCAL_DB)
    conn.row_factory = sqlite3.Row

    tables = {}
    for t in [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]:
        if t in SKIP_TABLES:
            continue
        cols = [r[1] for r in conn.execute('PRAGMA table_info("%s")' % t)]
        # 有的表没有 id 列（如 source_states），排序键要兜一下
        order = ' ORDER BY id' if 'id' in cols else ''
        if 'device_id' in cols:
            # 只留本设备的真实数据；simulated 是本机回归测试的注入样例，不上公网
            if 'data_origin' in cols:
                sql = ('SELECT * FROM "%s" WHERE device_id=? AND data_origin=\'device\'%s'
                       % (t, order))
            else:
                sql = 'SELECT * FROM "%s" WHERE device_id=?%s' % (t, order)
            rows = [dict(r) for r in conn.execute(sql, (KEEP_DEVICE,))]
        else:
            rows = [dict(r) for r in conn.execute('SELECT * FROM "%s"%s' % (t, order))]
        tables[t] = rows
    conn.close()

    print('=== 将要推送（整表覆盖）===')
    for t, rows in tables.items():
        print('  %-22s %d 行' % (t, len(rows)))
    if args.dry_run:
        print('\n--dry-run，未发送')
        return 0

    headers = {'Authorization': auth_header(), 'X-Import-Token': token}

    # 分表、分批推。第一批对每张表清表（append=False 只作用于该次请求里的表），
    # 后续批次必须 append=True，否则会把前面的批覆盖掉。
    for t, rows in tables.items():
        chunks = [rows[i:i + BATCH] for i in range(0, len(rows), BATCH)] or [[]]
        for idx, ch in enumerate(chunks):
            body = {'tables': {t: ch}, 'append': idx > 0}
            rep = post('/api/_import', body, headers)
            print('  %-22s 批%d/%d -> %s' % (t, idx + 1, len(chunks),
                                             rep.get('report', {}).get(t)))
    print('\n=== 推完，核对 ===')
    print('  count :', get('/api/count', headers))
    print('  latest:', get('/api/latest', headers))
    return 0


if __name__ == '__main__':
    sys.exit(main())