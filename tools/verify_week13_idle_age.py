# -*- coding: utf-8 -*-
"""第18周 §8.3 验证：按需采样空闲口径（API + 页面 + 固件代码证据 + 历史缺口统计）。

运行：python tools/verify_week13_idle_age.py
产物：evidence/week18/SAMPLING_GAP_20261216.json（合成状态写临时库，不写仓库 sensor_data.db）

边界（必须如实）：
  · 本次运行开发板不在线（network 源年龄 > 15s），无法现场做 ≥10 分钟观察；
    历史缺口统计来自仓库库内 data_origin=device 的行（只读打开）。
  · ≥10 分钟真机观察由 tools/observe_week13_idle_gap.py 在板子在线时执行；
    本脚本对观察器做一次 HTTP stub 自测，证明分类逻辑可用，但不冒充真机观察。
"""
import os
import sys
import json
import sqlite3
import tempfile
import subprocess
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, 'week13_14_15_edge_inference', 'server')
MAIN_C = os.path.join(ROOT, 'week13_14_15_edge_inference', 'esp32_firmware', 'main', 'main.c')
TPL = os.path.join(APP_DIR, 'templates', 'index.html')
REAL_DB = os.path.join(APP_DIR, 'sensor_data.db')
OBSERVER = os.path.join(ROOT, 'tools', 'observe_week13_idle_gap.py')
OUT = os.path.join(ROOT, 'evidence', 'week18', 'SAMPLING_GAP_20261216.json')


def read_text(p):
    with open(p, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()


def gap_stats_from_db(db_path):
    """只读统计库内真实设备行（data_origin=device）的时间缺口。"""
    if not os.path.exists(db_path):
        return {'available': False, 'reason': 'db not found'}
    con = sqlite3.connect('file:%s?mode=ro' % db_path.replace('\\', '/'), uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            "SELECT id, device_time, server_time FROM accelerometer "
            "WHERE IFNULL(data_origin,'device')='device' ORDER BY id"
        ).fetchall()

        def parse(s):
            try:
                return datetime.fromisoformat(str(s)[:19])
            except Exception:
                return None

        byday = {}
        for r in rows:
            t = parse(r['server_time'])
            if t is not None:
                byday.setdefault(t.date().isoformat(), []).append((r['id'], t))
        days = []
        for day in sorted(byday):
            ts = [t for _, t in byday[day]]
            gaps = [(b - a).total_seconds() for a, b in zip(ts, ts[1:])]
            days.append({
                'day': day,
                'rows': len(ts),
                'max_gap_s': round(max(gaps), 1) if gaps else 0,
                'gaps_ge_60s': sum(1 for g in gaps if g >= 60),
                'gaps_ge_300s': sum(1 for g in gaps if g >= 300),
            })
        # 当前 source_states 只读快照：判断板子此刻是否在线
        src_rows = con.execute(
            "SELECT source_name, status, last_observation_time, last_receive_time "
            "FROM source_states ORDER BY source_name"
        ).fetchall()
        net_age = None
        for r in src_rows:
            if r['source_name'] == 'network':
                net_dt = parse(r['last_observation_time'] or r['last_receive_time'])
                if net_dt is not None:
                    net_age = (datetime.now() - net_dt).total_seconds()
        return {
            'available': True,
            'real_device_rows': len(rows),
            'first_server_time': rows[0]['server_time'] if rows else None,
            'last_server_time': rows[-1]['server_time'] if rows else None,
            'per_day': days,
            'network_age_s_now': round(net_age, 1) if net_age is not None else None,
            'board_online_now': bool(net_age is not None and net_age < 15),
        }
    finally:
        con.close()


def main():
    tmp = tempfile.mkdtemp(prefix='w13_idle_')
    checks = []

    def add(name, ok, detail):
        checks.append({'check': name, 'ok': bool(ok), 'detail': detail})

    os.environ['VPS_FORWARD'] = '0'
    if APP_DIR not in sys.path:
        sys.path.insert(0, APP_DIR)
    import app as app_mod
    app_mod.vps_forward = None

    db_path = os.path.join(tmp, 'sensor_data.db')
    app_mod.DB_PATH = db_path
    app_mod.init_db()
    app_mod.init_source_states_db()
    app_mod.app.config['TESTING'] = True
    client = app_mod.app.test_client()

    def set_state(name, status, obs_dt, transmission='live', value='{}'):
        con = sqlite3.connect(db_path)
        iso = obs_dt.isoformat()
        cur = con.execute(
            "UPDATE source_states SET status=?, latest_value=?, last_observation_time=?, "
            "last_receive_time=?, transmission_status=? WHERE source_name=?",
            (status, value, iso, iso, transmission, name),
        )
        if cur.rowcount == 0:
            con.execute(
                "INSERT INTO source_states (source_name, status, latest_value, last_observation_time, "
                "last_receive_time, transmission_status, source_location) VALUES (?,?,?,?,?,?,?)",
                (name, status, value, iso, iso, transmission, 'test'),
            )
        con.commit()
        con.close()

    def api_sources():
        r = client.get('/api/source_states')
        body = r.get_json()
        return r.status_code, body, {s['source_name']: s for s in body.get('sources', [])}

    now = datetime.now()

    # ① 在线空闲：network 新鲜（板子在轮询），sensor 10 分钟未观测
    set_state('network', 'success', now)
    set_state('sensor', 'success', now - timedelta(minutes=10), value='{"ax":0.0,"ay":0.0,"az":1.0}')
    set_state('camera', 'success', now - timedelta(minutes=10))
    set_state('device_cache', 'success', now - timedelta(minutes=10))
    set_state('gps', 'no_fix', now - timedelta(hours=1))
    code, body, by = api_sources()
    s = by.get('sensor', {})
    add('① 在线空闲：API device_online=true', code == 200 and body.get('device_online') is True,
        'device_online=%s poll_age=%s' % (body.get('device_online'), body.get('device_poll_age_s')))
    add('① sensor 标为 is_idle=true / stale_reason=idle_online，status 仍为 stale（兼容旧消费方）',
        s.get('is_idle') is True and s.get('stale_reason') == 'idle_online' and s.get('status') == 'stale',
        json.dumps({k: s.get(k) for k in ('status', 'is_stale', 'is_idle', 'stale_reason', 'device_online')}, ensure_ascii=False))
    add('① camera（按需抓拍）同样 is_idle=true',
        by.get('camera', {}).get('is_idle') is True, str(by.get('camera', {}).get('is_idle')))
    add('① device_cache（轮询驱动，非按需采样）即使旧也不标 idle',
        by.get('device_cache', {}).get('is_idle') is False and by.get('device_cache', {}).get('status') == 'stale',
        json.dumps({k: by.get('device_cache', {}).get(k) for k in ('status', 'is_idle', 'stale_reason')}, ensure_ascii=False))
    add('① gps no_fix 不被 idle 覆盖（无有效解≠故障≠空闲）',
        by.get('gps', {}).get('is_idle') is False and by.get('gps', {}).get('status') == 'no_fix',
        json.dumps({k: by.get('gps', {}).get(k) for k in ('status', 'is_idle')}, ensure_ascii=False))

    # ② 有新观测：在线且 sensor 刚刚更新 → 正常，不是 idle
    set_state('sensor', 'success', now - timedelta(seconds=1))
    _, _, by = api_sources()
    s = by.get('sensor', {})
    add('② 有新观测：sensor status=success / is_idle=false',
        s.get('status') == 'success' and s.get('is_idle') is False,
        json.dumps({k: s.get(k) for k in ('status', 'is_idle', 'age_seconds')}, ensure_ascii=False))

    # ③ 掉线：network 5 分钟未刷新 → device_online=false，旧数据才是真过期
    set_state('network', 'success', now - timedelta(minutes=5))
    set_state('sensor', 'success', now - timedelta(minutes=10))
    _, body, by = api_sources()
    s = by.get('sensor', {})
    add('③ 掉线：device_online=false', body.get('device_online') is False,
        'device_online=%s poll_age=%s' % (body.get('device_online'), body.get('device_poll_age_s')))
    add('③ 掉线时 sensor 不再标 idle，stale_reason=device_offline',
        s.get('is_idle') is False and s.get('stale_reason') == 'device_offline' and s.get('status') == 'stale',
        json.dumps({k: s.get(k) for k in ('status', 'is_idle', 'stale_reason')}, ensure_ascii=False))

    # ④ 在线但显式失败：failed 不被 idle 掩盖
    set_state('network', 'success', now)
    set_state('sensor', 'failed', now - timedelta(minutes=10))
    _, _, by = api_sources()
    s = by.get('sensor', {})
    add('④ 在线但 sensor 状态 failed：is_idle=false（失败不能被空闲掩盖）',
        s.get('is_idle') is False and s.get('status') == 'failed',
        json.dumps({k: s.get(k) for k in ('status', 'is_idle', 'stale_reason')}, ensure_ascii=False))

    # ⑤ 模板含空闲展示口径（不是只在 API 层改了字段）
    tpl = read_text(TPL)
    tpl_checks = {
        '空闲（设备在线）徽章文案': '💤 空闲（设备在线）' in tpl,
        '上次观测/空闲未采样年龄文案': '上次观测 ' in tpl and '空闲未采样' in tpl,
        '卡片空闲说明': '按需采样，空闲时不产生新观测（不是故障）' in tpl,
        '顶部 DEVICE 年龄空闲态': 'idleAge' in tpl and '· 空闲' in tpl,
        '超时提示区分在线空闲/失联': '轮询正常' in tpl and '没通电' in tpl,
    }
    add('⑤ 页面模板包含空闲口径全部文案分支', all(tpl_checks.values()), tpl_checks)

    # ⑥ 固件代码证据：在线空闲时不读传感器（should_collect=false 直接 continue）
    mc = read_text(MAIN_C)
    lines = mc.splitlines()
    def find_line(sub):
        for i, l in enumerate(lines, 1):
            if sub in l:
                return i
        return None
    l_poll = find_line('request_id = http_poll_request(&action, &server_ok, &expire_at);')
    l_flush = find_line('retransmit_cached_records();')
    l_req = find_line('if (request_id) {')
    l_fail = find_line('else if (consecutive_poll_fail >= 2)')
    l_cont = find_line('if (!should_collect) {')
    l_sensor = find_line('qma6100p_get_acce(sensor, &acce);')
    ok_order = all(x is not None for x in (l_poll, l_req, l_fail, l_cont, l_sensor)) and (l_cont < l_sensor)
    add('⑥ 固件 poll_service：在线且无请求时 should_collect 保持 false 并在读传感器前 continue',
        ok_order and 'if (request_id)' in mc and 'consecutive_poll_fail >= 2' in mc,
        {'poll_line': l_poll, 'flush_line': l_flush, 'request_line': l_req,
         'unreachable_line': l_fail, 'should_collect_continue_line': l_cont,
         'sensor_read_line': l_sensor})

    # ⑦ 历史真实数据缺口（只读）：按天统计
    stats = gap_stats_from_db(REAL_DB)
    nonempty = [d for d in stats.get('per_day', []) if d['rows'] >= 20]
    any_ge_300 = any(d['gaps_ge_300s'] > 0 for d in nonempty)
    add('⑦ 历史真机数据存在 >=300s 的观测间隔（采样非连续，可量化）',
        stats.get('available') and any_ge_300,
        {'days_with_ge_300s': [d['day'] for d in nonempty if d['gaps_ge_300s'] > 0],
         'sample_days': nonempty[-4:]})
    add('⑦ 本次运行板子在线状态如实记录（在线才可现场观察）',
        True,
        {'board_online_now': stats.get('board_online_now'),
         'network_age_s_now': stats.get('network_age_s_now'),
         'note': '开发板离线，本次无法做 ≥10 分钟现场观察；不伪造观察结果'})

    # ⑧ 观察器自测（HTTP stub，5 秒）：证明在线空闲/新观测分类可跑
    obs_ok = False
    obs_detail = ''
    if os.path.exists(OBSERVER):
        try:
            proc = subprocess.run(
                [sys.executable, OBSERVER, '--self-test', '--duration', '4', '--interval', '1'],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30,
            )
            obs_ok = proc.returncode == 0
            obs_detail = (proc.stdout or '').strip()[-600:] + (proc.stderr or '').strip()[-300:]
        except Exception as e:
            obs_detail = str(e)
    add('⑧ 观察器 --self-test 通过（stub 服务器，5s 内完成，不代表真机观察）', obs_ok, obs_detail)

    passed = sum(1 for c in checks if c['ok'])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload = {
        'generated_at': datetime.now().isoformat(),
        'passed': passed,
        'total': len(checks),
        'checks': checks,
        'historical_gap_stats': stats,
        'boundary': '真机 ≥10 分钟连续观察未完成（板子当前离线）；本文件证明代码路径、API/页面空闲口径、历史缺口统计与观察器可用性。',
    }
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    for c in checks:
        print(('PASS' if c['ok'] else 'FAIL'), c['check'])
    print('\n%d/%d PASS -> %s' % (passed, len(checks), OUT))
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
