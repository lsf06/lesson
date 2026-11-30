/**
 * servers.mjs - 按端口起停各周 Flask 服务（不改任何源码，仅用 import app 后 app.run）
 *
 * 端口纪律：绝不使用 5000（主代理与真机联调占用）。
 */
import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { sleep, portInUse } from './cdp.mjs';
import { request as httpRequest } from './http.mjs';

export const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

export const PYTHON = process.env.UI_EVIDENCE_PYTHON ||
  'C:\\Users\\user\\AppData\\Local\\Python310\\python.exe';

function pythonExe() {
  if (fs.existsSync(PYTHON)) return PYTHON;
  return 'python';
}

export async function startFlask({ key, dir, port, env = {}, logFile, readyPath = '/', timeoutMs = 30000 }) {
  if (await portInUse(port)) {
    throw new Error('端口 ' + port + ' 已被占用，拒绝启动第 ' + key + ' 周服务（端口纪律：不使用 5000）');
  }
  const serverDir = path.join(REPO_ROOT, dir, 'server');
  if (!fs.existsSync(path.join(serverDir, 'app.py'))) throw new Error('找不到 app.py: ' + serverDir);
  fs.mkdirSync(path.dirname(logFile), { recursive: true });
  const out = fs.openSync(logFile, 'w');
  // 直接用 import app 起服务：不走 app.py 的 __main__，所以要显式调用各周的 init_* 建表函数
  const boot = [
    'import os, sys',
    'sys.path.insert(0, os.getcwd())',
    'import app',
    "for _n in ('init_db', 'init_vision_db', 'init_source_states_db', 'init_user_preferences_db'):",
    '    _f = getattr(app, _n, None)',
    '    if callable(_f):',
    '        _f()',
    'app.app.run(host="127.0.0.1", port=' + port + ', debug=False, threaded=True)',
  ].join('\n');
  const proc = spawn(pythonExe(), ['-u', '-c', boot], {
    cwd: serverDir,
    env: { ...process.env, ...env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
    stdio: ['ignore', out, out],
    windowsHide: true,
  });
  let exited = null;
  proc.on('exit', (code) => { exited = code; });

  const base = 'http://127.0.0.1:' + port;
  const deadline = Date.now() + timeoutMs;
  let up = false;
  while (Date.now() < deadline) {
    if (exited !== null) throw new Error('第 ' + key + ' 周服务启动即退出 (code=' + exited + ')，看日志 ' + logFile);
    try {
      const r = await httpRequest(base + readyPath, { timeoutMs: 3000 });
      if (r.status < 500) { up = true; break; }
    } catch { /* not up */ }
    await sleep(250);
  }
  if (!up) { await killProcess(proc.pid); throw new Error('第 ' + key + ' 周服务 ' + timeoutMs + 'ms 内未就绪（端口 ' + port + '）'); }

  return {
    key, port, base, pid: proc.pid, logFile, proc,
    async stop() {
      try { proc.kill(); } catch { /* ignore */ }
      for (let i = 0; i < 20; i++) { await sleep(150); if (!(await portInUse(port))) break; }
      if (await portInUse(port)) await killProcessByPort(port);
      try { fs.closeSync(out); } catch { /* ignore */ }
    },
  };
}

async function killProcess(pid) {
  if (!pid) return;
  try {
    if (process.platform === 'win32') execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore' });
    else process.kill(pid, 'SIGKILL');
  } catch { /* ignore */ }
}

async function killProcessByPort(port) {
  if (process.platform !== 'win32') return;
  try {
    const outText = execFileSync('powershell', ['-NoProfile', '-Command',
      '(Get-NetTCPConnection -LocalPort ' + port + ' -State Listen -ErrorAction SilentlyContinue).OwningProcess'],
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
    for (const line of outText.split(/\s+/)) {
      const pid = parseInt(line, 10);
      if (pid) await killProcess(pid);
    }
  } catch { /* ignore */ }
}

export async function assertPortsFree(ports) {
  const busy = [];
  for (const [k, p] of Object.entries(ports)) if (await portInUse(p)) busy.push(k + ':' + p);
  if (busy.length) throw new Error('以下端口已被占用，不能开始取证（避免串台）: ' + busy.join(', '));
}

export function nodeVersion() { return process.version; }
export function hostName() { return os.hostname(); }
