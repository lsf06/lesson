# -*- coding: utf-8 -*-
"""第12周偏好写入的原子性 / 去双写 / 过期回归（2026-12-16）。

在临时库副本上直接调用 week12 app.py 的接口，不动 server/sensor_data.db。
覆盖：
  D1 单次 ignore 只写一条偏好（event_ignore_<event_key>，不再有 event_ignore_<result_id>）
  D2 并发写 8 次 → config_version 各不相同且连续递增（BEGIN IMMEDIATE 串行化）
  reset 后只剩 _RESET_ 行且版本 = 旧 MAX+1
  duration 秒级过期：窗口内 preference_exists=True，过期后 False
"""
import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_DIR = os.path.join(REPO, 'week12_feedback_preferences', 'server')
OUT_JSON = os.path.join(REPO, 'evidence', 'week12', 'PREFS_ATOMIC_20261216.json')

sys.path.insert(0, SERVER_DIR)
os.chdir(SERVER_DIR)
spec = importlib.util.spec_from_file_location('week12_app', os.path.join(SERVER_DIR, 'app.py'))
app_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app_mod)

tmpdir = tempfile.mkdtemp(prefix='w12_prefs_atomic_')
tmp_db = os.path.join(tmpdir, 'sensor_data.db')
src_db = os.path.join(SERVER_DIR, 'sensor_data.db')
if os.path.exists(src_db):
    shutil.copyfile(src_db, tmp_db)
app_mod.DB_PATH = tmp_db
app_mod.init_db()
app_mod.init_vision_db()
app_mod.init_source_states_db()
app_mod.init_user_preferences_db()
app_mod.app.config['TESTING'] = True

results = []
def check(name, ok, detail):
    results.append({'name': name, 'ok': bool(ok), 'detail': detail})
    print(('PASS' if ok else 'FAIL'), name, '|', detail)

client = app_mod.app.test_client()

# 清空偏好起点
r = client.post('/api/preferences/reset')
base_ver = r.get_json()['config_version']

# ── D1：一次「忽略」（前端真实调用顺序：record_user_action + preference）只落一条偏好 ──
conn = sqlite3.connect(tmp_db)
conn.execute("UPDATE vision_results SET user_action=NULL, action_at=NULL WHERE 1=1")
conn.commit()
row_id = conn.execute("SELECT id FROM vision_results ORDER BY id DESC LIMIT 1").fetchone()
if row_id is None:
    conn.execute("INSERT INTO vision_results (image_path, model_label, model_score, model_version, status, created_at) VALUES ('x.jpg','未识别',0.1,'TEST','uncertain',?)", (datetime.now().isoformat(),))
    conn.commit()
    row_id = conn.execute("SELECT last_insert_rowid()").fetchone()
result_id = row_id[0]
conn.close()

EVENT_KEY = 'evt_atomic_test_001'
r1 = client.post('/api/record_user_action', json={'result_id': result_id, 'action': 'ignore', 'event_key': EVENT_KEY})
r2 = client.post('/api/preference', json={'key': 'event_ignore_' + EVENT_KEY, 'value': 'ignore'})
conn = sqlite3.connect(tmp_db)
pref_rows = conn.execute("SELECT preference_key, preference_value, config_version FROM user_preferences WHERE preference_key NOT LIKE '\\_%' ESCAPE '\\' AND preference_key != '_RESET_'").fetchall()
action_row = conn.execute("SELECT user_action FROM vision_results WHERE id=?", (result_id,)).fetchone()
conn.close()
keys = [p[0] for p in pref_rows]
check('D1 单次 ignore 只写 1 条偏好且键为 event_key',
      r1.status_code == 200 and r2.status_code == 200 and keys == ['event_ignore_' + EVENT_KEY] and action_row[0] == 'ignore',
      'keys=%s action=%s' % (keys, action_row[0]))
check('D1 不再出现 event_ignore_<result_id> 残留行',
      ('event_ignore_%d' % result_id) not in keys,
      'result_id=%d keys=%s' % (result_id, keys))

# ── D2：8 个并发写，config_version 不允许重复 ──
N = 8
barrier = threading.Barrier(N)
vers = [None] * N
errs = [None] * N

def worker(i):
    c = app_mod.app.test_client()
    try:
        barrier.wait(timeout=10)
        resp = c.post('/api/preference', json={'key': 'event_snooze_evt_conc_%d' % i, 'value': 'snooze', 'duration': 60})
        vers[i] = resp.get_json().get('config_version')
    except Exception as e:  # noqa
        errs[i] = repr(e)

threads = [threading.Thread(target=worker, args=(i,)) for i in range(N)]
for t in threads: t.start()
for t in threads: t.join()

ok_unique = all(v is not None for v in vers) and len(set(vers)) == N and all(e is None for e in errs)
conn = sqlite3.connect(tmp_db)
db_vers = sorted(v for (v,) in conn.execute("SELECT config_version FROM user_preferences").fetchall())
conn.close()
# 版本序列应严格连续（从 base_ver+1 开始每次 +1；ignore 占 1 个，并发 8 个占 8 个）
uniq_sorted = sorted(set(v for v in vers if v is not None))
check('D2 并发 8 次写入 config_version 各不相同', ok_unique,
      'response_versions=%s errors=%s' % (sorted(vers, key=lambda x: (x is None, x)), errs))
check('D2 并发版本连续递增无空洞',
      len(uniq_sorted) == N and uniq_sorted == list(range(uniq_sorted[0], uniq_sorted[0] + N)) if uniq_sorted else False,
      'versions=%s db_versions=%s' % (uniq_sorted, db_vers))

# ── reset：清空 + 新版本 = 旧 MAX+1 ──
conn = sqlite3.connect(tmp_db)
old_max = conn.execute("SELECT MAX(config_version) FROM user_preferences").fetchone()[0]
conn.close()
rr = client.post('/api/preferences/reset').get_json()
conn = sqlite3.connect(tmp_db)
remaining = conn.execute("SELECT preference_key, config_version FROM user_preferences").fetchall()
conn.close()
check('reset 后只剩 _RESET_ 行且版本=旧MAX+1',
      rr.get('success') and rr.get('config_version') == old_max + 1 and len(remaining) == 1 and remaining[0][0] == '_RESET_' and remaining[0][1] == old_max + 1,
      'old_max=%s resp=%s remaining=%s' % (old_max, rr, remaining))

# ── 过期：duration=1s ──
p = client.post('/api/preference', json={'key': 'event_snooze_evt_exp', 'value': 'snooze', 'duration': 1}).get_json()
c1 = client.get('/api/check_preference?key=event_snooze_evt_exp').get_json()
time.sleep(1.3)
c2 = client.get('/api/check_preference?key=event_snooze_evt_exp').get_json()
check('snooze duration 秒级过期：窗口内存在、过期后失效',
      bool(p.get('expires_at')) and c1.get('preference_exists') is True and c2.get('preference_exists') is False,
      'expires_at=%s in_window=%s after_expiry=%s' % (p.get('expires_at'), c1, c2))

summary = {
    'generated_at': datetime.now().isoformat(timespec='seconds'),
    'db': 'temp copy of week12 server/sensor_data.db',
    'passed': sum(1 for x in results if x['ok']),
    'total': len(results),
    'results': results,
}
os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
with open(OUT_JSON, 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print('SUMMARY %d/%d -> %s' % (summary['passed'], summary['total'], OUT_JSON))
try:
    shutil.rmtree(tmpdir, ignore_errors=True)
except Exception:
    pass
sys.exit(0 if summary['passed'] == summary['total'] else 1)
