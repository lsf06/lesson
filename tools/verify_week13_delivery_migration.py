# -*- coding: utf-8 -*-
"""C11 验证：week13-15 主服务真正 import/调用 week17_migration 模块的 5 个子项。

运行：python tools/verify_week13_delivery_migration.py
产物：evidence/week17/DELIVERY_MIGRATION_20261216.json（合成样本，不写仓库 sensor_data.db）
"""
import os, sys, json, sqlite3, tempfile, shutil, logging, subprocess, importlib.util
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, 'week13_14_15_edge_inference', 'server')
MOD_DIR = os.path.join(ROOT, 'week17_migration', 'module')
OUT = os.path.join(ROOT, 'evidence', 'week17', 'DELIVERY_MIGRATION_20261216.json')

if '--probe' in sys.argv:
    # 子进程：验证环境变量 RECOVERED_DELAY_S 在 import 时生效
    if APP_DIR not in sys.path:
        sys.path.insert(0, APP_DIR)
    import app as app_mod
    print(json.dumps({
        'env': os.environ.get('RECOVERED_DELAY_S'),
        'threshold': app_mod.RECOVERED_DELAY_S,
        'delta45': app_mod.classify_delivery(1700000000, 1700000045,
                                             recovered_delay_s=app_mod.RECOVERED_DELAY_S),
        'delta61': app_mod.classify_delivery(1700000000, 1700000061,
                                             recovered_delay_s=app_mod.RECOVERED_DELAY_S),
        'module_file': app_mod.classify_delivery.__module__,
    }))
    sys.exit(0)


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append({'level': record.levelname, 'msg': record.getMessage()})


def main():
    tmp = tempfile.mkdtemp(prefix='w13_c11_')
    checks = []
    try:
        # 测试注入数据绝不转发公网：强制关闭 VPS 转发（环境里 VPS_* 可能已配置）
        os.environ['VPS_FORWARD'] = '0'
        if APP_DIR not in sys.path:
            sys.path.insert(0, APP_DIR)
        if MOD_DIR not in sys.path:
            sys.path.insert(0, MOD_DIR)
        import app as app_mod
        app_mod.vps_forward = None
        from delivery_status import classify_delivery, dual_state

        db_path = os.path.join(tmp, 'sensor_data.db')
        app_mod.DB_PATH = db_path
        app_mod.init_db()
        for fn in ('init_vision_db', 'init_source_states_db', 'init_user_preferences_db'):
            if hasattr(app_mod, fn):
                getattr(app_mod, fn)()
        app_mod.app.config['TESTING'] = True
        client = app_mod.app.test_client()

        cap = Capture()
        app_mod.log.addHandler(cap)
        app_mod.log.setLevel(logging.INFO)

        def add_check(name, ok, detail):
            checks.append({'check': name, 'ok': bool(ok), 'detail': detail})

        # ① 主服务 import 的是 week17 模块里的同一个函数
        src = os.path.abspath(sys.modules[classify_delivery.__module__].__file__)
        add_check('① app.py 使用 week17 模块 classify_delivery（同一函数对象/文件）',
                  app_mod.classify_delivery is classify_delivery and src.startswith(MOD_DIR),
                  {'module_file': src, 'same_object': app_mod.classify_delivery is classify_delivery})

        base = 1700000000
        r1 = client.post('/api/upload', json={
            'device_id': 'c11_test', 'ax': 0.1, 'ay': 0.2, 'az': 1.0,
            'device_time': '2026-12-16 12:00:00',
            'original_ts': base, 'retransmit_ts': base + 20})
        r2 = client.post('/api/upload', json={
            'device_id': 'c11_test', 'ax': 0.1, 'ay': 0.2, 'az': 1.0,
            'device_time': '2026-12-16 12:00:10',
            'original_ts': base + 100, 'retransmit_ts': base + 140})
        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT original_ts, retransmit_ts, delivery_status FROM accelerometer "
            "WHERE device_id='c11_test' ORDER BY retransmit_ts").fetchall()
        conn.close()
        add_check('上传 20s 延迟判 live、40s 延迟判 recovered（默认阈值 30s）',
                  r1.status_code == 200 and r2.status_code == 200
                  and [x[2] for x in rows] == ['live', 'recovered'],
                  {'statuses': [x[2] for x in rows],
                   'rows': rows})

        # ③ 环境变量阈值：子进程 import 时 45s 延迟在 RECOVERED_DELAY_S=60 下变 live
        env = dict(os.environ)
        env['RECOVERED_DELAY_S'] = '60'
        env['PYTHONIOENCODING'] = 'utf-8'
        probe = subprocess.run([sys.executable, os.path.abspath(__file__), '--probe'],
                               capture_output=True, text=True, env=env, cwd=ROOT)
        probe_out = None
        try:
            probe_out = json.loads(probe.stdout.strip().splitlines()[-1])
        except Exception:
            probe_out = {'stdout': probe.stdout[-400:], 'stderr': probe.stderr[-400:]}
        add_check('③ RECOVERED_DELAY_S=60 环境变量生效：45s→live，61s→recovered',
                  isinstance(probe_out, dict) and probe_out.get('threshold') == 60.0
                  and probe_out.get('delta45') == 'live' and probe_out.get('delta61') == 'recovered',
                  probe_out)

        # ⑤ 时钟倒退 60s：retransmit_ts < original_ts → unknown + ALERT 日志
        cap.records.clear()
        r3 = client.post('/api/upload', json={
            'device_id': 'c11_test', 'ax': 0.1, 'ay': 0.2, 'az': 1.0,
            'device_time': '2026-12-16 12:01:00',
            'original_ts': base + 200, 'retransmit_ts': base + 140})
        conn = sqlite3.connect(db_path)
        neg_status = conn.execute(
            "SELECT delivery_status FROM accelerometer WHERE original_ts=? AND retransmit_ts=?",
            (base + 200, base + 140)).fetchone()
        conn.close()
        alerts = [x for x in cap.records if 'ALERT delivery_status=unknown' in x['msg']]
        add_check('⑤ 时钟倒退（补传时间早于原始时间 60s）判 unknown，不判 live',
                  r3.status_code == 200 and neg_status and neg_status[0] == 'unknown',
                  {'stored': neg_status[0] if neg_status else None,
                   'module_result': classify_delivery(base + 200, base + 140)})
        add_check('④ unknown 写 ALERT 告警日志（不再静默）',
                  len(alerts) >= 1 and alerts[-1]['level'] == 'WARNING',
                  alerts[-1] if alerts else None)

        # ④ 无线 offline_status：unknown 计数 + banner 警告
        st = client.get('/api/offline_status').get_json()
        add_check('④ /api/offline_status 返回 unknown_delivery_count=1 且 banner 含时间戳异常警告',
                  st.get('unknown_delivery_count') == 1
                  and 'delivery_status=unknown' in (st.get('banner_text') or '')
                  and '时间戳异常' in (st.get('banner_text') or ''),
                  {'unknown_delivery_count': st.get('unknown_delivery_count'),
                   'banner_text': st.get('banner_text')})

        # ② dual_state() 调用点：写 device_cache 行，接口返回与模块函数输出一致
        def set_cache(count, capacity, drops):
            conn = sqlite3.connect(db_path)
            conn.execute("DELETE FROM source_states WHERE source_name='device_cache'")
            conn.execute(
                "INSERT INTO source_states (source_name, status, latest_value, last_receive_time) "
                "VALUES ('device_cache','success',?,?)",
                (json.dumps({'count': count, 'capacity': capacity, 'drops': drops}),
                 datetime.now().isoformat()))
            conn.commit()
            conn.close()

        set_cache(3, 90, 0)
        st_pending = client.get('/api/offline_status').get_json()
        conn = sqlite3.connect(db_path)
        total = conn.execute('SELECT COUNT(*) FROM accelerometer').fetchone()[0]
        conn.close()
        expect_pending = dual_state(3, 90, drops=0, server_received=total)
        add_check('② 缓存 3/90 时 /api/offline_status.dual_state 与模块输出一致',
                  st_pending.get('dual_state') == expect_pending
                  and st_pending['dual_state']['state'] == 'pending',
                  {'api': st_pending.get('dual_state'), 'expected': expect_pending})

        set_cache(0, 90, 2)
        st_synced = client.get('/api/offline_status').get_json()
        expect_synced = dual_state(0, 90, drops=2, server_received=total)
        add_check('② 缓存 0/90 时 dual_state 为 synced，且文本来自模块词句',
                  st_synced.get('dual_state') == expect_synced
                  and st_synced['dual_state']['state'] == 'synced'
                  and '均已送达' in st_synced['dual_state']['text'],
                  {'api': st_synced.get('dual_state'), 'expected': expect_synced})

        doc = {
            'generated_at': datetime.now().isoformat(timespec='seconds'),
            'subject': 'C11 week17 迁移模块在 week13-15 主服务的 5 个子项',
            'method': '临时 sqlite + Flask test_client；未写入仓库 sensor_data.db，未触碰 5000 端口服务',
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
