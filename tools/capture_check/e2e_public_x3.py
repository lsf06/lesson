# -*- coding: utf-8 -*-
"""公网页连续拍照 3 次，确认每次都拿到新图。"""
import base64
import hashlib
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


def hist():
    r = urllib.request.Request(BASE + '/api/image_history', headers={'Authorization': AUTH})
    with urllib.request.urlopen(r, timeout=30) as f:
        return json.loads(f.read().decode()).get('history') or []


seen = set(x.get('filename') for x in hist())
print('基线公网图片: %d 条' % len(seen))

rows = []
for i in range(3):
    t0 = time.time()
    req = urllib.request.Request(BASE + '/api/capture_image', data=b'{}', method='POST',
                                headers={'Content-Type': 'application/json',
                                         'Authorization': AUTH})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body = json.loads(r.read().decode())
            code = r.status
    except urllib.error.HTTPError as e:
        body = json.loads(e.read().decode())
        code = e.code
    dt = round(time.time() - t0, 1)
    img = body.pop('image', '') or ''
    sha = hashlib.sha256(base64.b64decode(img)).hexdigest()[:16] if img else ''
    rows.append({'n': i + 1, 'http': code, 'sec': dt, 'source': body.get('source'),
                 'b64_len': len(img), 'sha16': sha, 'error': (body.get('error') or '')[:60]})
    print(json.dumps(rows[-1], ensure_ascii=False))
    if i < 2:
        time.sleep(3)

after = hist()
new = [x.get('filename') for x in after if x.get('filename') not in seen]
print('\n公网图片: %d -> %d，本轮新增 %d 张' % (len(seen), len(after), len(new)))
print('新增文件名:', new)
got = sum(1 for r in rows if r['b64_len'] > 1000)
uniq = len(set(r['sha16'] for r in rows if r['sha16']))
print('公网页拿到图: %d/3，不同图片哈希: %d 个' % (got, uniq))