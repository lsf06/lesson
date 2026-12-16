#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第10周：构造「旧位置 + 本次 no_fix」并可复跑的原始 JSON 样例（2026-12-16，对应 C13）。

做法：
  1. 临时 sqlite（DB_PATH 指向临时文件，不动 server/sensor_data.db）
  2. 写入 GPS 源：status=success，坐标为回放演示坐标（source_location 明写无真实 GNSS）
  3. 调真实接口 POST /api/simulate_no_fix → 再 GET /api/source_states
  4. 把真实响应原样存成 JSON，并逐项断言

用法：
  PYTHONIOENCODING=utf-8 python week10_multi_source_state/tools/no_fix_sample.py
产出：
  evidence/week10/NO_FIX_SAMPLE_20261216.json
"""
import importlib.util
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
WEEK_DIR = os.path.dirname(HERE)
REPO = os.path.dirname(WEEK_DIR)
SERVER_DIR = os.path.join(WEEK_DIR, 'server')
OUT_PATH = os.path.join(REPO, 'evidence', 'week10', 'NO_FIX_SAMPLE_20261216.json')

sys.path.insert(0, SERVER_DIR)
os.chdir(SERVER_DIR)
spec = importlib.util.spec_from_file_location('week10_app', os.path.join(SERVER_DIR, 'app.py'))
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)

TMP_DIR = tempfile.mkdtemp(prefix='w10_nofix_')
W.DB_PATH = os.path.join(TMP_DIR, 'sensor_data.db')
W.init_db()
W.init_vision_db()
W.init_source_states_db()
W.app.config['TESTING'] = True
client = W.app.test_client()

NOW = datetime.now()
LAST_SUCCESS_OBS = (NOW - timedelta(minutes=14)).strftime('%Y-%m-%dT%H:%M:%S')
LAST_SUCCESS_RECV = LAST_SUCCESS_OBS

conn = W.get_db()
conn.execute(
    """UPDATE source_states SET status='success', latest_value=?, last_observation_time=?,
       last_receive_time=?, source_location=?, previous_value=NULL, previous_observation_time=NULL
       WHERE source_name='gps'""",
    (json.dumps({'lat': 31.2304, 'lng': 121.4737, 'note': '回放数据-仅供演示'}, ensure_ascii=False),
     LAST_SUCCESS_OBS, LAST_SUCCESS_RECV, W.SOURCE_LOCATIONS['gps']))
conn.commit()
conn.close()

before = client.get('/api/source_states').get_json()
sim = client.post('/api/simulate_no_fix').get_json()
after = client.get('/api/source_states').get_json()


def gps_of(payload):
    return next((s for s in payload.get('sources', []) if s.get('source_name') == 'gps'), {})


b_gps = gps_of(before)
a_gps = gps_of(after)

checks = []


def ck(name, ok, detail):
    checks.append({'check': name, 'ok': bool(ok), 'detail': detail})
    print(('OK  ' if ok else 'GAP '), name, '|', str(detail)[:150])


ck('no_fix 之前：GPS 为 success 且带演示坐标',
   b_gps.get('status') in ('success', 'stale') and isinstance(b_gps.get('latest_value'), dict)
   and b_gps['latest_value'].get('lat') == 31.2304,
   'status=%s value=%s' % (b_gps.get('status'), b_gps.get('latest_value')))
ck('simulate_no_fix 接口成功', sim.get('success') is True, sim)
ck('本次状态为 no_fix（不是 failed）', a_gps.get('status') == 'no_fix', 'status=%s' % a_gps.get('status'))
ck('本次值明确写「无有效解，非故障」', a_gps.get('latest_value') == '无有效解，非故障', 'latest_value=%r' % a_gps.get('latest_value'))
prev = a_gps.get('previous_value')
ck('旧坐标保留在 previous_value（不被丢弃也不冒充当前值）',
   isinstance(prev, dict) and prev.get('lat') == 31.2304 and prev.get('lng') == 121.4737,
   'previous_value=%s' % prev)
ck('旧坐标的观测时间保留，且能算出年龄（previous_age>0）',
   bool(a_gps.get('previous_age')) and a_gps.get('previous_age') > 0,
   'previous_age=%s' % a_gps.get('previous_age'))
ck('本次 no_fix 时间戳是新的（age_seconds 很小、is_stale=false）',
   a_gps.get('age_seconds') is not None and a_gps.get('age_seconds') < 10 and a_gps.get('is_stale') is False,
   'age=%s is_stale=%s' % (a_gps.get('age_seconds'), a_gps.get('is_stale')))
ck('GPS 来源标注明写无真实 GNSS 硬件（回放数据）',
   '回放数据-仅供演示' in (a_gps.get('source_location') or ''),
   'source_location=%s' % a_gps.get('source_location'))
ck('其他源未被这次 no_fix 影响（sensor/network/camera 仍在）',
   sorted(s.get('source_name') for s in after.get('sources', [])) == ['camera', 'gps', 'network', 'sensor'],
   [s.get('source_name') for s in after.get('sources', [])])

doc = {
    'generated_at': datetime.now().isoformat(timespec='seconds'),
    'engine': {'file': 'week10_multi_source_state/server/app.py', 'endpoints': ['GET /api/source_states', 'POST /api/simulate_no_fix']},
    'method': '临时 sqlite；GPS 初始为回放演示坐标（14 分钟前）；调用真实 /api/simulate_no_fix 后取真实 /api/source_states 响应',
    'input_before': before,
    'simulate_response': sim,
    'response_after': after,
    'checks': checks,
    'passed': sum(1 for c in checks if c['ok']),
    'total': len(checks),
}
os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
with open(OUT_PATH, 'w', encoding='utf-8') as f:
    json.dump(doc, f, ensure_ascii=False, indent=2)
print('SUMMARY %d/%d -> %s' % (doc['passed'], doc['total'], OUT_PATH))
sys.exit(0 if doc['passed'] == doc['total'] else 1)
