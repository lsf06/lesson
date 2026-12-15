"""把第3周 Flask 起在指定端口（默认 5001），用于"板子→5000 链路断开"的对照实验。

为什么不直接改 app.py 的 port：那会改动产品代码，取证就不干净了。
这里只 import 模块、手动调 init_db()、再 run 到另一个端口，app.py 一行不动。

用法：python tools/_week3_serve_5001.py [port]
"""
import os
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5001
SRV = r'D:\lesson\xiaolin\lesson-main (1)\lesson-main\week3_key_feedback\server'

os.chdir(SRV)
sys.path.insert(0, SRV)

import app as w3  # noqa: E402

w3.init_db()
print('serving week3 on port %d (db=%s)' % (PORT, w3.DB_PATH), flush=True)
w3.app.run(host='0.0.0.0', port=PORT, debug=False, use_reloader=False)