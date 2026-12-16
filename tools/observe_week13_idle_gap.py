# -*- coding: utf-8 -*-
"""第18周 §8.3：≥10 分钟真机「在线空闲」采样间隔观察器。

需要在开发板通电并正常轮询时运行：
    python tools/observe_week13_idle_gap.py --base http://127.0.0.1:5000 --duration 600
默认只读 GET /api/source_states 与 /api/history，不向数据库写任何数据。

判定（与 app.py 的 DEVICE_POLL_ALIVE_S 一致）：
    device_online = network 源年龄 < 15s（板子每秒 poll /api/pending_request）
    在线空闲     = device_online 且持续没有新的真机观测（/api/history 最新 device 行不变）
输出：evidence/week18/SAMPLING_GAP_OBSERVE_<timestamp>.json
"""
import os
import sys
import json
import time
import argparse
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_json(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def fetch_once(base):
    states = get_json(base.rstrip('/') + '/api/source_states')
    hist = get_json(base.rstrip('/') + '/api/history?count=20')
    sources = {s.get('source_name'): s for s in states.get('sources', [])}
    net = sources.get('network') or {}
    sensor = sources.get('sensor') or {}
    recs = hist.get('records') or []
    dev = [r for r in recs if (r.get('data_origin') or 'device') == 'device']
    latest_dev_time = None
    if dev:
        latest_dev_time = max((r.get('server_time') or '') for r in dev) or None
    return {
        'at': datetime.now().isoformat(timespec='seconds'),
        'device_online': bool(states.get('device_online')),
        'network_age_s': net.get('age_seconds'),
        'sensor_age_s': sensor.get('age_seconds'),
        'sensor_is_idle': bool(sensor.get('is_idle')),
        'latest_device_server_time': latest_dev_time,
    }


def run_observe(base, duration, interval, out_path):
    started = time.time()
    samples = []
    idle_start = None
    idle_intervals = []
    last_obs = '__init__'
    new_detected = False
    while time.time() - started < duration:
        try:
            s = fetch_once(base)
        except Exception as e:
            s = {'at': datetime.now().isoformat(timespec='seconds'), 'error': str(e),
                 'device_online': False}
        samples.append(s)
        if s.get('device_online'):
            if s.get('latest_device_server_time') != last_obs:
                if idle_start is not None:
                    idle_intervals.append({'start': idle_start['at'], 'end': s['at'],
                                           'seconds': round(time.time() - idle_start['t'], 1)})
                    idle_start = None
                if last_obs != '__init__':
                    new_detected = True
                last_obs = s.get('latest_device_server_time')
            elif idle_start is None:
                idle_start = {'at': s['at'], 't': time.time()}
        else:
            if idle_start is not None:
                idle_intervals.append({'start': idle_start['at'], 'end': s['at'],
                                       'seconds': round(time.time() - idle_start['t'], 1)})
                idle_start = None
        time.sleep(interval)
    if idle_start is not None:
        idle_intervals.append({'start': idle_start['at'], 'end': samples[-1]['at'] if samples else None,
                               'seconds': round(time.time() - idle_start['t'], 1)})
    online_samples = sum(1 for s in samples if s.get('device_online'))
    max_idle = max([iv['seconds'] for iv in idle_intervals], default=0)
    payload = {
        'generated_at': datetime.now().isoformat(),
        'base': base,
        'duration_s': duration,
        'interval_s': interval,
        'samples': samples,
        'online_samples': online_samples,
        'new_observation_detected': new_detected,
        'idle_intervals': idle_intervals,
        'max_continuously_online_no_new_obs_s': max_idle,
        'verified_10min_online_idle': bool(duration >= 600 and max_idle >= 600),
        'note': '只有在开发板在线时运行才有意义；verified_10min_online_idle=true 才代表完成 ≥10 分钟真机观察。',
    }
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return payload


def self_test(duration, interval):
    """本地 HTTP stub：前 2 个采样点在线空闲，之后出现新观测。不碰任何真实服务。"""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    t0 = time.time()
    state = {'latest': '2026-12-16 12:00:00'}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if time.time() - t0 > 2.0:
                state['latest'] = '2026-12-16 12:00:05'
            if self.path.startswith('/api/source_states'):
                body = {'success': True, 'device_online': True, 'sources': [
                    {'source_name': 'network', 'age_seconds': 0.4, 'status': 'success'},
                    {'source_name': 'sensor', 'age_seconds': 600.0, 'status': 'stale', 'is_idle': True},
                ]}
            else:
                body = {'records': [
                    {'server_time': state['latest'], 'data_origin': 'device'},
                    {'server_time': '2026-12-16 13:00:00', 'data_origin': 'simulated'},
                ]}
            raw = json.dumps(body).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        out = os.path.join(ROOT, '_local_scratch', 'observe_self_test.json')
        payload = run_observe('http://127.0.0.1:%d' % port, duration, interval, out)
        ok = payload['online_samples'] >= 2 and payload['new_observation_detected']
        print(json.dumps({'self_test': True, 'ok': ok,
                          'online_samples': payload['online_samples'],
                          'new_observation_detected': payload['new_observation_detected'],
                          'idle_intervals': payload['idle_intervals']}, ensure_ascii=False))
        return 0 if ok else 1
    finally:
        srv.shutdown()
        srv.server_close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:5000')
    ap.add_argument('--duration', type=int, default=600)
    ap.add_argument('--interval', type=int, default=5)
    ap.add_argument('--out', default='')
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        return self_test(a.duration, max(1, a.interval))
    out = a.out or os.path.join(ROOT, 'evidence', 'week18',
                                'SAMPLING_GAP_OBSERVE_%s.json' % datetime.now().strftime('%Y%m%d_%H%M%S'))
    payload = run_observe(a.base, a.duration, a.interval, out)
    print(json.dumps({k: payload[k] for k in (
        'online_samples', 'new_observation_detected', 'max_continuously_online_no_new_obs_s',
        'verified_10min_online_idle')}, ensure_ascii=False))
    print('saved ->', out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
