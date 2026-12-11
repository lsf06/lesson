# -*- coding: utf-8 -*-
"""在本机用 ctypes 版 Vosk 识别真实中文音频，验证封装正确。

这一步必须在「上传到公网」之前做完：如果 API 用法错了，
传了 90MB 上去才发现，就要重来一轮。本机先用 pip 装好的
libvosk.dll 把逻辑验通，公网只是换一个 .so。

注意：封装本体只有一份，在 server_vps/src/vosk_ctypes.py。
不在 tools/ 下再放一份副本 —— 两份「必须保持同步」的文件迟早会漂移，
而这个项目已经因为「两份模板要手动 cp」吃过亏。
"""
import array
import os
import sys
import wave

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, os.path.join(REPO, 'week13_14_15_edge_inference', 'server_vps', 'src'))
from vosk_ctypes import Model, recognize_pcm16, load  # noqa: E402

# pip 装的 vosk 自带 libvosk.dll，本机测试用它
DLL_DIR = r'C:/Users/user/AppData/Local/Python310/Lib/site-packages/vosk'
MODEL_DIR = r'D:\lesson\models\vosk-model-small-cn-0.22'
WAV = sys.argv[1] if len(sys.argv) > 1 else '_fake_zh.wav'
EXPECT = sys.argv[2] if len(sys.argv) > 2 else '现在几点了'

os.environ['LIBVOSK_PATH'] = os.path.join(DLL_DIR, 'libvosk.dll')

lib, err = load()
print('libvosk 加载: %s' % ('OK' if lib else 'FAIL ' + str(err)))
if not lib:
    raise SystemExit(1)

print('模型目录存在: %s' % os.path.isdir(MODEL_DIR))
m = Model(MODEL_DIR)
print('模型加载 OK')

with wave.open(WAV, 'rb') as w:
    ch, sw, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
    frames = w.readframes(w.getnframes())
print('wav: ch=%d sampwidth=%d rate=%d bytes=%d' % (ch, sw, sr, len(frames)))

if ch != 1 or sw != 2:
    raise SystemExit('期望单声道 16bit')

if sr != 16000:
    # 线性插值重采样（与 server 端同一算法）
    arr = array.array('h')
    arr.frombytes(frames)
    ratio = float(sr) / 16000
    n_out = int(len(arr) / ratio)
    out = array.array('h')
    for i in range(n_out):
        pos = i * ratio
        i0 = int(pos)
        f = pos - i0
        a = arr[i0]
        b = arr[i0 + 1] if i0 + 1 < len(arr) else a
        out.append(int(a + (b - a) * f))
    frames = out.tobytes()
    print('重采样 %d -> 16000' % sr)
    sr = 16000

text, detail = recognize_pcm16(m, frames, sr)
print('\n识别结果: %r' % text)
print('期望:     %r' % EXPECT)
print('原始结果 JSON 片段: %s' % str(detail)[:200])

if not text:
    print('\nFAIL: 没有识别出文本')
    raise SystemExit(1)
hit = sum(1 for c in EXPECT if c in text)
print('\n字符命中: %d/%d' % (hit, len(EXPECT)))
print('PASS' if hit == len(EXPECT) else 'PARTIAL/FAIL')
raise SystemExit(0 if hit == len(EXPECT) else 1)
