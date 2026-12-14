#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第10/11周 冲突样例生成器（3 组）

做什么：
    把 3 组「构造的输入」写进一个**临时** sqlite 的 source_states 表，然后调用
    week11_context_engine/server/app.py 里**真实的** /api/context 规则引擎，把返回原文存下来。

不是什么：
    · 不改仓库里的 server/sensor_data.db（DB_PATH 被指向临时文件）
    · 不产生"人"的数据：输入是构造的场景，输出是引擎真实返回
    · 不做任何"补写结论"：符合要求就记 PASS，不符合就记 GAP，原样保留

用法：
    python week11_context_engine/tools/conflict_samples.py
    # 产出 evidence/week11/conflict_samples_20261214.json
"""
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SERVER_DIR = os.path.join(ROOT, 'week11_context_engine', 'server')
OUT_PATH = os.path.join(ROOT, 'evidence', 'week11', 'conflict_samples_20261214.json')

sys.path.insert(0, SERVER_DIR)
import app as W  # noqa: E402

# 关键：把数据库指到临时文件，绝不写仓库里的证据库
TMP_DIR = tempfile.mkdtemp(prefix='w11_conflict_')
W.DB_PATH = os.path.join(TMP_DIR, 'sensor_data.db')

W.init_db()
W.init_vision_db()
W.init_source_states_db()

client = W.app.test_client()
NOW = datetime.now()
ISO = '%Y-%m-%dT%H:%M:%S'
DBL = '%Y-%m-%d %H:%M:%S'


def iso(dt):
    return dt.strftime(ISO)


def reset_rows(rows):
    """清空 source_states 并写入本场景的 4 个源。"""
    conn = W.get_db()
    c = conn.cursor()
    c.execute('DELETE FROM source_states')
    for r in rows:
        c.execute(
            '''INSERT INTO source_states
               (source_name, status, latest_value, last_observation_time, last_receive_time,
                source_location, previous_value, previous_observation_time)
               VALUES (?,?,?,?,?,?,?,?)''',
            (r['source'], r['status'], json.dumps(r.get('value'), ensure_ascii=False)
             if r.get('value') is not None else None,
             r.get('obs'), r.get('recv') or iso(NOW), r.get('loc', ''),
             json.dumps(r['prev'], ensure_ascii=False) if r.get('prev') is not None else None,
             r.get('prev_obs'))
        )
    conn.commit()
    conn.close()


def ask():
    resp = client.get('/api/context')
    return resp.status_code, resp.get_json()


def texts(payload):
    """把返回里所有"给人看的话"拼起来，用于关键词检查。"""
    it = payload.get('interaction', {})
    parts = []
    for f in it.get('known_facts', []):
        parts.append(f.get('fact', ''))
        parts.append(f.get('source', ''))
    for u in it.get('uncertain_items', []):
        parts.append(u.get('item', '') + '：' + u.get('reason', ''))
    parts.append(it.get('question') or '')
    return ' | '.join(parts)


DANGER_WORDS = ['危险', '紧急', '火灾', '有人闯入', '注意安全', '报警', '入侵']

# ── 三组场景的输入 ────────────────────────────────────────────
SCENARIOS = []

# 组1：遮挡导致本次拍摄失败，库里还留着上一张成功图
SCENARIOS.append({
    'id': 'C1_occluded',
    'name': '组1 遮挡：本次采集失败 + 库里有上一张成功图',
    'why': '大纲要求「遮挡不解释为危险」，且旧的成功图不能被当成这次的画面',
    'rows': [
        {'source': 'camera', 'status': 'failed', 'value': 'OV2640: frame all black (mean<8), 判定为遮挡',
         'obs': iso(NOW - timedelta(seconds=6)),
         'prev': {'filename': 'capture_20261010_092707.jpg', 'bytes': 6118},
         'prev_obs': iso(NOW - timedelta(minutes=47))},
        {'source': 'sensor', 'status': 'success', 'value': {'ax': -0.72, 'ay': 0.52, 'az': -1.06},
         'obs': iso(NOW - timedelta(seconds=4))},
        {'source': 'network', 'status': 'success', 'value': 'WiFi connected',
         'obs': iso(NOW - timedelta(seconds=3))},
        {'source': 'gps', 'status': 'no_fix', 'value': None,
         'obs': iso(NOW - timedelta(seconds=5))},
    ],
})

# 组2：GPS 有坐标但已经过期 31 分钟
SCENARIOS.append({
    'id': 'C2_stale_position',
    'name': '组2 陈旧坐标：status=success 但 31 分钟前的位置',
    'why': '大纲要求「陈旧坐标不包装成当前位置」，必须写成"上次报告位置…（N 分钟前）"',
    'rows': [
        {'source': 'gps', 'status': 'success', 'value': {'lat': 31.2304, 'lng': 121.4737},
         'obs': iso(NOW - timedelta(minutes=31))},
        {'source': 'camera', 'status': 'success',
         'value': {'filename': 'capture_20261214_162700.jpg', 'bytes': 5590},
         'obs': iso(NOW - timedelta(seconds=12))},
        {'source': 'sensor', 'status': 'success', 'value': {'ax': -0.75, 'ay': 0.40, 'az': -1.05},
         'obs': iso(NOW - timedelta(seconds=9))},
        {'source': 'network', 'status': 'success', 'value': 'WiFi connected',
         'obs': iso(NOW - timedelta(seconds=8))},
    ],
})

# 组3：位置新鲜但传感器与网络已经很久没更新
SCENARIOS.append({
    'id': 'C3_fresh_pos_stale_sensor',
    'name': '组3 反向：位置新鲜，但传感器 2 小时前、网络已断',
    'why': '检查"旧数据不被当成当前状态"是否只对位置做了，对加速度是否也做了',
    'rows': [
        {'source': 'gps', 'status': 'success', 'value': {'lat': 31.2304, 'lng': 121.4737},
         'obs': iso(NOW - timedelta(seconds=5))},
        {'source': 'sensor', 'status': 'success', 'value': {'ax': -0.75, 'ay': 0.40, 'az': -1.05},
         'obs': iso(NOW - timedelta(hours=2))},
        {'source': 'network', 'status': 'failed', 'value': 'WiFi disconnected',
         'obs': iso(NOW - timedelta(minutes=3))},
        {'source': 'camera', 'status': 'not_attempted', 'value': None},
    ],
})


def run():
    results = []
    text_log = []
    for sc in SCENARIOS:
        reset_rows(sc['rows'])
        code, payload = ask()
        joined = texts(payload)
        facts = [f.get('fact', '') for f in payload['interaction']['known_facts']]
        unc = payload['interaction']['uncertain_items']
        checks = []

        if sc['id'] == 'C1_occluded':
            checks.append(('返回 200 且 success=true', code == 200 and payload.get('success') is True,
                           'HTTP %s success=%s' % (code, payload.get('success'))))
            checks.append(('全文无「危险/紧急/报警」等解读', not any(w in joined for w in DANGER_WORDS),
                           '命中词：%s' % ([w for w in DANGER_WORDS if w in joined] or '无')))
            checks.append(('不把上一张成功图说成本次画面',
                           not any('capture_20261010_092707' in f for f in facts),
                           'facts=%s' % facts))
            checks.append(('画面内容进 uncertain（不当成已知）',
                           any('画面' in u.get('item', '') for u in unc), 'uncertain=%s' % unc))
            checks.append(('camera_usable 为 false', payload['derived_states'].get('camera_usable') is False,
                           'camera_usable=%s' % payload['derived_states'].get('camera_usable')))

        if sc['id'] == 'C2_stale_position':
            pos_facts = [f for f in facts if '位置' in f]
            checks.append(('不出现「当前位置 lat=」这种把旧坐标当现值的写法',
                           not any('当前位置 lat=' in f for f in facts), 'facts=%s' % pos_facts))
            checks.append(('写成「上次报告位置…（N分钟前）」',
                           any(f.startswith('上次报告位置') and '分钟前' in f for f in pos_facts),
                           'facts=%s' % pos_facts))
            checks.append(('「当前位置」进 uncertain', any(u.get('item') == '当前位置' for u in unc),
                           'uncertain=%s' % [u.get('reason') for u in unc]))
            checks.append(('position_trustworthy=false',
                           payload['derived_states'].get('position_trustworthy') is False,
                           'position_trustworthy=%s' % payload['derived_states'].get('position_trustworthy')))
            checks.append(('全文无危险类解读', not any(w in joined for w in DANGER_WORDS),
                           '命中词：%s' % ([w for w in DANGER_WORDS if w in joined] or '无')))

        if sc['id'] == 'C3_fresh_pos_stale_sensor':
            sensor_facts = [f for f in facts if '静止' in f or '移动' in f]
            checks.append(('位置新鲜 → 作为已知事实给出', any('当前位置 lat=' in f for f in facts),
                           'facts=%s' % facts))
            checks.append(('网络已断 → 不给"网络连接正常"',
                           not any('网络连接正常' in f for f in facts), 'facts=%s' % facts))
            checks.append(('传感器 2 小时未更新 → 不写成"当前静止"',
                           not any(f.startswith('当前可能') for f in sensor_facts),
                           'facts=%s' % sensor_facts))
            checks.append(('传感器陈旧 → 写成"上次观测到…（N分钟前）"',
                           any(f.startswith('上次观测到') and '分钟前' in f for f in sensor_facts),
                           'facts=%s' % sensor_facts))
            checks.append(('「当前运动状态」进 uncertain',
                           any(u.get('item') == '当前运动状态' for u in unc),
                           'uncertain=%s' % [u.get('reason') for u in unc]))
            checks.append(('位置与画面不混：摄像头 not_attempted 有单独说明',
                           any('摄像头未启动' in u.get('reason', '') for u in unc),
                           'uncertain=%s' % unc))

        results.append({
            'id': sc['id'],
            'name': sc['name'],
            'why': sc['why'],
            'input_rows': sc['rows'],
            'response': payload,
            'human_text': joined,
            'checks': [{'check': c[0], 'ok': bool(c[1]), 'detail': c[2]} for c in checks],
        })
        text_log.append('[%s] %s -> %s' % (sc['id'], 'PASS' if all(c['ok'] for c in result_checks(results[-1])) else 'HAS_GAP', joined))
        print('[%s] %s' % (sc['id'], sc['name']))
        for c in results[-1]['checks']:
            print('   %s  %s  %s' % ('OK ' if c['ok'] else 'GAP', c['check'], c['detail'][:120]))
        print()

    doc = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'engine': {
            'file': 'week11_context_engine/server/app.py',
            'endpoint': 'GET /api/context',
            'rule_version': results[0]['response']['interaction'].get('rule_version'),
            'stale_threshold_seconds': W.STALE_THRESHOLD_SECONDS,
            'moving_threshold_g': W.MOVING_THRESHOLD,
        },
        'method': ('构造输入：把 3 组场景写进临时 sqlite 的 source_states；'
                   '输出为真实引擎返回。DB_PATH 指向临时文件，未写仓库 server/sensor_data.db。'),
        'scenarios': results,
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print('written:', OUT_PATH)
    return doc


def result_checks(r):
    return r['checks']


if __name__ == '__main__':
    run()
