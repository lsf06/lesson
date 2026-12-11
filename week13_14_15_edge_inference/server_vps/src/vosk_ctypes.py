# -*- coding: utf-8 -*-
"""vosk_ctypes.py —— 用 ctypes 直接调用 Vosk 的 C API，绕开 cffi 依赖。

为什么不用 pip 装的 vosk 包
--------------------------
Vosk 0.3.45 的 `vosk/__init__.py` 依赖 `cffi`(需要编译扩展 `_cffi_backend`)、
`srt`、`tqdm`、`requests`。课程平台容器里这些都是 missing。
其中 `_cffi_backend` 是**按 Python 版本编译的二进制**（cp38/cp310/cp311…），
不确定平台 Python 版本就无法准备它 —— 这是方案里最大的不确定性来源。

Vosk 真正的能力全在 `libvosk.so` 里，C API 只有几个函数。
用**标准库 ctypes** 直接调，就只剩「一个 .so + 一个模型目录」两个依赖，
不挑 Python 版本，也不需要联网。

红线：识别不出就返回空字符串，绝不编造文本。
"""
import ctypes
import json
import os
import sys

_lib = None
_lib_err = None


def _find_lib():
    """按平台找库文件：同目录优先，其次系统默认搜索路径。"""
    here = os.path.dirname(os.path.abspath(__file__))
    if sys.platform == 'win32':
        names = ['libvosk.dll', 'vosk.dll']
    elif sys.platform == 'darwin':
        names = ['libvosk.dylib']
    else:
        names = ['libvosk.so', 'libvosk.so.1']
    # 1) 与本文件同目录（发布时随代码上传的位置）
    for n in names:
        p = os.path.join(here, n)
        if os.path.isfile(p):
            return p
    # 2) 环境变量显式指定
    p = (os.environ.get('LIBVOSK_PATH') or '').strip()
    if p and os.path.isfile(p):
        return p
    # 3) 交给系统搜索（Linux 下 ldconfig 能找到的话）
    return names[0]


def load():
    """加载 libvosk 并声明函数签名。返回 (lib, err)。"""
    global _lib, _lib_err
    if _lib is not None:
        return _lib, None
    if _lib_err is not None:
        return None, _lib_err

    path = _find_lib()
    try:
        if sys.platform == 'win32':
            # Windows 下 DLL 可能依赖同目录的其他 dll，需要加搜索目录
            d = os.path.dirname(os.path.abspath(path))
            if d and os.path.isdir(d):
                os.environ['PATH'] = d + os.pathsep + os.environ.get('PATH', '')
                if hasattr(os, 'add_dll_directory'):
                    try:
                        os.add_dll_directory(d)
                    except OSError:
                        pass
        lib = ctypes.CDLL(path)

        # ---- 声明签名（不声明的话 64 位指针会被截断成 32 位，直接崩）----
        lib.vosk_model_new.argtypes = [ctypes.c_char_p]
        lib.vosk_model_new.restype = ctypes.c_void_p

        lib.vosk_model_free.argtypes = [ctypes.c_void_p]
        lib.vosk_model_free.restype = None

        lib.vosk_recognizer_new.argtypes = [ctypes.c_void_p, ctypes.c_float]
        lib.vosk_recognizer_new.restype = ctypes.c_void_p

        lib.vosk_recognizer_accept_waveform.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.vosk_recognizer_accept_waveform.restype = ctypes.c_int

        lib.vosk_recognizer_result.argtypes = [ctypes.c_void_p]
        lib.vosk_recognizer_result.restype = ctypes.c_char_p

        lib.vosk_recognizer_partial_result.argtypes = [ctypes.c_void_p]
        lib.vosk_recognizer_partial_result.restype = ctypes.c_char_p

        lib.vosk_recognizer_final_result.argtypes = [ctypes.c_void_p]
        lib.vosk_recognizer_final_result.restype = ctypes.c_char_p

        lib.vosk_recognizer_free.argtypes = [ctypes.c_void_p]
        lib.vosk_recognizer_free.restype = None

        _lib = lib
        return lib, None
    except Exception as e:  # OSError / AttributeError 等
        _lib_err = '%s: %s (path=%s)' % (type(e).__name__, e, path)
        return None, _lib_err


class Model(object):
    """模型句柄。析构时释放，避免每次请求都重新加载 40MB 模型。"""

    def __init__(self, model_dir):
        lib, err = load()
        if lib is None:
            raise RuntimeError('libvosk 加载失败: %s' % err)
        if not os.path.isdir(model_dir):
            raise RuntimeError('模型目录不存在: %s' % model_dir)
        self._m = lib.vosk_model_new(model_dir.encode('utf-8'))
        if not self._m:
            raise RuntimeError('vosk_model_new 返回空（模型目录可能不完整）: %s' % model_dir)

    def __del__(self):
        try:
            if getattr(self, '_m', None):
                lib, _ = load()
                if lib:
                    lib.vosk_model_free(self._m)
                self._m = None
        except Exception:
            pass


def recognize_pcm16(model, pcm_bytes, sample_rate=16000):
    """对一段 **16bit 单声道** PCM 做一次性识别，返回 (text, detail)。

    text 为空字符串表示"没识别出内容"，绝不返回编造的文字。
    """
    lib, err = load()
    if lib is None:
        raise RuntimeError('libvosk 加载失败: %s' % err)
    rec = lib.vosk_recognizer_new(model._m, ctypes.c_float(float(sample_rate)))
    if not rec:
        raise RuntimeError('vosk_recognizer_new 失败（采样率 %s）' % sample_rate)
    try:
        # 分块喂入：一次性喂整段在长音频上会占用过多内存
        step = 16000 * 2  # 约 0.5 秒
        total = len(pcm_bytes)
        for i in range(0, total, step):
            chunk = pcm_bytes[i:i + step]
            lib.vosk_recognizer_accept_waveform(rec, chunk, len(chunk))
        raw = lib.vosk_recognizer_final_result(rec)
        if not raw:
            return '', {'raw': None}
        txt = raw.decode('utf-8', 'replace')
        obj = json.loads(txt)
        words = []
        for w in obj.get('result') or []:
            words.append(w.get('word', ''))
        text = ''.join(words) or (obj.get('text') or '').replace(' ', '')
        return text, obj
    finally:
        lib.vosk_recognizer_free(rec)
