"""把第8周 Flask 起在 5000 且绑定 0.0.0.0，让板子（192.168.31.137）能连上。

为什么必须 5000 + 0.0.0.0
-------------------------
板子固件（week13_14_15_edge_inference/esp32_firmware/main/main.c）里地址是编译期写死的：
    SERVER_POLL_URL    "http://192.168.31.214:5000/api/pending_request?device_id=..."
    CAPTURE_SERVER_URL "http://192.168.31.214:5000/api/capture_image"
所以：
  - 端口必须 5000（换端口板子就找不到）；
  - 必须绑 0.0.0.0（绑 127.0.0.1 板子连不上，2026-12-15 排查过 3 小时）。

为什么单独写个脚本
------------------
servers.mjs 的 startFlask 有意只用 127.0.0.1 且避开 5000（端口纪律）。
但"让真板子拍照"这件事绕不开 5000，所以这里显式开一个专用入口，
并把风险写清楚：**只在需要真机联调时用，用完立刻停**。

产品代码 app.py 一行不改。

用法：python tools/_week8_serve_for_board.py
"""
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRV = os.path.join(REPO, 'week8_vision_feedback', 'server')
PORT = 5000

os.chdir(SRV)
sys.path.insert(0, SRV)

import app as w8  # noqa: E402

for name in ('init_db', 'init_vision_db'):
    fn = getattr(w8, name, None)
    if callable(fn):
        fn()

print('第8周服务启动: 0.0.0.0:%d (板子固件指向 192.168.31.214:5000)' % PORT, flush=True)
print('DB: %s' % getattr(w8, 'DB_PATH', '?'), flush=True)
w8.app.run(host='0.0.0.0', port=PORT, debug=False, threaded=True, use_reloader=False)