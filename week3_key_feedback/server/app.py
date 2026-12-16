from flask import Flask, request, jsonify, render_template
import sqlite3
import time
import os
import logging
import random

# ─── Logging ───────────────────────────────────────────────
LOG_FILE = os.path.join(os.path.dirname(__file__), 'flask.log')
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(__file__), 'sensor_data.db')

# ─── Database ──────────────────────────────────────────────
def get_db():
    """Thread-safe DB connection."""
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS accelerometer (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    ax REAL,
                    ay REAL,
                    az REAL,
                    device_time TEXT,
                    server_time TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS collection_requests (
                    request_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    status TEXT DEFAULT 'PENDING',
                    created_at TEXT,
                    completed_at TEXT,
                    ax REAL,
                    ay REAL,
                    az REAL,
                    device_time TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS trigger_events (
                    event_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    status TEXT DEFAULT 'LOCAL_TRIGGERED',
                    created_at TEXT,
                    acknowledged_at TEXT,
                    cancelled_at TEXT,
                    responded_at TEXT,
                    viewer_action TEXT
                )''')
    # 2026-12-16 迁移：老库没有查看者回应两列，补上。
    # 大纲第3周后2学时要求「触发—本地反馈—远端显示—回应/取消」四段，
    # 此前只做到「远端显示」，缺查看者侧的回应落点。
    _cols = {r[1] for r in c.execute('PRAGMA table_info(trigger_events)').fetchall()}
    for _col, _typ in (('responded_at', 'TEXT'), ('viewer_action', 'TEXT')):
        if _col not in _cols:
            c.execute('ALTER TABLE trigger_events ADD COLUMN %s %s' % (_col, _typ))
            log.info('Migrated trigger_events: added column %s', _col)
    conn.commit()
    conn.close()
    log.info('Database initialized: %s', DB_PATH)

# ─── Helpers ────────────────────────────────────────────────
REQUEST_TIMEOUT_S = 5

def _check_timeouts():
    """Mark any PENDING/RECEIVED requests older than 5s as TIMEOUT."""
    now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
    conn = get_db()
    c = conn.cursor()
    c.execute(
        '''UPDATE collection_requests SET status='TIMEOUT', completed_at=?
           WHERE status IN ('PENDING','RECEIVED')
             AND (strftime('%s',?, 'utc') - strftime('%s',created_at, 'utc')) > ?''',
        (now_str, now_str, REQUEST_TIMEOUT_S)
    )
    affected = c.rowcount
    conn.commit()
    conn.close()
    if affected:
        log.info('Timeout: marked %d request(s) as TIMEOUT', affected)

def _gen_request_id():
    """Generate a unique request ID: YYYYMMDD_HHMMSS_XXXXXX."""
    ts = time.strftime('%Y%m%d_%H%M%S', time.localtime())
    suffix = ''.join(random.choices('0123456789ABCDEF', k=6))
    return f'{ts}_{suffix}'

# ─── Request Logger ───────────────────────────────────────
@app.before_request
def log_request():
    log.info('>>> %s %s ? %s  from %s',
             request.method, request.path,
             request.query_string.decode(), request.remote_addr)

@app.after_request
def force_close(response):
    # response.headers['Connection'] = 'close'
    return response

# ─── Routes ────────────────────────────────────────────────
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/upload', methods=['POST'])
def upload():
    try:
        data = request.get_json()
    except Exception as e:
        log.error('Upload JSON parse error: %s', e)
        return jsonify({'status': 'error', 'message': str(e)}), 400

    device_id = data.get('device_id', 'unknown')
    ax = data.get('ax', 0)
    ay = data.get('ay', 0)
    az = data.get('az', 0)
    device_time = data.get('device_time', '')
    request_id = data.get('request_id', None)
    server_time = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())

    conn = get_db()
    c = conn.cursor()

    # Always insert into accelerometer
    c.execute(
        'INSERT INTO accelerometer (device_id, ax, ay, az, device_time, server_time) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (device_id, ax, ay, az, device_time, server_time)
    )

    # If request_id present, mark the collection request as COMPLETED
    if request_id:
        c.execute(
            '''UPDATE collection_requests SET status='COMPLETED', completed_at=?,
               ax=?, ay=?, az=?, device_time=?
               WHERE request_id=? AND status IN ('PENDING','RECEIVED')''',
            (server_time, ax, ay, az, device_time, request_id)
        )
        if c.rowcount > 0:
            log.info('Upload: request_id=%s COMPLETED', request_id)

    conn.commit()
    conn.close()
    log.info('Upload: device=%s ax=%.3f ay=%.3f az=%.3f', device_id, ax, ay, az)
    return jsonify({'status': 'ok', 'server_time': server_time})

@app.route('/api/latest')
def latest():
    """Return the most recent record."""
    _check_timeouts()
    conn = get_db()
    row = conn.execute(
        'SELECT device_id, ax, ay, az, device_time, server_time '
        'FROM accelerometer ORDER BY id DESC LIMIT 1'
    ).fetchone()
    conn.close()
    if row:
        return jsonify({
            'device_id': row['device_id'],
            'ax': row['ax'],
            'ay': row['ay'],
            'az': row['az'],
            'device_time': row['device_time'],
            'server_time': row['server_time']
        })
    # No data yet - return safe defaults
    return jsonify({
        'device_id': 'waiting', 'ax': 0, 'ay': 0, 'az': 0,
        'device_time': '', 'server_time': ''
    })

@app.route('/api/history')
def history():
    """Return recent records for initial chart population."""
    count = request.args.get('count', 100, type=int)
    if count > 500:
        count = 500
    conn = get_db()
    rows = conn.execute(
        'SELECT device_id, ax, ay, az, device_time, server_time '
        'FROM accelerometer ORDER BY id DESC LIMIT ?',
        (count,)
    ).fetchall()
    conn.close()
    result = []
    for r in rows:
        result.append({
            'device_id': r['device_id'],
            'ax': r['ax'],
            'ay': r['ay'],
            'az': r['az'],
            'device_time': r['device_time'],
            'server_time': r['server_time']
        })
    result.reverse()  # oldest first
    log.info('History: returned %d records', len(result))
    return jsonify({'records': result})

@app.route('/api/count')
def count():
    """Return total record count."""
    conn = get_db()
    total = conn.execute('SELECT COUNT(*) as c FROM accelerometer').fetchone()['c']
    conn.close()
    return jsonify({'total': total})

# ─── Week 2: Collection Request Endpoints ──────────────────
@app.route('/api/request_collection', methods=['POST'])
def request_collection():
    """Create a new collection request."""
    try:
        data = request.get_json()
    except Exception:
        data = {}
    device_id = data.get('device_id', 'group01_esp32s3eye')
    request_id = _gen_request_id()
    now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())

    conn = get_db()
    c = conn.cursor()
    c.execute(
        'INSERT INTO collection_requests (request_id, device_id, status, created_at) '
        'VALUES (?, ?, ?, ?)',
        (request_id, device_id, 'PENDING', now_str)
    )
    conn.commit()
    conn.close()

    log.info('Request created: id=%s device=%s status=PENDING', request_id, device_id)
    return jsonify({
        'request_id': request_id,
        'device_id': device_id,
        'status': 'PENDING',
        'created_at': now_str
    })

@app.route('/api/request_status/<request_id>', methods=['GET'])
def request_status(request_id):
    """Query status of a collection request. Also triggers timeout check."""
    _check_timeouts()
    conn = get_db()
    row = conn.execute(
        'SELECT request_id, device_id, status, created_at, completed_at, '
        'ax, ay, az, device_time FROM collection_requests WHERE request_id=?',
        (request_id,)
    ).fetchone()
    conn.close()

    if not row:
        return jsonify({'error': 'request_id not found'}), 404

    return jsonify({
        'request_id': row['request_id'],
        'device_id': row['device_id'],
        'status': row['status'],
        'created_at': row['created_at'],
        'completed_at': row['completed_at'],
        'ax': row['ax'],
        'ay': row['ay'],
        'az': row['az'],
        'device_time': row['device_time']
    })

@app.route('/api/pending_request', methods=['GET'])
def pending_request():
    """ESP32 polls this to get the oldest PENDING request.
       Returns request_id and marks it RECEIVED."""
    device_id = request.args.get('device_id', 'group01_esp32s3eye')

    _check_timeouts()
    conn = get_db()
    c = conn.cursor()
    row = c.execute(
        '''SELECT request_id, device_id, created_at FROM collection_requests
           WHERE device_id=? AND status='PENDING'
           ORDER BY created_at ASC LIMIT 1''',
        (device_id,)
    ).fetchone()

    if not row:
        conn.close()
        return jsonify({'has_request': False})

    request_id = row['request_id']
    c.execute(
        'UPDATE collection_requests SET status=? WHERE request_id=?',
        ('RECEIVED', request_id)
    )
    conn.commit()
    conn.close()

    log.info('Pending request delivered: id=%s device=%s', request_id, device_id)
    return jsonify({
        'has_request': True,
        'request_id': request_id
    })

# ─── Week 3: Trigger / Cancel Endpoints ─────────────────
@app.route('/api/trigger', methods=['POST'])
def trigger():
    """ESP32 button press sends event: create trigger event and ACK."""
    try:
        data = request.get_json()
    except Exception:
        return jsonify({'ack': False, 'error': 'invalid JSON'}), 400

    device_id = data.get('device_id', 'group01_esp32s3eye')
    event_id = data.get('event_id', '')
    if not event_id:
        return jsonify({'ack': False, 'error': 'missing event_id'}), 400

    now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
    conn = get_db()
    c = conn.cursor()
    c.execute(
        'INSERT OR REPLACE INTO trigger_events (event_id, device_id, status, created_at) '
        'VALUES (?, ?, ?, ?)',
        (event_id, device_id, 'REMOTE_ACKED', now_str)
    )
    # Also set acknowledged_at
    c.execute(
        'UPDATE trigger_events SET status=?, acknowledged_at=? WHERE event_id=?',
        ('REMOTE_ACKED', now_str, event_id)
    )
    conn.commit()
    conn.close()

    log.info('Trigger ACK: event_id=%s device=%s status=REMOTE_ACKED', event_id, device_id)
    return jsonify({'ack': True, 'event_id': event_id})

@app.route('/api/cancel', methods=['POST'])
def cancel():
    """ESP32 button cancel: mark trigger event as CANCELLED."""
    try:
        data = request.get_json()
    except Exception:
        return jsonify({'ack': False, 'error': 'invalid JSON'}), 400

    event_id = data.get('event_id', '')
    if not event_id:
        return jsonify({'ack': False, 'error': 'missing event_id'}), 400

    now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
    conn = get_db()
    c = conn.cursor()
    c.execute(
        'UPDATE trigger_events SET status=?, cancelled_at=? WHERE event_id=?',
        ('CANCELLED', now_str, event_id)
    )
    affected = c.rowcount
    conn.commit()
    conn.close()

    log.info('Cancel: event_id=%s rows_affected=%d', event_id, affected)
    return jsonify({'ack': True, 'event_id': event_id})


# ─── 查看者回应（2026-12-16 新增）──────────────────────────────
# 大纲第3周后2学时原文：「实现 触发—本地反馈—远端显示—回应/取消」四段。
# 此前仓库只做了前三段：板子按键 → 板子 LCD/蜂鸣 → 网页显示状态。
# 「回应/取消」的主语是**查看信息的人**（本周问题原文：「佩戴者按下按键，
# 自己和查看信息的人分别应获得什么反馈？」），但 /api/cancel 的注释写的是
# 「ESP32 button cancel」，那是设备侧取消，不是查看者取消。
# 本段补上查看者侧的「我来处理 / 忽略 / 取消求助」三个动作。
#
# 设计取舍：
#   1. 只允许从 REMOTE_ACKED（有远端证据）或 LOCAL_TRIGGERED 转出，
#      不覆盖已 CANCELLED 的事件 —— 否则板子按了取消还能被网页改回来，
#      违反「取消/过期任务不复活」（第15周同一条原则）。
#   2. 幂等：同一 event_id 重复点「我来处理」不报错，返回当前状态，
#      前端可安全重试。这是「同一事件重放不重复提醒」（第12/15周）的同源要求。
#   3. 回应动作本身也要留时间戳（responded_at），因为页面要显示
#      「对方已于 xx:xx:xx 回应」，不能只给一个状态词。
_VIEWER_ACTIONS = {
    'ACK_BY_VIEWER': ('RESPONDED',  'viewer_acknowledged'),  # 查看者：我来处理
    'IGNORE':        ('IGNORED',    'viewer_ignored'),       # 查看者：本次忽略
    'CANCEL_BY_VIEWER': ('CANCELLED', 'viewer_cancelled'),   # 查看者：取消这次求助
}
# 允许被查看者改写的源状态；CANCELLED 不在其中（不可复活）
_VIEWER_SOURCE_STATUSES = ('REMOTE_ACKED', 'LOCAL_TRIGGERED', 'RESPONDED', 'IGNORED')


@app.route('/api/respond', methods=['POST'])
def respond():
    """查看者回应一次按键求助。

    请求体：{"event_id": "...", "action": "ACK_BY_VIEWER"|"IGNORE"|"CANCEL_BY_VIEWER",
             "viewer": "可选，操作人标识"}
    返回：  {"ok": true, "event_id": ..., "status": ..., "responded_at": ..., "changed": bool}
    """
    try:
        data = request.get_json()
    except Exception:
        return jsonify({'ok': False, 'error': 'invalid JSON'}), 400
    if not isinstance(data, dict):
        return jsonify({'ok': False, 'error': 'invalid JSON'}), 400

    event_id = (data.get('event_id') or '').strip()
    action = (data.get('action') or '').strip()
    viewer = (data.get('viewer') or 'viewer').strip()[:64]

    if not event_id:
        return jsonify({'ok': False, 'error': 'missing event_id'}), 400
    if action not in _VIEWER_ACTIONS:
        return jsonify({
            'ok': False,
            'error': 'unsupported action',
            'allowed': sorted(_VIEWER_ACTIONS.keys()),
        }), 400

    new_status, action_tag = _VIEWER_ACTIONS[action]
    now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())

    conn = get_db()
    row = conn.execute(
        'SELECT event_id, status, responded_at, viewer_action '
        'FROM trigger_events WHERE event_id=?', (event_id,)
    ).fetchone()

    if not row:
        conn.close()
        # 明确区分「没有这个事件」和「有这个事件但状态不允许」，
        # 便于前端和排错脚本判断到底卡在哪一环。
        return jsonify({'ok': False, 'error': 'event_not_found', 'event_id': event_id}), 404

    cur = row['status'] or ''
    if cur == 'CANCELLED' and new_status != 'CANCELLED':
        conn.close()
        # 已取消的事件不允许被查看者复活
        return jsonify({
            'ok': False, 'error': 'already_cancelled', 'event_id': event_id,
            'status': cur, 'cancelled_at': None,
        }), 409
    if cur not in _VIEWER_SOURCE_STATUSES and new_status not in (cur,):
        conn.close()
        return jsonify({
            'ok': False, 'error': 'status_not_respondable',
            'event_id': event_id, 'status': cur,
        }), 409

    # 幂等：同一动作重复提交，只更新时间戳，不让状态抖动
    changed = (cur != new_status) or (row['viewer_action'] != action_tag)
    if changed:
        conn.execute(
            'UPDATE trigger_events SET status=?, responded_at=?, viewer_action=? '
            'WHERE event_id=?',
            (new_status, now_str, action_tag, event_id)
        )
        conn.commit()
    resp_at = now_str if changed else (row['responded_at'] or now_str)
    conn.close()

    log.info('Viewer respond: event_id=%s action=%s viewer=%s %s -> %s changed=%s',
             event_id, action, viewer, cur, new_status, changed)
    return jsonify({
        'ok': True,
        'event_id': event_id,
        'status': new_status,
        'viewer_action': action_tag,
        'responded_at': resp_at,
        'prev_status': cur,
        'changed': changed,
    })


@app.route('/api/trigger_history', methods=['GET'])
def trigger_history():
    """查看者侧的事件列表（最近的在前），供网页展示历史求助与回应记录。

    与 /api/trigger_status 的分工：
      - trigger_status 面向「本次会话有没有新证据」，带 since 水位线，防冒充；
      - trigger_history 面向「历史上发生过什么」，纯只读列表，不做本次判定。
    两者分开，是为了避免"给历史列表加个 since 就算修好了冒充缺陷"这种偷懒改法。
    """
    count = request.args.get('count', 20, type=int)
    count = max(1, min(count, 200))
    conn = get_db()
    rows = conn.execute(
        'SELECT event_id, device_id, status, created_at, acknowledged_at, '
        '       cancelled_at, responded_at, viewer_action '
        'FROM trigger_events ORDER BY created_at DESC LIMIT ?', (count,)
    ).fetchall()
    conn.close()
    return jsonify({
        'count': len(rows),
        'events': [{
            'event_id': r['event_id'],
            'device_id': r['device_id'],
            'status': r['status'],
            'created_at': r['created_at'],
            'acknowledged_at': r['acknowledged_at'],
            'cancelled_at': r['cancelled_at'],
            'responded_at': r['responded_at'],
            'viewer_action': r['viewer_action'],
        } for r in rows],
    })

@app.route('/api/trigger_status', methods=['GET'])
def trigger_status():
    """Return the latest trigger event for frontend display.

    2026-12-15 缺陷修复（对齐第3周当堂验证）：
    大纲原文要求「无远端接收证据时不得显示"对方已收到"」。
    改前的实现是「无条件返回全表最新一条」，于是出现这种情况：
      - 板子按下键、新 event_id 因 HTTP 503 没能入库；
      - 接口返回的仍是几小时前那条旧事件，状态 REMOTE_ACKED；
      - 页面据此显示「远端已确认」——把旧证据当成了本次结果。
    这就是大纲明令禁止的冒充。

    改法：引入「会话水位线」。
      - 页面首次轮询不带 since，服务端把**服务器当前时间**作为 server_now 回给前端，
        前端把它当作水位线起点。这样"页面打开前就已存在的历史事件"一律不算本次结果。
      - 此后每次轮询都带 since=<水位线>，服务端只返回严格晚于水位线的事件。
      - 本次按键没入库 → 没有新行 → has_event=False → 页面显示"待机"，
        历史记录单独以"上次: ... + 时间戳"呈现，绝不冒充本次已收到。

    since 用「严格大于」而非「大于等于」，避免水位线那条自己被反复当成新事件。
    """
    since = (request.args.get('since') or '').strip()
    now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())

    conn = get_db()
    if since:
        row = conn.execute(
            'SELECT event_id, device_id, status, created_at, acknowledged_at, cancelled_at, '
            '       responded_at, viewer_action '
            'FROM trigger_events WHERE created_at > ? '
            'ORDER BY created_at DESC LIMIT 1',
            (since,)
        ).fetchone()
    else:
        row = conn.execute(
            'SELECT event_id, device_id, status, created_at, acknowledged_at, cancelled_at, '
            '       responded_at, viewer_action '
            'FROM trigger_events ORDER BY created_at DESC LIMIT 1'
        ).fetchone()
    conn.close()

    if not row:
        # 只有 since 水位线之后没有任何事件时才走这里。
        # 前端收到 has_event=False 必须显示「待机」，不得显示「远端已确认」。
        return jsonify({
            'has_event': False,
            'event_id': '',
            'device_id': '',
            'status': 'IDLE',
            'created_at': '',
            'acknowledged_at': '',
            'cancelled_at': '',
            'responded_at': '',
            'viewer_action': '',
            'since': since,
            'watermark': '',
            'server_now': now_str
        })

    return jsonify({
        'has_event': True,
        'event_id': row['event_id'],
        'device_id': row['device_id'],
        'status': row['status'],
        'created_at': row['created_at'],
        'acknowledged_at': row['acknowledged_at'],
        'cancelled_at': row['cancelled_at'],
        'responded_at': row['responded_at'],
        'viewer_action': row['viewer_action'],
        'since': since,
        # server_now 只在首次轮询（since 为空）时用作会话水位线起点
        'server_now': now_str,
        # watermark：本条事件的时间，前端下次轮询可作水位线
        'watermark': row['created_at'],
        # is_history：True 表示这是页面打开前就存在的旧事件，不是本次结果
        'is_history': (not since)
    })

# ─── Main ──────────────────────────────────────────────────
if __name__ == '__main__':
    init_db()
    log.info('Starting sensor dashboard on http://0.0.0.0:5000')
    app.run(host='0.0.0.0', port=5000, debug=False)
