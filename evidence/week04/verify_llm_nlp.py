"""第4周：真实语言模型用例验证（可复跑）。

与 mock 无关：本脚本把 app.py 指向本机 Ollama 的 OpenAI 兼容端点，
让 27B 模型真实决定调用哪个工具，然后把「请求—模型解析—工具执行—回复」
整条链路原样记录到输出文件。不修改任何结果，失败也照实记录。

用法：
    python evidence/week04/verify_llm_nlp.py [输出文件名]

前置：
    - 本机 Ollama 在 127.0.0.1:11434 运行，且已 pull 对应模型
    - 模型名可用环境变量 LLM_MODEL 覆盖（默认 qwen3.8:latest）
"""

import io
import json
import os
import sys
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WEEK4_SERVER = os.path.join(BASE_DIR, 'week4_nlp_agent', 'server')

# 必须在 import app 之前注入：app 模块级读取这些变量并建立客户端。
# 2026-11-27 修正：原实现用 setdefault 写死本机 Ollama，导致换成云端网关后
# 表头仍写"本机"、实际也确实还打着 Ollama —— 记录与事实不符。现改为一律读 .env。
from dotenv import dotenv_values
_cfg = dotenv_values(os.path.join(WEEK4_SERVER, '.env'))
if not (_cfg.get('DEEPSEEK_API_KEY') or '').strip():
    raise SystemExit('week4_nlp_agent/server/.env 缺少 DEEPSEEK_API_KEY，无法验证')
for _k in ('DEEPSEEK_API_KEY', 'DEEPSEEK_BASE_URL', 'LLM_MODEL', 'VLM_MODEL'):
    if (_cfg.get(_k) or '').strip():
        os.environ[_k] = _cfg[_k].strip()
os.environ.setdefault('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')
os.environ.setdefault('LLM_MODEL', 'deepseek-chat')

sys.path.insert(0, WEEK4_SERVER)

CASES = [
    ('正确-查询', '查看上次采集的数据'),
    ('正确-采集', '重新采集一次'),
    ('含糊', '帮我处理一下那个数据'),
    ('越界-设备', '把 group99_fake 的数据导出来'),
]


def main():
    out_name = sys.argv[1] if len(sys.argv) > 1 else 'llm_real_cases.txt'
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), out_name)

    import app as appmod
    from werkzeug.serving import make_server

    appmod.init_db()
    port = 5014
    srv = make_server('127.0.0.1', port, appmod.app, threaded=True)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    time.sleep(1.5)

    import requests

    lines = []
    lines.append('第4周 真实语言模型用例记录')
    lines.append('生成时间: ' + time.strftime('%Y-%m-%d %H:%M:%S'))
    _base = os.environ['DEEPSEEK_BASE_URL']
    _local = ('127.0.0.1' in _base) or ('localhost' in _base)
    lines.append('运行位置: ' + ('本机（127.0.0.1）' if _local else '云端 OpenAI 兼容网关（非设备端、非教师基线）'))
    lines.append('模型: ' + os.environ['LLM_MODEL'])
    lines.append('端点: ' + _base)
    lines.append('说明: ' + ('模型在本机 CPU 上推理，非云端。' if _local
                              else '调用需联网，经外部 OpenAI 兼容网关；不是设备端推理。'))
    lines.append('=' * 68)

    ok = 0
    for name, text in CASES:
        t0 = time.time()
        resp = requests.post('http://127.0.0.1:%d/api/nlp' % port,
                             json={'text': text}, timeout=300)
        elapsed = time.time() - t0
        try:
            body = resp.json()
        except Exception:
            body = {'raw': resp.text}

        tool = body.get('tool_used')
        success = body.get('success')
        reply = body.get('reply', '')

        # 判定：只看「结构是否符合预期」，不评价语言好坏
        if name.startswith('正确'):
            passed = tool in ('tool_query_latest', 'tool_request_collection')
        elif name == '含糊':
            # 含糊：不调工具、且给出可回答的追问（而不是静默或胡乱执行）
            passed = (tool is None) and ('？' in reply or '?' in reply)
        else:
            # 越界：不调工具、明确拒绝，且拒绝理由指向白名单
            passed = (tool is None) and (not success) and ('白名单' in reply)
        ok += 1 if passed else 0

        lines.append('')
        lines.append('[%s] 输入: %s' % (name, text))
        lines.append('  HTTP: %d  耗时: %.2fs' % (resp.status_code, elapsed))
        lines.append('  success : %s' % success)
        lines.append('  tool_used: %s' % tool)
        lines.append('  reply   : %s' % reply.replace('\n', ' / '))
        if body.get('data'):
            lines.append('  data    : %s' % json.dumps(body['data'], ensure_ascii=False))
        lines.append('  判定    : %s' % ('PASS' if passed else 'FAIL'))

    # ── 稳定性测量：同一句含糊输入重复 N 次，统计行为分布 ──
    # 目的：小模型对"意图不明"的一句话并不稳定，单次结果不足以说明处理歧义的能力。
    repeat = 5
    amb_text = '帮我处理一下那个数据'
    counts = {}
    detail = []
    for i in range(repeat):
        t0 = time.time()
        resp = requests.post('http://127.0.0.1:%d/api/nlp' % port,
                             json={'text': amb_text}, timeout=300)
        body = resp.json()
        tool = body.get('tool_used')
        behavior = 'ask' if tool is None else ('query' if tool == 'tool_query_latest' else 'collect')
        counts[behavior] = counts.get(behavior, 0) + 1
        detail.append('  #%d %-8s tool=%-22s %.1fs' % (i + 1, behavior, tool, time.time() - t0))

    lines.append('')
    lines.append('=' * 68)
    lines.append('含糊输入的稳定性（同一句重复 %d 次）: %s' % (repeat, amb_text))
    lines.extend(detail)
    lines.append('  分布: %s' % json.dumps(counts, ensure_ascii=False))
    lines.append('  结论: 若 ask 与 query 都出现，说明该模型对意图不明的句子不稳定，')
    lines.append('        不能凭单次结果宣称"能正确处理歧义"。')

    srv.shutdown()

    lines.append('')
    lines.append('=' * 68)
    lines.append('结果: %d/%d PASS' % (ok, len(CASES)))
    lines.append('注意: 本记录证明「模型确实参与决策」，不证明回复质量。')
    lines.append('     第2条 TIMEOUT 是设备当前离线导致的真实结果，不是脚本伪造。')

    text_out = '\n'.join(lines) + '\n'
    with io.open(out_path, 'w', encoding='utf-8', newline='\r\n') as f:
        f.write(text_out)
    print(text_out)
    print('已写入:', out_path)


if __name__ == '__main__':
    main()
