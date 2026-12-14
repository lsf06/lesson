from flask import Flask, request, jsonify, render_template
import sqlite3
import time
import os
import base64
import hashlib
import logging
import random
import re
import sys
import threading
import uuid
import json
import math
import requests
from datetime import datetime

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

# ─── Env & AI ──────────────────────────────────────────────
from dotenv import load_dotenv
load_dotenv()

# LLM 模型名：可由环境变量覆盖。阿里百炼/DashScope 兼容模式没有 deepseek-chat，
# 需填其自有模型名（如 qwen-plus），并同时把 DEEPSEEK_BASE_URL 指向
# https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL = os.environ.get('LLM_MODEL', 'deepseek-chat').strip() or 'deepseek-chat'
# 视觉模型名：与文本模型分开配置（如阿里百炼 qwen-vl-plus）。留空则沿用 LLM_MODEL。
VLM_MODEL = os.environ.get('VLM_MODEL', '').strip() or LLM_MODEL
VLM_TIMEOUT = float((os.environ.get('VLM_TIMEOUT', '45') or '45').strip() or 45)
VLM_MAX_EDGE = int((os.environ.get('VLM_MAX_EDGE', '768') or '768').strip() or 768)

_OPENAI_AVAILABLE = False
_openai_client = None
try:
    from openai import OpenAI
    api_key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    base_url = os.environ.get('DEEPSEEK_BASE_URL', 'https://api.deepseek.com').strip()
    if api_key:
        _openai_client = OpenAI(api_key=api_key, base_url=base_url)
        _OPENAI_AVAILABLE = True
        log.info('LLM client initialized | base_url=%s model=%s', base_url, LLM_MODEL)
    else:
        log.info('DEEPSEEK_API_KEY is empty, using local rule engine')
except Exception as e:
    log.info('openai not available (%s), using local rule engine', e)

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(__file__), 'sensor_data.db')

# ─── Slow Injection (测试用) ─────────────────────────────────
# 手动改为 True 来模拟慢响应（10秒延迟），测试中途取消后结果隔离
ENABLE_SLOW_INJECTION = False

# ─── Active Task State (取消/隔离) ───────────────────────────
active_task = {"request_id": None, "task_state": "idle", "start_time": None}
# 2026-11-30 修复死锁：_cancel_collection() 在 with task_lock: 内被调用，
# 而它内部又 with task_lock:。threading.Lock 不可重入 → 取消后请求线程永久持锁，
# 之后所有 /api/nlp 挂起（浏览器实测：取消后 /api/nlp 6s 不返回）。
# 改用 RLock：同线程可重入，行为与原来一致。
task_lock = threading.RLock()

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
                    device_time TEXT,
                    action TEXT DEFAULT 'data'
                )''')
    # Add action column if missing (existing DB migration)
    try:
        c.execute("ALTER TABLE collection_requests ADD COLUMN action TEXT DEFAULT 'data'")
    except Exception:
        pass  # column already exists
    # Week15: add expire_at column (epoch seconds) for expired-task handling
    try:
        c.execute("ALTER TABLE collection_requests ADD COLUMN expire_at INTEGER")
    except Exception:
        pass  # column already exists
    c.execute('''CREATE TABLE IF NOT EXISTS trigger_events (
                    event_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    status TEXT DEFAULT 'LOCAL_TRIGGERED',
                    created_at TEXT,
                    acknowledged_at TEXT,
                    cancelled_at TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS captured_images (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    source TEXT DEFAULT 'precaptured',
                    created_at TEXT
                )''')
    # Week14 migration: add delivery/retransmit columns to accelerometer
    for col, col_type in [('original_ts', 'INTEGER'), ('retransmit_ts', 'INTEGER'),
                          ('delivery_status', "TEXT DEFAULT 'live'"),
                          ('data_origin', "TEXT DEFAULT 'device'")]:
        try:
            c.execute(f'ALTER TABLE accelerometer ADD COLUMN {col} {col_type}')
        except Exception:
            pass
    conn.commit()
    conn.close()
    log.info('Database initialized: %s', DB_PATH)

# ─── 第12周：用户偏好表 ──────────────────────────────────────
def init_user_preferences_db():
    """Create user_preferences table for preference recording & dedup."""
    conn = get_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS user_preferences (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    preference_key TEXT NOT NULL UNIQUE,
                    preference_value TEXT NOT NULL DEFAULT 'ignore',
                    created_at TEXT,
                    expires_at TEXT,
                    config_version INTEGER DEFAULT 1
                )''')
    conn.commit()
    conn.close()
    log.info('User preferences table initialized')

def _get_next_config_version():
    """Return (current max config_version) + 1, or 1 if empty."""
    conn = get_db()
    cur_max = conn.execute(
        'SELECT COALESCE(MAX(config_version),0) FROM user_preferences'
    ).fetchone()[0]
    conn.close()
    return cur_max + 1


def init_vision_db():
    """Create vision_results table for storing inference results & human corrections."""
    conn = get_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS vision_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    image_path TEXT,
                    model_label TEXT,
                    model_score REAL,
                    model_version TEXT,
                    status TEXT,
                    human_corrected_label TEXT,
                    corrected_at TEXT,
                    created_at TEXT
                )''')
    # 第9周新增：用户操作记录（retake / ignore）与操作时间
    for col, col_type in [('user_action', 'TEXT'), ('action_at', 'TEXT'),
                          ('event_key', 'TEXT')]:
        try:
            c.execute(f'ALTER TABLE vision_results ADD COLUMN {col} {col_type}')
        except Exception:
            pass  # 列已存在
    conn.commit()
    conn.close()
    log.info('Vision database initialized')

# ─── 第10周：多源状态追踪 ──────────────────────────────────────

SOURCE_STALE_THRESHOLDS = {
    'sensor': 5,      # 加速度 >5s 过期
    'network': 30,    # 网络 >30s 过期
    'camera': 60,     # 摄像头 >60s 过期
    'gps': 60,        # 位置 >60s 过期
}

SOURCE_LOCATIONS = {
    'sensor':  'ESP32-S3-EYE QMA6100P @ COM4',
    'network': 'ESP32-S3-EYE WiFi @ COM4',
    'camera':  'ESP32-S3-EYE OV2640 @ COM4',
    'gps':     '回放数据-仅供演示（无真实GNSS硬件）',
    'device_inference': 'ESP32-S3-EYE @ COM4',
    # 2026-11-30：ESP-DL 视觉推理必须与「加速度规则推理」分开存。
    # 原实现两者共用 device_inference 键，5 Hz 的加速度推理每秒写 5 次，
    # 会立刻覆盖抓拍时算出的 cat/dog 结果，导致能力表把 label=moving 当成「最近一次视觉推理」。
    'device_vision': 'ESP32-S3-EYE @ COM4 (ESP-DL)',
}

def init_source_states_db():
    """Create source_states table for multi-source state tracking."""
    conn = get_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS source_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_name TEXT NOT NULL UNIQUE,
                    last_observation_time TEXT,
                    last_receive_time TEXT,
                    status TEXT NOT NULL DEFAULT 'not_attempted',
                    latest_value TEXT,
                    source_location TEXT,
                    previous_value TEXT,
                    previous_observation_time TEXT,
                    transmission_status TEXT DEFAULT 'live'
                )''')
    # Week14 migration: add columns if missing
    for col, col_type in [('transmission_status', "TEXT DEFAULT 'live'")]:
        try:
            c.execute(f'ALTER TABLE source_states ADD COLUMN {col} {col_type}')
        except Exception:
            pass
    conn.commit()
    conn.close()

    # Seed default rows for all 4 sources
    _seed_source_states()

def _seed_source_states():
    """Ensure all 4 sources have a row, populated with demo data for GPS."""
    conn = get_db()
    c = conn.cursor()
    for src in ['sensor', 'network', 'camera', 'gps', 'device_inference', 'device_vision']:
        c.execute('INSERT OR IGNORE INTO source_states (source_name, status, source_location) VALUES (?,?,?)',
                  (src, 'not_attempted', SOURCE_LOCATIONS.get(src, '')))
    # GPS: seed with demo replay data so it's visible immediately
    demo_gps_value = json.dumps({'lat': 31.2304, 'lng': 121.4737, 'note': '回放数据-仅供演示'})
    c.execute('''UPDATE source_states SET latest_value=?, status='success',
                 last_observation_time=?, last_receive_time=?
                 WHERE source_name='gps' AND status='not_attempted' ''',
              (demo_gps_value, datetime.now().isoformat(), datetime.now().isoformat()))
    conn.commit()
    conn.close()
    log.info('Source states seeded')

def update_source_state(source_name, status, latest_value, observation_time=None, receive_time=None, transmission_status=None):
    """Thread-safe update of a source state row. observation_time = 原始观测时间."""
    print(f"[DBG] update_source_state source={source_name} obs={observation_time} recv={receive_time} ts_status={transmission_status}")
    try:
        now = receive_time or datetime.now().isoformat()
        obs = observation_time or now
        # Normalize observation_time to parseable ISO format
        try:
            obs = datetime.fromisoformat(obs).isoformat()
        except Exception:
            try:
                obs = datetime.strptime(obs, '%Y-%m-%d %H:%M:%S').isoformat()
            except Exception:
                obs = now
        conn = get_db()
        c = conn.cursor()
        # Preserve previous value if new status is failed and we had a success before
        c.execute('SELECT status, latest_value, last_observation_time FROM source_states WHERE source_name=?', (source_name,))
        row = c.fetchone()
        if row is None:
            # 新来源（如第14周 device_cache）首次出现：插入而不是静默丢弃
            c.execute('''INSERT INTO source_states
                         (source_name, status, latest_value, last_observation_time, last_receive_time, transmission_status)
                         VALUES (?,?,?,?,?,?)''',
                      (source_name, status, latest_value, obs, now, transmission_status))
            conn.commit()
            conn.close()
            return
        prev_val = None
        prev_obs = None
        if row and row[0] == 'success' and status in ('failed', 'no_fix'):
            prev_val = row[1]
            prev_obs = row[2]
        # Build SET clause dynamically for optional transmission_status
        if status in ('failed', 'no_fix') and row and row[0] == 'success':
            # Keep previous success data visible
            if transmission_status:
                c.execute('''UPDATE source_states SET status=?, latest_value=?, last_observation_time=?,
                             last_receive_time=?, previous_value=?, previous_observation_time=?,
                             transmission_status=? WHERE source_name=?''',
                          (status, latest_value, obs, now, prev_val, prev_obs, transmission_status, source_name))
            else:
                c.execute('''UPDATE source_states SET status=?, latest_value=?, last_observation_time=?,
                             last_receive_time=?, previous_value=?, previous_observation_time=?
                             WHERE source_name=?''',
                          (status, latest_value, obs, now, prev_val, prev_obs, source_name))
        else:
            if transmission_status:
                c.execute('''UPDATE source_states SET status=?, latest_value=?,
                             last_observation_time=?, last_receive_time=?, transmission_status=?
                             WHERE source_name=?''',
                          (status, latest_value, obs, now, transmission_status, source_name))
            else:
                c.execute('''UPDATE source_states SET status=?, latest_value=?,
                             last_observation_time=?, last_receive_time=?
                             WHERE source_name=?''',
                          (status, latest_value, obs, now, source_name))
        conn.commit()
        conn.close()
    except Exception as e:
        log.error('update_source_state(%s): %s', source_name, e)

# ─── Helpers ────────────────────────────────────────────────
# 2026-12-10 同步 server/app.py：原 5s 前提是「1s 一轮询」，实测不成立
# （板端轮询间隔 1~10s 抖动，端到端最坏 ~11s），真实采集会被误判 TIMEOUT。
# 放宽到 20s。详见 server/app.py 同一位置的详细注释。
REQUEST_TIMEOUT_S = 20    # 投递窗口：PENDING/RECEIVED 超过 20s 不再投递
REQUEST_EXPIRE_S = 60     # Week15: 任务执行有效期（写入 expire_at）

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


# 设备多久没上报就算"不在线"（与本地版同一口径：90 秒）
DEVICE_STALE_S = 90


def _human_age(sec):
    """秒数说成人话。"""
    if sec is None:
        return '无记录'
    if sec < 90:
        return '%d 秒前' % int(sec)
    if sec < 3600:
        return '%d 分钟前' % int(sec / 60)
    if sec < 86400:
        return '%.1f 小时前' % (sec / 3600.0)
    return '%.1f 天前' % (sec / 86400.0)


def _device_age_s(device_id):
    """设备最近一次上报距今多少秒；没有记录返回 None。

    语音说"重新采集一次"时，设备不在线会白等 10 秒（同步等一个不会来的回执）。
    先量这个，不在线就立刻如实回话。
    """
    try:
        conn = get_db()
        row = conn.execute(
            'SELECT server_time FROM accelerometer '
            'WHERE device_id=? AND data_origin=\'device\' ORDER BY id DESC LIMIT 1',
            (device_id,)
        ).fetchone()
        conn.close()
        if not row or not row['server_time']:
            return None
        ts = time.mktime(time.strptime(row['server_time'], '%Y-%m-%d %H:%M:%S'))
        return max(0.0, time.time() - ts)
    except Exception:
        return None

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
    request_id = data.get('request_id', None) or None   # 空字符串统一成 None
    original_ts = data.get('original_ts', 0)
    retransmit_ts = data.get('retransmit_ts', 0)
    client_status = str(data.get('status', '') or '').upper()
    is_expired_receipt = (client_status == 'EXPIRED')
    server_time = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
    print(f"[DBG-UPLOAD] device_time={repr(device_time)} server_time={server_time} orig_ts={original_ts} retrans_ts={retransmit_ts}")

    # Week14: Determine delivery_status
    delivery_status = 'live'
    if retransmit_ts and retransmit_ts > 0:
        if original_ts and original_ts > 0:
            delay_s = retransmit_ts - original_ts
            if delay_s > 30:
                delivery_status = 'recovered'
                log.info('Upload: detected RECOVERED delivery (delay=%ds)', delay_s)
            else:
                delivery_status = 'live'
        else:
            delivery_status = 'recovered'

    # ── Week15: 幂等 / 过期 / 取消（同一事务内判定，抗并发） ──
    conn = get_db()
    conn.isolation_level = None          # 显式事务控制
    c = conn.cursor()
    c.execute('BEGIN IMMEDIATE')         # 串行化同一 request_id 的并发上传

    late_response = False
    existing_status = None
    if request_id:
        existing = c.execute(
            'SELECT status, expire_at FROM collection_requests WHERE request_id=?',
            (request_id,)
        ).fetchone()
        if existing:
            existing_status = existing['status']

        # ① 已 COMPLETED → 幂等丢弃，直接 200
        if existing_status == 'COMPLETED':
            conn.rollback()
            conn.close()
            log.info('Duplicate upload ignored: request_id=%s already COMPLETED', request_id)
            return jsonify({'status': 'ok', 'duplicate': True, 'server_time': server_time})

        # ② 设备主动上报“任务已过期”：只改状态，不写加速度
        if is_expired_receipt:
            if existing:
                c.execute(
                    '''UPDATE collection_requests SET status='EXPIRED', completed_at=?
                       WHERE request_id=? AND status IN ('PENDING','RECEIVED','TIMEOUT')''',
                    (server_time, request_id)
                )
            conn.commit()
            conn.close()
            log.info('Task expired receipt recorded: request_id=%s (was=%s)',
                     request_id, existing_status or 'UNKNOWN')
            return jsonify({'status': 'ok', 'expired': True, 'server_time': server_time})

        # ②' 命令已过期（expire_at 早于当前时间）→ 控制任务不得执行，原始观测仅留档
        # 修复（2026-11-30）：此前只在 CANCELLED/EXPIRED 状态拦截，PENDING 但已过期的请求仍会被执行
        if existing_status in ('PENDING', 'RECEIVED', 'TIMEOUT'):
            _exp = existing['expire_at']
            try:
                _exp_val = float(_exp) if _exp is not None else 0
            except Exception:
                _exp_val = 0
            if _exp_val and _exp_val < time.time():
                late_response = True
                c.execute(
                    '''UPDATE collection_requests SET status='EXPIRED', completed_at=?
                       WHERE request_id=? AND status IN ('PENDING','RECEIVED','TIMEOUT')''',
                    (server_time, request_id)
                )
                log.info('Expired command response ignored: request_id=%s expire_at=%s (raw only)',
                         request_id, _exp)

        # ③ 已取消/已过期 → 原始数据可留，但推理结果不得覆盖最新状态
        if existing_status in ('CANCELLED', 'EXPIRED'):
            late_response = True
            log.info('Late response ignored: request_id=%s status=%s (raw only)',
                     request_id, existing_status)

    # 数据来源：device=真实设备上传；simulated=测试注入（tools/backfill_fixture.py 等）
    data_origin = str(data.get('data_origin') or '').strip().lower()
    if data_origin not in ('device', 'simulated'):
        data_origin = 'simulated' if data.get('simulated') else 'device'

    # Always insert into accelerometer (Week14: original_ts/retransmit_ts/delivery_status; fix: data_origin)
    try:
        c.execute(
            'INSERT INTO accelerometer (device_id, ax, ay, az, device_time, server_time, original_ts, retransmit_ts, delivery_status, data_origin) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (device_id, ax, ay, az, device_time, server_time, original_ts, retransmit_ts, delivery_status, data_origin)
        )
    except Exception:
        # Fallback: columns may not exist yet
        c.execute(
            'INSERT INTO accelerometer (device_id, ax, ay, az, device_time, server_time) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (device_id, ax, ay, az, device_time, server_time)
        )

    # If request_id present, mark the collection request as COMPLETED (skip if CANCELLED)
    if request_id and not late_response:
        c.execute(
            '''UPDATE collection_requests SET status='COMPLETED', completed_at=?,
               ax=?, ay=?, az=?, device_time=?
               WHERE request_id=? AND status IN ('PENDING','RECEIVED','TIMEOUT')''',
            (server_time, ax, ay, az, device_time, request_id)
        )
        if c.rowcount > 0:
            log.info('Upload: request_id=%s COMPLETED', request_id)

    conn.commit()
    conn.close()
    log.info('Upload: device=%s ax=%.3f ay=%.3f az=%.3f delivery=%s', device_id, ax, ay, az, delivery_status)

    # 第10周：更新传感器源状态（Week14: 带 transmission_status）
    sensor_val = json.dumps({'ax': ax, 'ay': ay, 'az': az})
    update_source_state('sensor', 'success', sensor_val, observation_time=device_time,
                       receive_time=server_time, transmission_status=delivery_status)

    # 网络源：板子成功上传说明网络通
    update_source_state('network', 'success', 'WiFi connected', receive_time=server_time,
                       transmission_status=delivery_status)

    # 第13周：设备端加速度规则推理（CANCELLED/EXPIRED 的迟到数据只写原始数据，不更新推理状态）
    device_inference = data.get('device_inference', None)
    if device_inference and not late_response:
        update_source_state('device_inference', 'success', json.dumps(device_inference),
                           observation_time=device_inference.get('computed_at', server_time),
                           receive_time=server_time, transmission_status=delivery_status)
    elif device_inference and late_response:
        log.info('Upload: request_id=%s is %s, skipping device_inference state update',
                 request_id, existing_status)

    return jsonify({'status': 'ok', 'server_time': server_time})

@app.route('/api/latest')
def latest():
    """Return the most recent record.

    2026-12-14 修：新增 ?origin=device 只取真机行。
    回归/补传演示注入的行 data_origin='simulated'，其 device_time 是伪造的旧时间
    但 id 更大，不过滤就会冒充「最新一条」，把「板子已多久没上报」盖住。
    """
    _check_timeouts()
    origin = (request.args.get('origin') or '').strip()
    sql = ('SELECT device_id, ax, ay, az, device_time, server_time, data_origin '
           'FROM accelerometer ')
    params = ()
    if origin in ('device', 'simulated'):
        sql += 'WHERE data_origin=? '
        params = (origin,)
    sql += 'ORDER BY id DESC LIMIT 1'
    conn = get_db()
    row = conn.execute(sql, params).fetchone()
    conn.close()
    if row:
        return jsonify({
            'device_id': row['device_id'],
            'ax': row['ax'],
            'ay': row['ay'],
            'az': row['az'],
            'device_time': row['device_time'],
            'server_time': row['server_time'],
            'data_origin': row['data_origin'],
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
        'SELECT id, device_id, ax, ay, az, device_time, server_time, '
        'original_ts, retransmit_ts, delivery_status, data_origin '
        'FROM accelerometer ORDER BY id DESC LIMIT ?',
        (count,)
    ).fetchall()
    conn.close()
    result = []
    for r in rows:
        result.append({
            'id': r['id'],
            'device_id': r['device_id'],
            'ax': r['ax'],
            'ay': r['ay'],
            'az': r['az'],
            'device_time': r['device_time'],
            'server_time': r['server_time'],
            'original_ts': r['original_ts'],
            'retransmit_ts': r['retransmit_ts'],
            'delivery_status': r['delivery_status'],
            'data_origin': r['data_origin']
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
    expire_epoch = int(time.time()) + REQUEST_EXPIRE_S

    conn = get_db()
    c = conn.cursor()
    c.execute(
        'INSERT INTO collection_requests (request_id, device_id, status, created_at, expire_at) '
        'VALUES (?, ?, ?, ?, ?)',
        (request_id, device_id, 'PENDING', now_str, expire_epoch)
    )
    conn.commit()
    conn.close()

    log.info('Request created: id=%s device=%s status=PENDING expire_at=%d', request_id, device_id, expire_epoch)
    return jsonify({
        'request_id': request_id,
        'device_id': device_id,
        'status': 'PENDING',
        'created_at': now_str,
        'expire_at': expire_epoch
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
    update_source_state('network', 'success', 'WiFi connected', receive_time=datetime.now().isoformat())

    # 第14周：设备轮询时上报缓存状态（容量/当前/累计丢弃），用于页面"不静默隐藏"
    try:
        c_count = int(request.args.get('cache_count', -1))
        c_cap = int(request.args.get('cache_cap', -1))
        c_drops = int(request.args.get('cache_drops', -1))
        if c_count >= 0:
            cache_info = {
                'count': c_count,
                'capacity': c_cap,
                'drops': c_drops,
                'full': (c_cap > 0 and c_count >= c_cap),
                'device_id': device_id,
            }
            update_source_state('device_cache', 'success',
                                json.dumps(cache_info, ensure_ascii=False),
                                observation_time=datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
                                receive_time=datetime.now().isoformat())
            if c_drops > 0:
                log.warning('DEVICE_CACHE: queue=%d/%d, dropped_total=%d（缓存满丢最旧）',
                            c_count, c_cap, c_drops)
    except Exception as e:
        log.warning('device_cache: 解析缓存状态失败 %s', e)
    conn = get_db()
    c = conn.cursor()
    row = c.execute(
        '''SELECT request_id, device_id, created_at, expire_at, action FROM collection_requests
           WHERE device_id=? AND status='PENDING'
           ORDER BY created_at ASC LIMIT 1''',
        (device_id,)
    ).fetchone()

    if not row:
        conn.close()
        return jsonify({'has_request': False})

    request_id = row['request_id']
    expire_at_val = row['expire_at'] if row['expire_at'] else 0
    c.execute(
        'UPDATE collection_requests SET status=? WHERE request_id=?',
        ('RECEIVED', request_id)
    )
    conn.commit()
    conn.close()

    # Determine action value (handle missing column gracefully)
    try:
        act_val = row['action'] if row['action'] else 'data'
    except (KeyError, IndexError):
        act_val = 'data'

    log.info('Pending request delivered: id=%s device=%s action=%s expire_at=%s', request_id, device_id, act_val, expire_at_val)
    return jsonify({
        'has_request': True,
        'request_id': request_id,
        'action': act_val,
        'expire_at': expire_at_val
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

@app.route('/api/trigger_status', methods=['GET'])
def trigger_status():
    """Return the latest trigger event for frontend display."""
    conn = get_db()
    row = conn.execute(
        'SELECT event_id, device_id, status, created_at, acknowledged_at, cancelled_at '
        'FROM trigger_events ORDER BY created_at DESC LIMIT 1'
    ).fetchone()
    conn.close()

    if not row:
        return jsonify({
            'has_event': False,
            'event_id': '',
            'device_id': '',
            'status': 'IDLE',
            'created_at': '',
            'acknowledged_at': '',
            'cancelled_at': ''
        })

    return jsonify({
        'has_event': True,
        'event_id': row['event_id'],
        'device_id': row['device_id'],
        'status': row['status'],
        'created_at': row['created_at'],
        'acknowledged_at': row['acknowledged_at'],
        'cancelled_at': row['cancelled_at']
    })

# ─── Week 4: NLP Agent ─────────────────────────────────────

VALID_DEVICES = ['group01_esp32s3eye']

# 时间类问法（2026-12-11 新增，本地规则与 LLM 短路共用同一份，避免两处词表走样）
TIME_KW = ('几点', '现在时间', '当前时间', '什么时间', '几号', '日期', '星期几')
# 是否同时还在问数据/要采集 —— 有这些词就不按"问时间"处理
DATA_KW = ('查', '看', '数据', '采集', '测', '最新')
# 拍照类说法（2026-12-11 新增）。
#   起因：实测里用户对着麦克风说的就是"帮我拍一张照片"，识别出了文字，
#   但意图表里没有拍照，回一句"没理解您的意图" —— 看着像语音坏了。
#   不用单字"拍"：会把"拍手""一拍"也吞进来，误触发拍照。
PHOTO_KW = ('拍照', '拍一张', '拍张', '拍个照', '拍一下照', '照一张', '照相', '画面', '拍一张照片')

NLP_TOOLS = [
    {'type':'function','function':{'name':'tool_query_latest','description':'查询指定设备最近一次传感器数据（ax,ay,az）及时间戳','parameters':{'type':'object','properties':{'device_id':{'type':'string','description':'设备ID，如 group01_esp32s3eye'}},'required':['device_id']}}},
    {'type':'function','function':{'name':'tool_request_collection','description':'向指定设备发起一次新的数据采集请求，用于"重新采集""帮我测一下"等意图','parameters':{'type':'object','properties':{'device_id':{'type':'string','description':'设备ID，如 group01_esp32s3eye'}},'required':['device_id']}}}
]

SYSTEM_PROMPT = (
    '你是一个传感器数据查询助手。只使用 tool_query_latest 或 tool_request_collection。'
    'device_id 必须明确，不能说"那个设备"。device_id 只能是 group01_esp32s3eye。'
    '输出严格 JSON：{"intent":"tool_query_latest","device_id":"group01_esp32s3eye","ambiguous":false} '
    '如果模糊则 {"intent":"","device_id":"","ambiguous":true,"message":"请问您要查的是什么设备的数据？"}'
)


def _local_nlp_parse(text):
    """本地规则引擎：关键词匹配解析自然语言。"""
    t = text.lower().strip()

    # 1. 提取 device_id
    fdev = None
    for d in VALID_DEVICES:
        if d.lower() in t:
            fdev = d
            break

    # 2. 越界设备检测
    cids = re.findall(r'(group\d+_?\w*|esp32\w*|device_\w+)', t, re.I)
    for cid in cids:
        if cid.lower() not in [x.lower() for x in VALID_DEVICES]:
            return {'intent':'','device_id':'','ambiguous':False,'rejected':True,
                    'reject_msg':f'⛔ 设备 "{cid}" 不在白名单中。仅支持：{", ".join(VALID_DEVICES)}。'}

    # 3. 歧义检测
    amb = ['那个','这个','东西','它','他','某个','随便','任意']
    if any(w in t for w in amb) and not fdev:
        return {'intent':'','device_id':'','ambiguous':True,
                'message':f'请问您要查的是什么设备的数据？目前支持：{", ".join(VALID_DEVICES)}。'}

    # 4. 意图分类
    qkw = ['查','查看','看','上次','最近','最新','数据','是什么','多少','看看','查询','上一条','记录','状态','显示','读取']
    ckw = ['采集','重新采集','测','测试','帮我测','收集','抓取','上报','发送','重新测','测一下','采一下','采','取样','捕获','capture']

    is_q = any(k in t for k in qkw)
    is_c = any(k in t for k in ckw)
    # 时间类问句（2026-12-11 新增）：实测里"现在几点了"是语音高频句，
    # 原来没有对应意图，识别出文字却回"没理解您的意图"，看着像语音坏了。
    is_t = any(k in t for k in TIME_KW) and not any(k in t for k in DATA_KW)
    is_p = any(k in t for k in PHOTO_KW)

    if is_t:
        # "现在是什么时间"带"是什么"，不先判就会被 qkw 抢成查数据；
        # "查看最新数据的时间"带"数据"，仍然应该走查询。
        intent = 'answer_time'
    elif is_p:
        # 明确说"拍"的时候，哪怕还有"看看"，要的也是画面不是加速度。
        intent = 'capture_photo'
    elif is_c and not is_q:
        intent = 'tool_request_collection'
    elif is_q:
        intent = 'tool_query_latest'
    elif is_c:
        intent = 'tool_request_collection'
    elif fdev:
        intent = 'tool_query_latest'
    else:
        return {'intent':'','device_id':'','ambiguous':True,
                'message':f'抱歉，我没理解您的意图。请问要"查看最新数据"还是"重新采集"？支持：{", ".join(VALID_DEVICES)}。'}

    if not fdev:
        fdev = VALID_DEVICES[0]

    return {'intent':intent,'device_id':fdev,'ambiguous':False,'rejected':False}


def _llm_nlp_parse(text):
    """大模型 API 解析（备用路径）。

    2026-12-11：问时间 / 要拍照的句子先短路回本地规则。
    那两个 tool 都要求 device_id，这类句子没有设备，回来会被白名单拦成
    reject_msg —— 等于答非所问。本地规则判得更准，还省一次 API 往返。
    """
    if any(k in text for k in TIME_KW) and not any(k in text for k in DATA_KW):
        return _local_nlp_parse(text)
    if any(k in text for k in PHOTO_KW):
        return _local_nlp_parse(text)
    try:
        resp = _openai_client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{'role':'system','content':SYSTEM_PROMPT},{'role':'user','content':text}],
            tools=NLP_TOOLS, tool_choice='auto', temperature=0.1, max_tokens=300
        )
        msg = resp.choices[0].message
        if msg.tool_calls:
            tc = msg.tool_calls[0]
            func_name = tc.function.name
            import json as _j
            args = _j.loads(tc.function.arguments) if tc.function.arguments else {}
            did = args.get('device_id','')
            if did not in VALID_DEVICES:
                return {'intent':'','device_id':'','ambiguous':False,'rejected':True,
                        'reject_msg':f'⛔ 设备 "{did}" 不在白名单中。'}
            return {'intent':func_name,'device_id':did,'ambiguous':False,'rejected':False}
        content = (msg.content or '').strip()
        if content.startswith('```'):
            content = re.sub(r'^```(?:json)?\s*','',content)
            content = re.sub(r'\s*```$','',content)
        try:
            import json as _j
            result = _j.loads(content)
        except Exception:
            result = {}
        if result.get('ambiguous'):
            return {'intent':'','device_id':'','ambiguous':True,
                    'message':result.get('message','请问您要查的是什么设备的数据？')}
        did = result.get('device_id','')
        intent = result.get('intent','')
        if did not in VALID_DEVICES:
            return {'intent':'','device_id':'','ambiguous':False,'rejected':True,
                    'reject_msg':f'⛔ 设备 "{did}" 不在白名单中。'}
        if intent not in ('tool_query_latest','tool_request_collection','answer_time','capture_photo'):
            return {'intent':'','device_id':'','ambiguous':True,'message':'抱歉，我没理解您的意图。'}
        return {'intent':intent,'device_id':did,'ambiguous':False,'rejected':False}
    except Exception as e:
        log.warning('LLM API call failed: %s, falling back to local parser', e)
        return _local_nlp_parse(text)


# ─── 本机 ASR（2026-12-12 修正）──────────────────────────────────────────
# 之前这里写死「公网没有本机 Vosk」，并断言"模型 50MB 带不上去"。**这个判断是错的**，
# 而且错在没有量就下结论：
#   · vosk 的 Python 包只是 cffi 包装，真正能力在 libvosk.so（约 25MB）；
#   · 用标准库 ctypes 直接调 C API，就不需要 cffi/_cffi_backend（那才挑 Python 版本）；
#   · 中文小模型 66MB，平台 /data 可写，SFTP 实测 1.2MB/s → 90MB 只要 80 秒。
# 于是公网**真能本地识别**，不依赖出网，也不依赖浏览器连 Google。
#
# 红线：识别不出就如实返回空文本 + 原因，绝不编造。
_HERE_DIR = os.path.dirname(os.path.abspath(__file__))
if _HERE_DIR not in sys.path:
    sys.path.insert(0, _HERE_DIR)

VOSK_SO_PATH = (os.environ.get('VOSK_SO_PATH') or '/data/vosk/libvosk.so').strip()
VOSK_MODEL_DIR_PUB = (os.environ.get('VOSK_MODEL_DIR') or '/data/vosk_model').strip()
os.environ.setdefault('LIBVOSK_PATH', VOSK_SO_PATH)

_ASR_DIR = os.path.join('/tmp', 'egolink_audio')
try:
    os.makedirs(_ASR_DIR, exist_ok=True)
except Exception:
    _ASR_DIR = None

_asr_pub = {'model': None, 'err': None, 'tried': False}
_asr_pub_lock = threading.Lock()


def _resample_pcm16_pub(frames, src_rate, dst_rate):
    """16bit 单声道线性插值重采样（纯标准库，与客户端解耦）。

    为什么必须做：蓝牙耳机走 HFP 常见 8kHz，浏览器 AudioContext 也可能是 44.1k/48k。
    直接把这些数据丢给 16k 模型，识别结果会是乱码 —— 用户只会看到"识别不出来"。
    """
    import array
    arr = array.array('h')
    arr.frombytes(frames)
    if src_rate == dst_rate:
        return frames
    ratio = float(src_rate) / float(dst_rate)
    n_out = int(len(arr) / ratio)
    out = array.array('h')
    for i in range(n_out):
        pos = i * ratio
        i0 = int(pos)
        frac = pos - i0
        a = arr[i0]
        b = arr[i0 + 1] if i0 + 1 < len(arr) else a
        out.append(int(a + (b - a) * frac))
    return out.tobytes()


def _get_asr_pub():
    """懒加载 libvosk + 模型。只加载一次，避免每次请求吃掉 66MB。"""
    with _asr_pub_lock:
        if _asr_pub['tried']:
            return _asr_pub['model'], _asr_pub['err']
        _asr_pub['tried'] = True
        try:
            import vosk_ctypes
            lib, lerr = vosk_ctypes.load()
            if lib is None:
                _asr_pub['err'] = 'libvosk 加载失败: %s' % lerr
                log.error('ASR: %s', _asr_pub['err'])
                return None, _asr_pub['err']
            _asr_pub['model'] = vosk_ctypes.Model(VOSK_MODEL_DIR_PUB)
            _asr_pub['err'] = None
            log.info('ASR: 模型已加载 %s', VOSK_MODEL_DIR_PUB)
        except Exception as e:
            _asr_pub['err'] = '%s: %s' % (type(e).__name__, e)
            log.error('ASR: 加载失败 %s', _asr_pub['err'])
        return _asr_pub['model'], _asr_pub['err']


@app.route('/api/asr', methods=['POST'])
def api_asr():
    """公网语音识别：接收 WAV，返回文本。**不依赖外网，不依赖浏览器连 Google。**

    契约与本机版完全一致（POST 原始 WAV 字节），前端一套代码两种部署都能用。
    """
    import io
    import wave

    raw = request.get_data() if 'audio' not in request.files else request.files['audio'].read()
    if not raw or len(raw) < 44:
        return jsonify({'ok': False, 'error': 'empty_audio',
                        'detail': '没有收到音频数据'}), 400

    model, err = _get_asr_pub()
    if model is None:
        # 如实报"引擎不可用"，不假装识别失败
        return jsonify({'ok': False, 'error': 'asr_unavailable', 'detail': err,
                        'reason': 'vosk-load-failed',
                        'hint': '公网容器内 /data/vosk 或 /data/vosk_model 缺失'}), 503

    t0 = time.time()
    try:
        wf = wave.open(io.BytesIO(raw), 'rb')
        ch, sw, sr, n = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
        frames = wf.readframes(n)
        wf.close()
        if ch != 1 or sw != 2:
            return jsonify({'ok': False, 'error': 'expect_mono16bit',
                            'got': {'channels': ch, 'sampwidth': sw}}), 400
        resampled_from = None
        if sr != 16000:
            resampled_from = sr
            frames = _resample_pcm16_pub(frames, sr, 16000)
            sr = 16000

        import vosk_ctypes
        text, _detail = vosk_ctypes.recognize_pcm16(model, frames, sr)
        el = round(time.time() - t0, 3)
        log.info('ASR(public): %d bytes %.2fs -> %r', len(frames), el, text)
        return jsonify({'ok': bool(text), 'text': text, 'elapsed_s': el,
                        'model': 'vosk-small-cn', 'engine': 'public-vosk',
                        'reason': '' if text else 'empty_text',
                        'resampled_from': resampled_from,
                        'duration_s': round(n / float(resampled_from or sr), 2)})
    except Exception as e:
        log.error('ASR(public): 识别失败 %s', e)
        return jsonify({'ok': False, 'error': 'asr_failed', 'detail': str(e)}), 500


@app.route('/api/asr_status')
def api_asr_status():
    """语音能力自证：真的去加载一次，把结果如实说出来。

    2026-12-12 修正：原来这里写死 local_asr_available=False，
    理由是"平台禁止出网 + 没有 vosk" —— 但本地识别根本不需要出网，
    而 libvosk.so + 模型是能传上去的（已实测上传 89.9MB、SHA256 全一致）。
    写死 False 的结果是：明明能识别的公网页面，页面却告诉用户"本页不支持"。
    """
    model, err = _get_asr_pub()
    return jsonify({
        'local_asr_available': model is not None,
        'reason': 'ok' if model is not None else 'vosk-load-failed',
        'vosk_installed': model is not None,
        'vosk_error': err,
        'lib_path': VOSK_SO_PATH,
        'lib_exists': os.path.isfile(VOSK_SO_PATH),
        'model_dir': VOSK_MODEL_DIR_PUB,
        'model_dir_exists': os.path.isdir(VOSK_MODEL_DIR_PUB),
        'model_loaded': model is not None,
        'load_error': err,
        'egress': 'blocked-by-platform',
        'note': '公网版内置 Vosk，识别在本机完成，不需要浏览器连 Google，也不需要平台出网；'
                '若 local_asr_available=False，说明 /data 下的库或模型没传全。',
    })


@app.route('/api/tts', methods=['POST'])
def api_tts():
    """公网版没有 Windows SAPI，如实返回不可用，由前端退回浏览器 TTS。"""
    return jsonify({
        'ok': False,
        'error': 'tts_unavailable',
        'detail': '公网部署在 Linux 容器内，没有 Windows SAPI；请使用浏览器语音播报',
    }), 503


@app.route('/api/cancel_nlp', methods=['POST'])
def cancel_nlp():
    """取消当前 NLP 任务。前端点击停止或语音说"取消"时调用。"""
    global active_task
    with task_lock:
        rid = active_task.get("request_id")
        log.info('Cancel NLP task: request_id=%s', rid)
        if rid:
            active_task["task_state"] = "cancelled"
            try:
                conn = get_db()
                conn.execute(
                    "UPDATE collection_requests SET status='CANCELLED' WHERE request_id=? AND status IN ('PENDING','RECEIVED')",
                    (rid,)
                )
                conn.commit()
                conn.close()
            except Exception:
                pass
    return jsonify({'success': True, 'reply': '⏹ 已取消，回到空闲状态'})


@app.route('/api/nlp', methods=['POST'])
def nlp_query():
    """自然语言查询入口（支持取消与结果隔离）。"""
    global active_task
    try:
        data = request.get_json()
    except Exception:
        return jsonify({'reply': '⚠️ 请以 JSON 格式发送请求。', 'success': False}), 400

    text = (data.get('text', '') or '').strip()
    if not text:
        return jsonify({'reply': '💬 请输入您的问题。', 'success': False})

    # ── 生成本次任务唯一 request_id ──
    task_request_id = str(uuid.uuid4())[:8] + '_' + str(int(time.time() * 1000))
    with task_lock:
        active_task["request_id"] = task_request_id
        active_task["task_state"] = "executing"
        active_task["start_time"] = time.time()

    def _build_resp(reply, success, tool_used, data=None, reason=None):
        """构建包含 task_state 的响应，实现结果隔离。"""
        with task_lock:
            current_rid = active_task.get("request_id")
            if current_rid == task_request_id and active_task.get("task_state") == "cancelled":
                active_task["request_id"] = None
                active_task["task_state"] = "idle"
                return jsonify({
                    'reply': '⏹ 任务已被用户取消',
                    'success': False, 'tool_used': tool_used,
                    'data': data,
                    'request_id': task_request_id, 'task_state': 'cancelled', 'reason': 'cancelled'
                })
            if current_rid == task_request_id:
                active_task["task_state"] = "completed"
                ts = "completed"
            else:
                ts = "stale"
        return jsonify({
            'reply': reply, 'success': success, 'tool_used': tool_used,
            'data': data, 'request_id': task_request_id, 'task_state': ts, 'reason': reason
        })

    # 解析：【2026-12-14 改成本地规则优先，与本地版保持一致】
    # 公网平台禁止应用出网，_OPENAI_AVAILABLE 实际为 False，这句等价于只走本地规则；
    # 但逻辑保持同一套，避免两边行为分叉。
    result = _local_nlp_parse(text)
    if result.get('ambiguous') and _OPENAI_AVAILABLE:
        _llm = _llm_nlp_parse(text)
        if not _llm.get('ambiguous') and not _llm.get('rejected'):
            log.info('本地规则判不出，LLM 补出意图: %s', _llm.get('intent'))
            result = _llm
        else:
            log.info('LLM 也判不出，保留本地追问: %s', _llm)

    log.info('NLP parse: "%s" -> %s', text[:60], result)

    # 歧义
    if result.get('ambiguous'):
        return _build_resp('🤔 ' + result.get('message', '请问您要查的是什么设备的数据？'), True, None)
    # 拒绝
    if result.get('rejected'):
        return _build_resp(result.get('reject_msg', '请求被拒绝。'), False, None)

    intent = result['intent']
    device_id = result['device_id']

    # ── capture_photo ──
    # 板子领取拍照任务的方式是轮询 collection_requests 里 action='capture' 的 PENDING 行，
    # 所以这里只插一条记录就能让它去拍 —— 不必让 /api/nlp 调那个会阻塞 30s 等图的端点。
    if intent == 'capture_photo':
        rid = _gen_request_id()
        now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
        expire_epoch = int(time.time()) + REQUEST_EXPIRE_S
        try:
            conn = get_db()
            conn.execute(
                'INSERT INTO collection_requests (request_id, device_id, status, created_at, action, expire_at) '
                'VALUES (?,?,?,?,?,?)',
                (rid, device_id, 'PENDING', now_str, 'capture', expire_epoch)
            )
            conn.commit()
            conn.close()
        except Exception as e:
            log.error('NLP capture_photo: 建拍照请求失败: %s', e)
            return _build_resp('⚠️ 拍照请求没建成：' + str(e), False, 'capture_photo', None)
        log.info('NLP capture_photo: 已建拍照请求 request_id=%s device=%s', rid, device_id)
        return _build_resp(
            f'📷 收到，已经让 {device_id} 拍照了。\n'
            f'　设备下一次轮询会领走这个任务（约 3~5 秒出图），'
            f'拍好会出现在「📷 图像采集」页。\n'
            f'　请求号：{rid}',
            True, 'capture_photo',
            {'request_id': rid, 'device_id': device_id},
        )

    # ── answer_time ──
    if intent == 'answer_time':
        now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
        conn = get_db()
        row = conn.execute(
            'SELECT device_id, server_time FROM accelerometer '
            'WHERE data_origin=\'device\' ORDER BY id DESC LIMIT 1'
        ).fetchone()
        conn.close()
        if row:
            _age = _device_age_s(row['device_id'])
            _tail_age = f'（{_human_age(_age)}）' if _age is not None else ''
            tail = (f'\n　📡 最近一次真机采集：{row["device_id"]} @ '
                    f'{row["server_time"]}{_tail_age}')
        else:
            tail = '\n　📡 暂无采集数据'
        return _build_resp(
            f'🕐 现在是 {now_str}（服务器时间）。{tail}',
            True, 'answer_time',
            {'server_time': now_str,
             'last_sample': (row['server_time'] if row else None),
             'device_id': (row['device_id'] if row else None)},
        )

    # ── tool_query_latest ──
    if intent == 'tool_query_latest':
        conn = get_db()
        row = conn.execute(
            'SELECT device_id, ax, ay, az, device_time, server_time '
            'FROM accelerometer WHERE device_id=? AND data_origin=\'device\' '
            'ORDER BY id DESC LIMIT 1',
            (device_id,)
        ).fetchone()
        conn.close()
        if not row:
            return _build_resp(f'📭 设备 {device_id} 暂无数据。', True, 'tool_query_latest', None)
        _age = _device_age_s(device_id)
        _stale = (_age is not None and _age > DEVICE_STALE_S)
        return _build_resp(
            (f'📡 设备 {row["device_id"]} 最新数据'
             + (f'（{_human_age(_age)}，设备当前不在线）' if _stale else '') + '：\n'
             f'　AX={row["ax"]:.2f}　AY={row["ay"]:.2f}　AZ={row["az"]:.2f}\n'
             f'　📅 设备时间：{row["device_time"]}\n'
             f'　⏱ 服务器时间：{row["server_time"]}'),
            True, 'tool_query_latest',
            {'device_id': row['device_id'], 'ax': row['ax'], 'ay': row['ay'],
             'az': row['az'], 'device_time': row['device_time'],
             'server_time': row['server_time'],
             'last_seen_age_s': round(_age, 1) if _age is not None else None}
        )

    # ── tool_request_collection ──
    if intent == 'tool_request_collection':
        request_id = _gen_request_id()
        now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
        expire_epoch = int(time.time()) + REQUEST_EXPIRE_S
        conn = get_db()
        c = conn.cursor()
        c.execute(
            'INSERT INTO collection_requests (request_id, device_id, status, created_at, expire_at) '
            'VALUES (?,?,?,?,?)',
            (request_id, device_id, 'PENDING', now_str, expire_epoch)
        )
        conn.commit()
        conn.close()
        log.info('NLP collection request: id=%s device=%s expire_at=%d',
                 request_id, device_id, expire_epoch)

        # ── 设备不在线：不干等，立刻如实回话（2026-12-14，与本地版一致）──
        _age = _device_age_s(device_id)
        if _age is None or _age > DEVICE_STALE_S:
            return _build_resp(
                (f'📥 已提交采集请求 {request_id}\n'
                 f'　⚠️ 但设备当前不在线：{device_id} 最后一次上报在 {_human_age(_age)}。\n'
                 f'　任务已入队（有效期 {REQUEST_EXPIRE_S}s），设备连上网络后会自己领走，\n'
                 f'　届时页面数据会自动更新。'),
                True, 'tool_request_collection',
                {'request_id': request_id, 'device_online': False,
                 'last_seen_age_s': round(_age, 1) if _age is not None else None},
                reason='device_offline')

        # ── 延迟注入（测试中途取消） ──
        if ENABLE_SLOW_INJECTION:
            log.info('⚠️ Slow injection ENABLED — sleeping 10 seconds')
            for i in range(20):
                with task_lock:
                    if (active_task.get("request_id") == task_request_id and
                            active_task.get("task_state") == "cancelled"):
                        return _cancel_collection(request_id, device_id, task_request_id)
                time.sleep(0.5)
            log.info('Slow injection finished')

        for _ in range(20):  # 10s
            time.sleep(0.5)

            # ── 每次轮询前检查是否被取消 ──
            with task_lock:
                if (active_task.get("request_id") == task_request_id and
                        active_task.get("task_state") == "cancelled"):
                    return _cancel_collection(request_id, device_id, task_request_id)

            conn = get_db()
            row = conn.execute(
                'SELECT * FROM collection_requests WHERE request_id=?', (request_id,)
            ).fetchone()
            conn.close()
            if row and row['status'] == 'COMPLETED':
                return _build_resp(
                    (f'✅ 采集成功！设备 {row["device_id"]} 已上报：\n'
                     f'　AX={row["ax"]:.2f}　AY={row["ay"]:.2f}　AZ={row["az"]:.2f}\n'
                     f'　📅 设备时间：{row["device_time"]}\n'
                     f'　🔖 request_id: {request_id}'),
                    True, 'tool_request_collection',
                    {'request_id': request_id, 'device_id': row['device_id'],
                     'ax': row['ax'], 'ay': row['ay'], 'az': row['az'],
                     'device_time': row['device_time'], 'status': 'COMPLETED'}
                )

        return _build_resp(
            (f'⏰ 设备无响应，采集失败。\n'
             f'　request_id={request_id}\n'
             f'　已等待 10 秒，设备 {device_id} 未上报新数据。请确认硬件在线。'),
            False, 'tool_request_collection',
            {'request_id': request_id, 'device_id': device_id, 'status': 'TIMEOUT'}
        )

    return _build_resp('🤷 未识别的操作。', False) , 400


def _cancel_collection(request_id, device_id, task_request_id):
    """取消采集任务并释放 active_task。"""
    global active_task
    try:
        conn2 = get_db()
        conn2.execute(
            "UPDATE collection_requests SET status='CANCELLED' "
            "WHERE request_id=? AND status IN ('PENDING','RECEIVED')",
            (request_id,)
        )
        conn2.commit()
        conn2.close()
    except Exception:
        pass
    with task_lock:
        active_task["request_id"] = None
        active_task["task_state"] = "idle"
    return jsonify({
        'reply': '⏹ 任务已被用户取消',
        'success': False, 'tool_used': 'tool_request_collection',
        'data': {'request_id': request_id, 'device_id': device_id, 'status': 'CANCELLED'},
        'request_id': task_request_id, 'task_state': 'cancelled', 'reason': 'cancelled'
    })


# ─── Main ──────────────────────────────────────────────────



# ====== Sensor History API (for frontend sensor table) ======

@app.route('/api/sensor_history')
def sensor_history():
    """Return sensor data history for the frontend data table."""
    count = request.args.get('count', 200, type=int)
    if count > 1000:
        count = 1000
    try:
        conn = get_db()
        rows = conn.execute(
            'SELECT id, device_id, ax, ay, az, device_time, server_time, '
            'original_ts, retransmit_ts, delivery_status, data_origin '
            'FROM accelerometer ORDER BY id DESC LIMIT ?',
            (count,)
        ).fetchall()
        conn.close()
        result = []
        for r in rows:
            result.append({
                'id': r['id'],
                'device_id': r['device_id'],
                'ax': r['ax'],
                'ay': r['ay'],
                'az': r['az'],
                'device_time': r['device_time'],
                'server_time': r['server_time'],
                'original_ts': r['original_ts'],
                'retransmit_ts': r['retransmit_ts'],
                'delivery_status': r['delivery_status'],
                'data_origin': r['data_origin']
            })
        result.reverse()
        return jsonify({'success': True, 'data': result})
    except Exception as e:
        log.error('sensor_history error: %s', e)
        return jsonify({'success': False, 'data': [], 'error': str(e)})




# ====== Image History API (for frontend history tab) ======

@app.route('/api/image_history')
def image_history():
    """Return captured image history from DB."""
    import base64, os
    limit = request.args.get('limit', 50, type=int)
    if limit > 100:
        limit = 100
    try:
        conn = get_db()
        rows = conn.execute(
            'SELECT id, filename, source, created_at '
            'FROM captured_images ORDER BY id DESC LIMIT ?',
            (limit,)
        ).fetchall()
        conn.close()
        history = []
        static_dir = os.path.join(os.path.dirname(__file__), 'static')
        # 2026-12-11 修：新拍的图写在 CAPTURE_DIR（平台上是可写的 /data/runtime/captured），
        # 而这里原来只查 static/captured —— 于是「新图明明拍成功了、页面也能看到 latest，
        # 但图片历史里每一条都是 exists=False」，看起来就像"照片被清理掉了"。
        # 真相不是清掉了，是**查错了目录**：写进 A，读的是 B。
        # 现在把 CAPTURE_DIR 排在最前面，static 里那些随包上传的历史图仍能查到。
        _cap = _captured_dir()
        for r in rows:
            # 修复（2026-11-30）：ESP32 实时抓拍存 static/captured/，原实现只查 precaptured_images/，
            # 导致图片历史全部 image=null（页面上"看不了"）。现在按 captured → precaptured → static 根目录依次查找。
            candidates = [
                os.path.join(_cap, r['filename']),                     # 新图：可写目录
                os.path.join(_cap, 'latest.jpg') if r['filename'] == 'latest.jpg' else None,
                os.path.join(static_dir, 'captured', r['filename']),
                os.path.join(static_dir, 'precaptured_images', r['filename']),
                os.path.join(static_dir, r['filename']),
            ]
            candidates = [p for p in candidates if p]
            fpath = next((p for p in candidates if os.path.isfile(p)), None)
            img_b64 = None
            if fpath:
                with open(fpath, 'rb') as f:
                    raw = f.read()
                img_b64 = base64.b64encode(raw).decode('utf-8')
                ext = os.path.splitext(fpath)[1].lower()
                mime_map = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.bmp': 'image/bmp'}
                mime = mime_map.get(ext, 'image/jpeg')
                img_b64 = f'data:{mime};base64,{img_b64}'
            history.append({
                'id': r['id'],
                'image': img_b64,
                'exists': bool(img_b64),
                'filename': r['filename'],
                'source': r['source'],
                'created_at': r['created_at']
            })
        return jsonify({'success': True, 'history': history})
    except Exception as e:
        log.error('image_history error: %s', e)
        return jsonify({'success': False, 'history': [], 'error': str(e)})


# ====== Week 7: Image Capture (Precaptured Only) ======

def _captured_dir():
    """抓拍图到底写哪儿。

    2026-12-11 修。原来这里写死 `os.path.join(os.path.dirname(__file__), 'static', 'captured')`，
    在课程平台上那个目录是**只读**的（应用代码目录挂载为 ro），
    于是板子把图 POST 上来时 `open(fpath,'wb')` 直接抛 OSError → 公网返回 500，
    本机回推图片也就永远失败（实测 `image_failed` +1、`IMG HTTP 500`）。

    这是本轮「公网页拍照拿不到图」的第二层原因：
      第一层：本机压根没把图转发到公网（已在 vps_forward.forward_image_async 补上）；
      第二层：就算转发到了，公网也写不进只读目录（就是这里）。

    解法：环境变量 `CAPTURE_DIR` 优先（server.py 会把它指向可写的 /data/runtime/captured），
    没配时才回落到原来的 static/captured（本机开发时行为完全不变）。
    写不进去就让它如实报错，不伪造成功。
    """
    d = (os.environ.get('CAPTURE_DIR') or '').strip()
    if not d:
        d = os.path.join(os.path.dirname(__file__), 'static', 'captured')
    try:
        os.makedirs(d, exist_ok=True)
    except Exception as _e:
        log.warning('CAPTURE_DIR 创建失败（%s），仍按该路径写入，失败会如实报错', _e)
    return d

@app.route('/api/capture_image', methods=['POST'])
def api_capture_image():
    """
    Dual-channel endpoint:
      - ESP32 uploads binary JPEG (Content-Type: image/jpeg) → save to static/captured/
      - Browser calls (no body / JSON) → create pending capture request, poll for image, return base64
    """
    import base64, os, time
    from datetime import datetime
    log.info('>>> 收到拍照请求！')

    captured_dir = _captured_dir()
    latest_path = os.path.join(captured_dir, 'latest.jpg')

    # ============== Channel 1: ESP32 JPEG upload ==============
    content_type = request.content_type or ''
    if 'image/jpeg' in content_type:
        raw = request.get_data()
        if not raw or len(raw) < 100:
            return jsonify({'success': False, 'error': 'empty or too small image data'}), 400

        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        fname = f'capture_{ts}.jpg'
        fpath = os.path.join(captured_dir, fname)
        with open(fpath, 'wb') as f:
            f.write(raw)
        # Also update latest.jpg for convenient access
        with open(latest_path, 'wb') as f:
            f.write(raw)

        # Update DB
        # 2026-11-30 修复（从 week7_image_capture 回补到合并工程）：
        # 原 week13 合并版本只写 captured_images，不闭环对应的 capture 请求，
        # 导致该请求停在 RECEIVED，5 s 后被 _check_timeouts() 刷成 TIMEOUT ——状态图与统计全错。
        # 固件当前不带 request_id（CAPTURE_SERVER_URL 无 query），故回退到
        # 「该设备最新一条未完成的 capture 请求」。
        rid = (request.args.get('request_id') or request.headers.get('X-Request-Id') or '').strip()
        dev = (request.args.get('device_id') or 'group01_esp32s3eye').strip()
        now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        try:
            conn = get_db()
            conn.execute('INSERT INTO captured_images (filename, source, created_at) VALUES (?,?,?)',
                         (fname, 'esp32_camera', datetime.now().isoformat()))
            if rid:
                cur = conn.execute(
                    "UPDATE collection_requests SET status='COMPLETED', completed_at=? "
                    "WHERE request_id=? AND status IN ('PENDING','RECEIVED')",
                    (now_str, rid)
                )
            else:
                cur = conn.execute(
                    "UPDATE collection_requests SET status='COMPLETED', completed_at=? "
                    "WHERE request_id = ("
                    "    SELECT request_id FROM collection_requests "
                    "    WHERE device_id=? AND action='capture' AND status IN ('PENDING','RECEIVED') "
                    "    ORDER BY created_at DESC, rowid DESC LIMIT 1)",
                    (now_str, dev)
                )
            conn.commit()
            matched = cur.rowcount
            conn.close()
            if matched:
                log.info('Capture: collection_requests COMPLETED (request_id=%s, matched=%d, completed_at=%s)',
                         rid or 'auto:latest_pending_capture', matched, now_str)
            else:
                log.warning('Capture: no PENDING/RECEIVED capture request to complete '
                            '(request_id=%s, device=%s)', rid or 'auto', dev)
        except Exception as e:
            log.error('Capture: failed to record image/request in DB: %s', e)

        log.info('Image saved from ESP32: %s (%d bytes)', fname, len(raw))

        # 第10周：更新摄像头源状态
        update_source_state('camera', 'success', json.dumps({'filename': fname, 'bytes': len(raw)}),
                           receive_time=datetime.now().isoformat())

        # 第13周：目标端推理结果（设备在拍照时现场跑 ESP-DL 模型，随 JPEG 一并回传）
        # 标签语义注意：catdog_mobilenet_v2 的标签是 cat/dog，不是本周场景标签，前端/报告必须标注
        dev_label = (request.args.get('device_label') or '').strip()
        dev_model = (request.args.get('device_model') or '').strip()
        if dev_label and dev_label != 'unknown':
            try:
                dev_score = float(request.args.get('device_score') or 0)
            except Exception:
                dev_score = 0.0
            try:
                dev_ms = int(float(request.args.get('device_ms') or 0))
            except Exception:
                dev_ms = 0
            dev_payload = {
                'label': dev_label,
                'score': dev_score,
                'infer_ms': dev_ms,
                'model': dev_model or 'catdog_mobilenet_v2',
                'framework': 'ESP-DL (esp32-s3, on-device)',
                'label_scope': 'cat/dog —— 非本课程场景标签，仅作"目标端真实推理已接入"的证据',
                'image': fname,
            }
            # 写独立源 device_vision（不用 device_inference，否则会被 5 Hz 加速度规则覆盖）
            update_source_state('device_vision', 'success', json.dumps(dev_payload, ensure_ascii=False),
                                observation_time=datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
                                receive_time=datetime.now().isoformat())
            log.info('DEV_INFER: label=%s score=%.4f ms=%d model=%s (on-device ESP-DL)',
                     dev_label, dev_score, dev_ms, dev_payload['model'])
        elif request.args.get('device_label'):
            log.warning('DEV_INFER: device reported unknown label (model not ready?)')

        return jsonify({'success': True, 'message': 'image saved', 'filename': fname})

    # ============== Channel 2: Browser call ==============
    # 2a. Check if a recent captured image already exists (< 30s old)
    if os.path.isfile(latest_path):
        age = time.time() - os.path.getmtime(latest_path)
        # 2026-12-11 改：原来只要 <30s 就直接返回缓存并**不发起新拍摄**。
        # 后果是：连点两次拍照，第二次永远拿同一张图，还标"非本次采集"——
        # 用户看到的就是「拍照按钮点了没用」。
        # 现改为：只有极短窗口（2s，够挡掉误触双击）才走缓存；
        # 超过 2s 视为用户确实想要新图，正常去让板子拍。
        if age < 2:
            with open(latest_path, 'rb') as f:
                raw = f.read()
            img_b64 = base64.b64encode(raw).decode('utf-8')
            mtime = os.path.getmtime(latest_path)
            captured_at = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))
            # Week7 red-line fix: a cached frame must never be reported as a live capture.
            log.info('Capture: reusing frame from %.1fs ago (double-click guard), not re-shooting', age)
            return jsonify({
                'success': False,
                'error': f'刚拍过（{age:.1f}s 前），本次未重复拍摄。间隔 2s 以上再点即可拍新图',
                'waited_seconds': 0.0,
                'cache_file': 'latest.jpg',
                'source': 'recent_cache',
                'captured_at': captured_at,
                'age_seconds': round(age, 1),
                'image': f'data:image/jpeg;base64,{img_b64}'
            })

    # 2b. No recent image → create a pending capture request for ESP32
    request_id = _gen_request_id()
    device_id = 'group01_esp32s3eye'
    now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
    expire_epoch = int(time.time()) + REQUEST_EXPIRE_S
    try:
        conn = get_db()
        conn.execute(
            'INSERT INTO collection_requests (request_id, device_id, status, created_at, action, expire_at) VALUES (?,?,?,?,?,?)',
            (request_id, device_id, 'PENDING', now_str, 'capture', expire_epoch)
        )
        conn.commit()
        conn.close()
    except Exception as e:
        log.error('Capture: failed to create pending request: %s', e)
        return jsonify({'success': False, 'error': 'db error: ' + str(e)}), 500

    log.info('Capture pending request created: id=%s', request_id)

    # 2c. 等板子把新图传上来
    #
    # 2026-12-11 重写。原来的实现有两个真实缺陷，导致「拍照时好时坏」：
    #
    # 缺陷①：用 `age < 2.0` 猜「是不是新图」。
    #   轮询间隔 0.5s，而板子端一次拍照要 3.3s 左右（capture_and_upload 里含
    #   ESP-DL 推理，日志实测 device_ms=3322/3380）。图片落盘后 mtime 是写盘那一刻，
    #   但板子 POST 到达与 Flask 写文件之间还有延迟；一旦这轮循环错过了 2s 窗口，
    #   这张**刚拍的新图**就被判成「旧图」，于是继续空等 → 30s 超时。
    #   证据：日志里同一次请求出现过 `attempt 17`（等了 8.5s 才看到）和 `attempt 0`，
    #   波动完全来自这个时间窗口猜测。
    #
    # 缺陷②：完全不知道「板子在忙」。
    #   板子固件 main.c:1119 在 `!cache_is_empty()` 时**先串行补传缓存**再处理新请求
    #   （`while (!cache_is_empty())`），每条一次 HTTP。实测缓存峰值 84 条
    #   → 最坏约 40s 内板子根本不理新任务。此时无论等 30s 还是 60s 都白等。
    #
    # 现在的做法：
    #   · 用**请求创建时刻**作为基线，只要 latest.jpg 的 mtime 晚于它就认为是新图；
    #     不再猜 2 秒窗口，也不受轮询相位影响。
    #   · 每轮顺便查一次板子回报的 cache_count；若板子正在补传，就如实告知
    #     "板子正在补传 N 条缓存，请稍候"，而不是让用户对着转圈猜。
    #   · 总等待时长从 30s 提到 45s（覆盖 84 条缓存 × ~0.5s 的最坏排队）。
    started_at = time.time()
    baseline_mtime = 0.0
    if os.path.isfile(latest_path):
        baseline_mtime = os.path.getmtime(latest_path)

    CAPTURE_WAIT_S = 18.0 if os.environ.get('PLATFORM_NO_EGRESS') else 45.0
    # 2026-12-11 修（公网实测）：平台前置 nginx 在约 35 s 就断开长请求，
    # 实测 `POST /api/capture_image` 等 35 s 后拿到的是 **nginx 的 405 HTML 页面**，
    # 不是本应用返回的 JSON —— 用户看到的就是「点了拍照弹一张错误页」。
    # 原值 45 s 在平台上前置网关早就掐断了，等再久也没机会把话说完。
    # 平台侧压到 18 s，保证应用自己先返回一条可读的 JSON（成功或如实超时）。
    deadline = started_at + CAPTURE_WAIT_S
    last_busy_note = ''
    checked_cache = False

    while time.time() < deadline:
        time.sleep(0.4)

        # ── 是否是这次拍的新图 ──
        if os.path.isfile(latest_path):
            mtime = os.path.getmtime(latest_path)
            if mtime > baseline_mtime + 0.001:
                with open(latest_path, 'rb') as f:
                    raw = f.read()
                img_b64 = base64.b64encode(raw).decode('utf-8')
                log.info('Capture: ESP32 image received after %.1fs (size=%d B)',
                         time.time() - started_at, len(raw))
                return jsonify({
                    'success': True,
                    'image': f'data:image/jpeg;base64,{img_b64}',
                    'source': 'esp32_camera',
                    'waited_seconds': round(time.time() - started_at, 1),
                    'bytes': len(raw)
                })

        # ── 板子是否在忙着补传缓存（只查一次，避免刷日志）──
        if not checked_cache and (time.time() - started_at) > 4.0:
            checked_cache = True
            try:
                conn = get_db()
                row = conn.execute(
                    "SELECT latest_value FROM source_states WHERE source_name='device_cache'"
                ).fetchone()
                conn.close()
                if row and row['latest_value']:
                    info = json.loads(row['latest_value'])
                    n = int(info.get('count') or 0)
                    if n > 8:
                        last_busy_note = (
                            '板子正在补传 %d 条离线缓存（每条一次 HTTP，串行），'
                            '新任务要排在它们后面。等待时间会偏长，不是故障。' % n
                        )
                        log.info('Capture: device busy retransmitting %d cached records', n)
            except Exception as e:
                log.warning('Capture: failed to read device_cache state: %s', e)

    # 2d. 超时 —— 如实说明为什么没等到
    waited = round(time.time() - started_at, 1)
    log.warning('Capture timeout: no new image after %.1fs (request_id=%s, busy_note=%s)',
                waited, request_id, last_busy_note or 'none')
    err = 'no images'
    if last_busy_note:
        err = last_busy_note
    if os.environ.get('PLATFORM_NO_EGRESS'):
        # 公网部署没有接板子（平台限制不让应用出网、也不在教室局域网里），
        # 与其让用户以为「再点一次就好」，不如直接说清这一页拍不了新图。
        err = ('本页是公网演示部署，没有接入开发板的实时采集链路，'
               '无法现场拍照；页面里显示的是此前真机采集并已入库的图像。'
               '要现场拍照请在本机 http://127.0.0.1:5000/ 使用')
    return jsonify({
        'success': False,
        'error': err,
        'source': 'timeout',
        'waited_seconds': waited,
        'device_busy_note': last_busy_note or None,
        'hint': ('公网部署无设备在线，请改用本机控制台拍照'
                 if os.environ.get('PLATFORM_NO_EGRESS')
                 else '再点一次通常就好；若反复失败请查看 server\\flask.log')
    }), 404


# ═══════════════════════════════════════════════════════════
# Vision Inference Module（视觉推理模块）
# ═══════════════════════════════════════════════════════════

# 2026-11-27 改造：原实现在 ENABLE_MOCK_VISION=False 时仍调用 _mock_infer()，
# 等于无论怎么配都返回 MOCK-V1。现改为：配置了 VLM_MODEL 且凭据可用 -> 真实模型。
ENABLE_MOCK_VISION = not (bool(VLM_MODEL) and _OPENAI_AVAILABLE)
if ENABLE_MOCK_VISION:
    log.info('VISION: MOCK 模式 | VLM_MODEL=%r openai_ready=%s', VLM_MODEL, _OPENAI_AVAILABLE)
else:
    log.info('VISION: 真实模型 %s | timeout=%ss max_edge=%spx', VLM_MODEL, VLM_TIMEOUT, VLM_MAX_EDGE)
VISION_LABELS = [
    "环境正常", "人员走动", "物体移动", "光照变化",
    "异常闯入", "设备异常", "画面模糊"
]

def _quality_infer(q):
    """浏览器端算出来的「画面可用性」判定（2026-12-14 新增）。

    为什么要它：本部署平台禁止应用出网，云端 VLM 调不到，之前的「视觉推理」
    走的是 _mock_infer() —— random.choice 随机标签 + random.uniform 随机分数。
    那对界面演示够用，但**不是任何计算的结果**，用户问"为什么公网和本地不一样"
    时这就是最直接的那条。

    浏览器拿到的是真实的解码后像素，能算亮度 / 对比度 / 拉普拉斯清晰度。
    这三项足以完成第 8 周的保底任务：**画面可用性 / 遮挡识别**。
    计算发生在浏览器（页面里 analyzeFrameQuality），这里只负责判定与落库口径，
    因此不需要服务器有 PIL / numpy / 模型，也不需要出网。

    注意：score 是算法给出的"可用性把握"，**不是概率、不是正确率**。
    """
    try:
        b = float(q.get('brightness'))
        c = float(q.get('contrast'))
        s = float(q.get('sharpness'))
    except (TypeError, ValueError):
        return None

    def _r(v):
        return round(max(0.0, min(1.0, v)), 4)

    if b < 38:
        return {'label': '画面过暗', 'score': _r(0.55 + (38 - b) / 76.0), 'status': 'success',
                'detail': '平均亮度 %.1f/255，几乎没有可用细节' % b}
    if b > 228:
        return {'label': '画面过曝', 'score': _r(0.55 + (b - 228) / 54.0), 'status': 'success',
                'detail': '平均亮度 %.1f/255，高光溢出' % b}
    if c < 11:
        return {'label': '疑似遮挡', 'score': _r(0.9 - c / 55.0), 'status': 'success',
                'detail': '对比度 %.1f 过低，画面几乎无层次（镜头被挡或对着纯色面）' % c}
    if s < 9:
        return {'label': '画面模糊', 'score': _r(0.6 + (9 - s) / 30.0), 'status': 'uncertain',
                'detail': '清晰度 %.1f 偏低，可能失焦或抖动' % s}
    return {'label': '画面可用', 'score': _r(0.6 + min(0.39, s / 100.0)), 'status': 'success',
            'detail': '亮度 %.1f、对比度 %.1f、清晰度 %.1f 均在正常范围' % (b, c, s)}


def _mock_infer():
    """
    模拟视觉推理。
    约 30% 概率返回低分 (< 0.7) 以演示 uncertain 状态。
    标注 model_version: "MOCK-V1"，严禁冒充真实模型分数。
    """
    label = random.choice(VISION_LABELS)
    # 30% 低分概率 → uncertain 状态
    if random.random() < 0.3:
        score = round(random.uniform(0.30, 0.68), 4)
        status = "uncertain"
    else:
        score = round(random.uniform(0.72, 0.95), 4)
        status = "success"
    return {
        "label": label,
        "score": score,
        "status": status,
        "model_version": "MOCK-V1"
    }



# --- 真实视觉推理（2026-11-27 新增） -------------------------------
VLM_LABELS = ['画面不可用'] + VISION_LABELS

VLM_SYSTEM_PROMPT = (
    '你是设备端视觉助手，只判断这一帧画面能否用于后续读取。'
    '严格输出 JSON，不要解释、不要 Markdown 代码块：'
    '{"label":"<标签>","score":<0到1的小数>,"reason":"<20字以内的依据>"}。'
    'label 只能取：' + '/'.join(VLM_LABELS) + '。'
    '全黑、被遮挡、严重模糊、明显过曝时用「画面不可用」。'
    'score 是你自己的把握程度，不是现实正确率。'
)


def _prepare_image_b64(image_path, max_edge=None):
    # 读取图片并按最长边缩放后转 base64，避免原图过大导致请求超限
    max_edge = max_edge or VLM_MAX_EDGE
    with open(image_path, 'rb') as f:
        raw_bytes = f.read()
    orig_bytes = len(raw_bytes)
    size = None
    try:
        from PIL import Image
        import io as _io
        img = Image.open(_io.BytesIO(raw_bytes))
        if img.mode != 'RGB':
            img = img.convert('RGB')
        w, h = img.size
        scale = min(1.0, float(max_edge) / float(max(w, h)))
        if scale < 1.0:
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        buf = _io.BytesIO()
        img.save(buf, format='JPEG', quality=85)
        raw_bytes = buf.getvalue()
        size = img.size
    except Exception as e:
        log.warning('图片缩放失败(%s)，按原图发送', e)
    return base64.b64encode(raw_bytes).decode('utf-8'), size, orig_bytes, len(raw_bytes)


def _parse_json_block(text):
    # 从模型输出取第一个 JSON 对象，容忍 ```json 包裹或前后多余文字
    if not text:
        return {}
    t = re.sub(r'^```(?:json)?', '', text.strip()).strip()
    t = re.sub(r'```$', '', t).strip()
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r'\{.*\}', t, re.S)
        if not m:
            return {}
        try:
            return json.loads(m.group(0))
        except Exception:
            return {}


def _real_infer(image_path):
    # 调用真实视觉模型做单帧判断；失败抛异常，由调用方记为 failed，不伪造结果
    img_b64, size, orig_bytes, sent_bytes = _prepare_image_b64(image_path)
    t0 = time.time()
    resp = _openai_client.chat.completions.create(
        model=VLM_MODEL,
        messages=[
            {'role': 'system', 'content': VLM_SYSTEM_PROMPT},
            {'role': 'user', 'content': [
                {'type': 'text', 'text': '判断这一帧画面是否可用，并按 JSON 返回。'},
                {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + img_b64}},
            ]},
        ],
        max_tokens=200, temperature=0,
        timeout=VLM_TIMEOUT,
    )
    elapsed = round(time.time() - t0, 2)
    text = (resp.choices[0].message.content or '').strip()
    obj = _parse_json_block(text)
    label = str(obj.get('label', '')).strip()
    if label not in VLM_LABELS:
        label = '未识别'
    try:
        score = float(obj.get('score', 0) or 0)
    except Exception:
        score = 0.0
    score = max(0.0, min(1.0, score))
    status = 'success' if (label != '未识别' and score >= 0.7) else 'uncertain'
    return {
        'label': label, 'score': score, 'status': status,
        'model_version': VLM_MODEL,
        'reason': str(obj.get('reason', ''))[:60],
        'raw_text': text[:200], 'elapsed_s': elapsed,
        'image_size': size, 'image_bytes_orig': orig_bytes,
        'image_bytes_sent': sent_bytes,
        'score_note': '模型自评把握度，未校准，不等于现实正确率',
    }


@app.route('/api/infer_image', methods=['POST'])
def api_infer_image():
    """对最新采集的图片执行推理，返回标签、置信度、状态。"""
    data = request.get_json(silent=True) or {}
    image_id = data.get('image_id')
    log.info('收到推理请求，image_id=%s', image_id)

    # 与 api_capture_image 保持一致的路径：server/static/captured/latest.jpg
    captured_dir = _captured_dir()
    latest_path = os.path.join(captured_dir, 'latest.jpg')
    log.info('推理目标图片路径: %s (exists=%s)', latest_path, os.path.isfile(latest_path))

    if not os.path.isfile(latest_path):
        return jsonify({'success': False, 'error': 'no image available for inference'}), 404

    image_path = latest_path

    # 2026-12-14：浏览器端传上来真实像素指标时，用它做判定（真实计算，不是随机数）。
    # 只在「本来要退回 mock」时才用 —— 有真 VLM 的部署不该被它覆盖。
    _q = data.get('quality')
    _qres = _quality_infer(_q) if (_q and ENABLE_MOCK_VISION) else None

    if _qres:
        _qres['model_version'] = 'browser-quality-v1'
        _qres['source'] = 'browser_near_edge'
        _qres['elapsed_s'] = round(float((data.get('quality') or {}).get('elapsed_s') or 0.0), 3)
        result = _qres
        log.info('Quality infer | label=%s score=%.4f b=%.1f c=%.1f s=%.1f',
                 result['label'], result['score'],
                 float(_q.get('brightness') or 0), float(_q.get('contrast') or 0),
                 float(_q.get('sharpness') or 0))
    elif ENABLE_MOCK_VISION:
        # 2026-12-14：不再返回随机标签 + 随机分数。
        # 没有浏览器端像素指标时，任何"结论"都只能是编的；如实说做不了，比给个随机数强。
        return jsonify({
            'success': False,
            'error': 'no_pixel_metrics',
            'detail': ('视觉推理在浏览器端对真实像素计算亮度/对比度/清晰度；'
                       '本次请求没带 quality 字段，无法给出结论（不会用随机数冒充）。'
                       '请在页面上点「推理」，页面会先算指标再提交。')
        }), 400
    else:
        try:
            result = _real_infer(image_path)
            log.info('VLM infer | model=%s label=%s score=%.4f status=%s %.2fs',
                     result['model_version'], result['label'], result['score'],
                     result['status'], result['elapsed_s'])
        except Exception as e:
            log.error('VLM infer failed: %s', e)
            try:
                conn = get_db()
                conn.execute(
                    'INSERT INTO vision_results (image_path, model_label, model_score, model_version, status, created_at) VALUES (?,?,?,?,?,?)',
                    (image_path, None, None, VLM_MODEL, 'failed', datetime.now().isoformat()))
                conn.commit()
                conn.close()
            except Exception as e2:
                log.error('Failed to record infer failure: %s', e2)
            return jsonify({'success': False, 'error': 'model_infer_failed',
                            'detail': str(e)[:300], 'model_version': VLM_MODEL}), 502

    # 写入 vision_results 表
    try:
        conn = get_db()
        cursor = conn.execute(
            'INSERT INTO vision_results (image_path, model_label, model_score, model_version, status, created_at) VALUES (?,?,?,?,?,?)',
            (image_path, result['label'], result['score'], result['model_version'], result['status'], datetime.now().isoformat())
        )
        result_id = cursor.lastrowid
        conn.commit()
        conn.close()
        result['result_id'] = result_id
    except Exception as e:
        log.error('Failed to save vision result: %s', e)

    result['success'] = True
    result['image_path'] = image_path
    return jsonify(result)


@app.route('/api/record_user_action', methods=['POST'])
def api_record_user_action():
    """记录用户对 uncertain 推理的响应：retake 或 ignore，存入 vision_results"""
    data = request.get_json(silent=True) or {}
    result_id = data.get('result_id')
    action = data.get('action', '').strip()
    if not result_id or action not in ('retake', 'ignore'):
        return jsonify({'success': False, 'error': 'result_id and action (retake/ignore) required'}), 400
    try:
        conn = get_db()
        conn.execute(
            'UPDATE vision_results SET user_action=?, action_at=? WHERE id=?',
            (action, datetime.now().isoformat(), result_id)
        )
        conn.commit()
        conn.close()
        log.info('User action recorded | result_id=%s action=%s', result_id, action)
        # ── 第12周：写入偏好表 ──
        try:
            pconn = get_db()
            pkey = 'event_' + action + '_' + str(result_id)
            pver = _get_next_config_version()
            pconn.execute(
                'INSERT OR REPLACE INTO user_preferences (preference_key,preference_value,created_at,config_version) VALUES (?,?,?,?)',
                (pkey, action, datetime.now().isoformat(), pver))
            pconn.commit()
            pconn.close()
            log.info('Preference recorded: %s=%s ver=%d', pkey, action, pver)
        except Exception as pe:
            log.warning('Preference write failed: %s', pe)
        # ─────────────────────────────
        return jsonify({'success': True, 'action': action, 'result_id': result_id})
    except Exception as e:
        log.error('Failed to record user action: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/correct_label', methods=['POST'])
def api_correct_label():
    """
    人工纠正：接收前端提交的 corrected_label，更新 vision_results 表。
    保存三方对应：image_path / model_label+model_score / human_corrected_label+corrected_at
    """
    data = request.get_json(silent=True) or {}
    result_id = data.get('result_id')
    corrected_label = data.get('corrected_label', '').strip()

    if not result_id or not corrected_label:
        return jsonify({'success': False, 'error': 'result_id and corrected_label are required'}), 400

    try:
        conn = get_db()
        conn.execute(
            'UPDATE vision_results SET human_corrected_label=?, corrected_at=? WHERE id=?',
            (corrected_label, datetime.now().isoformat(), result_id)
        )
        conn.commit()
        conn.close()
        log.info('Label corrected | result_id=%s corrected_label=%s', result_id, corrected_label)
        # ── 第12周：写入偏好表 ──
        try:
            pconn = get_db()
            pkey = 'label_correct_' + str(result_id)
            pver = _get_next_config_version()
            pconn.execute(
                'INSERT OR REPLACE INTO user_preferences (preference_key,preference_value,created_at,config_version) VALUES (?,?,?,?)',
                (pkey, corrected_label, datetime.now().isoformat(), pver))
            pconn.commit()
            pconn.close()
            log.info('Preference recorded: %s=%s ver=%d', pkey, corrected_label, pver)
        except Exception as pe:
            log.warning('Preference write failed: %s', pe)
        # ─────────────────────────────
        return jsonify({'success': True, 'message': 'label corrected', 'result_id': result_id})
    except Exception as e:
        log.error('Failed to correct label: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/vision_history', methods=['GET'])
def api_vision_history():
    """返回最近的视觉推理历史记录（含人工纠正）。"""
    limit = request.args.get('limit', 20, type=int)
    try:
        conn = get_db()
        rows = conn.execute(
            'SELECT * FROM vision_results ORDER BY id DESC LIMIT ?', (limit,)
        ).fetchall()
        conn.close()
        history = []
        for row in rows:
            history.append({
                'id': row['id'],
                'image_path': row['image_path'],
                'model_label': row['model_label'],
                'model_score': row['model_score'],
                'model_version': row['model_version'],
                'status': row['status'],
                'human_corrected_label': row['human_corrected_label'],
                'corrected_at': row['corrected_at'],
                'created_at': row['created_at']
            })
        return jsonify({'success': True, 'history': history})
    except Exception as e:
        log.error('Failed to fetch vision history: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 500


# ═══════════════════════════════════════════════════════════
# 第10周：多源状态追踪 API
# ═══════════════════════════════════════════════════════════

@app.route('/api/source_states', methods=['GET'])
def api_source_states():
    """返回所有数据源的最新状态、数据年龄、补传标记。"""
    try:
        conn = get_db()
        rows = conn.execute('SELECT * FROM source_states ORDER BY source_name').fetchall()
        conn.close()
        now = datetime.now()
        sources = []
        for row in rows:
            name = row['source_name']
            status = row['status'] or 'not_attempted'
            obs_str = row['last_observation_time']
            recv_str = row['last_receive_time']
            latest_val = row['latest_value']
            prev_val = row['previous_value']
            prev_obs = row['previous_observation_time']
            transmission_status = row['transmission_status'] or 'live'

            # Calculate ages
            age_seconds = None
            delay_seconds = None
            if obs_str:
                try:
                    # Try ISO format first, then fallback
                    obs_dt = datetime.fromisoformat(obs_str)
                except Exception:
                    obs_dt = datetime.strptime(obs_str, '%Y-%m-%d %H:%M:%S')
                age_seconds = (now - obs_dt).total_seconds()
            if obs_str and recv_str:
                try:
                    obs_dt = datetime.fromisoformat(obs_str)
                except Exception:
                    obs_dt = datetime.strptime(obs_str, '%Y-%m-%d %H:%M:%S')
                try:
                    recv_dt = datetime.fromisoformat(recv_str)
                except Exception:
                    recv_dt = datetime.strptime(recv_str, '%Y-%m-%d %H:%M:%S')
                delay_seconds = (recv_dt - obs_dt).total_seconds()

            # Check stale
            threshold = SOURCE_STALE_THRESHOLDS.get(name, 60)
            is_stale = age_seconds is not None and age_seconds > threshold
            if is_stale and status == 'success':
                status = 'stale'

            # Parse latest_value as JSON if possible
            val_parsed = latest_val
            if latest_val:
                try:
                    val_parsed = json.loads(latest_val)
                except Exception:
                    pass

            # Parse previous_value
            prev_parsed = None
            prev_age = None
            if prev_val:
                try:
                    prev_parsed = json.loads(prev_val)
                except Exception:
                    prev_parsed = prev_val
                if prev_obs:
                    try:
                        prev_dt = datetime.fromisoformat(prev_obs)
                    except Exception:
                        prev_dt = datetime.strptime(prev_obs, '%Y-%m-%d %H:%M:%S')
                    prev_age = (now - prev_dt).total_seconds()

            sources.append({
                'source_name': name,
                'status': status,
                'latest_value': val_parsed,
                'source_location': row['source_location'] or '',
                'age_seconds': round(age_seconds, 1) if age_seconds is not None else None,
                'delay_seconds': round(delay_seconds, 1) if delay_seconds is not None else None,
                'is_stale': is_stale,
                # Week14: is_delayed now derived from transmission_status, not raw delay
                'is_delayed': (transmission_status == 'recovered'),
                'transmission_status': transmission_status,
                'observation_time': obs_str,
                'previous_value': prev_parsed,
                'previous_age': round(prev_age, 1) if prev_age is not None else None,
            })

        return jsonify({'success': True, 'sources': sources})
    except Exception as e:
        log.error('api_source_states failed: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/simulate_no_fix', methods=['POST'])
def api_simulate_no_fix():
    """模拟 GNSS no_fix：位置源标记为 no_fix（无有效解 ≠ 故障），保留旧坐标。"""
    update_source_state('gps', 'no_fix', '无有效解，非故障',
                       observation_time=datetime.now().isoformat())
    return jsonify({'success': True, 'message': 'GPS set to no_fix'})


# ═══════════════════════════════════════════════════════════
# 第11周：上下文解释引擎 (Context Engine)
# ═══════════════════════════════════════════════════════════

RULES_VERSION = "v1.0"
MOVING_THRESHOLD = 0.5          # |accel_magnitude(g) - 1.0| > 0.5 → 可能在移动（设备单位为 g）
STALE_THRESHOLD_SECONDS = 60    # 源数据超过此时间视为过期


@app.route('/api/context', methods=['GET'])
def api_context():
    """三层结构：原始观测 → 派生状态 → 交互决策"""
    import math
    conn = get_db()
    rows = conn.execute('SELECT * FROM source_states ORDER BY source_name').fetchall()
    conn.close()
    now = datetime.now()

    # ── 第一层：原始观测 (raw_observations) ──
    raw = {}
    for r in rows:
        name = r['source_name']
        val = None
        if r['latest_value']:
            try:
                val = json.loads(r['latest_value'])
            except Exception:
                val = r['latest_value']
        obs_str = r['last_observation_time']
        obs_dt = None
        if obs_str:
            try:
                obs_dt = datetime.fromisoformat(obs_str)
            except Exception:
                try:
                    obs_dt = datetime.strptime(obs_str, '%Y-%m-%d %H:%M:%S')
                except Exception:
                    pass
        age = (now - obs_dt).total_seconds() if obs_dt else None
        raw[name] = {
            'status': r['status'] or 'not_attempted',
            'value': val,
            'age_seconds': round(age, 1) if age is not None else None,
            'source_location': r['source_location'] or '',
            'observation_time': obs_str,   # 2026-10-29 批1改动3：源的原始观测时间（不再用 now 冒充）
        }

    # ── 第二层：派生状态 (derived_states) ──
    derived = {}
    sensor = raw.get('sensor', {})
    sensor_val = sensor.get('value') or {}
    ax = float(sensor_val.get('ax', 0)) if isinstance(sensor_val, dict) else 0.0
    ay = float(sensor_val.get('ay', 0)) if isinstance(sensor_val, dict) else 0.0
    az = float(sensor_val.get('az', 0)) if isinstance(sensor_val, dict) else 0.0
    mag = math.sqrt(ax * ax + ay * ay + az * az)
    # 2026-10-29 批1改动1b：单位换算为 g（设备上报 g；本板静止实测模长≈1.3）
    mag_g = mag if mag <= 4.0 else mag / 9.80665
    derived['is_moving'] = '可能在移动' if abs(mag_g - 1.0) > MOVING_THRESHOLD else '静止'
    derived['accel_magnitude'] = round(mag_g, 3)
    gps = raw.get('gps', {})
    derived['position_trustworthy'] = (
        gps.get('status') == 'success' and
        gps.get('age_seconds') is not None and
        gps.get('age_seconds') < STALE_THRESHOLD_SECONDS
    )
    cam = raw.get('camera', {})
    derived['camera_usable'] = (
        cam.get('status') == 'success' and
        cam.get('age_seconds') is not None and
        cam.get('age_seconds') < STALE_THRESHOLD_SECONDS
    )

    # ── 第三层：交互决策 (interaction) ──
    def t_fmt(dt_obj):
        return dt_obj.strftime('%H:%M:%S') if dt_obj else ''

    def src_time(src):
        """2026-10-29 批1改动3：取源的原始观测时间，解析失败返回空串（绝不回退到 now）"""
        s = (src or {}).get('observation_time')
        if not s:
            return ''
        try:
            return datetime.fromisoformat(s).strftime('%H:%M:%S')
        except Exception:
            try:
                return datetime.strptime(s, '%Y-%m-%d %H:%M:%S').strftime('%H:%M:%S')
            except Exception:
                return ''

    known_facts = []
    uncertain_items = []

    # -- 加速度已知事实（规则推断）--
    sensor_age = sensor.get('age_seconds')
    if sensor_age is not None:
        fact_text = '当前可能静止' if derived['is_moving'] == '静止' else '当前可能在移动'
        known_facts.append({'fact': fact_text, 'source': '规则推断', 'observed_at': src_time(sensor)})

    # -- 网络已知事实 --
    net = raw.get('network', {})
    net_age = net.get('age_seconds')
    if net.get('status') == 'success' and net_age is not None and net_age < STALE_THRESHOLD_SECONDS:
        known_facts.append({'fact': '网络连接正常', 'source': '网络连接', 'observed_at': src_time(net)})

    # -- 位置处理 --
    gps_val = gps.get('value') or {}
    gps_age = gps.get('age_seconds')
    if derived.get('position_trustworthy'):
        lat = gps_val.get('lat', '?') if isinstance(gps_val, dict) else '?'
        lng = gps_val.get('lng', '?') if isinstance(gps_val, dict) else '?'
        known_facts.append({
            'fact': f'当前位置 lat={lat} lng={lng}',
            'source': f'位置GPS [{gps.get("source_location", "")}]',
            'observed_at': src_time(gps),
        })
    elif gps_val and isinstance(gps_val, dict) and (gps_val.get('lat') is not None) and gps_age is not None:
        lat = gps_val.get('lat', '?')
        lng = gps_val.get('lng', '?')
        min_ago = max(1, int(gps_age / 60))
        known_facts.append({
            'fact': f'上次报告位置是 lat={lat} lng={lng}（{min_ago}分钟前）',
            'source': f'位置GPS [{gps.get("source_location", "")}]',
            'observed_at': src_time(gps),
        })
        uncertain_items.append({
            'item': '当前位置',
            'reason': f'位置源上次报告在{min_ago}分钟前，已过期',
        })
    elif gps.get('status') in ('failed', 'no_fix'):
        uncertain_items.append({'item': '当前位置', 'reason': 'GPS 无有效解，非故障'})
    else:
        uncertain_items.append({'item': '当前位置', 'reason': '位置不可用'})

    # -- 摄像头处理（遮挡时绝不出危险/紧急）--
    cam_val = cam.get('value') or {}
    if derived.get('camera_usable'):
        fname = cam_val.get('filename', 'unknown') if isinstance(cam_val, dict) else 'unknown'
        known_facts.append({'fact': f'摄像头可用，最后采集 {fname}', 'source': '摄像头', 'observed_at': src_time(cam)})
    elif cam.get('status') == 'not_attempted':
        uncertain_items.append({'item': '画面内容', 'reason': '摄像头未启动'})
    else:
        uncertain_items.append({'item': '画面内容', 'reason': '画面不可用'})

    # -- 追问 --
    question = None
    if uncertain_items:
        items = [u['item'] for u in uncertain_items]
        question = f'需要确认：{"，".join(items)}。需要我重新采集吗？'

    return jsonify({
        'success': True,
        'raw_observations': raw,
        'derived_states': derived,
        'interaction': {
            'known_facts': known_facts,
            'uncertain_items': uncertain_items,
            'question': question,
            'rule_version': RULES_VERSION,
        },
    })


# ═══════════════════════════════════════════════════════════
# 第12周：用户偏好管理 (User Preferences)
# ═══════════════════════════════════════════════════════════

@app.route('/api/check_preference', methods=['GET'])
def api_check_preference():
    """检查某个 preference_key 是否存在且未过期。返回 {preference_exists, preference_value}."""
    key = request.args.get('key', '').strip()
    if not key:
        return jsonify({'preference_exists': False, 'error': 'missing key'})
    try:
        conn = get_db()
        row = conn.execute(
            'SELECT preference_value, expires_at FROM user_preferences WHERE preference_key=?',
            (key,)
        ).fetchone()
        conn.close()
        if row:
            expires = row['expires_at']
            now = datetime.now().isoformat()
            if expires is None or expires > now:
                return jsonify({'preference_exists': True, 'preference_value': row['preference_value']})
        return jsonify({'preference_exists': False})
    except Exception as e:
        return jsonify({'preference_exists': False, 'error': str(e)}), 500


@app.route('/api/preference', methods=['POST'])
def api_preference():
    """写入偏好：{key, value, duration?}。duration 秒数或 null=永久."""
    data = request.get_json(silent=True) or {}
    key = (data.get('key') or '').strip()
    value = (data.get('value') or 'ignore').strip()
    duration = data.get('duration')  # None = 永久, 数字 = 秒数
    if not key:
        return jsonify({'success': False, 'error': 'key required'}), 400
    try:
        now = datetime.now().isoformat()
        expires_at = None
        if duration is not None:
            try:
                secs = int(duration)
                from datetime import timedelta
                expires_at = (datetime.now() + timedelta(seconds=secs)).isoformat()
            except Exception:
                pass
        conn = get_db()
        ver = _get_next_config_version()
        conn.execute(
            'INSERT OR REPLACE INTO user_preferences (preference_key,preference_value,created_at,expires_at,config_version) VALUES (?,?,?,?,?)',
            (key, value, now, expires_at, ver))
        conn.commit()
        conn.close()
        log.info('Preference set: %s=%s expires=%s ver=%d', key, value, expires_at, ver)
        return jsonify({'success': True, 'key': key, 'value': value, 'config_version': ver})
    except Exception as e:
        log.error('Failed to set preference: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/preferences', methods=['GET'])
def api_preferences():
    """返回所有当前偏好及版本号."""
    try:
        conn = get_db()
        rows = conn.execute(
            'SELECT preference_key,preference_value,created_at,expires_at,config_version FROM user_preferences ORDER BY id DESC'
        ).fetchall()
        conn.close()
        prefs = [{'key': r['preference_key'], 'value': r['preference_value'],
                  'created_at': r['created_at'], 'expires_at': r['expires_at'],
                  'config_version': r['config_version']} for r in rows]
        ver = prefs[0]['config_version'] if prefs else 1
        return jsonify({'success': True, 'preferences': prefs, 'config_version': ver})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/preferences/reset', methods=['POST'])
def api_preferences_reset():
    """一键恢复默认：删除所有偏好，config_version+1."""
    try:
        conn = get_db()
        old_ver = conn.execute('SELECT COALESCE(MAX(config_version),0) FROM user_preferences').fetchone()[0]
        conn.execute('DELETE FROM user_preferences')
        new_ver = old_ver + 1
        conn.execute(
            'INSERT INTO user_preferences (preference_key,preference_value,created_at,config_version) VALUES (?,?,?,?)',
            ('_RESET_', 'reset', datetime.now().isoformat(), new_ver))
        conn.commit()
        conn.close()
        log.info('Preferences reset: old_ver=%d new_ver=%d', old_ver, new_ver)
        return jsonify({'success': True, 'config_version': new_ver, 'message': '已恢复默认'})
    except Exception as e:
        log.error('Failed to reset preferences: %s', e)
        return jsonify({'success': False, 'error': str(e)}), 500


# ═══════════════════════════════════════════════════════════
# 第13周：能力注册表 & 本地推理 & 云回退
# ═══════════════════════════════════════════════════════════

# ─── 离线检测 ───────────────────────────────────────────────
OFFLINE_MODE = False
OFFLINE_REASON = ""  # "no_api_key" / "network_unreachable" / ""

# 2026-12-11：能力表要按运行态如实派生，这里先声明本部署的真实底牌。
#   · 公网版没有 Windows SAPI，/api/tts 固定 503 —— 不能把「语音播报」标 available。
#   · 公网版没有 Vosk（容器里缺包、模型也没上传）—— 语音识别要标不可用。
TTS_AVAILABLE = False
VOSK_MODEL_DIR = (os.environ.get('VOSK_MODEL_DIR') or '').strip()
ENABLE_CLOUD_INFER = os.environ.get('ENABLE_CLOUD_INFER', 'true').strip().lower() == 'true'

def check_offline_status():
    """仅检查配置（不 ping 外网），外网可达性由实际 API 调用失败来判定。"""
    global OFFLINE_MODE, OFFLINE_REASON
    if not ENABLE_CLOUD_INFER:
        OFFLINE_MODE = True
        OFFLINE_REASON = "no_api_key"
        log.info('Offline mode: ENABLE_CLOUD_INFER=False — using local inference only')
        return OFFLINE_MODE
    if not _OPENAI_AVAILABLE:
        OFFLINE_MODE = True
        OFFLINE_REASON = "no_api_key"
        log.info('Offline mode: API key not configured — using local inference only')
        return OFFLINE_MODE
    # 曾经因网络不通进入离线，但尚未重试成功 → 保持离线标志，等 api_infer() 中实际调用成功来恢复
    return OFFLINE_MODE

# 启动时检测一次（仅检查配置）
check_offline_status()

# ─── 能力注册表 ──────────────────────────────────────────────
capabilities = [
    {
        "name": "传感器采集",
        "location": "device",
        "offline_available": True,
        "status": "available",
        "note": "ESP32-S3-EYE QMA6100P @ COM4"
    },
    {
        "name": "视觉推理",
        "location": "near_edge",
        "offline_available": True,
        "status": "available",
        "note": "本周指「画面可用性判定」：由近端边缘规则/云端模型完成；"
                "设备端视觉模型（ESP-DL cat/dog）已接入但标签非课程场景标签，见下一行"
    },
    {
        "name": "设备端加速度规则推理",
        "location": "device",
        "offline_available": True,
        "status": "available",
        "note": "ESP32-S3-EYE QMA6100P 直接计算"
    },
    {
        "name": "目标端视觉推理（ESP-DL）",
        "location": "device",
        "offline_available": True,
        "status": "not_attempted",
        "note": "ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；"
                "标签集 cat/dog，非本课程场景标签，仅作「目标端真实推理已接入」证据"
    },
    {
        "name": "离线缓存补传",
        "location": "device",
        "offline_available": True,
        "status": "available",
        "note": "ESP32-S3-EYE 断网时缓存≤20条，恢复后按采集顺序补传"
    },
    {
        "name": "NLP意图解析",
        "location": "near_edge",
        "offline_available": True,
        "status": "available",
        "note": "本地规则引擎"
    },
    {
        "name": "语音识别",
        "location": "near_edge",
        "offline_available": True,
        "status": "not_attempted",
        "note": "按 /api/asr_status 的实际结果派生"
    },
    {
        "name": "语音播报",
        "location": "near_edge",
        "offline_available": True,
        "status": "available",
        "note": "Web Speech API"
    },
    {
        "name": "云端大模型推理",
        "location": "cloud",
        "offline_available": False,
        "status": "fallback" if OFFLINE_MODE else "available",
        "note": "需外网，未配置时回退本地"
    }
]

@app.route('/api/capabilities', methods=['GET'])
def api_capabilities():
    # 第13周：目标端推理状态从 source_states 里实时读取（有没有真的在设备上跑过）
    dev_info = None
    try:
        conn = get_db()
        row = conn.execute(
            "SELECT latest_value, last_observation_time, status FROM source_states "
            "WHERE source_name='device_vision'").fetchone()
        conn.close()
        # 只有「真的跑过一次」才算：种子行是 status=not_attempted / latest_value=NULL，
        # 不能因为表里有行就报 available（否则会显示「最近一次：None（None）」）。
        if row and row['latest_value'] and (row['status'] or '') == 'success':
            dev_info = {
                'latest_value': row['latest_value'],
                'observation_time': row['last_observation_time'],
                'status': row['status'],
            }
    except Exception as e:
        log.warning('capabilities: 读取 device_vision 失败 %s', e)
    for cap in capabilities:
        if cap["name"] == "云端大模型推理":
            cap["status"] = "fallback" if OFFLINE_MODE else "available"
        if cap["name"] == "目标端视觉推理（ESP-DL）":
            if dev_info:
                cap["status"] = "available"
                cap["note"] = ("ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；"
                               "最近一次：%s（%s）；标签集 cat/dog，非本课程场景标签，"
                               "仅作「目标端真实推理已接入」证据"
                               % (str(dev_info.get('latest_value'))[:120], dev_info.get('observation_time')))
            else:
                cap["status"] = "not_attempted"
                cap["note"] = ("ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；"
                               "尚未收到过板端视觉推理结果（device_vision 无有效记录）；"
                               "标签集 cat/dog，非本课程场景标签")
    # ── 2026-12-11 修：这三项原来是**硬写 available**，与实际运行态不符 ──────────
    #   公网页于是宣称「视觉推理可用」「语音播报可用」，
    #   而实测：视觉是 MOCK-V1 随机标签、/api/tts 直接 503、/api/asr_status 报不可用。
    #   把不可用的能力标成 available，就是"写出来的实现"，不是真实可用。
    #   这里改为按运行态派生，宁可显示"不可用"，也不虚报。
    for cap in capabilities:
        if cap["name"] == "视觉推理":
            # 2026-12-14：从「MOCK-V1 随机数」改成浏览器端真实像素计算。
            # 平台禁止出网，云端 VLM 到不了；但浏览器手里有解码后的真实像素，
            # 亮度/对比度/拉普拉斯清晰度足以完成第8周保底任务（画面可用性/遮挡识别）。
            cap["status"] = "available"
            cap["note"] = ("画面可用性判定（browser-quality-v1）：由浏览器对真实像素计算"
                           "亮度均值 / 灰度标准差 / 拉普拉斯清晰度，输出 "
                           "画面可用·过暗·过曝·模糊·疑似遮挡。不联网、不需要模型，"
                           "也不返回随机数。前端与本机是同一份实现，因此两边结论一致。")
        if cap["name"] == "语音识别":
            # 2026-12-12：原来这里用 `import vosk` 判断，公网**必然**失败
            # （容器里没有 pip 装的 vosk 包；我们改成用 ctypes 直接调 libvosk.so），
            # 结果能力表永远显示"不可用"——而实际上已经从 /data 加载成功了。
            # 判断方式必须和真实加载路径一致，否则能力表就是假的。
            _asr_model, _asr_err = _get_asr_pub()
            if _asr_model is not None:
                cap["status"] = "available"
                cap["note"] = ("服务端 Vosk 离线识别（/data/vosk + /data/vosk_model），"
                               "不联网、不依赖浏览器麦克风；"
                               "可按住说话（需安全上下文）或选择音频文件识别")
            else:
                cap["status"] = "unavailable"
                cap["note"] = ("服务端识别引擎加载失败：%s；可退回浏览器 "
                               "SpeechRecognition（需能连在线语音服务）"
                               % (_asr_err or '未知原因'))
        if cap["name"] == "语音播报":
            # 2026-12-14 改：原来只要服务器 /api/tts 不可用就标 fallback/不可用，
            # 但页面播报是**浏览器优先**（window.speechSynthesis 直接在本机发声，
            # 完全不经过服务器）。用户看到「不可用」会以为公网没有播报能力，
            # 实际按下后是有声音的。这里改为按真实链路标注，并写清声音从哪来。
            cap["status"] = "available"
            cap["note"] = ("页面播报由浏览器 Web Speech 直接在本机合成发声（不经服务器，因此不需要平台出网）；"
                           "服务器自建的 /api/tts 在本容器内不可用（Linux 无 SAPI），仅作本地部署的兜底；"
                           "浏览器没有中文语音包时不出声，状态栏会如实说明。"
                           "本地与公网用的是同一份页面，播报行为一致。")
    # 取本机对外地址：**不能用 request.host** ——
    # miniweb 的 _Request 没有 host 属性（Flask 才有），会直接 AttributeError 500。
    # 这里从 Host 头里取，并且大小写不敏感（不同客户端写法不一）。
    _host = ''
    try:
        for _k, _v in (request.headers or {}).items():
            if str(_k).lower() == 'host':
                _host = str(_v).strip()
                break
    except Exception:
        _host = ''
    return jsonify({
        "success": True,
        "offline_mode": OFFLINE_MODE,
        "capabilities": capabilities,
        "runtime_locations": [
            # 2026-12-12 修：原来这里写死 "Flask @ 10.1.41.43:5000"，
            # 而这个页面是部署在平台容器里的 —— 那句话在本机是真的，在公网是假的。
            # 运行位置是课程明确要求如实标注的项（第13周验收），不能糊。
            {"name": "设备端", "detail": "ESP32-S3-EYE（Wi-Fi 上传；在线状态见多源状态）", "icon": "📟"},
            {"name": "服务端", "detail": "%s · 平台容器（纯标准库服务，识别引擎同机）"
                                        % (_host or '课程 VPS 平台'), "icon": "🖥️"},
            {"name": "云端模型", "detail": "平台禁止应用出网，本次部署不可达", "icon": "☁️"}
        ]
    })


@app.route('/api/local_infer', methods=['POST'])
def api_local_infer():
    """读取 source_states 表做规则推理，不传图像。"""
    try:
        conn = get_db()
        rows = conn.execute(
            'SELECT source_name, status, last_observation_time, latest_value FROM source_states'
        ).fetchall()
        conn.close()
        now = datetime.now()
        camera_age = None
        camera_status = None
        accelerometer_value = None
        for row in rows:
            name = row['source_name']
            status = row['status'] or 'not_attempted'
            obs_str = row['last_observation_time']
            latest_val = row['latest_value']
            if name == 'camera':
                camera_status = status
                if obs_str:
                    try:
                        obs_dt = datetime.fromisoformat(obs_str)
                    except Exception:
                        obs_dt = datetime.strptime(obs_str, '%Y-%m-%d %H:%M:%S')
                    camera_age = (now - obs_dt).total_seconds()
            if name == 'sensor' and latest_val:
                try:
                    accelerometer_value = json.loads(latest_val)
                except Exception:
                    pass
        if camera_status in (None, 'not_attempted', 'failed') or \
           (camera_age is not None and camera_age > 60):
            return jsonify({
                "success": True, "label": "画面不可用", "score": 0.0,
                "status": "uncertain", "source": "local_near_edge",
                "location_note": "近端边缘验证，目标设备验收待补",
                "detail": "摄像头数据过期或不可用"
            })
        if accelerometer_value and isinstance(accelerometer_value, dict):
            ax = float(accelerometer_value.get('ax', 0))
            ay = float(accelerometer_value.get('ay', 0))
            az = float(accelerometer_value.get('az', 0))
            mag = math.sqrt(ax*ax + ay*ay + az*az)
            # 2026-10-29 批1改动1：设备上报单位为 g（本板静止实测模长 1.31~1.34，含未校准偏置），
            # 原实现与 9.81 比较，静止时 |1.31-9.81|=8.5 > 2.0 → 恒判「可能在移动」。
            mag_g = mag if mag <= 4.0 else mag / 9.80665
            if abs(mag_g - 1.0) > 0.5:
                return jsonify({
                    "success": True, "label": "可能在移动",
                    "score": round(1.0 - min(abs(mag_g - 1.0) / 1.5, 1.0), 4),
                    "status": "success", "source": "local_near_edge",
                    "score_note": "本地规则固定分，非模型输出，未校准",
                    "location_note": "近端边缘验证，目标设备验收待补",
                    "detail": "加速度模长={:.2f}g（静止基准 1.0g）".format(mag_g)
                })
        return jsonify({
            "success": True, "label": "环境正常", "score": 0.85,
            "status": "success", "source": "local_near_edge",
            "score_note": "本地规则固定分，非模型输出，未校准",
            "location_note": "近端边缘验证，目标设备验收待补",
            "detail": "传感器与摄像头状态正常"
        })
    except Exception as e:
        log.error('local_infer failed: %s', e)
        return jsonify({
            "success": False, "error": str(e), "source": "local_near_edge",
            "label": "推理失败", "status": "uncertain"
        }), 500


def _latest_event_key():
    """第9/13周：事件指纹（图片内容哈希），同一画面重放用于去重。"""
    try:
        p = os.path.join(_captured_dir(), 'latest.jpg')
        if os.path.isfile(p):
            with open(p, 'rb') as f:
                return 'evt_' + hashlib.sha256(f.read()).hexdigest()[:16]
    except Exception:
        pass
    return None


def _record_vision_result(label, score, model_version, status, source=None):
    """把 /api/infer 的结果落库（vision_results），返回 (result_id, event_key)。
    修复（2026-11-30）：/api/infer 原实现不写库、不返回 result_id，
    导致页面"推理成功"后点"人工纠正"提示"请先执行推理"。"""
    try:
        image_path = os.path.join(_captured_dir(), 'latest.jpg')
        ev = _latest_event_key()
        conn = get_db()
        cur = conn.execute(
            'INSERT INTO vision_results (image_path, model_label, model_score, model_version, status, event_key, created_at) '
            'VALUES (?,?,?,?,?,?,?)',
            (image_path, label, score, model_version, status, ev, datetime.now().isoformat()))
        rid = cur.lastrowid
        conn.commit()
        conn.close()
        return rid, ev
    except Exception as e:
        log.error('record vision result failed: %s', e)
        return None, None


def _finalize_infer(payload):
    """给 /api/infer 的所有返回路径统一补 result_id / event_key，供人工纠正与去重使用。"""
    if not isinstance(payload, dict):
        return jsonify(payload)
    rid, ev = _record_vision_result(payload.get('label'), payload.get('score'),
                                    payload.get('model_version') or payload.get('source'),
                                    payload.get('status'), payload.get('source'))
    if rid:
        payload['result_id'] = rid
        payload['event_key'] = ev
    return jsonify(payload)


@app.route('/api/infer', methods=['POST'])
def api_infer():
    """云优先+本地回退推理。不预检外网，仅在真实调用失败时标记离线；成功时自动恢复。
    2026-11-30 修复：前端"边缘推理"按钮语义应为**近端边缘（本地规则）**，
    原来无条件先走云端（实测 24~60s 才返回），用户看到的是"卡住/推理不了"。
    现支持 body {"mode":"edge"} → 直接本地规则推理，不依赖外网、毫秒级返回。
    """
    global OFFLINE_MODE, OFFLINE_REASON
    _body = request.get_json(silent=True) or {}
    if str(_body.get('mode', '')).lower() == 'edge':
        log.info('Edge infer requested → local near-edge rules (no cloud call)')
        resp = api_local_infer()
        try:
            payload = resp[0].get_json() if isinstance(resp, tuple) else resp.get_json()
            if isinstance(payload, dict):
                payload['location_note'] = '近端边缘（本地规则，非云端 VLM 模型）'
                payload['mode'] = 'edge'
                return _finalize_infer(payload)
        except Exception:
            pass
        return resp
    if not _OPENAI_AVAILABLE:
        OFFLINE_REASON = "no_api_key"
        log.info('API key not configured — using local inference only')
        payload = api_local_infer().get_json()
        payload['location_note'] = '近端边缘（本地规则，无云端 Key）'
        payload['mode'] = 'local'
        return _finalize_infer(payload)
    # 有 API Key：始终尝试云调用（即使上次失败），成功则自动恢复
    try:
        import base64 as _b64
        latest_path = os.path.join(_captured_dir(), 'latest.jpg')
        if os.path.isfile(latest_path):
            _t0 = time.time()
            img_b64, _sz, _orig, _sent = _prepare_image_b64(latest_path)
            resp = _openai_client.chat.completions.create(
                timeout=min(30.0, float(VLM_TIMEOUT or 120)),
                model=VLM_MODEL,
                messages=[{
                    "role": "system",
                    "content": VLM_SYSTEM_PROMPT
                }, {"role": "user", "content": [
                    # 2026-11-27 修复：原实现只发了文字，图片虽已编码却从未放进请求，
                    # 等于让模型凭空描述一张看不到的图。这里按 OpenAI 兼容的多模态格式传 data URI。
                    {"type": "image_url",
                     "image_url": {"url": "data:image/jpeg;base64," + img_b64}},
                    {"type": "text", "text": "描述这张图片内容"}
                ]}],
                max_tokens=80, temperature=0.3
            )
            raw = resp.choices[0].message.content.strip()
            log.info('Cloud infer raw: %s', raw)
            # 2026-11-27 修复：原实现解析失败时默认 label=环境正常 / score=0.85，
            # 等于把「模型没按格式回答」伪造成一次高置信成功。现改为如实标记未识别。
            parsed = _parse_json_block(raw)
            label = str(parsed.get('label', '')).strip()
            if label not in VLM_LABELS:
                label = '未识别'
            try:
                score = float(parsed.get('score', 0) or 0)
            except Exception:
                score = 0.0
            score = max(0.0, min(1.0, score))
            # 云调用成功 → 恢复在线状态
            OFFLINE_MODE = False
            OFFLINE_REASON = ""
            return _finalize_infer({
                "success": True, "label": label, "score": round(score, 4),
                "status": "success" if (label != '未识别' and score >= 0.7) else "uncertain",
                "source": "cloud", "location_note": "云端视觉模型推理（" + VLM_MODEL + "）",
                "model_version": VLM_MODEL,
                "reason": str(parsed.get('reason', ''))[:60],
                "raw_text": raw[:200],
                "elapsed_s": round(time.time() - _t0, 2),
                "score_note": "模型自评把握度，未校准，不等于现实正确率"
            })
    except Exception as e:
        log.warning('Cloud inference failed, fallback to local: %s', e)
        OFFLINE_MODE = True
        OFFLINE_REASON = "network_unreachable"
    log.info('Using local inference (near_edge)')
    payload = api_local_infer().get_json()
    payload['location_note'] = '近端边缘（云端不可用，自动回退本地规则）'
    payload['mode'] = 'local_fallback'
    payload['offline_fallback'] = True
    return _finalize_infer(payload)


@app.route('/api/offline_status', methods=['GET'])
def api_offline_status():
    # 不调 check_offline_status，直接读全局变量
    banner = ""
    if OFFLINE_MODE:
        if OFFLINE_REASON in ("no_api_key", ""):
            banner = "云端大模型不可用：已切换至本地安全推理"
        else:
            banner = "网络离线：云端大模型不可用，已切换至本地安全推理"
    # 第14周：附带设备缓存状态（页面据此提示"缓存满/已丢弃 N 条"）
    cache = None
    try:
        conn = get_db()
        row = conn.execute(
            "SELECT latest_value, last_receive_time FROM source_states WHERE source_name='device_cache'").fetchone()
        conn.close()
        if row and row['latest_value']:
            try:
                cache = json.loads(row['latest_value'])
            except Exception:
                cache = None
            if cache is not None:
                cache['receive_time'] = row['last_receive_time']
    except Exception:
        cache = None
    # 第14周：远端已接收累计条数（用于"本地已保存/远端待接收"双重状态）
    server_received = None
    try:
        conn2 = get_db()
        server_received = conn2.execute('SELECT COUNT(*) FROM accelerometer').fetchone()[0]
        conn2.close()
    except Exception:
        server_received = None
    if cache and cache.get('drops', 0) > 0:
        warn = "⚠️ 设备缓存已满：已丢弃 %d 条最旧观测（本地缓存 %s/%s）" % (
            cache.get('drops', 0), cache.get('count'), cache.get('capacity'))
        banner = (banner + " | " + warn) if banner else warn
    return jsonify({"offline_mode": OFFLINE_MODE, "cloud_available": not OFFLINE_MODE,
                    "banner_text": banner, "device_cache": cache,
                    "server_received": server_received})


if __name__ == '__main__':
    init_db()
    init_vision_db()
    init_source_states_db()
    init_user_preferences_db()
    # 2026-10-29 批1改动0：端口参数化，默认 5000，避免与已占用端口冲突时无法另起实例
    _port = int(os.environ.get('PORT', '5000'))
    log.info('Starting sensor dashboard on http://0.0.0.0:%d', _port)
    app.run(host='0.0.0.0', port=_port, debug=False, threaded=True)
