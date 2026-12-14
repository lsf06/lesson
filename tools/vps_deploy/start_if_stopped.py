# -*- coding: utf-8 -*-
"""start_if_stopped.py —— 发布中断后的恢复工具

背景：publish_console.py release 的第一步就是把平台置为 stopped（官方要求
不能 running 状态下覆盖文件）。如果上传中途 SSH 断了，服务就**停在 stopped**，
公网返回 503。这个脚本只做一件事：把 control/deploy.json 置 start 并等 running。

用法：
    python tools/vps_deploy/start_if_stopped.py
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import paramiko  # noqa: E402

import publish_console as pc  # noqa: E402


def read_state(sftp):
    try:
        return json.loads(pc.read_remote_text(sftp, '/status/status.json')).get('state')
    except Exception:
        return None


def main():
    t, sftp = pc.connect()
    try:
        cur = read_state(sftp)
        print('current state = %s' % cur)
        if cur == 'running':
            print('already running, nothing to do')
            return 0

        pc._put_deploy_json(sftp, 'start')
        t0 = time.time()
        last = None
        while time.time() - t0 < 180:
            st = read_state(sftp)
            if st != last:
                print('  state=%s (t+%.0fs)' % (st, time.time() - t0))
                last = st
            if st == 'running':
                print('OK state=running')
                try:
                    log = pc.read_remote_text(sftp, '/status/runtime.log')
                    print('--- runtime.log tail ---')
                    print('\n'.join(log.strip().splitlines()[-15:]))
                except Exception as e:
                    print('runtime.log read failed: %s' % e)
                return 0
            time.sleep(5)
        print('TIMEOUT waiting for running')
        return 4
    finally:
        sftp.close()
        t.close()


if __name__ == '__main__':
    sys.exit(main())
