# -*- coding: utf-8 -*-
"""第16周：任务与运行数据检验体验 —— 记录器 + 指标计算（可比较两轮）
用法：
  python session_tool.py --record --participant P01 --task T1 --round 2
  python session_tool.py --analyze
  python session_tool.py --demo      # 写入明确标注的 synthetic 样例，仅演示工具
输出：data/sessions.jsonl、data/report.json
局限：小样本，不替代任务成功证据；同伴测试不得外推。
"""
import argparse, json, os, datetime, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
os.makedirs(DATA, exist_ok=True)
JSONL = os.path.join(DATA, 'sessions.jsonl')
REPORT = os.path.join(DATA, 'report.json')

TASKS = [
    ('T1', '查看最新一条传感数据并说出时间'),
    ('T2', '请求一次远程采集并确认是新数据'),
    ('T3', '画面不可用时重拍/忽略并说明原因'),
    ('T4', '语音区是否可用、页面是否说明原因'),
]


def ask_bool(prompt):
    while True:
        v = input(prompt + ' [y/n/na]: ').strip().lower()
        if v in ('y', 'n', 'na'):
            return {'y': True, 'n': False, 'na': None}[v]


def record(args):
    rec = {
        'ts': datetime.datetime.now().isoformat(timespec='seconds'),
        'participant': args.participant,
        'round': args.round,
        'task': args.task,
        'task_desc': dict(TASKS).get(args.task, ''),
        'synthetic': False,
    }
    print('任务：', rec['task_desc'])
    rec['success'] = ask_bool('任务是否完成')
    rec['understood'] = ask_bool('是否理解系统当前状态/提示')
    rec['mis_trigger'] = ask_bool('是否出现误触发/误提示')
    rec['recovered'] = ask_bool('出错后是否自行恢复')
    rec['wait_s'] = input('等待时长(秒，可空): ').strip()
    rec['note'] = input('观察记录(可空): ').strip()
    with open(JSONL, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    print('已记录 →', JSONL)


def demo(args):
    samples = [
        ('DEMO1', 1, 'T1', True, True, False, True, '2', '一眼看懂'),
        ('DEMO1', 1, 'T2', False, False, False, None, '12', '不知道是否新采集，等待焦虑'),
        ('DEMO1', 1, 'T3', True, True, False, True, '5', '重拍后成功'),
        ('DEMO1', 1, 'T4', False, False, True, None, '20', '离线状态文案没注意'),
        ('DEMO2', 2, 'T1', True, True, False, True, '2', ''),
        ('DEMO2', 2, 'T2', True, True, False, True, '6', '看到新时间戳后确认'),
        ('DEMO2', 2, 'T3', True, True, False, True, '4', ''),
        ('DEMO2', 2, 'T4', True, True, False, True, '9', '看到了"本地已保存/远端未接收"'),
    ]
    for p, rnd, task, ok, und, mis, rec, wait, note in samples:
        rec_obj = {'ts': datetime.datetime.now().isoformat(timespec='seconds'), 'participant': p,
                   'round': rnd, 'task': task, 'task_desc': dict(TASKS).get(task, ''),
                   'success': ok, 'understood': und, 'mis_trigger': mis, 'recovered': rec,
                   'wait_s': wait, 'note': note, 'synthetic': True}
        with open(JSONL, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec_obj, ensure_ascii=False) + '\n')
    print('已写入 synthetic 演示样例（标注 synthetic=true，分析时默认排除）')


def rate(rows, key):
    vals = [r.get(key) for r in rows if r.get(key) is not None]
    return (sum(1 for v in vals if v) / len(vals)) if vals else None


def analyze(args):
    if not os.path.exists(JSONL):
        print('暂无记录：', JSONL); return 1
    rows = [json.loads(l) for l in open(JSONL, encoding='utf-8') if l.strip()]
    all_rows = rows
    if not args.include_synthetic:
        rows = [r for r in rows if not r.get('synthetic')]
    if not rows:
        # 2026-12-11 改：原来这里只是 print 一句就 return，**把旧的 report.json 留在盘上**。
        # 那份旧报告是用 --demo 的演示数据算出来的，n_total=8、成功率 50%，
        # 一旦有人翻到就会被当成真实测试结果。现在显式覆写成「0 名真实参与者」。
        n_syn = sum(1 for r in all_rows if r.get('synthetic'))
        report = {
            'generated_at': datetime.datetime.now().isoformat(),
            'n_total': 0,
            'summary': {},
            'failures': [],
            'synthetic_excluded': n_syn,
            'caveat': ('真人测试尚未发生：sessions.jsonl 中 %d 条均为 --demo 演示样例（synthetic=true），'
                       '已排除，不计入任何指标。本文件不构成可用性结论。' % n_syn),
        }
        json.dump(report, open(REPORT, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
        print('没有真实记录（仅 synthetic %d 条）；已把 report.json 改写为 n_total=0，不可作为证据' % n_syn)
        return 0
    rounds = {}
    for r in rows:
        rounds.setdefault(r['round'], []).append(r)
    summary = {}
    print('| 指标 | ' + ' | '.join('第%d轮' % k for k in sorted(rounds)) + ' |')
    print('|---|' + '---|' * len(rounds))
    metrics = [('样本数', lambda rs: len(rs)), ('任务完成率', lambda rs: rate(rs, 'success')),
               ('状态理解率', lambda rs: rate(rs, 'understood')),
               ('误触发率', lambda rs: rate(rs, 'mis_trigger')),
               ('错误恢复率', lambda rs: rate(rs, 'recovered'))]
    for name, fn in metrics:
        vals = []
        for k in sorted(rounds):
            v = fn(rounds[k])
            vals.append('%.0f%%' % (v * 100) if isinstance(v, float) else str(v))
        print('| %s | %s |' % (name, ' | '.join(vals)))
    for k in sorted(rounds):
        summary['round_%d' % k] = {
            'n': len(rounds[k]), 'success_rate': rate(rounds[k], 'success'),
            'understood_rate': rate(rounds[k], 'understood'),
            'mis_trigger_rate': rate(rounds[k], 'mis_trigger'),
            'recovered_rate': rate(rounds[k], 'recovered')}
    fails = [r for r in rows if r.get('success') is False]
    report = {'generated_at': datetime.datetime.now().isoformat(), 'summary': summary,
              'n_total': len(rows), 'failures': fails,
              'caveat': '小样本形成性测试；同伴测试结论不外推；synthetic 已排除' if not args.include_synthetic
                        else '包含 synthetic 演示数据，不可作为真实证据'}
    json.dump(report, open(REPORT, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('\n失败任务数：%d（明细见 report.json failures）' % len(fails))
    print('报告：', REPORT)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--record', action='store_true')
    ap.add_argument('--demo', action='store_true')
    ap.add_argument('--analyze', action='store_true')
    ap.add_argument('--include-synthetic', action='store_true')
    ap.add_argument('--participant', default='P00')
    ap.add_argument('--round', type=int, default=2)
    ap.add_argument('--task', default='T1', choices=[t for t, _ in TASKS])
    args = ap.parse_args()
    if args.record: record(args)
    elif args.demo: demo(args)
    elif args.analyze: return analyze(args)
    else: ap.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
