# -*- coding: utf-8 -*-
"""连拍 4 次（间隔 3s），验证每次都是新拍而不是回放缓存。"""
import base64
import hashlib
import json
import time
import urllib.request

BASE = 'http://127.0.0.1:5000'
AUTH = 'Basic ' + base64.b64encode(b'admin:egolink2026').decode()

rows = []
for i in range(4):
    t0 = time.time()
    req = urllib.request.Request(BASE + '/api/capture_image', data=b'{}',
                                 method='POST', headers={'Content-Type': 'application/json',
                                                         'Authorization': AUTH})
    try:
        with urllib.request.urlopen(req, timeout=70) as r:
            body = json.loads(r.read().decode())
            code = r.status
    except urllib.error.HTTPError as e:
        body = json.loads(e.read().decode())
        code = e.code
    dt = round(time.time() - t0, 1)
    img = body.pop('image', '') or ''
    digest = hashlib.sha256(base64.b64decode(img)).hexdigest()[:16] if img else ''
    rows.append({'n': i + 1, 'http': code, 'sec': dt,
                 'source': body.get('source'), 'bytes': body.get('bytes') or len(img),
                 'sha16': digest, 'error': body.get('error', '')})
    print(json.dumps(rows[-1], ensure_ascii=False))
    if i < 3:
        time.sleep(3)

uniq = len(set(r['sha16'] for r in rows if r['sha16']))
fresh = sum(1 for r in rows if r['source'] == 'esp32_camera')
print('\n结果: %d 次全新拍摄 / %d 次调用，%d 个不同图片哈希' % (fresh, len(rows), uniq))