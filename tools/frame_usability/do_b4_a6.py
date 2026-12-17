#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""B4 / A6 一键采集：把板子拿在手里，按提示做动作即可。

为什么需要你本人在场：这两项测的是"画面糊/被挡住时系统怎么反应"，
必须有人真的晃动板子、真的把镜头盖住。我不会用合成图或回放帧冒充。

用法（仓库根目录，服务已在 5000 端口跑着，板子在线）：
    python tools/frame_usability/do_b4_a6.py --task C      # B4：快速晃动 10 张
    python tools/frame_usability/do_b4_a6.py --task A      # A6：完全遮挡 10 张
    python tools/frame_usability/do_b4_a6.py --task both   # 两个都做

做完会自动跑统计并把结果写进 evidence/week08/。
"""
import argparse
import subprocess
import sys
import time

TASKS = {
    'A': {
        'group': 'A',
        'name': 'A6 第9周 / 第8周 A组：完全遮挡',
        'how': [
            '1. 确认镜头前没有人（隐私）。',
            '2. 把镜头**完全贴着桌面**，或者用手掌**完全盖住**镜头。',
            '3. 保持不动，等脚本一张张拍完（约 20 秒）。',
            '4. 全程别松手 —— 松一下就会拍成正常画面，那条就废了。',
        ],
    },
    'C': {
        'group': 'C',
        'name': 'B4 第8周 C组：快速晃动（运动模糊）',
        'how': [
            '1. 把板子从支架上**取下来**拿在手里。',
            '2. 按下回车后，**横向快速来回晃动**板子。',
            '3. 晃动要持续到脚本拍完（约 20 秒），别停。',
            '4. 注意别甩到人，也别磕到硬物。',
        ],
    },
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--task', choices=['A', 'C', 'both'], required=True)
    ap.add_argument('--n', type=int, default=10, help='每组张数，默认 10（协议要求 ≥10）')
    args = ap.parse_args()

    todo = ['A', 'C'] if args.task == 'both' else [args.task]

    for t in todo:
        info = TASKS[t]
        print('\n' + '=' * 60)
        print(info['name'])
        print('=' * 60)
        for line in info['how']:
            print('  ' + line)
        print()
        input('  准备好了就按回车开始（Ctrl+C 可退出）... ')
        cmd = [sys.executable, 'tools/frame_usability/shoot_group.py',
               '--group', info['group'], '--n', str(args.n)]
        print('\n  执行：' + ' '.join(cmd) + '\n')
        rc = subprocess.call(cmd)
        if rc != 0:
            print('  ⚠️ 退出码 %d，这一组可能没拍全' % rc)
        time.sleep(2)

    stamp = time.strftime('%Y%m%d')
    out = 'evidence/week08/frame_usability_stats_%s.csv' % stamp
    print('\n' + '=' * 60)
    print('跑统计 →', out)
    print('=' * 60)
    subprocess.call([sys.executable, 'tools/frame_usability/collect_negative_samples.py',
                     '--out', out])

    print('\n完成。把上面的输出发我，我来核对并写进 evidence/。')
    print('（第8周要的是"画面糊/不可用"能被判出来，不是准确率。）')


if __name__ == '__main__':
    main()