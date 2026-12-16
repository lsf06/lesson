# -*- coding: utf-8 -*-
"""C2 验证：VLM 调用硬超时（不重试），慢响应在 VLM_TIMEOUT 附近返回，不再放大到 ~198s。

运行：python tools/verify_week9_vlm_deadline.py
产物：evidence/week9/VLM_DEADLINE_20261216.json
说明：使用本机 HTTP stub 模拟慢/快 OpenAI 兼容端点，属于合成延迟测试，不代表真实模型时延。
"""
import os, sys, json, time, threading, tempfile, shutil, subprocess
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, 'week9_proactive_inquiry', 'server')
OUT = os.path.join(ROOT, 'evidence', 'week9', 'VLM_DEADLINE_20261216.json')
WEEKS = [
    'week9_proactive_inquiry/server/app.py',
    'week10_multi_source_state/server/app.py',
    'week11_context_engine/server/app.py',
    'week12_feedback_preferences/server/app.py',
    'week13_14_15_edge_inference/server/app.py',
]


def probe(mode):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    payload = {'id': 'chatcmpl-stub', 'object': 'chat.completion', 'created': int(time.time()),
               'model': 'stub-vlm',
               'choices': [{'index': 0, 'message': {'role': 'assistant',
                                                    'content': '{"label":"环境正常","score":0.86,"reason":"stub"}'},
                            'finish_reason': 'stop'}],
               'usage': {'prompt_tokens': 10, 'completion_tokens': 4, 'total_tokens': 14}}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            self.rfile.read(n)
            if mode == 'slow':
                time.sleep(5.0)
            body = json.dumps(payload).encode('utf-8')
            try:
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception:
                pass

    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    os.environ['DEEPSEEK_API_KEY'] = 'stub-key'
    os.environ['DEEPSEEK_BASE_URL'] = 'http://127.0.0.1:%d/v1' % port
    os.environ['VLM_MODEL'] = 'stub-vlm'
    os.environ['VLM_TIMEOUT'] = '2'
    os.environ['NO_PROXY'] = ''
    os.environ['no_proxy'] = ''
    tmp = tempfile.mkdtemp(prefix='w9_c2_')
    try:
        from PIL import Image
        img_path = os.path.join(tmp, 'frame.jpg')
        Image.new('RGB', (32, 32), (120, 120, 120)).save(img_path, 'JPEG')
        if APP_DIR not in sys.path:
            sys.path.insert(0, APP_DIR)
        import app as app_mod
        info = {
            'mode': mode,
            'vlm_timeout_s': app_mod.VLM_TIMEOUT,
            'openai_available': bool(app_mod._OPENAI_AVAILABLE),
            'client_max_retries': getattr(app_mod._openai_client, 'max_retries', None),
        }
        t0 = time.time()
        if mode == 'slow':
            try:
                app_mod._real_infer(img_path)
                info.update({'error': None, 'elapsed_s': round(time.time() - t0, 3), 'timed_out': False})
            except TimeoutError as e:
                info.update({'error': str(e), 'elapsed_s': round(time.time() - t0, 3), 'timed_out': True})
            except Exception as e:
                info.update({'error': type(e).__name__ + ': ' + str(e)[:120],
                             'elapsed_s': round(time.time() - t0, 3), 'timed_out': False})
        else:
            try:
                r = app_mod._real_infer(img_path)
                info.update({'label': r.get('label'), 'score': r.get('score'),
                             'elapsed_s': round(time.time() - t0, 3), 'success': True})
            except Exception as e:
                info.update({'error': type(e).__name__ + ': ' + str(e)[:120],
                             'elapsed_s': round(time.time() - t0, 3), 'success': False})
        print('PROBE_JSON=' + json.dumps(info, ensure_ascii=False))
        sys.stdout.flush()
        os._exit(0)  # 不等待 slow stub 的挂起 worker 线程
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    if '--probe' in sys.argv:
        probe(sys.argv[sys.argv.index('--probe') + 1])
        return

    checks = []
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    results = {}
    for mode in ('slow', 'fast'):
        p = subprocess.run([sys.executable, os.path.abspath(__file__), '--probe', mode],
                           capture_output=True, text=True, encoding='utf-8', errors='replace', env=env, cwd=ROOT, timeout=20)
        line = next((l for l in p.stdout.splitlines() if l.startswith('PROBE_JSON=')), None)
        results[mode] = json.loads(line[len('PROBE_JSON='):]) if line else {
            'raw_stdout': p.stdout[-400:], 'raw_stderr': p.stderr[-400:]}

    slow = results['slow']
    checks.append({
        'check': 'OpenAI 客户端 max_retries=0（不再默认重试 2 次）',
        'ok': slow.get('client_max_retries') == 0,
        'detail': slow.get('client_max_retries'),
    })
    checks.append({
        'check': 'VLM_TIMEOUT=2 时慢端点（5s 才回）在 ~2s 触发 TimeoutError，而非等完整响应',
        'ok': slow.get('timed_out') is True and slow.get('elapsed_s') is not None
        and 1.5 <= slow['elapsed_s'] <= 3.2,
        'detail': slow,
    })
    fast = results['fast']
    checks.append({
        'check': '正常快响应（stub 立即返回）仍能解析 label/score',
        'ok': fast.get('success') is True and fast.get('label') == '环境正常'
        and abs(float(fast.get('score', 0)) - 0.86) < 1e-6,
        'detail': fast,
    })

    import io
    src_ok = True
    src_detail = {}
    for rel in WEEKS:
        txt = io.open(os.path.join(ROOT, rel), encoding='utf-8').read()
        ok = ('max_retries=0' in txt) and ('_fut.result(timeout=VLM_TIMEOUT)' in txt)
        src_ok = src_ok and ok
        src_detail[rel] = ok
    checks.append({
        'check': '第9-15周同一 VLM 调用路径均已设 max_retries=0 + 墙钟硬截止',
        'ok': src_ok,
        'detail': src_detail,
    })

    doc = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'subject': 'C2 VLM 硬超时（VLM_TIMEOUT=2s，stub 慢端点 5s）',
        'method': '本机 Python HTTP stub 模拟 OpenAI 兼容端点；合成 JPEG；未调用真实模型、未触碰 5000 端口服务',
        'probes': results,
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


if __name__ == '__main__':
    sys.exit(main())
