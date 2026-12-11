# -*- coding: utf-8 -*-
"""把 Vosk 运行资产上传到平台可写目录，让公网页能本地识别。

为什么放 /data
-------------
平台硬约束：容器内**代码目录只读**，只有 /data 与 /tmp 可写。
推理要读模型 + 加载 .so，所以两者都放 /data（SFTP 视角是 data/...）。

传什么
------
  data/vosk/libvosk.so        Vosk 的 C 库（Linux x86_64）
  data/vosk_model/<14 files>  中文小模型 vosk-model-small-cn-0.22

不传 vosk 的 Python 包：它依赖 cffi 编译扩展，挑 Python 版本；
我们改用标准库 ctypes 直接调 .so（见 src/vosk_ctypes.py）。

用法
----
  python tools/vps_deploy/upload_asr_assets.py plan     # 只统计
  python tools/vps_deploy/upload_asr_assets.py upload   # 上传并校验
  python tools/vps_deploy/upload_asr_assets.py verify   # 只回读校验
"""
import hashlib
import os
import sys

import paramiko

HOST, PORT, USER, PWD = '123.58.43.162', 22, 'linsufan', 'bGbGECpQIvIhoGsMCMWY7efp'

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
SO_LOCAL = os.path.join(REPO, '_vosk_linux', 'pkg', 'vosk', 'libvosk.so')
MODEL_LOCAL = os.environ.get('VOSK_MODEL_DIR') or r'D:\lesson\models\vosk-model-small-cn-0.22'

SO_REMOTE = 'data/vosk/libvosk.so'
MODEL_REMOTE_DIR = 'data/vosk_model'


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for blk in iter(lambda: f.read(1 << 20), b''):
            h.update(blk)
    return h.hexdigest()


def collect():
    """返回 [(local, remote, size)]。"""
    out = []
    if not os.path.isfile(SO_LOCAL):
        print('!! 缺少 libvosk.so: %s' % SO_LOCAL)
        print('   先执行: pip download vosk --platform manylinux2014_x86_64 --only-binary=:all: --no-deps --dest _vosk_linux')
        return out
    out.append((SO_LOCAL, SO_REMOTE, os.path.getsize(SO_LOCAL)))
    for root, _, files in os.walk(MODEL_LOCAL):
        for fn in sorted(files):
            lp = os.path.join(root, fn)
            rel = os.path.relpath(lp, MODEL_LOCAL).replace(os.sep, '/')
            out.append((lp, MODEL_REMOTE_DIR + '/' + rel, os.path.getsize(lp)))
    return out


def makedirs(sftp, remote_dir):
    cur = ''
    for p in remote_dir.strip('/').split('/'):
        cur = p if not cur else cur + '/' + p
        try:
            sftp.stat(cur)
        except IOError:
            sftp.mkdir(cur)


def connect():
    t = paramiko.Transport((HOST, PORT))
    t.connect(username=USER, password=PWD)
    return t, paramiko.SFTPClient.from_transport(t)


def cmd_plan():
    files = collect()
    total = sum(s for _, _, s in files)
    print('待上传 %d 个文件，共 %.1f MB' % (len(files), total / 1024.0 / 1024.0))
    for lp, rp, s in files:
        print('  %8.2f MB  %s' % (s / 1024.0 / 1024.0, rp))
    return 0


def cmd_upload():
    files = collect()
    if not files:
        return 1
    total = sum(s for _, _, s in files)
    print('共 %d 文件 %.1f MB' % (len(files), total / 1024.0 / 1024.0))
    t, sftp = connect()
    try:
        made = set()
        done = 0
        for idx, (lp, rp, s) in enumerate(files, 1):
            d = os.path.dirname(rp)
            if d not in made:
                makedirs(sftp, d)
                made.add(d)
            tmp = rp + '.part'
            sftp.put(lp, tmp)
            # 原子替换：避免平台启动时读到半个大文件
            try:
                sftp.remove(rp)
            except IOError:
                pass
            sftp.rename(tmp, rp)
            done += s
            print('  [%3d/%3d] %-42s %7.2f MB  (累计 %.1f MB)'
                  % (idx, len(files), rp, s / 1024.0 / 1024.0, done / 1024.0 / 1024.0))
        print('上传完成，开始回读校验...')
        bad = 0
        for lp, rp, s in files:
            rs = sftp.stat(rp).st_size
            if rs != s:
                print('  !! 大小不一致 %s local=%d remote=%d' % (rp, s, rs))
                bad += 1
                continue
            # 大文件逐个回读算 sha256（总 92MB，可接受）
            with sftp.open(rp, 'rb') as f:
                h = hashlib.sha256()
                while True:
                    blk = f.read(1 << 20)
                    if not blk:
                        break
                    h.update(blk)
            if h.hexdigest() != sha256(lp):
                print('  !! sha256 不一致 %s' % rp)
                bad += 1
        print('校验结果: %d 文件，%d 个不一致' % (len(files), bad))
        return 0 if bad == 0 else 1
    finally:
        sftp.close()
        t.close()


def cmd_verify():
    files = collect()
    t, sftp = connect()
    try:
        bad = 0
        for lp, rp, s in files:
            try:
                rs = sftp.stat(rp).st_size
            except IOError:
                print('  !! 远端缺失 %s' % rp)
                bad += 1
                continue
            if rs != s:
                print('  !! 大小不一致 %s local=%d remote=%d' % (rp, s, rs))
                bad += 1
        print('远端校验: %d 文件，%d 个不符' % (len(files), bad))
        return 0 if bad == 0 else 1
    finally:
        sftp.close()
        t.close()


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'plan'
    return {'plan': cmd_plan, 'upload': cmd_upload, 'verify': cmd_verify}.get(cmd, cmd_plan)()


if __name__ == '__main__':
    sys.exit(main())
