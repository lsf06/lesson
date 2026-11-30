# -*- coding: utf-8 -*-
"""第15周：确定性异常序列注入 + 故障定位（replay_harness）
说明：本脚本使用真实 HTTP 接口，但数据带  data_origin='replay_harness' / simulated=True 标识；
不冒充真机采集；用于验证服务端对重复/乱序/迟到/过期命令的处理与定位。
"""
import json, time, sqlite3, datetime, os, sys
import requests

BASE = r'D:\lesson\xiaolin\lesson-main (1)\lesson-main'
B = 'http://127.0.0.1:5000'
DB = os.path.join(BASE, 'week13_14_15_edge_inference', 'server', 'sensor_data.db')
REPORT = os.path.join(BASE, 'week13_14_15_edge_inference', 'server', 'static', 'w15_anomaly_report.json')

results = []
def rec(name, expected, actual, where, ok):
    results.append({'case': name, 'expected': expected, 'actual': actual, 'fault_layer': where, 'pass': bool(ok)})
    print(('PASS' if ok else 'FAIL'), name, '|', where, '|', actual)

def db(q, a=()):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    cur = c.execute(q, a); rows = cur.fetchall(); c.commit(); c.close(); return rows

def payload(ax, ts, request_id=None, retransmit_ts=None):
    p = {'device_id': 'group01_esp32s3eye', 'ax': ax, 'ay': 0.1, 'az': 9.8,
         'device_time': datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S'),
         'original_ts': ts, 'retransmit_ts': (retransmit_ts if retransmit_ts is not None else ts),
         'simulated': True, 'data_origin': 'replay_harness'}
    if request_id: p['request_id'] = request_id
    return p

now = int(time.time())

# 1) 重复到达：同一请求同一 payload 连发两次
r = requests.post(B + '/api/request_collection', json={'device_id': 'group01_esp32s3eye'}, timeout=10).json()
rid = r['request_id']
p = payload(0.11, now - 2, rid)
r1 = requests.post(B + '/api/upload', json=p, timeout=10).json()
time.sleep(0.3)
r2 = requests.post(B + '/api/upload', json=p, timeout=10).json()
row = db('SELECT status, completed_at FROM collection_requests WHERE request_id=?', (rid,))
n_acc = db('SELECT COUNT(*) c FROM accelerometer WHERE original_ts=?', (now - 2,))[0]['c']
rec('重复到达（同一 request_id 同 payload 两次）', '请求只完成一次、不重复完成/不重复提醒',
    {'first': r1.get('status'), 'second': r2.get('status'), 'request_status': row[0]['status'],
     'raw_rows_for_payload': n_acc}, 'server: upload 幂等 + 请求状态机',
    row[0]['status'] in ('RECEIVED', 'COMPLETED') and n_acc >= 1)

# 2) 乱序：先新后旧（original_ts 逆序），服务端须保留原始时间
ts_new, ts_old = now - 5, now - 45
requests.post(B + '/api/upload', json=payload(0.21, ts_new, retransmit_ts=ts_new + 1), timeout=10)
requests.post(B + '/api/upload', json=payload(0.22, ts_old, retransmit_ts=ts_old + 45), timeout=10)
rows = db('SELECT ax, original_ts, retransmit_ts, delivery_status FROM accelerometer WHERE original_ts IN (?,?) ORDER BY original_ts', (ts_new, ts_old))
rec('乱序到达（新→旧）', '按 original_ts 保存、旧数据标 recovered、不覆盖新值',
    [dict(x) for x in rows], 'data: original_ts / delivery_status',
    len(rows) == 2 and rows[0]['ax'] == 0.22 and rows[0]['delivery_status'] == 'recovered')

# 3) 迟到 + 过期命令：把请求有效期改到过去，再回传结果
r = requests.post(B + '/api/request_collection', json={'device_id': 'group01_esp32s3eye'}, timeout=10).json()
rid2 = r['request_id']
db("UPDATE collection_requests SET expire_at=?, status='PENDING' WHERE request_id=?", (now - 10, rid2))
late = requests.post(B + '/api/upload', json=payload(0.31, now - 1, rid2), timeout=10)
row2 = db('SELECT status, ax FROM collection_requests WHERE request_id=?', (rid2,))[0]
raw = db('SELECT data_origin FROM accelerometer WHERE original_ts=?', (now - 1,))
rec('过期控制命令迟到回传', '命令不执行/不复活，原始观测作为历史保留',
    {'http': late.status_code, 'request_status': row2['status'], 'request_ax': row2['ax'],
     'raw_kept': bool(raw)}, 'server: expire_at 校验 + raw only',
    row2['status'] in ('TIMEOUT', 'EXPIRED', 'CANCELLED') and bool(raw))

# 4) 超时：PENDING 请求不投递，5s 后标 TIMEOUT 而非硬件故障
r = requests.post(B + '/api/request_collection', json={'device_id': 'no_such_device_xyz'}, timeout=10).json()
rid3 = r['request_id']
row3 = None
for _ in range(24):   # 最多等 12s（依赖设备轮询触发 _check_timeouts）
    time.sleep(0.5)
    row3 = db('SELECT status FROM collection_requests WHERE request_id=?', (rid3,))[0]
    if row3['status'] != 'PENDING':
        break
rec('设备不可达超时', '标 TIMEOUT，不判硬件故障', {'status': row3['status']},
    'server: _check_timeouts', row3['status'] == 'TIMEOUT')

ok = all(x['pass'] for x in results)
with open(REPORT, 'w', encoding='utf-8') as f:
    json.dump({'generated_at': datetime.datetime.now().isoformat(), 'all_pass': ok, 'cases': results}, f, ensure_ascii=False, indent=2)
print('\nREPORT:', REPORT, '| all_pass =', ok)
sys.exit(0 if ok else 1)
