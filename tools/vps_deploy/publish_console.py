# -*- coding: utf-8 -*-
"""publish_console.py —— 把第13–15周**完整控制台**整体发布到课程 VPS 平台

为什么需要单独的脚本
--------------------
`vps.py` 只能单文件 put。这次要发的是**一个目录**：
    server_vps/server.py       平台入口（miniweb 顶替 flask）
    server_vps/miniweb.py      Flask 兼容层（纯标准库）
    server_vps/src/app.py      原 Flask 应用，一字未改
    server_vps/src/templates/  页面模板
    server_vps/src/static/     前端资源（含 echarts、72 张真实抓拍图）
共约 2.3 MB / 100+ 文件，必须递归 + 完整性校验，否则漏一个文件页面就白屏。

平台硬约束（evidence/week01/VPS_LIVE_20261210.md 已记录，这里再落实一遍）
----------------------------------------------------------------------
  · `/workspace` 是 SFTP 的 chroot 根**且是挂载点**，绝对路径 '/workspace/app/x' 会 ENOENT
    → 所有远端路径一律用相对路径 'app/x'
  · 代码目录在容器内**只读**，可写只有 /data 与 /tmp
  · 必须监听 0.0.0.0:8000
  · 页面在 /groups/<账号>/ 子路径，资源必须相对路径
  · 发布流程：stop → 传文件 → 等 >60s → start（官方要求，不能 running 状态下覆盖）

用法
----
  python tools/vps_deploy/publish_console.py plan      # 只统计要传什么，不连服务器
  python tools/vps_deploy/publish_console.py upload    # 只传文件（要求当前是 stopped）
  python tools/vps_deploy/publish_console.py verify    # 回读远端清单，与本地逐文件比对
  python tools/vps_deploy/publish_console.py release   # stop → upload → verify → 等 → start
"""

import hashlib
import io
import json
import os
import posixpath
import sys
import time

import paramiko

HOST, PORT, USER, PWD = '123.58.43.162', 22, 'linsufan', 'bGbGECpQIvIhoGsMCMWY7efp'

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
LOCAL_ROOT = os.path.join(REPO, 'week13_14_15_edge_inference', 'server_vps')
REMOTE_ROOT = 'app'

# 这些是本机调试产物，不该上平台
SKIP_NAMES = {'.DS_Store', 'Thumbs.db', '__pycache__'}
SKIP_DIRS = {'data', '.git', '__pycache__'}
SKIP_SUFFIX = {'.pyc', '.pyo', '.log', '.tmp', '.bak'}

# 平台启动只认 control/deploy.json 里的 entry；相对 app/ 的路径
ENTRY = 'server.py'


def sha16(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for blk in iter(lambda: f.read(1 << 20), b''):
            h.update(blk)
    return h.hexdigest()[:16]


def walk_local():
    """返回 [(local_abs, remote_relposix, size)]，remote 形如 'app/src/app.py'。"""
    out = []
    for dirpath, dirnames, filenames in os.walk(LOCAL_ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            if fn in SKIP_NAMES:
                continue
            if os.path.splitext(fn)[1].lower() in SKIP_SUFFIX:
                continue
            lp = os.path.join(dirpath, fn)
            rel = os.path.relpath(lp, LOCAL_ROOT).replace(os.sep, '/')
            out.append((lp, REMOTE_ROOT + '/' + rel, os.path.getsize(lp)))
    return out


def connect():
    t = paramiko.Transport((HOST, PORT))
    t.connect(username=USER, password=PWD)
    return t, paramiko.SFTPClient.from_transport(t)


def sftp_makedirs(sftp, remote_dir):
    """递归建远端目录；已存在则忽略。remote_dir 必须是相对路径。"""
    parts = remote_dir.strip('/').split('/')
    cur = ''
    for p in parts:
        cur = p if not cur else cur + '/' + p
        try:
            sftp.stat(cur)
        except IOError:
            sftp.mkdir(cur)


def read_remote_text(sftp, p):
    with sftp.open(p, 'rb') as f:
        return f.read().decode('utf-8', 'replace')


def cmd_plan():
    files = walk_local()
    total = sum(s for _, _, s in files)
    by_top = {}
    for _, rel, s in files:
        key = '/'.join(rel.split('/')[1:3])
        by_top[key] = by_top.get(key, 0) + 1
    print('本地根目录: %s' % LOCAL_ROOT)
    print('待上传文件: %d 个，合计 %.2f MB' % (len(files), total / 1024.0 / 1024.0))
    print('按目录分布:')
    for k in sorted(by_top):
        print('  %-32s %4d 个' % (k, by_top[k]))
    # 抽查关键文件，防止发了个空壳
    must = [
        ('server.py', 1000),
        ('miniweb.py', 15000),
        ('src/app.py', 100000),
        ('src/templates/index.html', 100000),
        ('src/static/echarts.min.js', 1000000),
    ]
    print('关键文件检查:')
    bad = False
    for rel, min_size in must:
        lp = os.path.join(LOCAL_ROOT, rel.replace('/', os.sep))
        if not os.path.isfile(lp):
            print('  ❌ 缺失 %s' % rel)
            bad = True
            continue
        sz = os.path.getsize(lp)
        flag = 'OK' if sz >= min_size else '❌ 太小'
        if sz < min_size:
            bad = True
        print('  %-32s %9d B  %s' % (rel, sz, flag))
    return 1 if bad else 0


def _upload_all(sftp, files):
    dirs_done = set()
    sent = 0
    sent_bytes = 0
    for lp, remote, size in files:
        rd = posixpath.dirname(remote)
        if rd not in dirs_done:
            sftp_makedirs(sftp, rd)
            dirs_done.add(rd)
        tmp = remote + '.tmp'
        sftp.put(lp, tmp)
        try:
            sftp.remove(remote)
        except IOError:
            pass
        sftp.rename(tmp, remote)
        sent += 1
        sent_bytes += size
        if sent % 20 == 0 or sent == len(files):
            print('  已传 %d/%d 个（%.2f MB）' % (sent, len(files), sent_bytes / 1024.0 / 1024.0),
                  flush=True)
    return sent, sent_bytes


def cmd_upload():
    files = walk_local()
    print('待上传 %d 个文件 / %.2f MB' % (len(files), sum(s for _, _, s in files) / 1048576.0))
    t, sftp = connect()
    try:
        st = None
        try:
            st = json.loads(read_remote_text(sftp, '/status/status.json'))
        except Exception:
            pass
        if st and st.get('state') == 'running':
            print('⚠️  平台当前 state=%s；官方要求先 stop 再覆盖文件。' % st.get('state'))
            print('    如确实已在 stopped，请用 --force 参数重跑（或先执行 release）。')
            if '--force' not in sys.argv:
                return 2
        t0 = time.time()
        sent, sz = _upload_all(sftp, files)
        print('上传完成：%d 个 / %.2f MB，用时 %.1f s' % (sent, sz / 1048576.0, time.time() - t0))
    finally:
        sftp.close()
        t.close()
    return 0


def cmd_verify():
    files = walk_local()
    t, sftp = connect()
    bad = []
    try:
        for lp, remote, size in files:
            try:
                back = sftp.open(remote, 'rb').read()
            except IOError:
                bad.append((remote, 'MISSING', size, 0))
                continue
            if hashlib.sha256(back).hexdigest()[:16] != sha16(lp):
                bad.append((remote, 'DIFF', size, len(back)))
        print('远端回读校验：%d 个文件，%d 个不一致' % (len(files), len(bad)))
        for r, why, ls, rs in bad[:20]:
            print('  ❌ %-8s %s  local=%d remote=%d' % (why, r, ls, rs))
        if len(bad) > 20:
            print('  ... 另有 %d 个' % (len(bad) - 20))
        # 顺带确认远端没混进不该有的东西
        try:
            st = json.loads(read_remote_text(sftp, '/status/status.json'))
            print('平台状态: %s' % json.dumps(st, ensure_ascii=False))
        except Exception as e:
            print('平台状态读取失败: %s' % e)
        try:
            log = read_remote_text(sftp, '/status/runtime.log')
            tail = log.strip().splitlines()[-12:]
            print('--- runtime.log 尾部 ---')
            print('\n'.join(tail))
        except Exception as e:
            print('runtime.log 读取失败: %s' % e)
    finally:
        sftp.close()
        t.close()
    return 1 if bad else 0


def _put_deploy_json(sftp, action, entry=ENTRY):
    body = json.dumps({'action': action, 'runtime': 'python', 'entry': entry},
                      separators=(',', ':'))
    tmp_local = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.deploy_tmp.json')
    io.open(tmp_local, 'w', encoding='utf-8', newline='\n').write(body + '\n')
    tmp_remote = 'control/deploy.json.tmp'
    sftp.put(tmp_local, tmp_remote)
    try:
        sftp.remove('control/deploy.json')
    except IOError:
        pass
    sftp.rename(tmp_remote, 'control/deploy.json')
    os.remove(tmp_local)
    print('control/deploy.json <- %s' % body)


def _wait_state(sftp, want, timeout_s=120, poll_s=5):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout_s:
        try:
            st = json.loads(read_remote_text(sftp, '/status/status.json'))
        except Exception:
            st = {}
        cur = st.get('state')
        if cur != last:
            print('  state=%s (t+%.0fs)' % (cur, time.time() - t0))
            last = cur
        if cur == want:
            return True
        time.sleep(poll_s)
    return False


def cmd_release():
    files = walk_local()
    print('发布目标：%d 个文件 / %.2f MB' % (len(files), sum(s for _, _, s in files) / 1048576.0))
    t, sftp = connect()
    try:
        print('\n[1/5] stop')
        _put_deploy_json(sftp, 'stop')
        if not _wait_state(sftp, 'stopped', timeout_s=150):
            print('❌ 未在 150s 内进入 stopped，中止（不在 running 状态下覆盖文件）')
            return 2

        print('\n[2/5] 上传')
        sent, sz = _upload_all(sftp, files)
        print('  已传 %d 个 / %.2f MB' % (sent, sz / 1048576.0))

        print('\n[3/5] 回读校验')
        bad = 0
        for lp, remote, size in files:
            try:
                back = sftp.open(remote, 'rb').read()
            except IOError:
                print('  ❌ MISSING %s' % remote)
                bad += 1
                continue
            if hashlib.sha256(back).hexdigest()[:16] != sha16(lp):
                print('  ❌ DIFF %s' % remote)
                bad += 1
        if bad:
            print('❌ %d 个文件校验失败，不启动' % bad)
            return 3
        print('  全部 %d 个文件 SHA256 一致' % len(files))

        print('\n[4/5] 等待官方要求的 60s 启动间隔')
        time.sleep(62)

        print('\n[5/5] start')
        _put_deploy_json(sftp, 'start')
        if not _wait_state(sftp, 'running', timeout_s=180):
            print('⚠️  未在 180s 内报 running，请用 verify 看 runtime.log')
            return 4
        print('\n✅ 已 start，state=running')
        try:
            log = read_remote_text(sftp, '/status/runtime.log')
            print('--- runtime.log 尾部 ---')
            print('\n'.join(log.strip().splitlines()[-20:]))
        except Exception as e:
            print('runtime.log 读取失败: %s' % e)
    finally:
        sftp.close()
        t.close()
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'plan'
    if not os.path.isdir(LOCAL_ROOT):
        print('❌ 本地目录不存在: %s' % LOCAL_ROOT)
        return 2
    if cmd == 'plan':
        return cmd_plan()
    if cmd == 'upload':
        return cmd_upload()
    if cmd == 'verify':
        return cmd_verify()
    if cmd == 'release':
        return cmd_release()
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())