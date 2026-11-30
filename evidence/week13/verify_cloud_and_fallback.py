# -*- coding: utf-8 -*-
"""第13周 云端推理 / 本地回退 真实验证（2026-11-27）

做三件事，全部走真实 HTTP 与真实服务端代码路径：

  A. 云端路径：配置真实网关（阿里云 token-plan + qwen3.8-max）后
     调 POST /api/infer，期望 source=cloud、model_version 为真实模型名；
  B. 同一实例调 POST /api/infer_image，走 _real_infer()，期望真实标签；
  C. 把 DEEPSEEK_BASE_URL 指向不可达地址启动，模拟"断外网"，
     期望 /api/infer 回退到本地规则（source=local_near_edge），
     且 /api/offline_status 返回 offline_mode=true；这属于**状态注入**，
     不是真的拔网线，记录里会写明。

诚实边界（写进记录，不隐瞒）：
  - 无设备在场，camera 的 source_states 时间戳由本脚本临时置为"刚刚"，
    否则服务端按"画面过期"先行返回，永远走不到云端分支；
    脚本会在结束时还原原值，并在记录里打印注入前后的值。
  - 被测图片是项目既有真实文件（设备实拍纯黑帧 / 预置教学样例）。
  - 模型自评分未校准，不作正确率解读。

用法：python evidence/week13/verify_cloud_and_fallback.py [输出文件名]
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
SERVER = os.path.join(ROOT, 'week13_14_15_edge_inference', 'server')
CAPTURED = os.path.join(SERVER, 'static', 'captured')
LATEST = os.path.join(CAPTURED, 'latest.jpg')
DB = os.path.join(SERVER, 'sensor_data.db')

BLACK = os.path.join(CAPTURED, 'capture_20261001_100041_631162.jpg')
# 第13周自身没有 precaptured_images，复用同仓库第8周的预置教学样例（真实照片）
CHAIR = os.path.join(ROOT, 'week8_vision_feedback', 'precaptured_images', 'sample_chair.jpg')

INIT = ('import sys\n'
        'sys.path.insert(0, ".")\n'
        'import app\n'
        'app.init_db(); app.init_vision_db(); app.init_source_states_db(); app.init_user_preferences_db()\n')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start(port, extra=None):
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    if extra:
        env.update(extra)
    code = INIT + 'app.app.run(host="127.0.0.1", port=%d, debug=False, threaded=True, use_reloader=False)\n' % port
    return subprocess.Popen([sys.executable, '-c', code], cwd=SERVER, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def wait_ready(port, timeout=45):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen('http://127.0.0.1:%d/' % port, timeout=2).read(64)
            return True
        except Exception:
            time.sleep(0.6)
    return False


def stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


def call(port, path, payload=None, timeout=180):
    data = None if payload is None else json.dumps(payload).encode('utf-8')
    req = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path), data=data,
                                 headers={'Content-Type': 'application/json'})
    t0 = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        return r.status, r.read().decode('utf-8'), round(time.time() - t0, 2)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8'), round(time.time() - t0, 2)


def sha16(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for c in iter(lambda: f.read(65536), b''):
            h.update(c)
    return h.hexdigest()[:16]


def main():
    out_name = sys.argv[1] if len(sys.argv) > 1 else 'cloud_infer_cases.txt'
    out = os.path.join(HERE, out_name)
    L = []
    w = L.append
    w('第13周 云端推理与本地回退 验证记录')
    w('生成时间: %s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    w('运行位置: 云端网关 + 本机 Flask；无设备在场')
    w('说明: 本文件由 verify_cloud_and_fallback.py 生成，内容为真实 HTTP 响应原文。')
    w('=' * 74)

    from dotenv import dotenv_values
    cfg = dotenv_values(os.path.join(SERVER, '.env'))
    w('网关: %s' % cfg.get('DEEPSEEK_BASE_URL'))
    w('视觉模型: %s' % cfg.get('VLM_MODEL'))

    # 备份 latest.jpg 与 camera 状态
    bak_latest = None
    if os.path.isfile(LATEST):
        bak_latest = LATEST + '.bak'
        shutil.copy2(LATEST, bak_latest)
    conn = sqlite3.connect(DB)
    cam = conn.execute("select source_name,status,last_observation_time from source_states where source_name='camera'").fetchone()
    conn.close()

    ok = bad = 0
    try:
        shutil.copy2(CHAIR, LATEST)

        # ── 状态注入：把 camera 置为"刚刚上报" ──────────────
        now_iso = time.strftime('%Y-%m-%dT%H:%M:%S')
        conn = sqlite3.connect(DB)
        conn.execute("update source_states set status='success', last_observation_time=? where source_name='camera'", (now_iso,))
        conn.commit()
        conn.close()
        w('')
        w('[状态注入] camera 原值: %s' % (cam,))
        w('[状态注入] 现置为: status=success, last_observation_time=%s' % now_iso)
        w('           原因: 无设备在场，不注入则服务端按"画面过期"先行返回，走不到云端分支。')
        w('           作用范围: 仅 source_states 一行，结束时还原。')

        # ── A. 云端路径 ────────────────────────────────────
        w('')
        w('-' * 74)
        w('A. POST /api/infer（云端优先）')
        w('-' * 74)
        w('    输入图: %s   sha256=%s' % (os.path.relpath(CHAIR, ROOT), sha16(CHAIR)))
        p = free_port()
        proc = start(p)
        if wait_ready(p):
            code, body, el = call(p, '/api/infer', {})
            w('    HTTP %s  往返 %.2fs' % (code, el))
            w('    原始响应: %s' % body[:600])
            try:
                d = json.loads(body)
                cloud_ok = (d.get('source') == 'cloud' and d.get('model_version') == cfg.get('VLM_MODEL'))
                w('    判定: %s（source=%s, model_version=%s）' % (
                    'PASS' if cloud_ok else 'FAIL', d.get('source'), d.get('model_version')))
                ok += 1 if cloud_ok else 0
                bad += 0 if cloud_ok else 1
            except Exception:
                bad += 1

            # ── B. infer_image 真实 VLM ────────────────────
            w('')
            w('-' * 74)
            w('B. POST /api/infer_image（_real_infer 直接路径）')
            w('-' * 74)
            code, body, el = call(p, '/api/infer_image', {})
            w('    HTTP %s  往返 %.2fs' % (code, el))
            w('    原始响应: %s' % body[:600])
            try:
                d = json.loads(body)
                b_ok = (d.get('model_version') == cfg.get('VLM_MODEL') and d.get('label'))
                w('    判定: %s' % ('PASS' if b_ok else 'FAIL'))
                ok += 1 if b_ok else 0
                bad += 0 if b_ok else 1
            except Exception:
                bad += 1
        else:
            w('    [FATAL] 服务未启动')
            bad += 1
        stop(proc)

        # ── C. 断网模拟：不可达 base_url ───────────────────
        w('')
        w('-' * 74)
        w('C. 模拟断外网（DEEPSEEK_BASE_URL 指向 127.0.0.1:9，不可达）')
        w('-' * 74)
        p2 = free_port()
        proc2 = start(p2, {'DEEPSEEK_BASE_URL': 'http://127.0.0.1:9/v1'})
        if wait_ready(p2):
            code, body, el = call(p2, '/api/infer', {})
            w('    HTTP %s  往返 %.2fs' % (code, el))
            w('    原始响应: %s' % body[:600])
            try:
                d = json.loads(body)
                c_ok = d.get('source') == 'local_near_edge'
                w('    判定: %s（source=%s）' % ('PASS' if c_ok else 'FAIL', d.get('source')))
                ok += 1 if c_ok else 0
                bad += 0 if c_ok else 1
            except Exception:
                bad += 1
            code, body, el = call(p2, '/api/offline_status')
            w('    GET /api/offline_status -> HTTP %s  %s' % (code, body[:300]))
            try:
                d = json.loads(body)
                d_ok = d.get('offline_mode') is True
                w('    判定: %s' % ('PASS' if d_ok else 'FAIL'))
                ok += 1 if d_ok else 0
                bad += 0 if d_ok else 1
            except Exception:
                bad += 1
        else:
            w('    [FATAL] 服务未启动')
            bad += 1
        stop(proc2)
    finally:
        # 还原 camera 状态与 latest.jpg
        if cam:
            conn = sqlite3.connect(DB)
            conn.execute("update source_states set status=?, last_observation_time=? where source_name='camera'", (cam[1], cam[2]))
            conn.commit()
            conn.close()
        if bak_latest and os.path.isfile(bak_latest):
            shutil.move(bak_latest, LATEST)
        elif not os.path.isfile(LATEST):
            pass

    w('')
    w('=' * 74)
    w('汇总: PASS=%d FAIL=%d' % (ok, bad))
    w('边界: C 段是状态注入（改 base_url 指向不可达地址），不是真的断开物理网络；')
    w('      目标设备端推理仍未验收，本记录只覆盖"云端可用 / 云端不可用"两种路由。')
    open(out, 'w', encoding='utf-8').write('\n'.join(L))
    print('\n'.join(L))
    return 0 if bad == 0 else 2


if __name__ == '__main__':
    sys.exit(main())
