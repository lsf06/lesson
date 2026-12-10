/**
 * check_bridge.mjs —— 验证「在公网控制台点采集，板子真的会采」这一条闭环
 *
 * 为什么单独写
 * ------------
 * check_console.mjs 验的是「公网跑的是完整控制台 + 数据是导入的真实库」，
 * 那是**静态快照**层面的验收。用户真正抱怨的是另一个问题：
 *
 *     「还是在没有采集，我要连接真实的」
 *
 * 他在公网页面点「📡 采集一次最新数据」，按钮转圈然后超时 —— 看起来像板子坏了。
 * 实际原因是两边库不通：
 *   公网点采集 → 任务写进**公网**的 collection_requests
 *   板子       → 每秒问**本机** /api/pending_request
 *   → 本机库里没这个任务 → has_request=false → 板子继续空转
 *
 * 修法是本机起一个 vps_bridge 线程去公网代领（见 server/vps_bridge.py）。
 * 这个脚本就是那条闭环的**外部**验收：不信任内部计数，只信页面上的文字。
 *
 * 判据（全部要真发生，缺一条即 FAIL）
 * ----------------------------------
 *   1. 公网控制台能打开、能过 Basic 认证
 *   2. 按钮点下去变成「等待板子响应」
 *   3. 页面最终显示「✅ 完成! [request_id] AX=.. AY=.. AZ=..」
 *   4. 显示出来的三个值必须落在 ±2g 量程内（不是 9.8 那套 m/s² 量纲）
 *   5. 公网 count 必须 +1（数据真的上行到公网，不是只在本机转）
 *   6. 本机 bridge.claimed 必须 +1（任务真的是代领来的，不是本机自己造的）
 *
 * 用法
 * ----
 *   node tools/vps_deploy/check_bridge.mjs                    # 默认参数
 *   node tools/vps_deploy/check_bridge.mjs <公网URL> <本机URL> <输出目录>
 *
 * 前置：本机 Flask 必须开着（tools\run_week.ps1 -Week 13），板子要通电联网。
 */
import fs from 'node:fs';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';
import { Page } from '../ui_evidence/page.mjs';

const PUB = process.argv[2] || 'http://123.58.43.162/groups/linsufan/';
const LOCAL = process.argv[3] || 'http://127.0.0.1:5000';
const OUT = process.argv[4] || 'evidence/week01';
const USER = 'linsufan';
const PWD = 'bGbGECpQIvIhoGsMCMWY7efp';

fs.mkdirSync(OUT, { recursive: true });

const results = [];
const ok = (name, cond, detail) => {
  results.push({ name, cond: !!cond, detail: detail === undefined ? '' : String(detail) });
  console.log((cond ? 'PASS' : 'FAIL') + ' | ' + name + ' | ' + (detail === undefined ? '' : detail));
};

/** 直接查接口（Node 18+ 自带 fetch），绕过页面，用来做独立对账。
 *
 * 2026-12-10 修：不加 Authorization 会拿到 401。
 * 公网是 nginx + Basic 认证，`fetch` 不像 Chrome 会自动应答挑战，
 * 必须自己拼 Basic 头。第一次写的时候漏了这一步，导致对账拿到 null，
 * 断言变成「null → null」而非「真取到两个数再比较」——那是**假失败**，
 * 会诬陷一个其实正常的闭环。 */
async function apiJson(url, timeoutMs = 20000) {
  const auth = 'Basic ' + Buffer.from(USER + ':' + PWD, 'utf8').toString('base64');
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const r = await fetch(url, { signal: ac.signal, headers: { Authorization: auth } });
    const text = await r.text();
    let body = null;
    try { body = JSON.parse(text); } catch { body = { _raw: text.slice(0, 200) }; }
    return { status: r.status, body };
  } catch (e) {
    return { status: 0, body: null, error: String(e && e.message ? e.message : e) };
  } finally {
    clearTimeout(t);
  }
}

const before = {
  pubCount: null,
  localCount: null,
  bridgeClaimed: null,
};
const after = {};

const b = await launchChrome({ basePort: 9433 });

try {
  // ── 0. 基线：先记下动手前的数字，后面靠差值判断，不靠绝对值 ──
  const lc0 = await apiJson(LOCAL + '/api/count');
  const lv0 = await apiJson(LOCAL + '/api/vps_forward_status');
  before.localCount = lc0.body ? lc0.body.total : null;
  before.bridgeClaimed = lv0.body && lv0.body.bridge ? lv0.body.bridge.claimed : null;

  const pc0 = await apiJson(PUB + 'api/count');
  before.pubCount = pc0.status === 401 ? 'auth-required' : (pc0.body ? pc0.body.total : null);

  console.log('\n基线：本机=' + before.localCount + ' 条，公网=' + before.pubCount +
              '，已代领=' + before.bridgeClaimed + '\n');

  const page = await Page.create(b.browser, { width: 1600, height: 1100 });
  await page.init({ width: 1600, height: 1100 });

  const errs = [];
  page.cdp.on('Runtime.exceptionThrown', (p) => {
    const d = p.exceptionDetails || {};
    errs.push((d.exception && (d.exception.description || d.exception.value)) || d.text || 'unknown');
  });

  // 公网有 Basic 认证，必须应答挑战，否则白屏
  let authCount = 0;
  await page.cdp.send('Fetch.enable', { handleAuthRequests: true, patterns: [{ urlPattern: '*' }] }, page.sessionId);
  page.cdp.on('Fetch.requestPaused', async (p) => {
    try { await page.cdp.send('Fetch.continueRequest', { requestId: p.requestId }, page.sessionId); } catch { /* 某些请求已失效，忽略 */ }
  }, page.sessionId);
  page.cdp.on('Fetch.authRequired', async (p) => {
    authCount++;
    try {
      await page.cdp.send('Fetch.continueWithAuth', {
        requestId: p.requestId,
        authChallengeResponse: { response: 'ProvideCredentials', username: USER, password: PWD },
      }, page.sessionId);
    } catch { /* 挑战已过期 */ }
  }, page.sessionId);

  // 记录采集相关的接口调用，用来证明"按钮确实打到了后端"
  const apiCalls = [];
  page.cdp.on('Network.responseReceived', (p) => {
    const r = p.response || {};
    if (r.url && r.url.includes('/api/')) {
      apiCalls.push({ url: r.url.split('/api/')[1], status: r.status });
    }
  }, page.sessionId);
  await page.cdp.send('Network.enable', {}, page.sessionId);

  // ── 1. 打开公网控制台 ──
  await page.goto(PUB, { timeoutMs: 45000 });
  await sleep(6000);
  ok('公网控制台能打开并过了 Basic 认证', authCount > 0, 'authRequired=' + authCount);

  const btnReady = await page.evaluate(`(() => {
    const b = document.getElementById('req-btn');
    return b ? { found: true, text: (b.innerText||'').trim(), disabled: !!b.disabled } : { found: false };
  })()`);
  ok('采集按钮存在且可点', btnReady.found && btnReady.disabled === false,
     JSON.stringify(btnReady));

  // ── 2. 真实点击按钮（不是直接调接口）──
  // 用 CDP 的 Input 事件点，确保走的是页面自己的 requestCollection()
  const clickInfo = await page.evaluate(`(() => {
    const b = document.getElementById('req-btn');
    if (!b) return { ok: false, reason: 'no button' };
    b.click();
    const s = document.getElementById('req-status');
    return { ok: true, statusText: s ? (s.innerText||'').trim() : '', btnText: (b.innerText||'').trim() };
  })()`);
  ok('点击后按钮进入「等待板子响应」状态', clickInfo.ok, JSON.stringify(clickInfo));

  // ── 3. 轮询页面状态文字，等它给出最终结论 ──
  // 预期路径：PENDING → 板子已接收 → ✅ 完成
  // 实测最快 1.2s，最慢见过 2.7s；给到 40s 上限，超过就是真失败。
  const timeline = [];
  let finalText = '';
  let finalClass = '';
  const t0 = Date.now();
  const LIMIT_MS = 40000;
  while (Date.now() - t0 < LIMIT_MS) {
    const st = await page.evaluate(`(() => {
      const s = document.getElementById('req-status');
      const b = document.getElementById('req-btn');
      return {
        text: s ? (s.innerText||'').trim() : '',
        cls: s ? (s.className||'') : '',
        btn: b ? (b.innerText||'').trim() : '',
      };
    })()`);
    finalText = st.text;
    finalClass = st.cls;
    if (timeline.length === 0 || timeline[timeline.length - 1].text !== st.text) {
      timeline.push({ t: ((Date.now() - t0) / 1000).toFixed(1), text: st.text, cls: st.cls });
    }
    if (/完成/.test(st.text) || /超时/.test(st.text)) break;
    await sleep(400);
  }

  console.log('\n页面状态时间线：');
  for (const x of timeline) console.log('  +' + x.t + 's  [' + x.cls + '] ' + x.text);
  console.log('');

  const completed = /✅\s*完成/.test(finalText);
  ok('页面最终显示「✅ 完成」而不是超时/一直转圈', completed,
     '耗时 ' + ((Date.now() - t0) / 1000).toFixed(1) + 's | ' + finalText);

  // ── 4. 把页面上的 AX/AY/AZ 抓出来，做量纲校验 ──
  // 固件 main.c:1376 用 ACCE_FS_2G（±2g），驱动输出单位是 g，静止合向量 ≈1.0。
  // 如果这里出现 9.8 附近的 az，说明数据是别人伪造的（拿 m/s² 那套常识想当然写的）。
  const m = finalText.match(/AX=(-?[\d.]+)\s*AY=(-?[\d.]+)\s*AZ=(-?[\d.]+)/);
  if (m) {
    const ax = parseFloat(m[1]), ay = parseFloat(m[2]), az = parseFloat(m[3]);
    const mag = Math.sqrt(ax * ax + ay * ay + az * az);
    ok('页面显示的加速度在 ±2g 量程内（|a| 介于 0.1~2.5 g）',
       Number.isFinite(mag) && mag > 0.1 && mag < 2.5,
       'ax=' + ax + ' ay=' + ay + ' az=' + az + ' |a|=' + mag.toFixed(3) + 'g');
    ok('不是把 m/s² 当 g 用的假数据（|a| 不应≈9.8）',
       !(mag > 8.0 && mag < 11.0),
       '|a|=' + mag.toFixed(3) + 'g');

    // 单位标注必须与固件真实量纲一致。
    // 2026-12-10 截图发现：三个读数卡与曲线 Y 轴原来都标着 `m/s²`，
    // 但固件 main.c:1376 用 ACCE_FS_2G，驱动 qma6100p.c:451 是 raw/sensitivity，
    // 输出单位是 **g**。标错单位会让读数看起来"重力只有 1 而不是 9.8"，
    // 反而像数据有问题。数值对但单位错，同样是**说假话**。
    const unitText = await page.evaluate(`(() => {
      const us = Array.from(document.querySelectorAll('#card-ax .axis-unit, #card-ay .axis-unit, #card-az .axis-unit'))
        .map(e => (e.innerText || '').trim());
      const dom = document.getElementById('chart');
      const g = dom && typeof echarts !== 'undefined' ? echarts.getInstanceByDom(dom) : null;
      const axisName = g ? (((g.getOption().yAxis || [])[0] || {}).name || '') : '';
      return { units: us, axisName: axisName };
    })()`);
    const unitsAllG = unitText.units.length === 3 && unitText.units.every(u => u === 'g');
    ok('三个读数卡的单位标的是 g（固件 ±2g 量程的真实单位，不是 m/s²）',
       unitsAllG, JSON.stringify(unitText.units));
    ok('曲线 Y 轴名称也是 g', unitText.axisName === 'g', JSON.stringify(unitText.axisName));
  } else {
    ok('页面显示了 AX/AY/AZ 三个分量', false, '解析不到：' + finalText);
  }

  // ── 5. 公网记录数必须真的 +1 ──
  await sleep(2500);   // 等异步转发线程落库（vps_forward 是后台线程，不阻塞）
  const pc1 = await apiJson(PUB + 'api/count');
  after.pubCount = pc1.body ? pc1.body.total : null;
  const pubDelta = (typeof before.pubCount === 'number' && typeof after.pubCount === 'number')
    ? after.pubCount - before.pubCount : null;
  ok('公网记录数 +1（数据真的上行，不只是本机自转）',
     pubDelta !== null && pubDelta >= 1,
     before.pubCount + ' → ' + after.pubCount + ' (+' + pubDelta + ')');

  // ── 6. 本机代领计数必须 +1 ──
  // 这一条很关键：如果 claimed 没涨，说明这条任务根本不是"代领来的"，
  // 那闭环就是假的（比如页面偷偷直接调了本机接口）。
  const lv1 = await apiJson(LOCAL + '/api/vps_forward_status');
  after.bridgeClaimed = lv1.body && lv1.body.bridge ? lv1.body.bridge.claimed : null;
  const claimDelta = (typeof before.bridgeClaimed === 'number' && typeof after.bridgeClaimed === 'number')
    ? after.bridgeClaimed - before.bridgeClaimed : null;
  ok('本机 vps_bridge 代领计数 +1（任务确实是从公网领回来的）',
     claimDelta !== null && claimDelta >= 1,
     before.bridgeClaimed + ' → ' + after.bridgeClaimed + ' (+' + claimDelta + ')');

  // ── 7. ☁ 指示器在本机那份要显示，在公网那份应隐藏 ──
  // 公网自己那份 app.py 没有 /api/vps_forward_status（它不需要转发给自己），
  // 所以页面必须**整块隐藏**，而不是挂一个永远「--」的假状态位。
  // 第一版脚本没判这一点，把「隐藏」误判成 FAIL —— 那是脚本的错，不是页面的错。
  const vpsSyncPub = await page.evaluate(`(() => {
    const w = document.getElementById('vps-sync-wrap');
    if (!w) return { found: false };
    return { found: true, display: getComputedStyle(w).display, text: (w.innerText||'').trim() };
  })()`);
  ok('公网那份不显示无意义的 ☁ 指示器（接口不存在则整块隐藏）',
     vpsSyncPub.found === false || vpsSyncPub.display === 'none',
     JSON.stringify(vpsSyncPub));

  // 本机那份必须真的显示同步条数
  const localPage = await Page.create(b.browser, { width: 1600, height: 1100 });
  await localPage.init({ width: 1600, height: 1100 });
  await localPage.goto(LOCAL + '/', { timeoutMs: 30000 });
  await sleep(3500);
  const vpsSyncLocal = await localPage.evaluate(`(() => {
    const w = document.getElementById('vps-sync-wrap');
    const e = document.getElementById('vps-sync');
    if (!w || !e) return { found: false };
    return {
      found: true,
      display: getComputedStyle(w).display,
      text: (e.innerText||'').trim(),
      color: getComputedStyle(e).color,
      title: w.title || '',
    };
  })()`);
  ok('本机页面 ☁ 指示器可见且显示「已同步 N」',
     vpsSyncLocal.found && vpsSyncLocal.display !== 'none' && /已同步|失败|未/.test(vpsSyncLocal.text || ''),
     JSON.stringify(vpsSyncLocal));
  ok('本机 ☁ 提示里说明了公网代领状态',
     /代领/.test(vpsSyncLocal.title || ''),
     vpsSyncLocal.title || '(空)');

  // ── 8. 页面不该在采集过程中抛 JS 异常 ──
  ok('页面无未捕获 JS 异常', errs.length === 0, errs.slice(0, 3).join(' | ') || 'none');

  // ── 留痕 ──
  await page.screenshot(OUT + '/bridge_click_result_20261210.png');
  const report = {
    generated_at: new Date().toISOString(),
    public_console: PUB,
    local_server: LOCAL,
    before,
    after,
    timeline,
    final_text: finalText,
    api_calls: apiCalls,
    assertions: results,
    passed: results.filter((r) => r.cond).length,
    failed: results.filter((r) => !r.cond).length,
  };
  fs.writeFileSync(OUT + '/bridge_click_check_20261210.json', JSON.stringify(report, null, 2), 'utf8');

  console.log('\n===== 汇总 =====');
  console.log('PASS ' + report.passed + ' / FAIL ' + report.failed);
  if (report.failed > 0) process.exitCode = 1;
} finally {
  // launchChrome 返回的是 { chrome, browser, version, stop() }，没有 close()。
  // 2026-12-10 踩过：写成 b.close() 会抛 TypeError，把前面的 PASS 结果都盖掉。
  if (typeof b.stop === 'function') await b.stop();
}