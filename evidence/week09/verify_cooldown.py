"""第9周 主动询问冷却：可复跑的实机（真实 HTTP）验证脚本。

为什么要有这个脚本：
    冷却机制原先只存在于前端 localStorage，换浏览器/清缓存即可绕过。
    2026-11-27 改为服务端落库强制后，必须能被人**重跑**验证，而不是只在
    文档里写"已实现"。本脚本自己拉起一个真实的 Flask 进程、用真实 HTTP
    打接口，把每次响应原文和时间戳写进结果文件。

覆盖 5 个判据：
    T1 初始未冷却
    T2 ignore 后进入冷却（返回 cooldown_until）
    T3 冷却期内再次查询仍在冷却
    T4 冷却到期自动解除（用 PROACTIVE_COOLDOWN_S=2 压缩时间）
    T5 retake 不触发冷却
    （另在文档中记录 T6 进程重启后冷却仍生效，见 README）

用法：
    cd week9_proactive_inquiry/server
    python ../../evidence/week09/verify_cooldown.py

依赖：flask、python-dotenv（同 requirements.txt）。
注意：脚本会清空本周库的 proactive_state 表（仅冷却计时，无业务数据）。
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.abspath(os.path.join(HERE, "..", "..", "week9_proactive_inquiry", "server"))
OUT = os.path.join(HERE, "proactive_cooldown_VERIFY.txt")

lines = []


def say(text=""):
    lines.append(str(text))
    print(text)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def http(method, url, payload=None, timeout=5):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def wait_up(base, seconds=25):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            code, _ = http("GET", base + "/api/proactive_state", timeout=2)
            if code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def main():
    os.chdir(SERVER_DIR)
    sys.path.insert(0, SERVER_DIR)
    # 取一条真实存在的 result_id，避免用不存在的 id 空跑
    import sqlite3
    con = sqlite3.connect(os.path.join(SERVER_DIR, "sensor_data.db"))
    con.execute("DELETE FROM proactive_state")
    con.commit()
    row = con.execute("select id from vision_results order by id desc limit 1").fetchone()
    con.close()
    rid = row[0] if row else 1

    port = free_port()
    base = "http://127.0.0.1:%d" % port
    env = dict(os.environ)
    env["PROACTIVE_COOLDOWN_S"] = "2"   # 压缩冷却时间，便于观察到期解除

    say("=" * 78)
    say("第9周 主动询问冷却 · 真实 HTTP 验证")
    say("运行时间: %s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    say("服务目录: %s" % SERVER_DIR)
    say("端口: %d    PROACTIVE_COOLDOWN_S=%s    result_id=%s" % (port, env["PROACTIVE_COOLDOWN_S"], rid))
    say("=" * 78)

    proc = subprocess.Popen(
        [sys.executable, "-c",
         "import app; app.init_db(); app.init_vision_db(); "
         "app.app.run(host='127.0.0.1', port=%d, debug=False, threaded=True, use_reloader=False)" % port],
        cwd=SERVER_DIR, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    try:
        if not wait_up(base):
            say("!! 服务未能启动，输出如下：")
            say(proc.stdout.read() if proc.stdout else "(no output)")
            return

        code, body = http("GET", base + "/api/proactive_state")
        say("\n[T1] 初始状态            GET  /api/proactive_state  -> %d" % code)
        say("     %s" % body)
        t1 = json.loads(body)

        code, body = http("POST", base + "/api/record_user_action",
                          {"result_id": rid, "action": "ignore"})
        say("\n[T2] 点击忽略            POST /api/record_user_action -> %d" % code)
        say("     %s" % body)
        t2 = json.loads(body)

        code, body = http("GET", base + "/api/proactive_state")
        say("\n[T3] 冷却期内再查        GET  /api/proactive_state  -> %d" % code)
        say("     %s" % body)
        t3 = json.loads(body)

        time.sleep(3)
        code, body = http("GET", base + "/api/proactive_state")
        say("\n[T4] 等 3 秒后查询       GET  /api/proactive_state  -> %d" % code)
        say("     %s" % body)
        t4 = json.loads(body)

        code, body = http("POST", base + "/api/record_user_action",
                          {"result_id": rid, "action": "retake"})
        say("\n[T5] 点击重拍(不应冷却) POST /api/record_user_action -> %d" % code)
        say("     %s" % body)
        t5 = json.loads(body)

        code, body = http("GET", base + "/api/proactive_state")
        say("\n[T5b] 重拍后状态         GET  /api/proactive_state  -> %d" % code)
        say("     %s" % body)
        t5b = json.loads(body)

        say("\n" + "-" * 78)
        checks = [
            ("T1 初始未冷却", t1.get("cooling") is False),
            ("T2 ignore 写入冷却截止时间", bool(t2.get("cooldown_until"))),
            ("T3 冷却期内 cooling=true", t3.get("cooling") is True and t3.get("remaining_s", 0) > 0),
            ("T4 到期自动解除", t4.get("cooling") is False),
            ("T5 retake 不返回冷却时间", t5.get("cooldown_until") is None),
            ("T5b retake 后仍不在冷却", t5b.get("cooling") is False),
        ]
        for name, ok in checks:
            say("%s  %s" % ("PASS" if ok else "FAIL", name))
        passed = sum(1 for _, ok in checks if ok)
        say("\n结果: %d/%d PASS" % (passed, len(checks)))
        say("-" * 78)
        say("\n复现方式：cd week9_proactive_inquiry/server && python ../../evidence/week09/verify_cooldown.py")
        say("说明：本脚本自起真实 Flask 进程 + 真实 HTTP，非 test_client 桩。")
        say("      冷却到期用 PROACTIVE_COOLDOWN_S=2 压缩，逻辑与默认 60s 完全相同。")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n已写入 %s" % OUT)


if __name__ == "__main__":
    main()
