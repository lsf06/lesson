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

print('\n[1] 发一条真实设备数据（应转发）')
c, b = upload({'device_id': 'group01_esp32s3eye', 'ax': -0.7, 'ay': 0.3, 'az': -1.02,
               'device_time': time.strftime('%Y-%m-%d %H:%M:%S'), 'data_origin': 'device'})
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