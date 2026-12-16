/**
 * run.mjs - UI 证据采集入口
 *
 * 用法：
 *   node tools/ui_evidence/run.mjs                  # 跑全部用例
 *   node tools/ui_evidence/run.mjs week6            # 只跑第 6 周（按服务键）
 *   node tools/ui_evidence/run.mjs week02_request   # 只跑单个用例 id
 *   node tools/ui_evidence/run.mjs --list           # 列出用例
 *   node tools/ui_evidence/run.mjs --keep-chrome    # 结束后不关 Chrome（调试用）
 *
 * 退出码：全部 PASS=0；出现 FAIL/ERROR=1；环境/启动异常=2。
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { launchChrome, sleep } from './cdp.mjs';
import { Page } from './page.mjs';
import { Recorder } from './report.mjs';
import { REPO_ROOT, startFlask, assertPortsFree, PYTHON, nodeVersion } from './servers.mjs';
import { get as httpGet, post as httpPost } from './http.mjs';

const execFileAsync = promisify(execFile);
const EVIDENCE = path.join(REPO_ROOT, 'evidence');
const RUN_LOG = path.join(EVIDENCE, 'ui_evidence', 'run.log');

const CASE_FILES = [
  'week13_dashboard.mjs',
  'week13_dev_infer_capability.mjs',
  'week14_offline.mjs',
  // 2026-12-15：第3周按键反馈回归（修了「拿旧事件冒充本次已收到」的真实缺陷）
  'week03_trigger_feedback.mjs',
  // 2026-12-16：第1周停采判据 + 设备归属（修了「数值不变当停采」的误报）
  'week01_stale_and_device.mjs',
  'week02_request.mjs',
  'week06_latency.mjs',
  'week06_clarify.mjs',
  'week07_image.mjs',
  'week08_correction.mjs',
  'week09_proactive.mjs',
  'week10_sources.mjs',
  'week11_context.mjs',
  'week12_prefs.mjs',
  // 2026-12-16：C10 第10-13周按键反馈水位线 + 查看者回应（移植第3周）
  'week10_trigger_feedback.mjs',
  'week11_trigger_feedback.mjs',
  'week12_trigger_feedback.mjs',
  'week13_trigger_feedback.mjs',
  'week16_modal_copy.mjs',
  'week17_delivery_status.mjs',
  // 2026-12-16：第18周 §8.3 按需采样空闲口径（在线空闲 ≠ 过期/失联）
  'week13_idle_age.mjs',
];

let logFd = null;
function log(msg) {
  const line = '[' + new Date().toISOString() + '] ' + msg;
  console.log(line);
  if (logFd !== null) { try { fs.writeSync(logFd, line + '\n'); } catch { /* ignore */ } }
}

async function loadCases() {
  const cases = [];
  for (const f of CASE_FILES) {
    const mod = await import('./cases/' + f);
    cases.push(mod.uiCase);
  }
  return cases;
}

function makeHttp() {
  return {
    get: (url, o) => httpGet(url, o),
    post: (url, body, o) => httpPost(url, body, o),
  };
}

async function probeDb(args) {
  const script = path.join(REPO_ROOT, 'tools', 'ui_evidence', 'probe_db.py');
  const py = fs.existsSync(PYTHON) ? PYTHON : 'python';
  const { stdout } = await execFileAsync(py, [script, ...args], { cwd: REPO_ROOT, maxBuffer: 8 * 1024 * 1024 });
  return JSON.parse(stdout);
}

async function main() {
  const argv = process.argv.slice(2);
  const all = await loadCases();

  if (argv.includes('--list')) {
    for (const c of all) console.log(c.id + '\t' + c.week + '\t' + c.title);
    return 0;
  }

  const keepChrome = argv.includes('--keep-chrome');
  const selector = argv.find((a) => !a.startsWith('--')) || 'all';
  const selected = all.filter((c) => selector === 'all' || c.id === selector || c.week === selector);
  if (!selected.length) { console.error('没有匹配的用例: ' + selector + '（用 --list 查看）'); return 2; }

  fs.mkdirSync(path.dirname(RUN_LOG), { recursive: true });
  logFd = fs.openSync(RUN_LOG, 'w');

  // 端口纪律：先确认所有要用到的端口都空着，避免和主代理/其它实例串台
  const ports = {};
  for (const c of selected) ports[c.week] = c.server.port;
  try { await assertPortsFree(ports); } catch (e) { log('端口检查失败：' + e.message); return 2; }

  log('用例选择: ' + selected.map((c) => c.id).join(', '));
  const chrome = await launchChrome({ basePort: 9333 });
  log('Chrome: ' + chrome.version.Browser + ' @ ' + chrome.exe + ' (CDP 端口 ' + chrome.port + ')');
  log('Node: ' + nodeVersion());

  const http = makeHttp();
  const results = [];
  const byWeek = new Map();
  for (const c of selected) {
    if (!byWeek.has(c.week)) byWeek.set(c.week, []);
    byWeek.get(c.week).push(c);
  }

  for (const [week, cases] of byWeek) {
    const first = cases[0];
    const logFile = path.join(EVIDENCE, first.evidenceSubdir, 'server_' + week + '.log');
    let server = null;
    let page = null;
    try {
      log('启动 ' + week + ' 服务: ' + first.server.dir + ' (端口 ' + first.server.port + ')');
      server = await startFlask({
        key: week, dir: first.server.dir, port: first.server.port, env: first.server.env || {}, logFile,
      });
      log('服务就绪: ' + server.base);

      page = await Page.create(chrome.browser, { width: 1440, height: 1000 });

      for (const c of cases) {
        const outDir = path.join(EVIDENCE, c.evidenceSubdir);
        const rec = new Recorder({
          id: c.id, title: c.title, outDir,
          meta: {
            '被测地址': server.base + '/',
            '服务进程': 'python -u -c "import app; app.app.run(...port=' + server.port + ')" (PID ' + server.pid + ')',
            '浏览器': chrome.version.Browser + ' (headless=new, CDP)',
            '窗口': '1440x1000',
            ...(c.meta || {}),
          },
        });
        log('--- 用例开始: ' + c.id);
        const t0 = Date.now();
        try {
          page.resetDiagnostics();
          await c.run({
            page, rec, server, http, sleep,
            probeDb, dbQuery: probeDb,
            repoRoot: REPO_ROOT,
            evidenceDir: outDir,
            chrome,
          });
        } catch (e) {
          rec.error = (e && e.stack) ? e.stack : String(e);
          log('用例异常: ' + c.id + ' -> ' + (e && e.message));
        }
        const payload = await rec.save();
        log('--- 用例结束: ' + c.id + ' => ' + payload.status + ' (' + ((Date.now() - t0) / 1000).toFixed(1) + 's, 断言 ' + payload.assertions.length + ')');
        results.push(payload);
        try { await page.evaluate('window && window.stop ? (window.stop(), true) : true'); } catch { /* ignore */ }
      }
    } catch (e) {
      log('服务/浏览器阶段失败（' + week + '）: ' + (e && e.stack ? e.stack : e));
      for (const c of cases) {
        const outDir = path.join(EVIDENCE, c.evidenceSubdir);
        const rec = new Recorder({ id: c.id, title: c.title, outDir, meta: { '被测地址': first.server.base + '/' } });
        rec.error = '服务启动/浏览器阶段失败: ' + (e && e.message ? e.message : String(e));
        results.push(await rec.save());
      }
    } finally {
      if (page) { try { await page.close(); } catch { /* ignore */ } }
      if (server) { try { await server.stop(); log('已停止 ' + week + ' 服务 (端口 ' + server.port + ')'); } catch (e) { log('停止服务失败: ' + e.message); } }
    }
  }

  if (!keepChrome) { try { await chrome.stop(); } catch { /* ignore */ } }
  else log('Chrome 仍在运行（--keep-chrome），CDP 端口 ' + chrome.port);

  // ── 汇总 ──
  const pass = results.filter((r) => r.status === 'PASS').length;
  const fail = results.filter((r) => r.status === 'FAIL').length;
  const err = results.filter((r) => r.status === 'ERROR').length;
  const summary = {
    at: new Date().toISOString(),
    chrome: chrome.version.Browser,
    node: nodeVersion(),
    totals: { cases: results.length, pass, fail, error: err },
    cases: results.map((r) => ({
      id: r.case, title: r.title, status: r.status, durationMs: r.durationMs,
      assertions: r.assertions.length, failed: r.assertions.filter((a) => !a.ok).length,
      dir: path.posix.join('evidence', findSubdir(all, r.case)),
    })),
  };
  fs.mkdirSync(path.join(EVIDENCE, 'ui_evidence'), { recursive: true });
  fs.writeFileSync(path.join(EVIDENCE, 'ui_evidence', 'summary.json'), JSON.stringify(summary, null, 2), 'utf8');
  fs.writeFileSync(path.join(EVIDENCE, 'ui_evidence', 'summary.md'), renderSummary(summary, results), 'utf8');

  log('');
  log('==== 汇总: ' + results.length + ' 个用例, PASS ' + pass + ', FAIL ' + fail + ', ERROR ' + err + ' ====');
  for (const r of results) log('  ' + r.status.padEnd(5) + ' ' + r.case + '  (' + r.assertions.filter((a) => !a.ok).length + '/' + r.assertions.length + ' 失败)');
  try { fs.closeSync(logFd); } catch { /* ignore */ }
  return (fail || err) ? 1 : 0;
}

function findSubdir(all, caseId) {
  const c = all.find((x) => x.id === caseId);
  return c ? c.evidenceSubdir : '';
}

function renderSummary(summary, results) {
  const p = [];
  // 2026-12-09 修：原实现用 r.dir 取证据目录，但 results 来自 rec.save() 的载荷，
  // 里面根本没有 dir 字段（dir 只写在 summary.cases 上），于是整列全渲染成 `/`。
  // 改为从 summary.cases 反查，与 summary.json 保持一致。
  const dirByCase = new Map((summary.cases || []).map((c) => [c.id, c.dir]));
  p.push('# 浏览器渲染证据汇总（headless Chrome + CDP）');
  p.push('');
  p.push('- 生成时间：' + summary.at);
  p.push('- 浏览器：' + summary.chrome + '（headless=new，CDP 驱动；无 playwright / selenium / jsdom）');
  p.push('- Node：' + summary.node);
  p.push('- 用例：' + summary.totals.cases + '，PASS ' + summary.totals.pass + '，FAIL ' + summary.totals.fail + '，ERROR ' + summary.totals.error);
  p.push('');
  p.push('| 用例 | 结论 | 断言 | 耗时 | 证据目录 |');
  p.push('| :-- | :-- | :-- | :-- | :-- |');
  for (const r of results) {
    const sub = dirByCase.get(r.case) || '';
    p.push('| ' + r.case + ' | ' + (r.status === 'PASS' ? 'PASS' : '**' + r.status + '**') + ' | ' +
      (r.assertions.length - r.assertions.filter((a) => !a.ok).length) + '/' + r.assertions.length + ' | ' +
      (r.durationMs / 1000).toFixed(1) + ' s | `' + sub + '/` |');
  }
  p.push('');
  p.push('> 数据来源说明：本目录所有截图与 DOM 断言均来自真实 Chrome 渲染；页面展示的数值来自各周 SQLite 库中');
  p.push('> 既有的历史/演示数据（或注入的故障态），**不是本次真机实测**。逐用例的来源标注见各周 report.md。');
  p.push('');
  return p.join('\n');
}

main().then((code) => { process.exitCode = code; }).catch((e) => {
  console.error('run.mjs 致命错误:', e);
  try { fs.closeSync(logFd); } catch { /* ignore */ }
  process.exitCode = 2;
});
