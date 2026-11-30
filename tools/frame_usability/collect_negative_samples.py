# -*- coding: utf-8 -*-
"""
frame_usability: 对真实摄像头帧做"画面可用性"指标统计（亮度/遮挡/过曝/清晰度）。

用法（仓库根目录）：
    python tools/frame_usability/collect_negative_samples.py --out evidence/week08/frame_stats.csv
    python tools/frame_usability/collect_negative_samples.py --dir week13_14_15_edge_inference/server/static/captured --out x.csv

依赖：Pillow、numpy（仅统计用，产品代码不依赖）。
注意：本脚本只做指标计算与分类，**不是模型**，输出不能写成"识别准确率"。
"""
import argparse
import glob
import hashlib
import os
import statistics
import sys

try:
    import numpy as np
    from PIL import Image
except ImportError:  # pragma: no cover
    sys.exit('需要 Pillow 与 numpy: pip install pillow numpy')

DEFAULT_DIRS = [
    'week7_image_capture/server/static/captured',
    'week8_vision_feedback/server/static/captured',
    'week9_proactive_inquiry/server/static/captured',
    'week10_multi_source_state/server/static/captured',
    'week11_context_engine/server/static/captured',
    'week13_14_15_edge_inference/server/static/captured',
    'week1_vps_upload/server/static/captured',
]

THRESHOLDS = dict(
    dark_frac=0.90,   # 全黑/遮挡
    mean_dark=40.0,   # 极暗
    sat_frac=0.05,    # 过曝/逆光
    sharp=25.0,       # 低锐度/雾化（320x240 Laplacian 方差）
)


def metrics(path):
    im = Image.open(path).convert('L').resize((320, 240), Image.BILINEAR)
    a = np.asarray(im, dtype=np.float32)
    lap = np.abs(4 * a[1:-1, 1:-1] - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:])
    return dict(mean=float(a.mean()), std=float(a.std()),
                p05=float(np.percentile(a, 5)), p95=float(np.percentile(a, 95)),
                dark_frac=float((a < 20).mean()), sat_frac=float((a >= 245).mean()),
                sharp=float(lap.var()))


def classify(m):
    if m['dark_frac'] > THRESHOLDS['dark_frac']:
        return 'A_全黑遮挡'
    if m['mean'] < THRESHOLDS['mean_dark']:
        return 'B_极暗低对比'
    if m['sat_frac'] > THRESHOLDS['sat_frac']:
        return 'C_过曝逆光'
    if m['sharp'] < THRESHOLDS['sharp']:
        return 'D_低锐度雾化'
    return 'E_正常'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', action='append', help='要扫描的目录（可多次）；默认扫描仓库内各周 captured/')
    ap.add_argument('--out', default='evidence/week08/frame_stats.csv')
    ap.add_argument('--min-bytes', type=int, default=900, help='小于该字节数的图视为占位图跳过')
    args = ap.parse_args()

    dirs = args.dir or DEFAULT_DIRS
    seen, rows = set(), []
    for d in dirs:
        if not os.path.isdir(d):
            print(f'[skip] 目录不存在: {d}')
            continue
        for p in sorted(glob.glob(os.path.join(d, '*'))):
            if p.lower().rsplit('.', 1)[-1] not in ('jpg', 'jpeg', 'png'):
                continue
            size = os.path.getsize(p)
            if size < args.min_bytes:
                continue
            sha = hashlib.sha256(open(p, 'rb').read()).hexdigest()
            if sha in seen:
                continue
            seen.add(sha)
            try:
                m = metrics(p)
            except Exception as e:  # pragma: no cover
                print(f'[warn] 无法解析 {p}: {e}')
                continue
            m.update(dir=d, name=os.path.basename(p), sha16=sha[:16], bytes=size, cls=classify(m))
            rows.append(m)

    if not rows:
        sys.exit('没有可统计的图片；检查 --dir')

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    cols = ['dir', 'name', 'sha16', 'bytes', 'cls', 'mean', 'std', 'p05', 'p95',
            'dark_frac', 'sat_frac', 'sharp']
    with open(args.out, 'w', encoding='utf-8') as f:
        f.write(','.join(cols) + '\n')
        for r in rows:
            f.write(','.join([str(r[c]) if c in ('dir', 'name', 'sha16', 'bytes', 'cls')
                              else '%.4f' % r[c] for c in cols]) + '\n')

    print(f'帧数（去重后）: {len(rows)}  ->  {args.out}')
    by = {}
    for r in rows:
        by.setdefault(r['cls'], []).append(r)
    for k in sorted(by):
        sub = by[k]
        print('  %-12s n=%-3d mean[%.1f..%.1f] sharp_med=%.1f sat_med=%.4f' % (
            k, len(sub), min(x['mean'] for x in sub), max(x['mean'] for x in sub),
            statistics.median([x['sharp'] for x in sub]),
            statistics.median([x['sat_frac'] for x in sub])))
    print('注意：这是指标统计与规则分类，不是模型推理，不能表述为"识别准确率"。')


if __name__ == '__main__':
    main()
