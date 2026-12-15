#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第16周口径守卫：从 sessions.jsonl 重算 report.json，不一致就非零退出。

背景：2026-12-14 复核发现 sessions.jsonl 里同时有 DEMO1(round=1) 和 DEMO2(round=2)
两组 synthetic 样例，容易被读成「第二轮做了半轮」。本脚本把拆解固定打印出来，
并把 report.json 的可核对字段重算一遍；谁改了数据没重跑 report，这里会报错。

用法：
    python week16_usability_test/verify_week16.py          # 校验
    python week16_usability_test/verify_week16.py --json   # 额外输出机器可读结果
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
JSONL = os.path.join(DATA, 'sessions.jsonl')
REPORT = os.path.join(DATA, 'report.json')

FIELDS = ('success', 'understood', 'mis_trigger', 'recovered')


def rate(rows, key):
    vals = [r.get(key) for r in rows if r.get(key) is not None]
    return (sum(1 for v in vals if v) / len(vals)) if vals else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()

    if not os.path.exists(JSONL):
        print('[FAIL] 缺少 %s' % JSONL)
        return 2
    rows = [json.loads(l) for l in open(JSONL, encoding='utf-8') if l.strip()]
    real = [r for r in rows if not r.get('synthetic')]
    synth = [r for r in rows if r.get('synthetic')]

    breakdown = {}
    for r in rows:
        k = 'round=%s synthetic=%s' % (r.get('round'), bool(r.get('synthetic')))
        breakdown[k] = breakdown.get(k, 0) + 1

    print('sessions.jsonl 共 %d 行，其中真人 %d 行、synthetic %d 行' % (len(rows), len(real), len(synth)))
    for k in sorted(breakdown):
        print('  %-26s %d' % (k, breakdown[k]))
    if synth:
        labels = sorted({(r.get('participant'), r.get('round')) for r in synth})
        print('  synthetic 来源：%s' % ', '.join('%s/round%s' % (p, rd) for p, rd in labels))

    rounds = {}
    for r in real:
        rounds.setdefault(r.get('round'), []).append(r)
    summary = {}
    for rd, rs in sorted(rounds.items()):
        summary['round_%d' % rd] = {
            'n': len(rs),
            'success_rate': rate(rs, 'success'),
            'understood_rate': rate(rs, 'understood'),
            'mis_trigger_rate': rate(rs, 'mis_trigger'),
            'recovered_rate': rate(rs, 'recovered'),
        }
    fails = [r for r in real if r.get('success') is False]

    problems = []
    if not os.path.exists(REPORT):
        problems.append('缺少 report.json')
        report = {}
    else:
        report = json.load(open(REPORT, encoding='utf-8'))

    if report.get('n_total') != len(real):
        problems.append('n_total: report=%r 重算=%d' % (report.get('n_total'), len(real)))
    for rd, exp in summary.items():
        got = (report.get('summary') or {}).get(rd)
        if not got:
            problems.append('%s 在 report.summary 中缺失' % rd)
            continue
        for f in ('n',) + FIELDS:
            key = f if f == 'n' else f + '_rate'
            if got.get(key) != exp[key]:
                problems.append('%s.%s: report=%r 重算=%r' % (rd, key, got.get(key), exp[key]))
    extra = set((report.get('summary') or {})) - set(summary)
    for rd in sorted(extra):
        problems.append('report 有 %s，但真人数据里没有该轮' % rd)
    got_fail = [(r.get('participant'), r.get('task')) for r in report.get('failures') or []]
    exp_fail = [(r.get('participant'), r.get('task')) for r in fails]
    if sorted(got_fail) != sorted(exp_fail):
        problems.append('failures: report=%r 重算=%r' % (got_fail, exp_fail))

    print('\n真人各轮：')
    for rd, exp in sorted(summary.items()):
        print('  %s n=%d success=%r understood=%r mis_trigger=%r recovered=%r' % (
            rd, exp['n'], exp['success_rate'], exp['understood_rate'],
            exp['mis_trigger_rate'], exp['recovered_rate']))
    print('失败任务（保留不删）：%s' % (exp_fail or '无'))

    # 2026-12-15 新增：把「哪一轮还没做」显式打出来。
    # 背景：Round 1 有 16 条、Round 2 一条真人记录都没有，但 JSON 里还残留 4 条
    # DEMO2/round=2 的 synthetic 样例。只打印 round_1 会让人误以为两轮都在跑，
    # 而 [OK] 又容易被读成"两轮对照已完成"。这里把缺失的轮次直接点名。
    real_rounds = set(rounds.keys())
    want_rounds = {1, 2}
    missing_rounds = sorted(want_rounds - real_rounds)
    print('\n两轮对照状态：')
    for rd in sorted(want_rounds):
        if rd in real_rounds:
            print('  round_%d 真人记录 %d 条 ✅' % (rd, len(rounds[rd])))
        else:
            print('  round_%d 真人记录 0 条 ❌ 未做' % rd)
    if missing_rounds:
        print('  ⚠️ 缺 round_%s 的真人记录 → 两轮对照**尚未成立**，不要写成"已完成两轮"。'
              % ','.join(str(x) for x in missing_rounds))

    if problems:
        print('\n[FAIL] report.json 与 sessions.jsonl 不一致：')
        for p in problems:
            print('  - ' + p)
        rc = 1
    else:
        print('\n[OK] report.json 与 sessions.jsonl 一致')
        print('     ↑ 这里只校验"报告与原始记录是否对得上"，**不代表两周对照已完成**；'
              '是否缺轮次看上面「两轮对照状态」。')
        rc = 0

    if args.json:
        print('\n' + json.dumps({
            'ok': rc == 0, 'total': len(rows), 'real': len(real), 'synthetic': len(synth),
            'breakdown': breakdown, 'summary': summary, 'problems': problems,
        }, ensure_ascii=False, indent=2))
    return rc


if __name__ == '__main__':
    sys.exit(main())
