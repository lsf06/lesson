# -*- coding: utf-8 -*-
"""验证重采样 + ASR 能接受 8k 输入（模拟蓝牙耳机 HFP 通道）。

做三件事：
  1. 直接测 _resample_pcm16 的长度/幅度正确性（8k -> 16k 应恰好 2 倍长）
  2. 造一段 8k WAV（用正弦+静音，不指望识别出字，只验链路不被 400 拒）
  3. 造一段 16k WAV 作对照
两者都要求 HTTP 200 / ok 字段存在，且 8k 那条响应里 resampled_from=8000。
"""
import array
import io
import json
import math
import os
import sys
import urllib.request
import wave

SERVER = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      '..', '..', 'week5_voice_agent', 'server'))
sys.path.insert(0, SERVER)

import app as A  # noqa: E402

print('=== 1. 纯函数测试：_resample_pcm16 ===')
for src_rate in (8000, 44100, 48000):
    n_src = int(src_rate * 0.5)                      # 0.5 秒
    src = array.array('h', [int(10000 * math.sin(2 * math.pi * 440 * i / src_rate))
                            for i in range(n_src)])
    out = A._resample_pcm16(src.tobytes(), src_rate, 16000)
    got = array.array('h')
    got.frombytes(out)
    expect = int(n_src * 16000 / src_rate)
    ok_len = abs(len(got) - expect) <= 2
    peak = max(abs(x) for x in got) if got else 0
    print('  %5dHz -> 16000Hz : %d 样本 (期望 %d) 长度%s  峰值=%d'
          % (src_rate, len(got), expect, 'OK' if ok_len else '错误', peak))

print('\n=== 2. 8k 与 16k WAV 的时长应一致（0.6s） ===')
for rate in (8000, 16000):
    n = int(rate * 0.6)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(array.array('h', [int(4000 * math.sin(2 * math.pi * 300 * i / rate))
                                        for i in range(n)]).tobytes())
    raw = buf.getvalue()
    wf = wave.open(io.BytesIO(raw), 'rb')
    print('  %5dHz: %d 帧, 时长 %.2fs' % (rate, wf.getnframes(),
                                          wf.getnframes() / wf.getframerate()))
    wf.close()

print('\n=== 3. 后端不再对 8k 返回 400（用真实 /api/asr 调用） ===')
base = os.environ.get('ASR_BASE', 'http://127.0.0.1:5005')
for rate in (8000, 16000):
    n = int(rate * 0.6)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(array.array('h', [int(4000 * math.sin(2 * math.pi * 300 * i / rate))
                                        for i in range(n)]).tobytes())
    req = urllib.request.Request(base + '/api/asr', data=buf.getvalue(), method='POST',
                                 headers={'Content-Type': 'audio/wav'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            code = r.status
            body = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        code = e.code
        body = json.loads(e.read().decode())
    print('  %5dHz -> HTTP %s  ok=%s  error=%s  resampled_from=%s'
          % (rate, code, body.get('ok'), body.get('error'),
             body.get('resampled_from')))