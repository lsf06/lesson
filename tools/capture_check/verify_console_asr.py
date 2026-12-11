"""
verify_console_asr.py -- 主控制台本机语音链路的真实验证。

为什么要这么测，不能只测"接口返回 200"：
    上一轮的教训是「提示改漂亮了，但功能根本没通」。
    所以这里必须走完整闭环：
      Windows SAPI 合成一段中文语音 (16k/8k/44.1k 三种采样率)
        -> POST /api/asr
        -> 看识别文本是否真的对得上
    语音是**真合成的音频**，不是假数据；识别是**真 Vosk**，不是写死文本。

跑法：python tools/capture_check/verify_console_asr.py
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import wave

BASE = os.environ.get('CONSOLE_BASE', 'http://127.0.0.1:5000')

_here = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_here, '..', '..'))

SENTENCES = [
    ('现在几点了', '短句'),
    ('帮我拍一张照片', '指令'),
    ('采样率测试第三句', '中等'),
]

PS_TTS = """Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = -1
$s.SetOutputToWaveFile('{wav}')
$t = Get-Content -Raw -Encoding UTF8 '{txt}'
$s.Speak($t)
$s.Dispose()
"""

failures = []
checks = 0


def ok(cond, msg, detail=''):
    global checks
    checks += 1
    if cond:
        print('  PASS  ' + msg)
    else:
        print('  FAIL  ' + msg + (('  <- ' + detail) if detail else ''))
        failures.append(msg)
    return cond


def sapi_to_wav(text, wav_path):
    """用 Windows SAPI 把文本合成为 wav。返回 (rate, channels, sampwidth)。

    坑（第一版踩过）：把中文经 stdin 喂给 PowerShell，PS 按本地代码页(GBK)解码
    UTF-8 字节，合成出来的是**乱码语音**（听起来像"蹲反串复合验方"），
    于是识别结果全错、看起来像"识别功能坏了"。实际是被测音频本身就错了。
    改成写 UTF-8 临时文件 + Get-Content -Raw -Encoding UTF8 读取，中文才正确。
    """
    txt_path = wav_path + '.src.txt'
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(text)
    ps = PS_TTS.format(wav=wav_path.replace('\\', '\\\\'),
                       txt=txt_path.replace('\\', '\\\\'))
    p = subprocess.run(
        ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps],
        capture_output=True, timeout=90)
    if p.returncode != 0:
        raise RuntimeError('SAPI 合成失败 rc=%s: %s' % (
            p.returncode, p.stderr.decode('gbk', 'replace')[:400]))
    if not os.path.isfile(wav_path) or os.path.getsize(wav_path) < 1000:
        raise RuntimeError('SAPI 没有产出有效 wav')
    with wave.open(wav_path, 'rb') as wf:
        return wf.getframerate(), wf.getnchannels(), wf.getsampwidth()


def convert(raw_wav, dst_rate, dst_path):
    """转成目标采样率/单声道/16bit。SAPI 默认是 22.05k 单声道 16bit。

    SAPI 直接指定 8k/44.1k 输出会失败（它对语音合成器有固定格式偏好），
    所以这里用纯 Python 线性插值重采样 —— 这本身也是被测对象要处理的情况。
    """
    import array
    with wave.open(raw_wav, 'rb') as wf:
        assert wf.getsampwidth() == 2, 'SAPI 输出不是 16bit'
        ch = wf.getnchannels()
        src_rate = wf.getframerate()
        n = wf.getnframes()
        frames = wf.readframes(n)
    src = array.array('h')
    src.frombytes(frames)
    if ch == 2:
        src = array.array('h', [int((src[i] + src[i + 1]) / 2) for i in range(0, len(src) - 1, 2)])

    if src_rate != dst_rate:
        ratio = float(dst_rate) / float(src_rate)
        n_dst = max(1, int(len(src) * ratio))
        out = array.array('h', bytes(n_dst * 2))
        for i in range(n_dst):
            pos = i / ratio
            i0 = int(pos)
            if i0 >= len(src) - 1:
                out[i] = src[len(src) - 1]
                continue
            frac = pos - i0
            out[i] = int(src[i0] * (1 - frac) + src[i0 + 1] * frac)
        data = out.tobytes()
    else:
        data = src.tobytes()

    with wave.open(dst_path, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(dst_rate)
        wf.writeframes(data)
    return dst_rate


def post_asr(wav_path):
    with open(wav_path, 'rb') as f:
        body = f.read()
    req = urllib.request.Request(BASE + '/api/asr', data=body,
                                 method='POST',
                                 headers={'Content-Type': 'audio/wav'})
    try:
        r = urllib.request.urlopen(req, timeout=180)
        return r.status, json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode('utf-8', 'replace') or '{}')


def norm(s):
    return ''.join(ch for ch in (s or '') if ch.strip())


def main():
    print('=== 0. /api/asr_status 自证 ===')
    try:
        st = json.loads(urllib.request.urlopen(BASE + '/api/asr_status', timeout=10).read().decode())
    except Exception as e:
        print('  FAIL  /api/asr_status 不可达: %s' % e)
        print('\n服务没起来，先启动 tools/start_server.ps1')
        return 1
    print('  ' + json.dumps(st, ensure_ascii=False))
    ok(st.get('vosk_installed') is True, 'Vosk 已安装')
    ok(st.get('model_dir_exists') is True, '模型目录存在')
    ok(st.get('local_asr_available') is True, '本机 ASR 可用 (local_asr_available=True)')

    tmpdir = tempfile.mkdtemp(prefix='console_asr_')
    print('\n=== 1. SAPI 合成真实中文语音 -> 16k 识别 ===')
    for text, tag in SENTENCES:
        raw = os.path.join(tmpdir, 'raw_%s.wav' % abs(hash(text)))
        try:
            sr, ch, sw = sapi_to_wav(text, raw)
        except Exception as e:
            ok(False, 'SAPI 合成「%s」' % text, str(e))
            continue
        print('  [%s] 合成「%s」 原始 %dHz/%dch/%dbit' % (tag, text, sr, ch, sw * 8))
        w16 = os.path.join(tmpdir, 'p16_%s.wav' % abs(hash(text)))
        convert(raw, 16000, w16)
        code, j = post_asr(w16)
        got = norm(j.get('text', ''))
        print('     HTTP %d  -> %r  (%ss, engine=%s)' % (code, j.get('text'), j.get('elapsed_s'), j.get('engine')))
        ok(code == 200, '「%s」HTTP 200' % text, 'code=%d' % code)
        ok(j.get('engine') == 'local-vosk', '「%s」引擎为本机 Vosk' % text, str(j.get('engine')))
        # 语音识别有误差，用"至少命中一半字"作为判据，不苛求完全一致
        hit = sum(1 for c in text if c in got)
        ok(hit >= max(2, len(text) // 2),
           '「%s」识别命中 %d/%d 字（真识别，非写死）' % (text, hit, len(text)),
           'got=' + repr(got))

    print('\n=== 2. 非 16k 输入（蓝牙耳机 8k / USB 声卡 44.1k）服务端兜底重采样 ===')
    base_text, _ = SENTENCES[1]
    raw = os.path.join(tmpdir, 'raw_non16k.wav')
    sapi_to_wav(base_text, raw)
    for rate, why in ((8000, '蓝牙耳机 HFP'), (44100, 'USB 声卡')):
        p = os.path.join(tmpdir, 'p%d.wav' % rate)
        convert(raw, rate, p)
        code, j = post_asr(p)
        got = norm(j.get('text', ''))
        print('  %5dHz(%s) -> HTTP %d  %r  resampled_from=%s' %
              (rate, why, code, j.get('text'), j.get('resampled_from')))
        ok(code == 200, '%dHz(%s) 不拒绝，HTTP 200' % (rate, why), 'code=%d %s' % (code, j.get('error')))
        ok(j.get('resampled_from') == rate,
           '%dHz 如实回报 resampled_from=%d（不假装本来就是 16k）' % (rate, rate),
           str(j.get('resampled_from')))
        hit = sum(1 for c in base_text if c in got)
        ok(hit >= 2, '%dHz 仍能识别出内容 (%d/%d 字)' % (rate, hit, len(base_text)), 'got=' + repr(got))

    print('\n=== 3. 异常输入必须如实报错，不许假装成功 ===')
    req = urllib.request.Request(BASE + '/api/asr', data=b'', method='POST',
                                 headers={'Content-Type': 'audio/wav'})
    try:
        r = urllib.request.urlopen(req, timeout=20)
        code, j = r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        code, j = e.code, json.loads(e.read().decode('utf-8', 'replace') or '{}')
    print('  空 body -> HTTP %d %s' % (code, j.get('error')))
    ok(code == 400 and j.get('ok') is False, '空音频返回 400 + ok=false', 'code=%d' % code)

    print('\n=== 4. TTS 端点（播报链路同样不能假装）===')
    req = urllib.request.Request(BASE + '/api/tts',
                                 data=json.dumps({'text': '测试播报'}).encode('utf-8'),
                                 method='POST', headers={'Content-Type': 'application/json'})
    try:
        r = urllib.request.urlopen(req, timeout=90)
        code, j = r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        code, j = e.code, json.loads(e.read().decode('utf-8', 'replace') or '{}')
    print('  HTTP %d  %s' % (code, json.dumps(j, ensure_ascii=False)))
    ok(code == 200 and j.get('ok') is True, 'TTS 合成成功', json.dumps(j, ensure_ascii=False))
    if j.get('url'):
        wav_url = BASE + j['url']
        try:
            wr = urllib.request.urlopen(wav_url, timeout=30)
            blob = wr.read()
            ok(len(blob) > 1000, '合成 wav 可下载且非空 (%d 字节)' % len(blob))
            with wave.open(io.BytesIO(blob), 'rb') as wf:
                print('    wav: %dHz %dch %dbit %.2fs' %
                      (wf.getframerate(), wf.getnchannels(), wf.getsampwidth() * 8,
                       wf.getnframes() / float(wf.getframerate())))
                ok(wf.getnframes() > 0, 'wav 有实际音频帧')
        except Exception as e:
            ok(False, '下载/解析合成 wav', str(e))

    print('\n==== 汇总: %d 项断言, %d 项失败 ====' % (checks, len(failures)))
    for f in failures:
        print('  FAIL ' + f)
    return 0 if not failures else 1


if __name__ == '__main__':
    sys.exit(main())