# -*- coding: utf-8 -*-
"""列出 SFTP 可见的远端目录结构，并测上传速度。

平台的坑：SFTP 根是 chroot 的 /workspace，绝对路径 '/tmp/x' 会 ENOENT
（容器内的 /data、/tmp 在 SFTP 里是别的位置）。所以先用相对路径探路。
"""
import hashlib
import os
import tempfile
import time

import paramiko

HOST, PORT, USER, PWD = '123.58.43.162', 22, 'linsufan', 'bGbGECpQIvIhoGsMCMWY7efp'


def main():
    t = paramiko.Transport((HOST, PORT))
    t.connect(username=USER, password=PWD)
    sftp = paramiko.SFTPClient.from_transport(t)

    print('=== SFTP 根目录 (.) ===')
    try:
        for a in sftp.listdir_attr('.'):
            print('  %-28s dir=%s size=%s' % (a.filename, bool(a.st_mode & 0o40000), a.st_size))
    except Exception as e:
        print('  listdir(.) 失败:', e)

    for cand in ('data', '../data', 'app', 'app/data'):
        try:
            names = sftp.listdir(cand)[:8]
            print('=== %s -> %s ...' % (cand, names))
        except Exception as e:
            print('=== %s -> 不可用 (%s)' % (cand, type(e).__name__))

    # 测速：写到 app/ 下的临时文件（app 是 SFTP 可写的）
    size_mb = 8
    data = os.urandom(size_mb * 1024 * 1024)
    lp = os.path.join(tempfile.gettempdir(), '_speedtest.bin')
    with open(lp, 'wb') as f:
        f.write(data)
    rp = 'app/_speedtest_%d.bin' % int(time.time())

    t0 = time.time()
    sftp.put(lp, rp)
    dt = time.time() - t0
    got = sftp.stat(rp).st_size
    with sftp.open(rp, 'rb') as f:
        same = hashlib.sha256(f.read()).hexdigest() == hashlib.sha256(data).hexdigest()
    print('\n上传 %.1f MB 用时 %.1f s -> %.2f MB/s (%.0f KB/s), 远端=%d 一致=%s'
          % (size_mb, dt, size_mb / dt, size_mb * 1024 / dt, got, same))
    print('预计 42MB 模型: %.1f 分钟' % (42.0 / (size_mb / dt) / 60))

    sftp.remove(rp)
    sftp.close()
    t.close()
    try:
        os.remove(lp)
    except OSError:
        pass


if __name__ == '__main__':
    main()
