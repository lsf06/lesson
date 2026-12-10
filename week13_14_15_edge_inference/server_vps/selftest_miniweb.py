# -*- coding: utf-8 -*-
"""miniweb 的单元自测：不依赖 flask，验证兼容层能顶住 app.py 用到的那些 API。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import miniweb  # noqa: E402

fail = []
ok = []


def chk(name, cond, detail=''):
    (ok if cond else fail).append(name)
    print(('  OK  ' if cond else '  FAIL') + '  ' + name + ('' if cond else '  << ' + str(detail)[:200]))


# ── 1. 路由编译：三种 converter ──
rx, names, convs = miniweb._compile_rule('/api/request_status/<request_id>')
m = rx.match('/api/request_status/abc123')
chk('普通变量能匹配', bool(m) and m.group(1) == 'abc123', m and m.groups())

rx2, n2, c2 = miniweb._compile_rule('/api/x/<int:rid>')
m2 = rx2.match('/api/x/42')
chk('int converter 能转成 int', bool(m2) and c2[0]('42') == 42)

rx3, n3, c3 = miniweb._compile_rule('/static/<path:filename>')
m3 = rx3.match('/static/a/b/c.png')
chk('path converter 支持多级目录', bool(m3) and m3.group(1) == 'a/b/c.png', m3 and m3.groups())

chk('尾部斜杠可选', bool(rx.match('/api/request_status/abc123/')))

# ── 2. jsonify：中文不转义、类型正确 ──
r = miniweb.jsonify({'msg': '画面不可用', 'n': 1})
body = r.body.decode('utf-8')
chk('jsonify 中文不被转义成 \\uXXXX', '画面不可用' in body, body)
chk('jsonify Content-Type 是 application/json', 'application/json' in r.headers.get('Content-Type', ''))

# ── 3. 返回值归一化 ──
n1 = miniweb._normalize({'a': 1})
chk('dict 自动转 JSON', 'application/json' in n1.headers.get('Content-Type', ''))
n2_ = miniweb._normalize(('text', 404))
chk('(body, code) 元组能带状态码', n2_.status == 404, n2_.status)
n3_ = miniweb._normalize(('x', 200, {'X-A': 'b'}))
chk('三元组能带自定义头', n3_.headers.get('X-A') == 'b', n3_.headers)

# ── 4. 静态文件防穿越 ──
static_dir = os.path.join(HERE, 'src', 'static')
if os.path.isdir(static_dir):
    try:
        miniweb.send_from_directory(static_dir, '../../server.py')
        chk('目录穿越被拦', False, '竟然读到了外部文件')
    except Exception:
        chk('目录穿越被拦', True)
    ech = os.path.join(static_dir, 'echarts.min.js')
    if os.path.isfile(ech):
        resp = miniweb.send_from_directory(static_dir, 'echarts.min.js')
        chk('echarts.min.js 能正常返回', resp.status == 200 and len(resp.body) > 100000,
            len(resp.body))
    else:
        print('  --  echarts.min.js 不在 src/static，跳过')

# ── 5. render_template：url_for 必须换成相对路径（平台硬约束）──
tpl = os.path.join(HERE, 'src', 'templates', 'index.html')
if os.path.isfile(tpl):
    # 模拟 app.py 调用：把 caller 的 __file__ 指到 src/app.py 同级
    fake_mod = type(sys)('fake_app')
    fake_mod.__file__ = os.path.join(HERE, 'src', 'app.py')
    sys.modules['fake_app'] = fake_mod
    import types
    code = compile('from miniweb import render_template\nr = render_template("index.html")',
                   '<test>', 'exec')
    g = {'__file__': fake_mod.__file__, '__name__': 'fake_app'}
    exec(code, g)
    html = g['r'].body.decode('utf-8')
    chk('render_template 能读出模板', len(html) > 1000, len(html))
    chk('url_for(static) 已换成相对路径 static/...',
        'url_for' not in html and 'static/echarts.min.js' in html,
        [line for line in html.split('\n') if 'echarts' in line][:2])
else:
    print('  --  模板不在，跳过')

# ── 6. request 对象：get_json / args / get_data ──
rq = miniweb._Request()
rq._raw_body = b'{"a": 1}'
chk('get_json 能解析', rq.get_json() == {'a': 1}, rq.get_json())
rq2 = miniweb._Request()
rq2._raw_body = b'not json'
chk('get_json(silent=True) 坏 JSON 返回 None 而不抛', rq2.get_json(silent=True) is None)

# ── 7. request.args 必须是 MultiDict（支持 get(key, default, type=)）──
# 2026-12-10 踩过：给普通 dict 时 app.py:544 `request.args.get('count', 100, type=int)`
# 直接抛 TypeError，/api/history 500。
a = miniweb.MultiDict({'count': '42', 'name': 'abc'})
chk('args.get 支持 type=int', a.get('count', 100, type=int) == 42, a.get('count', 100, type=int))
chk('args.get 缺省值生效', a.get('missing', 7, type=int) == 7, a.get('missing', 7, type=int))
chk('args.get 转换失败回落缺省值', a.get('name', 5, type=int) == 5,
    a.get('name', 5, type=int))
chk('args.get 不带 type 返回原字符串', a.get('name') == 'abc')
chk('args 普通下标仍可用', a['count'] == '42')
chk('args.getlist 支持多值', miniweb.MultiDict({'k': ['1', '2']}).getlist('k') == ['1', '2'])

print()
print('通过 %d 项，失败 %d 项' % (len(ok), len(fail)))
sys.exit(1 if fail else 0)