"""请求体验证：确认 /api/infer 的云端分支真的把图片放进了请求。

方式：起一个本地假 OpenAI 兼容端点，抓取收到的 JSON 请求体并原样存盘，
再返回一个固定响应。只验证「请求格式」，不验证模型效果，不作为模型证据。
"""

import json
import os
import tempfile
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

CAPTURED = os.path.join(tempfile.gettempdir(), 'cloud_infer_captured_body.json')

FAKE_RESPONSE = {
    "id": "stub-1",
    "object": "chat.completion",
    "created": 0,
    "model": "stub-vl",
    "choices": [{
        "index": 0,
        "message": {
            "role": "assistant",
            "content": json.dumps({"label": "环境正常", "score": 0.91}, ensure_ascii=False),
        },
        "finish_reason": "stop",
    }],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        raw = self.rfile.read(length)
        with open(CAPTURED, 'w', encoding='utf-8') as f:
            f.write(raw.decode('utf-8'))
        body = json.dumps(FAKE_RESPONSE).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main():
    server = HTTPServer(('127.0.0.1', 8765), Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    os.environ['DEEPSEEK_BASE_URL'] = 'http://127.0.0.1:8765/v1'
    os.environ['DEEPSEEK_API_KEY'] = 'sk-stub-for-payload-check'
    os.environ['LLM_MODEL'] = 'stub-text-model'
    os.environ['VLM_MODEL'] = 'stub-vl-model'

    server_dir = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, server_dir)
    import app as appmod

    appmod.OFFLINE_MODE = False
    client = appmod.app.test_client()
    resp = client.post('/api/infer', json={})
    payload = resp.get_json()

    server.shutdown()

    with open(CAPTURED, 'r', encoding='utf-8') as f:
        sent = json.load(f)

    user_msg = sent['messages'][1]['content']
    parts = user_msg if isinstance(user_msg, list) else [{'type': 'text', 'text': user_msg}]
    has_image = any(p.get('type') == 'image_url' for p in parts)
    url = ''
    for p in parts:
        if p.get('type') == 'image_url':
            url = p['image_url']['url']
    text_parts = [p.get('text') for p in parts if p.get('type') == 'text']

    print('--- 抓到的请求体 ---')
    print('model            :', sent.get('model'))
    print('messages 条数    :', len(sent['messages']))
    print('user content 类型:', type(user_msg).__name__)
    print('是否含 image_url :', has_image)
    print('图片 URI 前缀    :', url[:40] + ('...' if len(url) > 40 else ''))
    print('base64 长度      :', len(url.split('base64,')[-1]) if 'base64,' in url else 0)
    print('同请求里的文字   :', text_parts)
    print('--- 接口返回 ---')
    print(json.dumps(payload, ensure_ascii=False))

    ok = has_image and url.startswith('data:image/jpeg;base64,') and payload.get('source') == 'cloud'
    print('\n判定:', 'PASS — 图片确实进入请求体' if ok else 'FAIL — 图片未进入请求体')


if __name__ == '__main__':
    main()
