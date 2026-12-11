# -*- coding: utf-8 -*-
"""生成一段「真实中文语音」的 16kHz 单声道 WAV，供 Chrome 假音频输入使用。

用途：验证公网页上的浏览器语音识别是否真的能出文本。
Chrome 的 `--use-file-for-fake-audio-capture` 只接受标准 WAV
（16k/32k/44.1k/48k，单声道或立体声）。Windows SAPI 默认吐 22050Hz，
所以必须重采样 —— 而**重采样不能省略**，否则 Chrome 会静默忽略这个文件，
测出来的就是「假音频没说话」，会被误读成「识别坏了」。

注意（踩过的坑）：中文绝不能经 stdin 交给 PowerShell，
PowerShell 会按本地代码页(GBK)解码 UTF-8 字节，合成出乱码语音，
识别结果全错，还会让人误判成功能坏了。必须写 UTF-8 临时文件 +
`Get-Content -Raw -Encoding UTF8`。
"""
import array
import os
import subprocess
import sys
import tempfile
import wave

TEXT = sys.argv[1] if len(sys.argv) > 1 else '现在几点了'
OUT = sys.argv[2] if len(sys.argv) > 2 else '_fake_zh.wav'

tmp = tempfile.mkdtemp()
txt_path = os.path.join(tmp, 't.txt')
wav_raw = os.path.join(tmp, 'raw.wav')
with open(txt_path, 'w', encoding='utf-8') as f:
    f.write(TEXT)

ps = r"""Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = -1
$s.SetOutputToWaveFile('{w}')
$t = Get-Content -Raw -Encoding UTF8 '{t}'
$s.Speak($t)
$s.Dispose()
""".format(w=wav_raw.replace('\\', '\\\\'), t=txt_path.replace('\\', '\\\\'))

proc = subprocess.run(
    ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps],
    capture_output=True, timeout=90, stdin=subprocess.DEVNULL)
print('SAPI rc=%s' % proc.returncode)
if proc.stderr:
    print('stderr=%s' % (proc.stderr or b'').decode('gbk', 'replace')[:300])
if not os.path.isfile(wav_raw):
    print('合成失败：没有生成 wav')
    raise SystemExit(1)
print('raw bytes=%d' % os.path.getsize(wav_raw))

with wave.open(wav_raw, 'rb') as w:
    src_rate = w.getframerate()
    ch = w.getnchannels()
    sw = w.getsampwidth()
    frames = w.readframes(w.getnframes())
print('源: rate=%d ch=%d sampwidth=%d' % (src_rate, ch, sw))

samples = array.array('h')
samples.frombytes(frames)
if ch == 2:
    mono = array.array('h', [(samples[i] + samples[i + 1]) // 2
                             for i in range(0, len(samples) - 1, 2)])
else:
    mono = samples

dst_rate = 16000
ratio = float(src_rate) / dst_rate
n_out = int(len(mono) / ratio)
out = array.array('h')
for i in range(n_out):
    pos = i * ratio
    i0 = int(pos)
    frac = pos - i0
    a = mono[i0]
    b = mono[i0 + 1] if i0 + 1 < len(mono) else a
    out.append(int(a + (b - a) * frac))

out_path = os.path.abspath(OUT)
with wave.open(out_path, 'wb') as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(dst_rate)
    w.writeframes(out.tobytes())

print('输出: %s  %d bytes  时长 %.2fs  文本=%r'
      % (out_path, os.path.getsize(out_path), len(out) / float(dst_rate), TEXT))
