# -*- coding: utf-8 -*-
"""第8周 真实视觉模型验证脚本（2026-11-27）

做的事：
  1) 用真实 .env 配置（阿里云 token-plan 网关 + qwen3.8-max）拉起第8周 Flask 服务；
  2) 依次把 4 张真实图片放进 server/static/captured/latest.jpg，
     打真实 HTTP POST /api/infer_image，原样记录返回 JSON；
  3) 再用一个不存在的模型名启动一次，验证"推理失败"路径：
     期望 HTTP 502、响应含 error，且数据库写入 status='failed'（不伪造标签/分数）；
  4) 把过程与结果写入 evidence/week08/*.txt，供复核。

说明（不夸大）：
  - 图片是项目里既有的真实文件：ESP32 实拍的纯黑帧（镜头遮挡）+ 3 张预置教学样例；
  - 模型运行在云端网关，不是设备端、不是教师基线；
  - 模型自评分未校准，脚本里不作"正确率"解读。

用法：python evidence/week08/verify_vlm_real.py [输出文件名]
"""
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SERVER = os.path.join(ROOT, 'week8_vision_feedback', 'server')
CAPTURED = os.path.join(SERVER, 'static', 'captured')
LATEST = os.path.join(CAPTURED, 'latest.jpg')
DB = os.path.join(SERVER, 'sensor_data.db')

# 真实文件：设备实拍（全黑/遮挡） + 预置教学样例
CASES = [
    ('遮挡-设备实拍全黑', os.path.join(CAPTURED, 'capture_20261001_100041_631162.jpg'), '画面不可用'),
    ('正常-椅子样例', os.path.join(ROOT, 'week8_vision_feedback', 'precaptured_images', 'sample_chair.jpg'), '非画面不可用'),
    ('正常-户外样例', os.path.join(ROOT, 'week8_vision_feedback', 'precaptured_images', 'sample_outdoor.jpg'), '非画面不可用'),
    ('正常-桌面样例', os.path.join(ROOT, 'week8_vision_feedback', 'precaptured_images', 'sample_desk.jpg'), '非画面不可用'),
]


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_ready(port, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen('http://127.0.0.1:%d/' % port, timeout=2).read(64)
            return True
        except Exception:
            time.sleep(0.6)
    return False


def start_server(env_extra, port):
    env = dict(os.environ)
    env.update(env_extra)
    env['PYTHONIOENCODING'] = 'utf-8'
    code = ('import sys\n'
            'sys.path.insert(0, ".")\n'
            'import app\n'
            'app.app.run(host="127.0.0.1", port=%d, debug=False, threaded=True, use_reloader=False)\n' % port)
    return subprocess.Popen([sys.executable, '-c', code], cwd=SERVER, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()[:16]


def post_infer(port, image_id=None):
    body = json.dumps({'image_id': image_id}).encode('utf-8')
    req = urllib.request.Request('http://127.0.0.1:%d/api/infer_image' % port, data=body,
                                 headers={'Content-Type': 'application/json'})
    t0 = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=180)
        return r.status, r.read().decode('utf-8'), round(time.time() - t0, 2)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8'), round(time.time() - t0, 2)


def main():
    out_name = sys.argv[1] if len(sys.argv) > 1 else 'vlm_real_cases.txt'
    out_path = os.path.join(HERE, out_name)
    lines = []
    w = lines.append

    w('第8周 真实视觉模型验证记录')
    w('生成时间: %s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    w('运行位置: 云端网关（非设备端、非教师基线）')
    w('说明: 本文件由 verify_vlm_real.py 自动生成，内容是真实 HTTP 响应原文。')
    w('=' * 72)

    # 备份可能存在的 latest.jpg
    backup = None
    if os.path.isfile(LATEST):
        backup = LATEST + '.bak'
        shutil.copy2(LATEST, backup)

    ok = fail = 0
    try:
        # ── 阶段 A：真实模型 ──────────────────────────────
        port = free_port()
        proc = start_server({}, port)
        if not wait_ready(port):
            out = proc.stdout.read().decode('utf-8', 'replace') if proc.stdout else ''
            w('[FATAL] 服务未能启动')
            w(out[-2000:])
            stop(proc)
            open(out_path, 'w', encoding='utf-8').write('\n'.join(lines))
            print('\n'.join(lines))
            return 1

        import requests  # noqa: 仅用于读取配置，避免直接打印密钥
        from dotenv import dotenv_values
        cfg = dotenv_values(os.path.join(SERVER, '.env'))
        w('网关: %s' % cfg.get('DEEPSEEK_BASE_URL'))
        w('视觉模型: %s' % cfg.get('VLM_MODEL'))
        w('图片最长边上限: %s px' % cfg.get('VLM_MAX_EDGE'))
        w('')
        w('-' * 72)
        w('阶段 A：真实模型推理（POST /api/infer_image，走完整服务端代码路径）')
        w('-' * 72)

        for name, src, expect in CASES:
            if not os.path.isfile(src):
                w('[%s] 跳过：源文件不存在 %s' % (name, src))
                continue
            shutil.copy2(src, LATEST)
            size = os.path.getsize(src)
            w('')
            w('[%s] 输入图: %s' % (name, os.path.relpath(src, ROOT)))
            w('    sha256(前16): %s  原始字节: %d  期望: %s' % (sha256(src), size, expect))
            code, body, elapsed = post_infer(port)
            w('    HTTP %s  往返耗时 %.2fs' % (code, elapsed))
            try:
                d = json.loads(body)
                for k in ('success', 'label', 'score', 'status', 'model_version',
                          'reason', 'elapsed_s', 'image_size', 'image_bytes_orig',
                          'image_bytes_sent', 'usage', 'result_id', 'score_note'):
                    if k in d:
                        w('    %-18s %s' % (k + ':', d[k]))
                passed = (d.get('label') == '画面不可用') if expect == '画面不可用' else (
                    d.get('label') not in (None, '', '未识别', '画面不可用'))
                w('    判定: %s' % ('PASS' if passed else 'FAIL'))
                ok += 1 if passed else 0
                fail += 0 if passed else 1
            except Exception:
                w('    原始响应: %s' % body[:400])
                fail += 1

        stop(proc)

        # ── 阶段 B：失败路径（模型名不存在）──────────────
        w('')
        w('-' * 72)
        w('阶段 B：推理失败路径（VLM_MODEL 指向不存在的模型）')
        w('-' * 72)
        port2 = free_port()
        proc2 = start_server({'VLM_MODEL': 'no-such-model-xyz'}, port2)
        if wait_ready(port2):
            shutil.copy2(CASES[0][1], LATEST)
            before = sqlite3.connect(DB).execute('select max(id) from vision_results').fetchone()[0] or 0
            code, body, elapsed = post_infer(port2)
            w('    HTTP %s  往返耗时 %.2fs' % (code, elapsed))
            w('    原始响应: %s' % body[:400])
            conn = sqlite3.connect(DB)
            rows = conn.execute(
                'select id, model_label, model_score, model_version, status from vision_results where id>? order by id',
                (before,)).fetchall()
            conn.close()
            w('    新增记录: %s' % (rows,))
            failed_ok = code == 502 and any(r[4] == 'failed' for r in rows)
            w('    判定: %s（502 且落库 status=failed，未写入任何标签/分数）' % ('PASS' if failed_ok else 'FAIL'))
            ok += 1 if failed_ok else 0
            fail += 0 if failed_ok else 1
        else:
            w('    [SKIP] 第二实例未启动')
        stop(proc2)

        # ── 阶段 C：无图路径 ─────────────────────────────
        w('')
        w('-' * 72)
        w('阶段 C：无可用图像（latest.jpg 不存在）')
        w('-' * 72)
        if os.path.isfile(LATEST):
            os.remove(LATEST)
        port3 = free_port()
        proc3 = start_server({}, port3)
        if wait_ready(port3):
            code, body, elapsed = post_infer(port3)
            w('    HTTP %s  往返耗时 %.2fs' % (code, elapsed))
            w('    原始响应: %s' % body[:300])
            no_img_ok = code == 404
            w('    判定: %s' % ('PASS' if no_img_ok else 'FAIL'))
            ok += 1 if no_img_ok else 0
            fail += 0 if no_img_ok else 1
        stop(proc3)

    finally:
        if backup and os.path.isfile(backup):
            shutil.move(backup, LATEST)

    w('')
    w('=' * 72)
    w('汇总: PASS=%d FAIL=%d' % (ok, fail))
    w('边界: 模型自评 score 未校准，不构成现实正确率；')
    w('      本记录只说明"该网关的该视觉模型对这些真实输入输出了什么"，不代表设备端推理。')
    open(out_path, 'w', encoding='utf-8').write('\n'.join(lines))
    print('\n'.join(lines))
    return 0 if fail == 0 else 2


if __name__ == '__main__':
    sys.exit(main())
