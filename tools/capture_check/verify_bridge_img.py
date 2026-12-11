# -*- coding: utf-8 -*-
"""验证 vps_bridge.is_from_vps 与 vps_forward.forward_image_async 的接线。"""
import os
import sys

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    '..', '..', 'week13_14_15_edge_inference', 'server')
sys.path.insert(0, os.path.abspath(HERE))

import vps_bridge as b
import vps_forward as f

print('1) 未知 id 必须 False:', b.is_from_vps('nope'), '->', b.is_from_vps('nope') is False)
b._remember('20261211_TEST_ABC')
print('2) 记住后必须 True:', b.is_from_vps('20261211_TEST_ABC'))
print('3) 空 id 必须 False:', b.is_from_vps(''), b.is_from_vps(None))

# 环形缓冲上限
for i in range(300):
    b._remember('R%03d' % i)
print('4) 环形上限 <=200:', len(b._claimed_ids), len(b._claimed_ids) <= 200)
print('5) 最老已被淘汰:', b.is_from_vps('20261211_TEST_ABC') is False)

print('6) forward_image_async 存在:', hasattr(f, 'forward_image_async'))
print('7) status 含图片字段:',
      'image_sent' in f.status(), 'image_failed' in f.status())
print('8) 未配置时返回 False:', f.forward_image_async(b'\xff\xd8\xff', 'x') is False)
print('9) 空图返回 False:', f.forward_image_async(b'', 'x') is False)
print('10) configured =', f.configured())