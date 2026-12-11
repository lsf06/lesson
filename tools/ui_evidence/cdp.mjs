/**
 * cdp.mjs - 极简 Chrome DevTools Protocol 客户端（零 npm 依赖）
 *
 * 只用 Node 内置能力：child_process / fetch / WebSocket(Node>=22) / fs。
 * 负责：启动 headless Chrome、建立 browser 级 WebSocket、创建/关闭 tab、发送命令、订阅事件。
 */
import { spawn } from 'node:child_process';
import { request as httpRequest } from './http.mjs';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export const CHROME_CANDIDATES = [
  process.env.CHROME_PATH,
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
].filter(Boolean);

export function findChrome() {
  for (const p of CHROME_CANDIDATES) {
    try { if (fs.existsSync(p)) return p; } catch { /* ignore */ }
  }
  throw new Error('找不到 Chrome，请用环境变量 CHROME_PATH 指定可执行文件路径');
}

/** CDP 连接：把 id->Promise 的收发和事件分发包一层 */
export class CDP {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 0;
    this.pending = new Map();
    this.handlers = new Map(); // key: "<sessionId>|<method>" 或 "<any>|<method>"
  }

  static async connect(url, { timeoutMs = 20000 } = {}) {
    const ws = new WebSocket(url);
    await new Promise((resolve, reject) => {
      const t = setTimeout(() => reject(new Error('WebSocket open timeout: ' + url)), timeoutMs);
      ws.addEventListener('open', () => { clearTimeout(t); resolve(); }, { once: true });
      ws.addEventListener('error', (e) => { clearTimeout(t); reject(new Error('WebSocket error: ' + (e.message || 'unknown'))); }, { once: true });
    });
    const client = new CDP(ws);
    ws.addEventListener('message', (ev) => client._onMessage(ev.data));
    ws.addEventListener('close', () => {
      for (const p of client.pending.values()) p.reject(new Error('CDP socket closed'));
      client.pending.clear();
    });
    return client;
  }

  _onMessage(raw) {
    let msg;
    try { msg = JSON.parse(typeof raw === 'string' ? raw : Buffer.from(raw).toString('utf8')); } catch { return; }
    if (msg.id !== undefined) {
      const p = this.pending.get(msg.id);
      if (!p) return;
      this.pending.delete(msg.id);
      if (msg.error) p.reject(new Error('CDP ' + msg.method + ': ' + msg.error.message));
      else p.resolve(msg.result);
      return;
    }
    this._emit('<any>|' + msg.method, msg.params, msg.sessionId);
    if (msg.sessionId) this._emit(msg.sessionId + '|' + msg.method, msg.params, msg.sessionId);
  }

  _emit(key, params, sessionId) {
    const list = this.handlers.get(key);
    if (!list) return;
    for (const h of list) { try { h(params, sessionId); } catch { /* 事件回调异常不打断主流程 */ } }
  }

  on(method, handler, sessionId) {
    const key = (sessionId || '<any>') + '|' + method;
    if (!this.handlers.has(key)) this.handlers.set(key, []);
    this.handlers.get(key).push(handler);
    return () => {
      const l = this.handlers.get(key) || [];
      const i = l.indexOf(handler);
      if (i >= 0) l.splice(i, 1);
    };
  }

  send(method, params = {}, sessionId, { timeoutMs = 180000 } = {}) {
    const id = ++this.nextId;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this.pending.has(id)) { this.pending.delete(id); reject(new Error('CDP timeout: ' + method)); }
      }, timeoutMs);
      this.pending.set(id, {
        resolve: (v) => { clearTimeout(timer); resolve(v); },
        reject: (e) => { clearTimeout(timer); reject(e); },
      });
      try { this.ws.send(JSON.stringify(payload)); } catch (e) { this.pending.delete(id); clearTimeout(timer); reject(e); }
    });
  }

  close() { try { this.ws.close(); } catch { /* ignore */ } }
}

export async function portInUse(port) {
  const { connect } = await import('node:net');
  return new Promise((resolve) => {
    const s = connect({ host: '127.0.0.1', port, timeout: 500 });
    s.on('connect', () => { s.destroy(); resolve(true); });
    s.on('timeout', () => { s.destroy(); resolve(false); });
    s.on('error', () => resolve(false));
  });
}

/** 启动 Chrome 并返回 {chrome, browser, version, stop()}
 *
 * extraArgs: 追加给 Chrome 的参数。需要麦克风/摄像头时用：
 *   launchChrome({ extraArgs: [
 *     '--use-fake-ui-for-media-stream',      // 自动答应权限提示
 *     '--use-fake-device-for-media-stream',  // 提供假设备（否则 getUserMedia 直接 NotFoundError）
 *   ]})
 * 不加这两项，headless Chrome 里 getUserMedia 会以 NotFoundError 失败 ——
 * 而很多页面的兜底逻辑会因此静默切到别的链路，测出来的结论就是假的。
 *
 * headless=false：有头模式。**语音识别必须用有头模式验证。**
 * 实测（2026-12-11）：headless=new 下 SpeechRecognition 即使拿到合法音频，
 * 也只回调 start → audiostart → audioend → error(no-speech) 就结束，
 * 根本不上报识别结果；同样条件换有头模式才可能出文本。
 * 若用 headless 的 no-speech 去断言「浏览器识别坏了」，就是拿工具限制当功能缺陷。
 */
export async function launchChrome({ basePort = 9333, width = 1440, height = 1000, verbose = false, extraArgs = [], headless = true } = {}) {
  const exe = findChrome();
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ui-evidence-chrome-'));
  let port = 0;
  for (let p = basePort; p < basePort + 40; p++) {
    if (!(await portInUse(p))) { port = p; break; }
  }
  if (!port) throw new Error('找不到空闲的 remote-debugging 端口 (' + basePort + '..' + (basePort + 39) + ')');

  const args = [
    ...(headless ? ['--headless=new'] : []),
    '--disable-gpu', '--no-sandbox', '--no-first-run', '--no-default-browser-check',
    '--remote-allow-origins=*', '--disable-extensions', '--disable-background-networking', '--disable-sync',
    '--disable-dev-shm-usage', '--hide-scrollbars', '--mute-audio',
    ...extraArgs,
    '--user-data-dir=' + userDataDir,
    '--remote-debugging-port=' + port,
    '--window-size=' + width + ',' + height,
    'about:blank',
  ];
  const chrome = spawn(exe, args, { stdio: verbose ? 'inherit' : 'ignore', windowsHide: true });

  let version = null;
  const deadline = Date.now() + 25000;
  while (Date.now() < deadline) {
    try {
      const r = await httpRequest('http://127.0.0.1:' + port + '/json/version', { timeoutMs: 2000 });
      if (r.status === 200 && r.json) { version = r.json; break; }
    } catch { /* not up yet */ }
    await sleep(200);
  }
  if (!version) {
    try { chrome.kill('SIGKILL'); } catch { /* ignore */ }
    throw new Error('Chrome 在 25s 内没有开放 CDP 端口 ' + port);
  }

  const browser = await CDP.connect(version.webSocketDebuggerUrl);

  async function stop() {
    try { await browser.send('Browser.close', {}, undefined, { timeoutMs: 5000 }); } catch { /* ignore */ }
    browser.close();
    await sleep(300);
    try { chrome.kill('SIGKILL'); } catch { /* ignore */ }
    await sleep(200);
    try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch { /* ignore */ }
  }

  return { chrome, browser, version, port, userDataDir, stop, exe };
}
