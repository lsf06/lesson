# -*- coding: utf-8 -*-
"""C1 验证：第13-15周提醒侧按 event_key 去重（同画面重放不重复提醒，记录仍逐条保留）。

运行：python tools/verify_week13_event_dedup.py
产物：evidence/week15/EVENT_DEDUP_20261216.json
"""
import os, sys, json, sqlite3, tempfile, shutil
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, 'week13_14_15_edge_inference', 'server')
OUT = os.path.join(ROOT, 'evidence', 'week15', 'EVENT_DEDUP_20261216.json')


def main():
    tmp = tempfile.mkdtemp(prefix='w13_c1_')
    checks = []
    try:
        os.environ['VPS_FORWARD'] = '0'
        cap_dir = os.path.join(tmp, 'captured')
        os.makedirs(cap_dir)
        img_a = os.path.join(cap_dir, 'latest.jpg')
        with open(img_a, 'wb') as f:
            f.write(b'\xff\xd8\xff\xe0' + b'synthetic-frame-A' * 32 + b'\xff\xd9')
        os.environ['W13_CAPTURED_DIR'] = cap_dir
        if APP_DIR not in sys.path:
            sys.path.insert(0, APP_DIR)
        import app as app_mod
        app_mod.vps_forward = None
        app_mod.DB_PATH = os.path.join(tmp, 'sensor_data.db')
        app_mod.init_db()
        for fn in ('init_vision_db', 'init_source_states_db', 'init_user_preferences_db'):
            if hasattr(app_mod, fn):
                getattr(app_mod, fn)()
        app_mod.app.config['TESTING'] = True
        client = app_mod.app.test_client()
        blur_q = {'brightness': 120, 'contrast': 30, 'sharpness': 3}

        def check(name, ok, detail):
            checks.append({'check': name, 'ok': bool(ok), 'detail': detail})

        r1 = client.post('/api/infer_image', json={'quality': blur_q}).get_json()
        r2 = client.post('/api/infer_image', json={'quality': blur_q}).get_json()
        check('首次 uncertain 画面：返回 event_key 且允许主动询问',
              r1.get('success') is True and r1.get('status') == 'uncertain'
              and str(r1.get('event_key', '')).startswith('evt_')
              and r1.get('proactive_allowed') is True and r1.get('already_asked') is False,
              {k: r1.get(k) for k in ('result_id', 'event_key', 'status', 'proactive_allowed', 'already_asked')})
        check('同一画面再次推理：result_id 变新，但 event_key 相同且提醒被抑制',
              r2.get('result_id') != r1.get('result_id')
              and r2.get('event_key') == r1.get('event_key')
              and r2.get('proactive_allowed') is False and r2.get('already_asked') is True,
              {k: r2.get(k) for k in ('result_id', 'event_key', 'status', 'proactive_allowed', 'already_asked')})

        conn = sqlite3.connect(app_mod.DB_PATH)
        n_results = conn.execute("SELECT COUNT(*) FROM vision_results WHERE event_key=?",
                                 (r1['event_key'],)).fetchone()[0]
        n_asked = conn.execute("SELECT COUNT(*) FROM proactive_state WHERE key=?",
                               ('asked_' + r1['event_key'],)).fetchone()[0]
        conn.close()
        check('两条推理记录都落库（历史不丢），proactive_state 仅登记 1 条事件',
              n_results == 2 and n_asked == 1,
              {'vision_results_same_event': n_results, 'proactive_state_asked_rows': n_asked})

        with open(img_a, 'wb') as f:
            f.write(b'\xff\xd8\xff\xe0' + b'synthetic-frame-B-different-content' * 32 + b'\xff\xd9')
        r3 = client.post('/api/infer_image', json={'quality': blur_q}).get_json()
        check('画面内容变化（新 event_key）→ 重新允许询问',
              r3.get('event_key') != r1.get('event_key')
              and r3.get('proactive_allowed') is True and r3.get('already_asked') is False,
              {k: r3.get(k) for k in ('result_id', 'event_key', 'proactive_allowed', 'already_asked')})

        # 偏好键按 event_key：ignore 只写一条偏好，record_user_action 不再重复写
        key = 'event_ignore_' + r1['event_key']
        p = client.post('/api/preference', json={'key': key, 'value': 'ignore'}).get_json()
        a = client.post('/api/record_user_action', json={
            'result_id': r1['result_id'], 'action': 'ignore', 'event_key': r1['event_key']}).get_json()
        prefs = client.get('/api/preferences').get_json()['preferences']
        conn = sqlite3.connect(app_mod.DB_PATH)
        act = conn.execute("SELECT user_action FROM vision_results WHERE id=?",
                           (r1['result_id'],)).fetchone()
        conn.close()
        check('ignore 偏好按 event_key 落 1 条，record_user_action 不再双写',
              p.get('success') is True and a.get('success') is True
              and len(prefs) == 1 and prefs[0]['key'] == key and act and act[0] == 'ignore',
              {'preferences': prefs, 'user_action': act[0] if act else None})
        ck = client.get('/api/check_preference?key=' + key).get_json()
        check('同一 event_key 重放时前端可查到已忽略偏好（含 result_id 变化的场景）',
              ck.get('preference_exists') is True,
              ck)

        doc = {
            'generated_at': datetime.now().isoformat(timespec='seconds'),
            'subject': 'C1 第13-15周提醒侧按 event_key 去重',
            'method': ('临时目录合成 latest.jpg + 临时 sqlite，Flask test_client 调 /api/infer_image；'
                       'quality 指标为浏览器像素指标接口的合成输入，非真实摄像头画面，未触碰 5000 端口服务'),
            'checks': checks,
            'summary': {'pass': sum(1 for c in checks if c['ok']), 'total': len(checks)},
        }
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, 'w', encoding='utf-8') as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        for c in checks:
            print(('OK  ' if c['ok'] else 'FAIL') + ' ' + c['check'])
            if not c['ok']:
                print('     detail:', c['detail'])
        print('%d/%d PASS -> %s' % (doc['summary']['pass'], doc['summary']['total'], OUT))
        return 0 if all(c['ok'] for c in checks) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
