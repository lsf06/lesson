# -*- coding: utf-8 -*-
"""VPS 平台 SFTP 操作小工具（只走 SFTP，平台不给 shell）。
用法：
  python vps.py status                看 /status/status.json + runtime.log 尾部
  python vps.py ls <remote_dir>        列目录
  python vps.py get <remote> <local>   下载
  python vps.py put <local> <remote>   上传（先写 .tmp 再 rename，避免读到半个文件）
  python vps.py deploy <action> <entry> 写 control/deploy.json 并原子替换
"""
import io, json, os, sys, time, posixpath
import paramiko

HOST, PORT, USER, PWD = '123.58.43.162', 22, 'linsufan', 'bGbGECpQIvIhoGsMCMWY7efp'


def connect():
    t = paramiko.Transport((HOST, PORT))
    t.connect(username=USER, password=PWD)
    return t, paramiko.SFTPClient.from_transport(t)


def read_text(sftp, p):
    with sftp.open(p, 'rb') as f:
        return f.read().decode('utf-8', 'replace')


def put_atomic(sftp, local, remote):
    """官方建议：先传 .tmp 再 rename，避免平台读到半个文件。"""
    tmp = remote + '.tmp'
    sftp.put(local, tmp)
    try:
        sftp.remove(remote)
    except IOError:
        pass
    sftp.rename(tmp, remote)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    t, sftp = connect()
    try:
        if cmd == 'status':
            for p in ('/status/status.json',):
                try:
                    print('--- ' + p + ' ---')
                    print(read_text(sftp, p))
                except IOError as e:
                    print('!! %s: %s' % (p, e))
            try:
                txt = read_text(sftp, '/status/runtime.log')
                lines = txt.splitlines()
                print('--- /status/runtime.log (last 40 of %d) ---' % len(lines))
                print('\n'.join(lines[-40:]))
            except IOError as e:
                print('!! runtime.log: %s' % e)
        elif cmd == 'ls':
            d = sys.argv[2]
            for a in sorted(sftp.listdir_attr(d), key=lambda x: x.filename):
                print('%-40s %10d  %s' % (a.filename, a.st_size, time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(a.st_mtime))))
        elif cmd == 'get':
            data = sftp.open(sys.argv[2], 'rb').read()
            open(sys.argv[3], 'wb').write(data)
            print('downloaded %d B -> %s' % (len(data), sys.argv[3]))
        elif cmd == 'put':
            local, remote = sys.argv[2], sys.argv[3]
            put_atomic(sftp, local, remote)
            print('uploaded %s (%d B) -> %s' % (local, os.path.getsize(local), remote))
        elif cmd == 'deploy':
            action, entry = sys.argv[2], sys.argv[3]
            body = json.dumps({'action': action, 'runtime': 'python', 'entry': entry}, separators=(',', ':'))
            tmp_local = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'deploy.json')
            io.open(tmp_local, 'w', encoding='utf-8', newline='\n').write(body + '\n')
            # /workspace 是 SFTP 的挂载点，绝对路径会 ENOENT，必须用相对路径
            put_atomic(sftp, tmp_local, 'control/deploy.json')
            print('deploy.json <- ' + body)
        else:
            print(__doc__)
    finally:
        sftp.close(); t.close()


if __name__ == '__main__':
    main()
