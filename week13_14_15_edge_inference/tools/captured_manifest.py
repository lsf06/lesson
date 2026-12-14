#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成抓拍清单：文件名/字节/md5/尺寸/平均亮度/是否含人。

用途：证据目录入库前先过一遍，含人脸的图不复制进证据目录。
「是否含人」是人工目视标注，白名单在 PERSON_FILES 里，不做自动识别。

用法：
    python week13_14_15_edge_inference/tools/captured_manifest.py --date 20261214
"""
import argparse
import csv
import hashlib
import os
from datetime import datetime

from PIL import Image, ImageStat

HERE = os.path.dirname(os.path.abspath(__file__))
CAPTURED = os.path.join(os.path.dirname(HERE), 'server', 'static', 'captured')

# 2026-12-14 目视筛查结果（见 evidence/week13/CAPTURED_MANIFEST_20261214.md）
PERSON_FILES = {
    'capture_20261214_141237.jpg': '人脸清晰（戴眼镜，画面上下颠倒）',
    'capture_20261214_140224.jpg': '人脸清晰（同一人，绿色光照）',
    'capture_20261214_141955.jpg': '人物躯干/手臂，无脸',
    'capture_20261214_140605.jpg': '人物躯干/手臂（白衣），无脸',
}
DUPLICATES = {
    'latest.jpg': '与 capture_20261214_161137.jpg 同为 5510 B，判断为副本',
}


def md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', default=datetime.now().strftime('%Y%m%d'))
    ap.add_argument('--out', default='')
    args = ap.parse_args()
    out = args.out or os.path.join(
        os.path.dirname(os.path.dirname(HERE)), 'evidence', 'week13',
        'CAPTURED_MANIFEST_%s.csv' % args.date)

    files = sorted(f for f in os.listdir(CAPTURED)
                   if args.date in f and os.path.isfile(os.path.join(CAPTURED, f)))
    rows = []
    for name in files:
        path = os.path.join(CAPTURED, name)
        with Image.open(path) as im:
            w, h = im.size
            mean = round(ImageStat.Stat(im.convert('L')).mean[0], 2)
        rows.append({
            'filename': name,
            'bytes': os.path.getsize(path),
            'md5': md5(path),
            'width': w,
            'height': h,
            'mean_luma': mean,
            'has_person': 'yes' if name in PERSON_FILES else 'no',
            'note': PERSON_FILES.get(name, DUPLICATES.get(name, '')),
            'archive': 'no' if name in PERSON_FILES else 'yes',
        })

    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else [])
        w.writeheader()
        w.writerows(rows)
    n_person = sum(1 for r in rows if r['has_person'] == 'yes')
    print('清单: %s' % out)
    print('文件 %d 个；含人 %d 个；可入库 %d 个' % (
        len(rows), n_person, len(rows) - n_person))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
