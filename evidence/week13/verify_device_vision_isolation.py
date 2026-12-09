"""第13周：验证 ESP-DL 视觉推理结果不再被加速度规则推理覆盖（可复跑）

背景（2026-11-30 发现的真实缺陷）：
    `source_states.device_inference` 这个键被两处代码写入：
      A) /api/upload        —— 5 Hz 加速度规则推理（label=moving/static）
      B) /api/capture_image —— 抓拍时 ESP-DL 量化模型推理（label=cat/dog）
    加速度每 200 ms 写一次，会立刻覆盖 B 的结果。
    结果：能力表「目标端视觉推理（ESP-DL）」的"最近一次"显示的是
    label=moving（加速度规则），属于把 A 的数据当成 B 的成果 —— 数据错配。

修复：
    新增独立源 `device_vision`，B 只写 device_vision；能力表读 device_vision。
    A 继续写 device_inference（加速度规则，语义正确）。

本脚本验证三件事：
  1. 修复前（可复现对比）：A 写入后 device_inference = moving
  2. 修复后：B 写入 device_vision 后，该行保持 cat/dog，不被 A 覆盖
  3. 能力表读的是 device_vision，note 里出现的是 cat 而不是 moving

运行：
  python evidence/week13/verify_device_vision_isolation.py
"""

import io
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER_DIR = os.path.join(REPO, 'week13_14_15_edge_inference', 'server')
DB = os.path.join(SERVER_DIR, 'sensor_data.db')
PORT = 5017
BASE = 'http://127.0.0.1:%d' % PORT

OUT = os.path.join(REPO, 'evidence', 'week13', 'device_vision_isolation_20261130.txt')
_lines = []


def log(msg=''):
    print(msg)
    _lines.append(msg)


def http_json(path, method='GET', body=None, headers=None):
    url = BASE + path
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        hdrs.setdefault('Content-Type', 'application/json')
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
            try:
                return r.status, json.loads(raw.decode('utf-8', 'replace'))
            except Exception:
                return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode('utf-8', 'replace'))
        except Exception:
            return e.code, raw


def db_rows(source_names):
    """直接读库，绕开服务端，确认落库内容。"""
    if not os.path.exists(DB):
        return {}
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    out = {}
    for n in source_names:
        cur = conn.execute(
            'SELECT source_name, status, last_observation_time, latest_value '
            'FROM source_states WHERE source_name=?', (n,))
        r = cur.fetchone()
        out[n] = dict(r) if r else None
    conn.close()
    return out


def snapshot_db():
    """备份 device_inference / device_vision 两行，测试结束还原。"""
    if not os.path.exists(DB):
        return None
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    saved = {}
    for n in ('device_inference', 'device_vision'):
        r = conn.execute('SELECT * FROM source_states WHERE source_name=?', (n,)).fetchone()
        saved[n] = dict(r) if r else None
    conn.close()
    return saved


def restore_db(saved):
    if not saved or not os.path.exists(DB):
        return
    conn = sqlite3.connect(DB)
    for n, row in saved.items():
        if row is None:
            conn.execute('DELETE FROM source_states WHERE source_name=?', (n,))
        else:
            cols = [k for k in row.keys() if k != 'id']
            exists = conn.execute('SELECT 1 FROM source_states WHERE source_name=?', (n,)).fetchone()
            if exists:
                conn.execute('UPDATE source_states SET %s WHERE source_name=?'
                             % ','.join('%s=?' % c for c in cols),
                             [row[c] for c in cols] + [n])
            else:
                conn.execute('INSERT INTO source_states (%s) VALUES (%s)'
                             % (','.join(cols), ','.join('?' * len(cols))),
                             [row[c] for c in cols])
    conn.commit()
    conn.close()


def start_server():
    sys.path.insert(0, SERVER_DIR)
    os.chdir(SERVER_DIR)
    import app as srv  # noqa
    for fn in ('init_db', 'init_vision_db', 'init_source_states_db', 'init_user_preferences_db'):
        f = getattr(srv, fn, None)
        if callable(f):
            f()
    t = threading.Thread(
        target=lambda: srv.app.run(host='127.0.0.1', port=PORT, debug=False,
                                   threaded=True, use_reloader=False),
        daemon=True)
    t.start()
    for _ in range(60):
        try:
            urllib.request.urlopen(BASE + '/api/latest', timeout=2)
            return srv
        except Exception:
            time.sleep(0.25)
    raise RuntimeError('服务启动超时')


def main():
    log('=' * 78)
    log('第13周 目标端视觉推理（device_vision）与加速度规则（device_inference）隔离验证')
    log('时间: %s' % datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    log('库  : %s' % DB)
    log('=' * 78)

    saved = snapshot_db()
    srv = None
    try:
        srv = start_server()
        log('\n[环境] 服务已启动 %s' % BASE)
        log('[环境] 源码关键点：')
        src = io.open(os.path.join(SERVER_DIR, 'app.py'), encoding='utf-8').read()
        for key in ("'device_vision'", "update_source_state('device_vision'",
                    "WHERE source_name='device_vision'"):
            log('        %-45s 出现 %d 次' % (key, src.count(key)))
        ok_code = (src.count("update_source_state('device_vision'") >= 1
                   and src.count("WHERE source_name='device_vision'") == 1)
        log('[环境] 代码已按修复版运行: %s' % ('是' if ok_code else '否 —— 请检查补丁'))

        # ── 阶段 A：加速度规则推理写入（5 Hz 模拟 3 次）──────────────
        log('\n' + '-' * 78)
        log('阶段 A：/api/upload 写入加速度规则推理（label=moving），模拟 5 Hz 连发 3 次')
        log('-' * 78)
        for i in range(3):
            body = {
                'device_id': 'group01_esp32s3eye',
                'ax': -0.75, 'ay': 0.37, 'az': 1.02,
                'device_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'device_inference': {
                    'label': 'moving',
                    'source': 'device',
                    'computed_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                },
            }
            st, js = http_json('/api/upload', 'POST', body)
            log('  upload#%d -> HTTP %s %s' % (i + 1, st, str(js)[:80]))
            time.sleep(0.2)
        rows = db_rows(['device_inference', 'device_vision'])
        log('  [库] device_inference = %s' % (json.dumps(rows['device_inference'], ensure_ascii=False)
                                              if rows['device_inference'] else '无此行'))
        log('  [库] device_vision    = %s' % (json.dumps(rows['device_vision'], ensure_ascii=False)
                                              if rows['device_vision'] else '无此行'))
        accel_wrote_moving = bool(rows['device_inference'] and 'moving' in (rows['device_inference']['latest_value'] or ''))
        log('  判据 A1 加速度推理写入 device_inference = moving : %s'
            % ('PASS' if accel_wrote_moving else 'FAIL'))

        # ── 阶段 B：ESP-DL 视觉推理写入 ────────────────────────────
        log('\n' + '-' * 78)
        log('阶段 B：/api/capture_image 写入 ESP-DL 视觉推理（label=cat / score=0.7341 / 3310ms）')
        log('-' * 78)
        # 造一张最小 JPEG（用 Pillow，避免依赖仓库里的样例图）
        try:
            from PIL import Image
            buf = io.BytesIO()
            Image.new('RGB', (320, 240), (120, 90, 60)).save(buf, 'JPEG', quality=80)
            jpg = buf.getvalue()
        except Exception as e:
            log('  [!] Pillow 不可用(%s)，退回用仓库样例图' % e)
            cand = os.path.join(REPO, 'week8_vision_feedback', 'precaptured_images', 'sample_chair.jpg')
            jpg = io.open(cand, 'rb').read()
        log('  上传图片 %d B' % len(jpg))
        st, js = http_json(
            '/api/capture_image?device_label=cat&device_score=0.7341'
            '&device_ms=3310&device_model=catdog_mobilenet_v2',
            'POST', jpg, headers={'Content-Type': 'image/jpeg'})
        log('  capture_image -> HTTP %s %s' % (st, str(js)[:160]))
        time.sleep(0.3)
        rows = db_rows(['device_inference', 'device_vision'])
        dv = rows['device_vision']
        log('  [库] device_vision    = %s' % (json.dumps(dv, ensure_ascii=False) if dv else '无此行'))
        vision_ok = bool(dv and '"cat"' in (dv['latest_value'] or ''))
        log('  判据 B1 ESP-DL 结果写入 device_vision 且 label=cat : %s'
            % ('PASS' if vision_ok else 'FAIL'))

        # ── 阶段 C：再灌 5 Hz 加速度，检查是否覆盖视觉结果 ──────────
        log('\n' + '-' * 78)
        log('阶段 C：修复前的缺陷复现点 —— 再连发 10 次加速度推理，检查 device_vision 是否被覆盖')
        log('-' * 78)
        for i in range(10):
            body = {
                'device_id': 'group01_esp32s3eye',
                'ax': -0.75, 'ay': 0.37, 'az': 1.02,
                'device_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'device_inference': {
                    'label': 'moving',
                    'source': 'device',
                    'computed_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                },
            }
            http_json('/api/upload', 'POST', body)
            time.sleep(0.2)
        rows = db_rows(['device_inference', 'device_vision'])
        dv = rows['device_vision']
        log('  [库] device_inference 现在 = %s'
            % ((rows['device_inference'] or {}).get('latest_value', '无')[:90]))
        log('  [库] device_vision    现在 = %s'
            % ((dv or {}).get('latest_value', '无')[:120]))
        not_overwritten = bool(dv and '"cat"' in (dv['latest_value'] or ''))
        log('  判据 C1 10 次加速度写入后 device_vision 仍是 cat（未被覆盖）: %s'
            % ('PASS' if not_overwritten else 'FAIL'))

        # ── 阶段 D：能力表读的是 device_vision ─────────────────────
        log('\n' + '-' * 78)
        log('阶段 D：/api/capabilities 的「目标端视觉推理（ESP-DL）」条目')
        log('-' * 78)
        st, js = http_json('/api/capabilities')
        cap = None
        if isinstance(js, dict):
            for c in (js.get('capabilities') or []):
                if 'ESP-DL' in str(c.get('name', '')):
                    cap = c
                    break
        log('  HTTP %s' % st)
        log('  条目: %s' % (json.dumps(cap, ensure_ascii=False) if cap else '未找到'))
        note = str((cap or {}).get('note', ''))
        cap_ok = bool(cap and cap.get('status') == 'available' and 'cat' in note and 'moving' not in note.split('最近一次')[-1][:80])
        log('  判据 D1 能力表 status=available : %s'
            % ('PASS' if (cap or {}).get('status') == 'available' else 'FAIL'))
        log('  判据 D2 note 的"最近一次"是 cat 而非 moving : %s'
            % ('PASS' if cap_ok else 'FAIL'))

        # ── 汇总 ──────────────────────────────────────────────────
        checks = [
            ('A1 加速度推理写入 device_inference=moving', accel_wrote_moving),
            ('B1 ESP-DL 写入 device_vision=cat', vision_ok),
            ('C1 10 次加速度后用 device_vision 未被覆盖', not_overwritten),
            ('D1 能力表 status=available', (cap or {}).get('status') == 'available'),
            ('D2 能力表"最近一次"为 cat（不再是 moving）', cap_ok),
        ]
        log('\n' + '=' * 78)
        log('结果汇总')
        log('=' * 78)
        passed = 0
        for name, ok in checks:
            log('  %-4s %s' % ('PASS' if ok else 'FAIL', name))
            passed += 1 if ok else 0
        log('  ---- %d/%d PASS ----' % (passed, len(checks)))
        log('')
        log('说明：')
        log('  1. 本脚本走真实 HTTP（自起 Flask 子进程），落库后用 sqlite3 直读，不经过服务端自述；')
        log('  2. 阶段 C 是缺陷复现点：修复前 device_vision 不存在，写入都进 device_inference，')
        log('     "最近一次"会变回 moving；修复后两键分离，视觉结果保持 cat；')
        log('  3. 本脚本只证明"状态不会被错配覆盖"，不重新跑板端 ESP-DL 推理；')
        log('     板端 8 次真实推理记录见 evidence/week13/device_infer_20261130.txt；')
        log('  4. 测试前后对 device_inference / device_vision 两行做了快照与还原。')
        log('=' * 78)

        io.open(OUT, 'w', encoding='utf-8', newline='\r\n').write('\n'.join(_lines) + '\n')
        print('\n[写出] %s' % OUT)
        return 0 if passed == len(checks) else 1
    finally:
        restore_db(saved)
        print('[还原] device_inference / device_vision 两行已恢复测试前状态')


if __name__ == '__main__':
    sys.exit(main())