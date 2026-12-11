# -*- coding: utf-8 -*-
"""公网页拍照闭环验证。

做的是真事：
  1. 记下公网 image_history 当前条数与最新文件名（基线）
  2. 向**公网** /api/capture_image 发一次拍照请求（等于用户在公网页面点按钮）
  3. 轮询公网 image_history，看有没有新图出现
  4. 同时读本机 vps_forward_status，看 image_sent 有没有 +1

关键：以前这个流程必然 45s 超时，因为图只落本机、从不推公网。
现在应当能看到公网真的多了一张新图。
"""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.request

_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
env = open(os.path.join(_ROOT, 'week13_14_15_edge_inference', 'server', '.env'),
           encoding='utf-8').read()
U = re.search(r'VPS_USER=(\S+)', env).group(1)
P = re.search(r'VPS_PASSWORD=(\S+)', env).group(1)
BASE = 'http://123.58.43.162/groups/linsufan'
AUTH = 'Basic ' + base64.b64encode(('%s:%s' % (U, P)).encode()).decode()
LOCAL = 'http://127.0.0.1:5000'
LAUTH = 'Basic ' + base64.b64encode(b'admin:egolink2026').decode()


def vps_get(path, timeout=30):
    r = urllib.request.Request(BASE + path, headers={'Authorization': AUTH})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read().decode())


def local_status():
    r = urllib.request.Request(LOCAL + '/api/vps_forward_status', headers={'Authorization': LAUTH})
    with urllib.request.urlopen(r, timeout=10) as f:
        return json.loads(f.read().decode())


def hist():
    d = vps_get('/api/image_history')
    h = d.get('history') or []
    return h


print('=== 基线 ===')
before = hist()
print('公网图片条数:', len(before))
before_names = set(x.get('filename') for x in before)
st0 = local_status()
print('image_sent 基线:', st0.get('image_sent'), ' claimed:', st0['bridge']['claimed'])

print('\n=== 向公网发起拍照（等同用户在公网页面点按钮）===')
t0 = time.time()
req = urllib.request.Request(BASE + '/api/capture_image', data=b'{}', method='POST',
                            headers={'Content-Type': 'application/json',
                                     'Authorization': AUTH})
try:
    with urllib.request.urlopen(req, timeout=120) as r:
        body = json.loads(r.read().decode())
        print('HTTP', r.status)
except urllib.error.HTTPError as e:
    body = json.loads(e.read().decode())
    print('HTTP', e.code)
elapsed = round(time.time() - t0, 1)
img = body.pop('image', '') or ''
print('耗时 %ss  source=%s  bytes=%s  error=%s'
      % (elapsed, body.get('source'), body.get('bytes') or len(img), body.get('error', '')))
print('返回图片 base64 长度:', len(img), '-> 本次是否拿到图:', bool(img))

print('\n=== 公网侧核对 ===')
after = hist()
new = [x for x in after if x.get('filename') not in before_names]
print('公网图片条数: %d -> %d' % (len(before), len(after)))
print('新增:', [x.get('filename') for x in new])

st1 = local_status()
print('\n=== 本机转发计数 ===')
print('image_sent: %s -> %s' % (st0.get('image_sent'), st1.get('image_sent')))
print('image_failed: %s -> %s' % (st0.get('image_failed'), st1.get('image_failed')))
print('last_error:', st1.get('last_error') or '(无)')

ok_img = bool(img)
ok_new = len(new) > 0
ok_sent = (st1.get('image_sent') or 0) > (st0.get('image_sent') or 0)
print('\n结论: 公网页拿到图=%s  公网新增图片=%s  本机回推+1=%s' % (ok_img, ok_new, ok_sent))