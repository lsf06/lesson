# -*- coding: utf-8 -*-
"""第18周：现场验收运行器（真实 HTTP，不伪造）
用例：
  A 正常任务：Web 创建远程采集 → 真机执行 → 新观测与 request_id 关联完成
  B 失败任务：设备不可达 → 请求 TIMEOUT，旧值不被标成本次完成
  C 异常恢复：重复上传幂等 + 过期命令不执行，之后系统能继续完成正常任务
输出：week18_acceptance/report.json + 控制台 markdown 摘要

注：本机无 requests（项目整体按零第三方依赖构建），改用 urllib 标准库，
行为与原先 requests 版一致：GET/POST JSON、超时可配。
"""
import json, os, sys, time, sqlite3, datetime, subprocess
import urllib.request, urllib.error

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = 'http://127.0.0.1:5000'
DB = os.path.join(BASE, 'week13_14_15_edge_inference', 'server', 'sensor_data.db')
OUT = os.path.join(BASE, 'week18_acceptance')
os.makedirs(OUT, exist_ok=True)
REPORT = os.path.join(OUT, 'report.json')


def http_get(path, timeout=5):
    with urllib.request.urlopen(B + path, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def http_post(path, obj, timeout=10):
    data = json.dumps(obj).encode('utf-8')
    req = urllib.request.Request(B + path, data=data, method='POST',
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def db(q, a=()):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    cur = c.execute(q, a); rows = cur.fetchall(); c.commit(); c.close(); return rows


def wait_request(rid, timeout_s, terminal=('COMPLETED', 'TIMEOUT', 'EXPIRED', 'CANCELLED')):
    end = time.time() + timeout_s
    last = None
    while time.time() < end:
        try:
            last = http_get('/api/request_status/' + rid, timeout=5)
        except Exception:
            time.sleep(0.5); continue
        if last.get('status') in terminal:
            return last
        time.sleep(0.4)
    return last


def git_head():
    try:
        return subprocess.check_output(['git', '-C', BASE, 'rev-parse', '--short', 'HEAD'],
                                       text=True).strip()
    except Exception:
        return 'unknown'


cases = []

# ---- A 正常任务 ----
t0 = time.time()
req = http_post('/api/request_collection', {'device_id': 'group01_esp32s3eye'})
rid = req['request_id']
status = wait_request(rid, 20)
row = db('SELECT status, device_time, ax, ay, az, completed_at FROM collection_requests WHERE request_id=?', (rid,))
A_ok = bool(status and status.get('status') == 'COMPLETED' and row and row[0]['device_time'])
cases.append({
    'case': 'A 正常任务（真机采集）', 'request_id': rid,
    'expected': '设备接收并完成，产生带原始时间的新观测',
    'actual': {'status': row[0]['status'] if row else None,
               'device_time': row[0]['device_time'] if row else None,
               'ax': row[0]['ax'] if row else None},
    'elapsed_s': round(time.time() - t0, 1), 'pass': A_ok,
})

# ---- B 失败任务 ----
t0 = time.time()
req = http_post('/api/request_collection', {'device_id': 'device_not_present_zzz'})
rid_b = req['request_id']
old = db('SELECT COUNT(*) c FROM accelerometer')[0]['c']
status_b = wait_request(rid_b, 55)
row_b = db('SELECT status, completed_at FROM collection_requests WHERE request_id=?', (rid_b,))
new = db('SELECT COUNT(*) c FROM accelerometer')[0]['c']
B_ok = bool(status_b and status_b.get('status') == 'TIMEOUT' and row_b and row_b[0]['completed_at'] and new == old)
cases.append({
    'case': 'B 失败任务（设备不可达）', 'request_id': rid_b,
    'expected': 'TIMEOUT；旧值不被标成本次完成；不新增观测',
    'actual': {'status': row_b[0]['status'] if row_b else None,
               'new_rows': new - old, 'elapsed_s': round(time.time() - t0, 1)},
    'pass': B_ok,
})

# ---- C 异常恢复 ----
t0 = time.time()
req = http_post('/api/request_collection', {'device_id': 'group01_esp32s3eye'})
rid_c = req['request_id']
now = int(time.time())
payload = {'device_id': 'group01_esp32s3eye', 'ax': 0.5, 'ay': 0.0, 'az': 9.8,
           'device_time': datetime.datetime.fromtimestamp(now).strftime('%Y-%m-%d %H:%M:%S'),
           'original_ts': now, 'retransmit_ts': now, 'request_id': rid_c,
           'simulated': True, 'data_origin': 'acceptance_runner'}
r1 = http_post('/api/upload', payload)
r2 = http_post('/api/upload', payload)
# 过期命令
req2 = http_post('/api/request_collection', {'device_id': 'group01_esp32s3eye'})
rid_d = req2['request_id']
db("UPDATE collection_requests SET expire_at=? WHERE request_id=?", (now - 10, rid_d))
late = http_post('/api/upload', {**payload, 'request_id': rid_d, 'original_ts': now - 1})
row_d = db('SELECT status FROM collection_requests WHERE request_id=?', (rid_d,))
# 恢复后仍可正常完成（另起一次请求由真机执行）
req3 = http_post('/api/request_collection', {'device_id': 'group01_esp32s3eye'})
st3 = wait_request(req3['request_id'], 20)
C_ok = bool(r2.get('duplicate') and row_d and row_d[0]['status'] == 'EXPIRED'
            and st3 and st3.get('status') == 'COMPLETED')
cases.append({
    'case': 'C 异常恢复（重复/过期后继续可用）', 'request_id': rid_d,
    'expected': '重复上传幂等；过期命令 EXPIRED；随后正常请求仍可完成',
    'actual': {'second_upload': r2, 'expired_status': row_d[0]['status'] if row_d else None,
               'recovery_request': req3['request_id'], 'recovery_status': st3.get('status') if st3 else None,
               'elapsed_s': round(time.time() - t0, 1)},
    'pass': C_ok,
})

report = {
    'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
    'git_head': git_head(),
    'server': B,
    'all_pass': all(c['pass'] for c in cases),
    'cases': cases,
    'notes': 'B 用未知设备模拟"设备不可达"；C 中 duplicate/expired 为 HTTP 注入（data_origin=acceptance_runner），其余为真机',
}
json.dump(report, open(REPORT, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
print('| 用例 | 期望 | 实际 | 结果 |')
print('|---|---|---|---|')
for c in cases:
    print('| %s | %s | %s | %s |' % (c['case'], c['expected'],
          json.dumps(c['actual'], ensure_ascii=False)[:120], 'PASS' if c['pass'] else 'FAIL'))
print('\nALL PASS =', report['all_pass']); print('REPORT =', REPORT)
sys.exit(0 if report['all_pass'] else 1)
