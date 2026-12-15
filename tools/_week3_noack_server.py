"""5000 端口上的"只收不 ack"替身服务（第3周链路断开的精确模拟）。

为什么不用"5000 空置"：
  实测那样会让板子反复连接失败并触发 task watchdog
  （串口 `E task_wdt: Task watchdog got triggered` + `Poll: HTTP open failed`），
  板子的 button_task 排不上 CPU，按了也没反应 —— 这就测不出"本地是否仍确认"了。
  这是链路"硬断"，不是"远端未确认"。

本替身模拟的是更贴近真实故障的情形：
  板子能连上（TCP 握手成功、请求被接收），但服务端不回 ack / 不落库。
  即"本地已发出，远端没给证据"。

实现：一个极简 HTTP 服务，对任何请求都返回 503 且无 JSON 体。
  板子的 http_post_trigger 拿不到 200 → 不会认为远端收到；
  固件据此停留在 LOCAL_TRIGGERED，LCD 保持红色（本地确认仍在）。
  同时 TCP 层是通的，不会触发 watchdog。

用法：python tools/_week3_noack_server.py [port]
"""
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
HITS = []


class NoAck(BaseHTTPRequestHandler):
    def _reply(self):
        n = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(n) if n else b''
        HITS.append({'path': self.path, 'len': len(body), 'body': body[:400].decode('utf-8', 'replace')})
        # 关键是"不回 200 + 不回 ack"：板子拿不到成功证据
        self.send_response(503)
        self.send_header('Content-Type', 'text/plain')
        self.end_headers()
        self.wfile.write(b'no ack')

    do_GET = _reply
    do_POST = _reply

    def log_message(self, fmt, *args):
        sys.stderr.write('[noack] %s\n' % (fmt % args))
        sys.stderr.flush()


if __name__ == '__main__':
    srv = HTTPServer(('0.0.0.0', PORT), NoAck)
    print('no-ack stub listening on 0.0.0.0:%d' % PORT, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass