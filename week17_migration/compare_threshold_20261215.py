# -*- coding: utf-8 -*-
"""第17周改动的**真实**前后对照（补 regression.py 覆盖不到的部分）

为什么需要这个脚本：
  `regression.py` 导入的是本仓库的 `module/delivery_status.py`（阈值仍是 30），
  它**看不到** Guardian-Star 仓库里 `src/delivery.py` 的改动（30 → 20）。
  所以对 Guardian-Star 的改动跑 regression.py，前后两份输出**逐字相同**——
  这个"相同"不能拿来做对照证据，那是自欺。

  本脚本直接加载 Guardian-Star 的 `src/delivery.py`，对比
    A. 旧阈值（30，写死为本脚本内的对照实现）
    B. 被测模块（缺省从 Guardian-Star 当前版本加载，证明真的读到改后的代码）
  在 20–30s 这段"改动只在这里生效"的区间上给出差异。

用法：
  python week17_migration/compare_threshold_20261215.py
      # 跑 after 版：加载 Guardian-Star 当前（已改为 20s）的模块
  python week17_migration/compare_threshold_20261215.py --module-path <另一个 delivery.py>
      # 跑 before 版：指向改动前的旧模块（阈值 30）
      # 此时脚本探测到边界就是 30，会自动按"基线模式"断言：
      # 0 处差异才是正确结果——这正是改动前应有的样子。
  python week17_migration/compare_threshold_20261215.py --fallback-const
      # Guardian-Star 不在本机时，用"把常量读出来做算术"的方式给出同样结论
"""
import argparse
import importlib.util
import os
import sys

GS_DELIVERY = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'Guardian-Star', 'src', 'delivery.py'))

BASE = 1796019000
# 覆盖三个区间：<20s（两版都 live）、20–30s（只有改动生效的区间）、>30s（两版都 recovered）
SAMPLES = [
    ('延迟 12s', 12),
    ('延迟 19s（新阈值内）', 19),
    ('延迟 20s（新边界）', 20),
    ('延迟 21s（新阈值外）', 21),
    ('延迟 25s ★改动区', 25),
    ('延迟 29s ★改动区', 29),
    ('延迟 30s（旧边界）', 30),
    ('延迟 31s（旧阈值外）', 31),
    ('延迟 120s', 120),
]


def old_rule(delay):
    """旧实现：延迟 > 30s 才 recovered。"""
    return 'recovered' if delay > 30 else 'live'


def load_gs_classify(path=None):
    """从指定 delivery.py 真实加载 classify_delivery；返回 (fn, 来源说明)。"""
    target = path or GS_DELIVERY
    if not os.path.exists(target):
        return None, '未找到 %s' % target
    spec = importlib.util.spec_from_file_location('gs_delivery', target)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as e:  # noqa: BLE001
        return None, '加载失败: %s' % e
    return (mod.classify_delivery, '已加载 %s（RECOVERED_DELAY_S=%s）'
            % (target, getattr(mod, 'RECOVERED_DELAY_S', '?')))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--module-path', default=None,
                    help='要加载的 delivery.py；缺省为 Guardian-Star 当前版本')
    ap.add_argument('--fallback-const', action='store_true',
                    help='Guardian-Star 不可用时，改用读取常量做算术（不加载模块）')
    args = ap.parse_args()

    target = args.module_path or GS_DELIVERY
    fn, src = load_gs_classify(target)
    mode = 'real-import'
    if fn is None and args.fallback_const:
        # 退化路径：直接读常量文本，自己算。必须在输出里标明，不能伪装成"跑通了模块"
        mode = 'fallback-const'
        th = None
        if os.path.exists(target):
            for line in open(target, encoding='utf-8'):
                if line.startswith('RECOVERED_DELAY_S'):
                    th = int(line.split('=')[1].split('#')[0].strip())
                    break
        if th is None:
            print('FAIL: 既加载不到模块，也读不到常量', file=sys.stderr)
            return 2
        fn = lambda o, r: 'recovered' if (r - o) > th else 'live'  # noqa: E731
        src = '读取常量文本 RECOVERED_DELAY_S=%d（未加载模块）' % th
    if fn is None:
        print('FAIL: %s' % src, file=sys.stderr)
        return 2

    print('=' * 66)
    print('改动前后对照：补传判定阈值 30s → 20s')
    print('=' * 66)
    print('被测模块：%s' % src)
    print('读取方式：%s%s' % (mode, '  ⚠️ 退化路径，结论可信度低于真实导入'
                             if mode == 'fallback-const' else ''))

    # 探测被测模块的实际边界：判 live 的最大延迟秒数
    boundary = None
    for d in range(0, 201):
        if fn(BASE, BASE + d) != 'live':
            boundary = d - 1
            break
    print('探测到的实际边界：延迟 ≤ %s s 判 live' % boundary)
    print()

    print('| 样本 | 旧阈值(30s) | 被测模块 | 判定是否变化 |')
    print('|---|---|---|---|')
    changed = []
    for name, d in SAMPLES:
        o_ts, r_ts = BASE, BASE + d
        a = old_rule(d)
        b = fn(o_ts, r_ts)
        ch = a != b
        if ch:
            changed.append((name, d, a, b))
        print('| %s | %s | %s | %s |' % (name, a, b, '**是**' if ch else ''))

    print()
    print('判定发生变化：%d / %d 个样本' % (len(changed), len(SAMPLES)))
    for name, d, a, b in changed:
        print('  · %s：%s → %s（延迟 %ds 落在 20–30s 之间）' % (name, a, b, d))

    if boundary == 30:
        # 基线模式：被测模块就是旧规则本身，0 处差异才是正确结果
        print()
        if changed:
            print('[FAIL] 被测模块边界是 30s，却出现差异，说明模块行为与声明不符')
            return 1
        print('[OK] 基线（改动前）：被测模块与旧规则(>30s)完全一致，0 处差异')
        print('     这是"改动前"应有的样子，保存此输出作为 before 对照')
        return 0

    if boundary != 20:
        print()
        print('[FAIL] 边界为 %ss，既不是改动前的 30s 也不是改动后的 20s，拒绝出结论'
              % boundary)
        return 1

    # 断言：只允许在 (20, 30] 区间发生变化，其余区间必须一致
    bad = [c for c in changed if not (20 < c[1] <= 30)]
    unchanged_ok = True
    if bad:
        unchanged_ok = False
        print('\nFAIL: 以下变化不在预期区间内：%r' % (bad,))
    expected = {d for _, d in SAMPLES if 20 < d <= 30}
    got = {d for _, d, _, _ in changed}
    if expected != got:
        unchanged_ok = False
        print('\nFAIL: 预期变化区间 %r，实际 %r' % (sorted(expected), sorted(got)))

    print()
    if unchanged_ok:
        print('[OK] 差异严格落在 20–30s 区间，其余区间两版一致')
        print('     即：本次改动只影响"延迟 20–30s 的补传"，未波及其他判定')
        return 0
    print('[FAIL] 差异范围与预期不符，见上')
    return 1


if __name__ == '__main__':
    sys.exit(main())