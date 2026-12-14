# -*- coding: utf-8 -*-
"""验证：测试注入（simulated）数据不再被转发到公网。

做法是真发两条 /api/upload 到本机：
  1. 一条 data_origin='device'（应与板子数据一样被转发）
  2. 一条 simulated=True 且 az=9.81（典型"把 m/s² 当 g"的编造值，绝不该外发）

然后看本机 vps_forward 的成功计数只 +1，并翻日志确认 simulated 那条被拦截。
"""
import base64
import json
import time
import urllib.request

LOCAL = 'http://127.0.0.1:5000'
AUTH = 'Basic ' + base64.b64encode(b'admin:egolink2026').decode()


def status():
    r = urllib.request.Request(LOCAL + '/api/vps_forward_status', headers={'Authorization': AUTH})
    with urllib.request.urlopen(r, timeout=10) as f:
        return json.loads(f.read().decode())


def upload(payload):
    body = json.dumps(payload).encode()
    r = urllib.request.Request(LOCAL + '/api/upload', data=body, method='POST',
                               headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=15) as f:
        return f.status, json.loads(f.read().decode())


s0 = status()
print('基线: sent=%s' % s0['sent'])

# 记录跑之前的最大 id，用于跑完删掉这两条探针（见文件末尾）
import os as _os
import sqlite3 as _sq
_DB = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                     '..', '..', 'week13_14_15_edge_inference',
                                     'server', 'sensor_data.db'))
_c = _sq.connect(_DB)
BASE_ID = _c.execute('SELECT COALESCE(MAX(id),0) FROM accelerometer').fetchone()[0]
_c.close()
t1 = time.strftime('%Y-%m-%d %H:%M:%S')

print('\n[1] 发一条真实设备数据（应转发）')
c, b = upload({'device_id': 'group01_esp32s3eye', 'ax': -0.7, 'ay': 0.3, 'az': -1.02,
               'device_time': t1, 'data_origin': 'device'})
print('   HTTP', c, b.get('status'))
time.sleep(3)
s1 = status()
print('   sent: %s -> %s  (%+d)' % (s0['sent'], s1['sent'], s1['sent'] - s0['sent']))

print('\n[2] 发一条测试注入数据 az=9.81（绝不该转发）')
c, b = upload({'device_id': 'group01_esp32s3eye', 'ax': 0.1, 'ay': -0.2, 'az': 9.81,
               'device_time': time.strftime('%Y-%m-%d %H:%M:%S'), 'simulated': True})
print('   HTTP', c, b.get('status'))
time.sleep(3)
s2 = status()
print('   sent: %s -> %s  (%+d)' % (s1['sent'], s2['sent'], s2['sent'] - s1['sent']))

print('\n结论:')
print('  真实数据被转发      :', s1['sent'] - s0['sent'] == 1)
print('  注入数据被拦截      :', s2['sent'] - s1['sent'] == 0)
print('  两者都符合预期      :', (s1['sent'] - s0['sent'] == 1) and (s2['sent'] - s1['sent'] == 0))

# ── 清理：这两条是探针，不是采样 ────────────────────────────────
# 2026-12-14 修：第 [1] 条必须带 data_origin='device' 才能验证转发，
# 但它一落库就成了「真机最新数据」，页面顶部会显示片刻前有数据 = 假在线。
# 之前跑完没清，导致我一度把这条当成板子恢复了。跑完按 id 阈值删掉。
print('\n清理探针数据（本地库）')
try:
    import os
    import sqlite3
    db = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      '..', '..', 'week13_14_15_edge_inference',
                                      'server', 'sensor_data.db'))
    conn = sqlite3.connect(db)
    ids = [r[0] for r in conn.execute('SELECT id FROM accelerometer ORDER BY id DESC')]
    probe = conn.execute(
        "SELECT COUNT(*) FROM accelerometer WHERE id > ?", (BASE_ID,)).fetchone()[0]
    conn.execute('DELETE FROM accelerometer WHERE id > ?', (BASE_ID,))
    conn.commit()
    last = conn.execute("SELECT id, device_time FROM accelerometer "
                        "WHERE data_origin='device' ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    print('  已删 %d 条；真机最后一条 %s' % (probe, last))
    print('  注意：第 [1] 条已被转发到公网，如需清干净，'
          '从公网 /data/sensor_data.db 删 device_time=%r 的行' % t1)
except Exception as e:
    print('  清理失败（手动删 device_time=%r）：%s' % (t1, e))