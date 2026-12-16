# -*- coding: utf-8 -*-
"""第17周回归对比：迁移前（旧规则）vs 迁移后（模块）——同一批样本给出不同结论的用例。"""
import sys, os, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from module.delivery_status import classify_delivery

samples = [
    ('实时上报', 1796019000, 1796019000),
    ('延迟 12s 补传', 1796019000, 1796019012),
    ('延迟 31s 补传（边界外）', 1796019000, 1796019031),
    ('延迟 120s 补传', 1796019000, 1796019120),
    ('无补传时间', 1796019000, 0),
    ('时钟倒退：补传时间早于原始时间 60s', 1796019060, 1796019000),
]

def old_rule(original_ts, retransmit_ts):
    # 旧实现：只看"有没有补传时间"（会把 12s 的短暂延迟也标成补传）
    return 'recovered' if (retransmit_ts or 0) > 0 else 'live'

print('| 样本 | 旧规则 | 新模块 | 是否变化 |')
print('|---|---|---|---|')
changed = 0
for name, o, r in samples:
    a, b = old_rule(o, r), classify_delivery(o, r)
    ch = '是' if a != b else ''
    changed += 1 if a != b else 0
    print('| %s | %s | %s | %s |' % (name, a, b, ch))
print('\n变化用例数：%d / %d' % (changed, len(samples)))

loader = unittest.TestLoader()
suite = loader.discover(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tests'), pattern='test_*.py')
res = unittest.TextTestRunner(verbosity=1).run(suite)
print('\n单元测试: run=%d failures=%d errors=%d' % (res.testsRun, len(res.failures), len(res.errors)))
sys.exit(0 if res.wasSuccessful() else 1)
