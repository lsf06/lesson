"""第3周第二轮专用：一边抓串口（看 BUTTON/LOCAL_TRIGGERED 是否真发生），
一边轮询 5001 的 trigger_status（看远端有没有收到）。

这样即使页面文案没变，也能从串口确认"按键到没到板子"，
避免把"没按到"误判成"程序问题"。

用法：python tools/_week3_dual_watch.py [seconds] [port]
"""
import json
import sys
import time
import urllib.request

import serial

SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 120
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 5001

ser = serial.Serial('COM4', 115200, timeout=0.2)
print('=== 双通道监测 %d 秒 ===' % SECONDS)
print('    串口 COM4（板子本地状态） + HTTP :%d（远端是否收到）' % PORT)
print('    请按板子 BOOT 键\n')

t0 = time.time()
t_end = t0 + SECONDS
serial_hits = []
seen_ids = set()
base_id = None
poll_n = 0

while time.time() < t_end:
    # 1) 串口
    data = ser.read(4096)
    if data:
        txt = data.decode('utf-8', errors='replace')
        for line in txt.splitlines():
            s = line.strip()
            if not s:
                continue
            if any(k in s for k in ('BUTTON:', 'LOCAL_TRIGGERED', 'CANCEL_TRIGGERED', 'Trigger ACK', 'TRIGGER')):
                print('  [%6.1fs][串口] %s' % (time.time() - t0, s))
                serial_hits.append({'t': round(time.time() - t0, 1), 'line': s})

    # 2) HTTP（每 0.5s 一次）
    if int((time.time() - t0) * 2) > poll_n:
        poll_n = int((time.time() - t0) * 2)
        try:
            with urllib.request.urlopen('http://127.0.0.1:%d/api/trigger_status' % PORT, timeout=2) as r:
                d = json.loads(r.read().decode('utf-8'))
            eid = d.get('event_id')
            if base_id is None:
                base_id = eid
                print('  [%6.1fs][HTTP ] 基线事件 = %s (%s)' % (time.time() - t0, eid, d.get('status')))
            elif eid != base_id and eid not in seen_ids:
                seen_ids.add(eid)
                print('  [%6.1fs][HTTP ] ★ 新事件 %s status=%s' % (time.time() - t0, eid, d.get('status')))
        except Exception:
            pass

ser.close()

print('\n=== 汇总 ===')
print('串口按键事件: %d 条' % len(serial_hits))
print('远端新事件  : %d 个' % len(seen_ids))
if serial_hits and not seen_ids:
    print('→ 本地确认发生了，远端没收到 = 正是第3周要的"无远端证据"场景 ✅')
elif serial_hits and seen_ids:
    print('→ 本地和远端都有（链路通，不是断链场景）')
elif not serial_hits:
    print('→ 按键根本没到板子（不是程序问题，需检查按键硬件/位置）')