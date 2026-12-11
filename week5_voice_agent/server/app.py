from flask import Flask, request, jsonify, render_template
import sqlite3
import time
import os
import logging
import random
import re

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
                    cancelled_at TEXT
                )''')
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

    if is_c and not is_q:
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
    """大模型 API 解析（备用路径）。"""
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
        if intent not in ('tool_query_latest','tool_request_collection'):
            return {'intent':'','device_id':'','ambiguous':True,'message':'抱歉，我没理解您的意图。'}
        return {'intent':intent,'device_id':did,'ambiguous':False,'rejected':False}
    except Exception as e:
        log.warning('LLM API call failed: %s, falling back to local parser', e)
        return _local_nlp_parse(text)


@app.route('/api/nlp', methods=['POST'])
def nlp_query():
    """自然语言查询入口。"""
    try:
        data = request.get_json()
    except Exception:
        return jsonify({'reply': '⚠️ 请以 JSON 格式发送请求。', 'success': False}), 400

    text = (data.get('text', '') or '').strip()
    if not text:
        return jsonify({'reply': '💬 请输入您的问题。', 'success': False})

    # 解析
    if _OPENAI_AVAILABLE:
        result = _llm_nlp_parse(text)
    else:
        result = _local_nlp_parse(text)

    log.info('NLP parse: "%s" -> %s', text[:60], result)

    # 歧义
    if result.get('ambiguous'):
        return jsonify({'reply': '🤔 ' + result.get('message', '请问您要查的是什么设备的数据？'),
                        'success': True, 'tool_used': None})
    # 拒绝
    if result.get('rejected'):
        return jsonify({'reply': result.get('reject_msg', '请求被拒绝。'),
                        'success': False, 'tool_used': None})

    intent = result['intent']
    device_id = result['device_id']

    # ── tool_query_latest ──
    if intent == 'tool_query_latest':
        conn = get_db()
        row = conn.execute(
            'SELECT device_id, ax, ay, az, device_time, server_time '
            'FROM accelerometer WHERE device_id=? ORDER BY id DESC LIMIT 1',
            (device_id,)
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({'reply': f'📭 设备 {device_id} 暂无数据。', 'success': True,
                            'tool_used': 'tool_query_latest', 'data': None})
        return jsonify({
            'reply': (f'📡 设备 {row["device_id"]} 最新数据：\n'
                      f'　AX={row["ax"]:.2f}　AY={row["ay"]:.2f}　AZ={row["az"]:.2f}\n'
                      f'　📅 设备时间：{row["device_time"]}\n'
                      f'　⏱ 服务器时间：{row["server_time"]}'),
            'success': True, 'tool_used': 'tool_query_latest',
            'data': {'device_id': row['device_id'], 'ax': row['ax'], 'ay': row['ay'],
                     'az': row['az'], 'device_time': row['device_time'],
                     'server_time': row['server_time']}
        })

    # ── tool_request_collection ──
    if intent == 'tool_request_collection':
        request_id = _gen_request_id()
        now_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
        conn = get_db()
        c = conn.cursor()
        c.execute(
            'INSERT INTO collection_requests (request_id, device_id, status, created_at) '
            'VALUES (?,?,?,?)',
            (request_id, device_id, 'PENDING', now_str)
        )
        conn.commit()
        conn.close()
        log.info('NLP collection request: id=%s device=%s', request_id, device_id)

        for _ in range(20):  # 10s
            time.sleep(0.5)
            conn = get_db()
            row = conn.execute(
                'SELECT * FROM collection_requests WHERE request_id=?', (request_id,)
            ).fetchone()
            conn.close()
            if row and row['status'] == 'COMPLETED':
                return jsonify({
                    'reply': (f'✅ 采集成功！设备 {row["device_id"]} 已上报：\n'
                              f'　AX={row["ax"]:.2f}　AY={row["ay"]:.2f}　AZ={row["az"]:.2f}\n'
                              f'　📅 设备时间：{row["device_time"]}\n'
                              f'　🔖 request_id: {request_id}'),
                    'success': True, 'tool_used': 'tool_request_collection',
                    'data': {'request_id': request_id, 'device_id': row['device_id'],
                             'ax': row['ax'], 'ay': row['ay'], 'az': row['az'],
                             'device_time': row['device_time'], 'status': 'COMPLETED'}
                })

        return jsonify({
            'reply': (f'⏰ 设备无响应，采集失败。\n'
                      f'　request_id={request_id}\n'
                      f'　已等待 10 秒，设备 {device_id} 未上报新数据。请确认硬件在线。'),
            'success': False, 'tool_used': 'tool_request_collection',
            'data': {'request_id': request_id, 'device_id': device_id, 'status': 'TIMEOUT'}
        })

    return jsonify({'reply': '🤷 未识别的操作。', 'success': False}), 400


# ─── 第5周：真实音频链路（本机 Vosk ASR + Windows SAPI TTS）──────────
# 运行位置：本机服务器（识别与合成都在本机，不依赖外网）。
# 浏览器只负责采集 PCM 并上传 WAV，以及播放服务器合成的 wav。
import io
import wave
import threading
import hashlib
import json as _json
import subprocess

VOSK_MODEL_DIR = (os.environ.get('VOSK_MODEL_DIR') or r'D:\lesson\models\vosk-model-small-cn-0.22').strip()
TTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'tts')
AUDIO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'audio')
os.makedirs(TTS_DIR, exist_ok=True)
os.makedirs(AUDIO_DIR, exist_ok=True)

_asr_state = {'model': None, 'err': None, 'lock': threading.Lock()}


def _get_asr():
    """懒加载 Vosk 模型（首次识别会慢几秒）。返回 (model, err)。"""
    if _asr_state['model'] is not None:
        return _asr_state['model'], None
    with _asr_state['lock']:
        if _asr_state['model'] is not None:
            return _asr_state['model'], None
        try:
            from vosk import Model
            if not os.path.isdir(VOSK_MODEL_DIR):
                raise RuntimeError('Vosk 模型目录不存在: %s' % VOSK_MODEL_DIR)
            _asr_state['model'] = Model(VOSK_MODEL_DIR)
            log.info('ASR: Vosk 模型已加载 %s', VOSK_MODEL_DIR)
            return _asr_state['model'], None
        except Exception as e:
            _asr_state['err'] = str(e)
            log.error('ASR: 模型加载失败 %s', e)
            return None, str(e)


def _sapi_tts_fallback(text, fpath):
    """pyttsx3 失败时用 PowerShell + System.Speech 兜底。文本经 UTF-8 临时文件传递，避免引号问题。"""
    txt_path = fpath + '.txt'
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(text)
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.SetOutputToWaveFile('%s'); "
        "$t = Get-Content -Raw -Encoding UTF8 '%s'; "
        "$s.Speak($t); $s.Dispose()" % (fpath.replace("'", "''"), txt_path.replace("'", "''"))
    )
    try:
        subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps],
                       check=True, capture_output=True, timeout=60)
    finally:
        try:
            os.remove(txt_path)
        except Exception:
            pass


def _resample_pcm16(frames, src_rate, dst_rate):
    """16-bit 单声道 PCM 线性插值重采样。纯标准库（struct/array），不引入 numpy。

    用途：蓝牙耳机（HFP 常见 8k）等非 16k 输入在送进 Vosk 前统一到 16k。
    用线性插值而非简单抽点：抽点会丢高频且长度算不准，识别率明显变差。
    """
    import array
    if src_rate == dst_rate or not frames:
        return frames
    src = array.array('h')
    src.frombytes(frames[:len(frames) - (len(frames) % 2)])
    n_src = len(src)
    if n_src == 0:
        return frames
    ratio = float(dst_rate) / float(src_rate)
    n_dst = int(n_src * ratio)
    if n_dst <= 0:
        return frames
    out = array.array('h', bytes(n_dst * 2))
    for i in range(n_dst):
        pos = i / ratio
        i0 = int(pos)
        if i0 >= n_src - 1:
            out[i] = src[n_src - 1]
            continue
        frac = pos - i0
        v = src[i0] * (1.0 - frac) + src[i0 + 1] * frac
        iv = int(v)
        out[i] = 32767 if iv > 32767 else (-32768 if iv < -32768 else iv)
    return out.tobytes()


@app.route('/api/asr', methods=['POST'])
def api_asr():
    """接收 16 kHz / 16 bit / 单声道 WAV，返回识别文本与耗时。

    2026-12-11 更新：现在也接受非 16k 输入（服务端会重采样），
    但**仍要求单声道 16bit** —— 那是 Vosk 的硬约束，改不了。
    """
    raw = None
    if 'audio' in request.files:
        raw = request.files['audio'].read()
    else:
        raw = request.get_data()
    if not raw or len(raw) < 44:
        return jsonify({'ok': False, 'error': 'empty audio'}), 400

    # 存一份原始录音，便于复核（也作为“真实音频输入”的证据）
    try:
        fn = 'asr_%s.wav' % time.strftime('%Y%m%d_%H%M%S')
        with open(os.path.join(AUDIO_DIR, fn), 'wb') as f:
            f.write(raw)
    except Exception:
        fn = None

    model, err = _get_asr()
    if model is None:
        return jsonify({'ok': False, 'error': 'asr_unavailable', 'detail': err}), 503

    t0 = time.time()
    try:
        wf = wave.open(io.BytesIO(raw), 'rb')
        ch, sw, sr, n = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
        frames = wf.readframes(n)
        wf.close()
        if ch != 1 or sw != 2:
            return jsonify({'ok': False, 'error': 'expect_mono16bit', 'got': {'channels': ch, 'sampwidth': sw}}), 400
        # 2026-12-11 改为「服务端兜底重采样」，不再一遇到非 16k 就 400 拒绝。
        # 原来这里是 `if sr != 16000: return 400 expect_16k`。
        # 前端已改成上传前重采样到 16k，但这一层必须能自保：
        #   · 蓝牙耳机走 HFP，设备侧就是 8k；
        #   · 万一前端老版本/别的客户端直接传 8k，400 只会让用户看到"识别失败"，
        #     根本不知道是采样率问题。
        # 现在：非 16k 就在服务端线性插值到 16k，并在响应里如实回报 resampled_from，
        # 不假装"本来就是 16k"。
        resampled_from = None
        if sr != 16000:
            resampled_from = sr
            frames = _resample_pcm16(frames, sr, 16000)
            log.info('ASR: 输入 %dHz，已重采样到 16000Hz 再识别', sr)
            sr = 16000
        import vosk
        rec = vosk.KaldiRecognizer(model, sr)
        rec.AcceptWaveform(frames)
        res = _json.loads(rec.FinalResult())
        text = (res.get('text') or '').replace(' ', '')
        el = round(time.time() - t0, 3)
        log.info('ASR: %d bytes %.1fs -> %r', len(frames), el, text)
        return jsonify({'ok': bool(text), 'text': text, 'elapsed_s': el,
                        'model': 'vosk-small-cn', 'saved': fn,
                        'reason': '' if text else 'empty_text',
                        # 如实回报是否重采样过：不把"我替你转过了"说成"本来就是 16k"
                        'resampled_from': resampled_from,
                        'duration_s': round(n / float(resampled_from or sr), 2)})
    except Exception as e:
        log.error('ASR: 识别失败 %s', e)
        return jsonify({'ok': False, 'error': 'asr_failed', 'detail': str(e)}), 500


@app.route('/api/tts', methods=['POST'])
def api_tts():
    """文本 -> 本机合成 wav（Windows SAPI，中文优先），返回可播放 URL。"""
    data = request.get_json(silent=True) or {}
    text = (data.get('text') or '').strip()
    if not text:
        return jsonify({'ok': False, 'error': 'empty text'}), 400
    # 播报前清洗：去掉 emoji / 换行 / 多余空白（SAPI 读 emoji 会卡）
    import re as _re
    text = _re.sub(r'[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]+', '', text)
    text = _re.sub(r'\s+', ' ', text).strip()
    text = text[:220]
    if not text:
        return jsonify({'ok': False, 'error': 'empty_after_clean'}), 400
    fname = 'tts_%s.wav' % hashlib.md5(text.encode('utf-8')).hexdigest()[:12]
    fpath = os.path.join(TTS_DIR, fname)
    t0 = time.time()
    try:
        if not os.path.exists(fpath) or os.path.getsize(fpath) < 1000:
            made = False
            try:
                import pyttsx3
                eng = pyttsx3.init()
                for v in eng.getProperty('voices') or []:
                    name = '%s %s' % (getattr(v, 'id', ''), getattr(v, 'name', ''))
                    if 'zh' in name.lower() or 'huihui' in name.lower() or 'chinese' in name.lower():
                        eng.setProperty('voice', v.id)
                        break
                eng.setProperty('rate', 165)
                eng.save_to_file(text, fpath)
                eng.runAndWait()
                made = os.path.exists(fpath) and os.path.getsize(fpath) > 1000
            except Exception as e:
                log.warning('TTS: pyttsx3 失败 %s，改用 SAPI 兜底', e)
            if not made:
                _sapi_tts_fallback(text, fpath)
        el = round(time.time() - t0, 3)
        log.info('TTS: %r -> %s (%.2fs)', text[:30], fname, el)
        return jsonify({'ok': True, 'url': '/static/tts/' + fname, 'text': text,
                        'elapsed_s': el, 'engine': 'sapi-zh'})
    except Exception as e:
        log.error('TTS: 合成失败 %s', e)
        return jsonify({'ok': False, 'error': 'tts_failed', 'detail': str(e)}), 503


# ─── Main ──────────────────────────────────────────────────
if __name__ == '__main__':
    init_db()
    log.info('Starting sensor dashboard on http://0.0.0.0:5000')
    app.run(host='0.0.0.0', port=5000, debug=False)
