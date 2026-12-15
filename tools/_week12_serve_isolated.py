"""把第12周 Flask 起在**隔离副本**上，供真人会话使用。

为什么要隔离
------------
第12周 `app.py` 里 DB_PATH 是写死的：
    DB_PATH = os.path.join(os.path.dirname(__file__), 'sensor_data.db')
真人会话会真的改偏好（写 user_preferences 表、推高 config_version）。
如果直接跑，就会污染仓库里的原始数据 —— 证据库应该是"只读的事实"，
不能因为做一次验证就被改乱（2026-12-15 冒烟测试时已踩过：库里多出一条
_RESET_ v74 记录）。

做法
----
1. 把原始 sensor_data.db 复制到临时目录；
2. import app 之后，把 app.DB_PATH 指向副本；
3. 再跑服务。

产品代码 app.py 一行不改。

用法：python tools/_week12_serve_isolated.py [port] [tmp_db_dir]
"""
import os
import shutil
import sqlite3
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRV = os.path.join(REPO, 'week12_feedback_preferences', 'server')
SRC_DB = os.path.join(SRV, 'sensor_data.db')
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5015
TMP_DIR = sys.argv[2] if len(sys.argv) > 2 else os.path.join(REPO, '_local_scratch', 'week12_human_db')

os.makedirs(TMP_DIR, exist_ok=True)
TMP_DB = os.path.join(TMP_DIR, 'sensor_data.db')

if os.path.isfile(SRC_DB):
    shutil.copy2(SRC_DB, TMP_DB)
    n = sqlite3.connect(TMP_DB).execute('SELECT COUNT(*) FROM user_preferences').fetchone()[0]
    print('复制库: %s -> %s (user_preferences %d 条)' % (SRC_DB, TMP_DB, n), flush=True)
else:
    print('警告: 原始库不存在，将从空库开始: %s' % TMP_DB, flush=True)

os.chdir(SRV)
sys.path.insert(0, SRV)

import app as w12  # noqa: E402

# 关键：把库指到副本。init 之前覆盖，确保建表/读写都落在副本上。
w12.DB_PATH = TMP_DB
print('DB_PATH 已重定向 -> %s' % w12.DB_PATH, flush=True)

for name in ('init_db', 'init_user_preferences_db'):
    fn = getattr(w12, name, None)
    if callable(fn):
        fn()

w12.app.run(host='127.0.0.1', port=PORT, debug=False, threaded=True, use_reloader=False)