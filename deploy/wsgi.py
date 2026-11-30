#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WSGI 入口：把 week13_14_15_edge_inference/server/app.py 暴露为可被 gunicorn 加载的应用。

为什么需要这个文件（不能直接 gunicorn week13_14_15.../app.py:app）：
  1) 模块名带路径不可导入：gunicorn 的参数是 "模块:变量"，模块名不能含斜杠与点路径片段，
     而 app.py 又不在包内（没有 __init__.py），只能通过 sys.path 注入后再 import。
  2) app.py 用 os.path.dirname(__file__) 定位三样东西：sensor_data.db、.env、static/templates。
     Flask(__name__) 也用模块 __file__ 推导 root_path。所以必须先把这个目录塞进 sys.path
     并 chdir 过去，行为才和直接 python app.py 一致；否则模板渲染会 500、DB 会跑到别处。
  3) app.py 的建表/迁移函数只在 __main__ 分支里调用。gunicorn 不会执行 __main__，
     所以这里显式补上，否则新机器首次请求就会 no such table。
  4) .env 用显式绝对路径加载，不依赖 WorkingDirectory —— systemd 的 cwd 和 gunicorn 的
     chdir 是两回事，一旦有人改 unit 文件，相对路径就会静默失效（密钥读不到，静默降级到
     本地规则引擎，很难查）。显式路径能让"读了哪个 .env"一眼确认。

目录布局支持两种（按顺序探测，先命中 app.py 的为准）：
  仓库布局:   <repo>/deploy/wsgi.py  +  <repo>/week13_14_15_edge_inference/server/app.py
  服务器布局: /opt/egolink/deploy/wsgi.py + /opt/egolink/server/app.py

本地自检（不启动服务、不监听端口）：
    python deploy/wsgi.py --check
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)

# 优先级从高到低；每一项都应为「包含 app.py 的目录」。
_CANDIDATE_DIRS = [
    os.environ.get("EGOLINK_SERVER_DIR"),                       # 应急覆盖
    os.path.join(_PARENT, "server"),                            # /opt/egolink/server
    os.path.join(_PARENT, "week13_14_15_edge_inference", "server"),
    os.path.join(_HERE, "..", "week13_14_15_edge_inference", "server"),
    os.path.join(_HERE, "server"),                              # deploy/ 旁边直接放 server/
]

# gunicorn 导入本模块时用的名字是 "wsgi"；直接 python wsgi.py 时是 "__main__"。
_IS_WSGI_IMPORT = __name__ != "__main__"


def resolve_server_dir():
    """返回包含 app.py 的绝对目录；找不到时给出可操作的报错。"""
    tried = []
    for raw in _CANDIDATE_DIRS:
        if not raw:
            continue
        path = os.path.abspath(raw)
        tried.append(path)
        if os.path.isfile(os.path.join(path, "app.py")):
            return path
    raise RuntimeError(
        "找不到 server/app.py。已尝试：\n  - " + "\n  - ".join(tried) +
        "\n请设置环境变量 EGOLINK_SERVER_DIR 指向包含 app.py 的目录。"
    )


def import_app_module():
    """按 app.py 的预期准备好 cwd / sys.path / .env，然后导入并返回模块对象。"""
    server_dir = resolve_server_dir()

    # ① chdir 到 server/：与 "python app.py" 的运行时视图一致（相对路径、日志、DB 都落这里）
    os.chdir(server_dir)

    # ② 让 import app 找得到 app.py（插到最前面，避免被别的同名模块抢走）
    if server_dir not in sys.path:
        sys.path.insert(0, server_dir)

    # ③ 显式加载 .env（绝对路径）。app.py 自己也会 load_dotenv()，但那是相对 cwd 搜索；
    #    这里先按绝对路径加载一遍，之后 app.py 的调用是幂等的（override=False）。
    try:
        from dotenv import load_dotenv
        env_path = os.path.join(server_dir, ".env")
        if os.path.isfile(env_path):
            load_dotenv(env_path, override=False)
            os.environ.setdefault("EGOLINK_ENV_FILE", env_path)
    except ImportError:  # python-dotenv 没装时 app.py 自己也会退化，这里不阻断
        pass

    # ④ 用普通 import：Flask(__name__) 依赖 sys.modules 中的模块对象推导 root_path，
    #    用 importlib 自定义模块名会让模板目录解析跑到 cwd，得不偿失。
    import app as app_module  # noqa: E402  （延迟导入是有意为之）
    return app_module


def init_databases(app_module):
    """补齐 app.py 只在 __main__ 分支执行的建表/迁移，保证首请求不 500。"""
    for fn_name in (
        "init_db",
        "init_vision_db",
        "init_source_states_db",
        "init_user_preferences_db",
    ):
        fn = getattr(app_module, fn_name, None)
        if callable(fn):
            fn()


_app_module = import_app_module()

# gunicorn / waitress 导入本模块时执行建表；python wsgi.py --check 时跳过，保持只读自检。
if _IS_WSGI_IMPORT:
    init_databases(_app_module)

# WSGI 3 个标准暴露名，配合 gunicorn 的 "wsgi:application" / "wsgi:app"
application = _app_module.app
app = application


def _describe():
    """打印自检信息。注意：任何密钥都只报"是否已配置"，绝不打印内容。"""
    import importlib
    server_dir = os.path.dirname(os.path.abspath(_app_module.__file__))
    flask_app = _app_module.app
    try:
        importlib.import_module("gunicorn")
        gunicorn_state = "installed"
    except Exception:
        gunicorn_state = "NOT installed"
    masked = []
    for key in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "LLM_MODEL", "VLM_MODEL",
                "VLM_TIMEOUT", "ENABLE_CLOUD_INFER"):
        val = os.environ.get(key)
        if key == "DEEPSEEK_API_KEY":
            masked.append("  %-18s : %s" % (key, "<set, hidden>" if val else "<empty>"))
        else:
            masked.append("  %-18s : %s" % (key, val if val else "<unset>"))
    rules = sorted(
        (str(r.rule), ",".join(sorted(r.methods - {"HEAD", "OPTIONS"})))
        for r in flask_app.url_map.iter_rules()
    )
    print("[wsgi] server dir     : %s" % server_dir)
    print("[wsgi] app.py         : %s" % os.path.abspath(_app_module.__file__))
    print("[wsgi] cwd            : %s" % os.getcwd())
    print("[wsgi] Flask name     : %s" % flask_app.name)
    print("[wsgi] template_folder: %s" % flask_app.template_folder)
    print("[wsgi] static_folder  : %s" % flask_app.static_folder)
    print("[wsgi] SQLite DB_PATH : %s" % getattr(_app_module, "DB_PATH", "<unknown>"))
    print("[wsgi] gunicorn       : %s" % gunicorn_state)
    print("[wsgi] env (masked)   :")
    print("\n".join(masked))
    print("[wsgi] routes (%d):" % len(rules))
    for r, m in rules:
        print("        %-6s %s" % (m, r))
    return 0


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="egolink WSGI 入口自检 / 本地兜底启动（生产请用 gunicorn）")
    parser.add_argument("--check", action="store_true",
                        help="只打印解析结果与路由表，不建表、不监听端口")
    parser.add_argument("--serve", type=int, metavar="PORT",
                        help="用 waitress 在本机起一个开发用服务（仅 Windows/无 gunicorn 时兜底）")
    args = parser.parse_args()

    if args.serve:
        from waitress import serve
        _host = os.environ.get("EGOLINK_DEV_HOST", "127.0.0.1")
        print("[wsgi] waitress dev server on http://%s:%d" % (_host, args.serve))
        init_databases(_app_module)
        serve(application, host=_host, port=args.serve, threads=8, channel_timeout=120)
    else:
        sys.exit(_describe())
