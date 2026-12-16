from flask import Flask, request, jsonify, render_template
import sqlite3
import time
import os
import logging

# ─── Logging ───────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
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
                    server_time TEXT,
                    verified INTEGER DEFAULT 1
                )''')
    # 2026-12-16 迁移：老库没有 verified 列，补上（历史行默认 1，
    # 因为它们在引入校验之前都能追溯到本组设备）。
    _cols = {r[1] for r in c.execute('PRAGMA table_info(accelerometer)').fetchall()}
    if 'verified' not in _cols:
        c.execute('ALTER TABLE accelerometer ADD COLUMN verified INTEGER DEFAULT 1')
        log.info('Migrated accelerometer: added column verified')
    conn.commit()
    conn.close()
    log.info('Database initialized: %s', DB_PATH)

# ─── Routes ────────────────────────────────────────────────
# 2026-12-16：本组设备标识校验（对齐第1周当堂验证「核对数据来自本组设备」）
# 改前：device_id 照单全收，谁 POST 一个 group01_esp32s3eye 都能写进库，
#       页面上"数据来自本组设备"这句话没有任何依据。
# 改后：从环境变量读预期标识（默认 group01_esp32s3eye）；不匹配的**不拒绝**入库，
#       因为拒绝会让共享设备/换板子时整条链路断掉、课堂现场不好排查；
#       而是打上 verified=0 标记 + 日志告警，页面上明确显示「非本组来源」。
#       这样既保住链路可用，又给出了"是否本组设备"的判定依据。
EXPECTED_DEVICE_ID = os.environ.get('EXPECTED_DEVICE_ID', 'group01_esp32s3eye')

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
    server_time = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())

    # 本组设备判定：标识大小写/空格差异不算不同设备，先归一化再比
    verified = 1 if str(device_id).strip().lower() == EXPECTED_DEVICE_ID.strip().lower() else 0
    if not verified:
        log.warning('Upload from NON-group device: got=%r expected=%r (recorded as verified=0)',
                    device_id, EXPECTED_DEVICE_ID)

    conn = get_db()
    c = conn.cursor()
    c.execute(
        'INSERT INTO accelerometer (device_id, ax, ay, az, device_time, server_time, verified) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        (device_id, ax, ay, az, device_time, server_time, verified)
    )
    conn.commit()
    conn.close()
    log.info('Upload: device=%s verified=%d ax=%.3f ay=%.3f az=%.3f',
             device_id, verified, ax, ay, az)
    return jsonify({'status': 'ok', 'server_time': server_time,
                    'verified': bool(verified),
                    'expected_device_id': EXPECTED_DEVICE_ID})

@app.route('/api/latest')
def latest():
    """Return the most recent record."""
    conn = get_db()
    row = conn.execute(
        'SELECT device_id, ax, ay, az, device_time, server_time, verified '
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
            'server_time': row['server_time'],
            'verified': bool(row['verified'] if row['verified'] is not None else 1),
            'expected_device_id': EXPECTED_DEVICE_ID
        })
    # No data yet - return safe defaults
    return jsonify({
        'device_id': 'waiting', 'ax': 0, 'ay': 0, 'az': 0,
        'device_time': '', 'server_time': '',
        'verified': False, 'expected_device_id': EXPECTED_DEVICE_ID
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

# ─── Main ──────────────────────────────────────────────────
if __name__ == '__main__':
    init_db()
    log.info('Starting sensor dashboard on http://0.0.0.0:5000')
    app.run(host='0.0.0.0', port=5000, debug=False)
