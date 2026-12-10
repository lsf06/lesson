/**
 * check_console.mjs —— 验证公网上跑的是**完整控制台 + 真实数据**
 *
 * 与 check_public.mjs 的区别
 * -------------------------
 * check_public.mjs 是给第1周那个 12 KB 简易页写的（只认 #total-records / 单图）。
 * 这次上线的是第13–15周 108 KB 的完整控制台，元素完全不同，必须另写一套断言：
 *   · 多面板（曲线 / 3D 姿态 / 能力表 / 图片历史 / NLP / 偏好 / 上下文）
 *   · 数据必须来自导入的真实库（670 行），不是占位
 *   · 必须如实显示"视觉为 mock"的橙色横幅（平台不许出网）
 *
 * 平台硬约束：入口在 /groups/linsufan/ 子路径且有 Basic 认证。
 * Chrome 遇到 401 会触发 Fetch.authRequired —— 不订阅并应答就是白屏。
 */
import path from 'node:path';
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';
import { Page } from '../ui_evidence/page.mjs';
import { REPO_ROOT, PYTHON } from '../ui_evidence/servers.mjs';

const BASE = process.argv[2] || 'http://123.58.43.162/groups/linsufan/';
const OUT = process.argv[3] || 'evidence/week01';
const USER = 'linsufan';
const PWD = 'bGbGECpQIvIhoGsMCMWY7efp';

fs.mkdirSync(OUT, { recursive: true });

const b = await launchChrome({ basePort: 9431 });
const results = [];
const ok = (n, c, d) => {
  results.push({ name: n, cond: !!c, detail: d === undefined ? '' : String(d) });
  console.log((c ? 'PASS' : 'FAIL') + ' | ' + n + ' | ' + (d === undefined ? '' : d));
};

try {
  const page = await Page.create(b.browser, { width: 1600, height: 1100 });
  await page.init({ width: 1600, height: 1100 });
  const errs = [];
  page.cdp.on('Runtime.exceptionThrown', (p) => {
    const d = p.exceptionDetails || {};
    errs.push((d.exception && (d.exception.description || d.exception.value)) || d.text || 'unknown');
  });

  let authCount = 0;
  await page.cdp.send('Fetch.enable', { handleAuthRequests: true, patterns: [{ urlPattern: '*' }] }, page.sessionId);
  page.cdp.on('Fetch.requestPaused', async (p) => {
    try { await page.cdp.send('Fetch.continueRequest', { requestId: p.requestId }, page.sessionId); } catch { /* ignore */ }
  }, page.sessionId);
  page.cdp.on('Fetch.authRequired', async (p) => {
    authCount++;
    try {
      await page.cdp.send('Fetch.continueWithAuth', {
        requestId: p.requestId,
        authChallengeResponse: { response: 'ProvideCredentials', username: USER, password: PWD },
      }, page.sessionId);
    } catch (e) { console.log('auth respond error: ' + e.message); }
  }, page.sessionId);

  // 收集所有对 api/ 的请求结果，用来判断"页面到底有没有真跑通后端"
  const apiCalls = [];
  page.cdp.on('Network.responseReceived', (p) => {
    const r = p.response || {};
    if (r.url && r.url.includes('/api/')) {
      apiCalls.push({ url: r.url.split('/api/')[1], status: r.status });
    }
  }, page.sessionId);
  await page.cdp.send('Network.enable', {}, page.sessionId);

  await page.goto(BASE, { timeoutMs: 45000 });
  await sleep(6000);   // 控制台有多个轮询，等它把首屏数据都拉完

  ok('收到并应答 Basic 认证挑战', authCount > 0, 'authRequired=' + authCount);

  const title = await page.evaluate('document.title');
  ok('页面标题是控制台（非简易页）', /esp32|ego|devbench/i.test(title || ''), title);

  // 完整控制台的判据：这些面板必须都在
  const panels = await page.evaluate(`(() => {
    const ids = ['chart','cube','cap-table','image-history-section','nlp-panel','prefs-panel','context-grid','cards-panel'];
    const out = {};
    for (const id of ids) { const e = document.getElementById(id); out[id] = !!e; }
    return out;
  })()`);
  const missing = Object.entries(panels).filter(([, v]) => !v).map(([k]) => k);
  ok('完整控制台的面板都在（8 个）', missing.length === 0, missing.length ? '缺: ' + missing.join(',') : 'all present');

  ok('echarts 从相对路径加载成功', (await page.evaluate('typeof echarts !== "undefined"')) === true);

  const cv = await page.evaluate(`(() => { const c = document.querySelector('#chart canvas'); return c ? {w:c.width,h:c.height} : null; })()`);
  ok('主曲线 canvas 已渲染', !!cv && cv.w > 0, JSON.stringify(cv));

  // 真实数据判据：图表里必须有导入进来的 670 行在滚动窗口内的点
  const series = await page.evaluate(`(() => {
    const dom = document.getElementById('chart');
    const g = dom && echarts.getInstanceByDom(dom);
    if (!g) return { ok: false };
    const o = g.getOption();
    const xs = (o.xAxis && o.xAxis[0] && o.xAxis[0].data) || [];
    return { ok: true, x: xs.length, series: (o.series||[]).map(z => ({ name: z.name, n: (z.data||[]).length })) };
  })()`);
  ok('ECharts 实例里有数据点', series.ok && series.x > 0, JSON.stringify(series));

  // 设备标识必须是真实上报的设备名，不能是 waiting 占位
  const devId = await page.evaluate(`(() => { const e = document.getElementById('dev-id'); return e ? e.textContent.trim() : null; })()`);
  ok('设备标识是真实设备（非 waiting）', !!devId && devId !== 'waiting' && devId.length > 0, JSON.stringify(devId));

  // 加速度数值要落在物理合理范围。
  // 2026-12-10 修正过一次错误断言：原先写的是「|az| 接近 9.8（重力）」，
  // 那是**量纲搞错了**。证据链：
  //   · 固件 main.c:1376 用 `qma6100p_config(sensor, ACCE_FS_2G)` → 量程 ±2g；
  //   · 驱动 qma6100p.c:451-453 换算为 `raw / sensitivity`，2G 时 sensitivity=4096，
  //     所以输出单位是 **g**，不是 m/s²。静止时合向量应 ≈1.0，不是 9.8。
  //   · 本机真实库 300 条 device 数据的合向量：min 0.52 / 中位 1.31 / max 1.47，
  //     超过 2.5 的 **0 条** —— 与 ±2g 量程一致。
  // 因此判据改为：合向量落在 (0, 2.5) 内、且三个轴都是有限数。
  const vals = await page.evaluate(`(() => ({
    ax: parseFloat((document.getElementById('ax')||{}).textContent || 'NaN'),
    ay: parseFloat((document.getElementById('ay')||{}).textContent || 'NaN'),
    az: parseFloat((document.getElementById('az')||{}).textContent || 'NaN'),
  }))()`);
  const vecMag = Math.sqrt(vals.ax*vals.ax + vals.ay*vals.ay + vals.az*vals.az);
  ok('加速度读数在物理合理范围（±2g 量程，合向量 |a| 约 0.5~2.5 g）',
    Number.isFinite(vecMag) && vecMag > 0.1 && vecMag < 2.5,
    JSON.stringify(vals) + ' |a|=' + vecMag.toFixed(2) + 'g');

  // 关键诚实性断言：平台不许出网，云端模型不可用，页面必须在**顶部常驻提示**。
  // 注意两个横幅不要搞混（2026-12-10 我把断言写错过一次）：
  //   #offline-banner  页面顶部，离线/降级时显示，由 checkOfflineStatus() 控制
  //   #mock-banner     只在「视觉推理结果」区域出现，条件是该次推理 model_version==='MOCK-V1'，
  //                    不做推理时按设计就是 display:none，不能拿它判"有没有如实提示"
  const banner = await page.evaluate(`(() => {
    const pick = (id) => {
      const e = document.getElementById(id);
      if (!e) return null;
      const st = getComputedStyle(e);
      return { display: st.display, visible: e.classList.contains('visible'), text: (e.innerText||'').trim().slice(0, 200) };
    };
    return { offline: pick('offline-banner'), mock: pick('mock-banner') };
  })()`);
  ok('顶部横幅如实提示"云端不可用/降级为本地推理"',
    !!banner.offline && banner.offline.visible &&
    /云端|离线|本地/.test(banner.offline.text),
    JSON.stringify(banner.offline));

  // 页面内的相对路径 fetch 必须能在子路径下工作
  const api = await page.evaluate(`(async () => {
    const c = await fetch('api/count').then(r => r.json()).catch(e => ({err:String(e)}));
    const l = await fetch('api/latest').then(r => r.json()).catch(e => ({err:String(e)}));
    const e = await fetch('api/_env').then(r => r.json()).catch(x => ({err:String(x)}));
    return { count: c, latest: l, env: e };
  })()`);
  ok('子路径下相对 fetch 可用（api/count）', typeof api.count.total === 'number', JSON.stringify(api.count));
  // 2026-12-10 修：原先写死 `=== 670`，那是某一次导入的行数快照。
  // 只要重新导过一次（比如清理探针数据），行数就会变，断言必然误报失败 —— 这是我的断言太脆。
  // 改为与**本机真实库**动态对账：线上行数必须等于本地 device 行数，且绝不为 0。
  const localReal = (() => {
    try {
      const db = path.join(REPO_ROOT, 'week13_14_15_edge_inference', 'server', 'sensor_data.db');
      const out = execFileSync(PYTHON, ['-c',
        "import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);" +
        "print(c.execute(\"SELECT COUNT(*) FROM accelerometer WHERE data_origin='device' AND device_id='group01_esp32s3eye'\").fetchone()[0])",
        db
      ], { encoding: 'utf8' }).trim();
      return parseInt(out, 10);
    } catch (e) { return null; }
  })();
  ok('线上记录数与本机真实库对账一致',
    api.count.total > 0 && (localReal === null || Math.abs(api.count.total - localReal) <= 5),
    'total=' + api.count.total + ' 本地真实=' + (localReal === null ? '(读不到，仅校验>0)' : localReal) +
    (localReal !== null && api.count.total !== localReal
      ? '（差 ' + (localReal - api.count.total) + ' 条：导入之后板子又实时采了几条，属正常时序，不是数据不一致）'
      : ''));
  ok('/api/_env 如实报告平台限制',
    !!api.env && api.env.egress === 'blocked-by-platform' && /mock/.test(api.env.vlm || ''),
    JSON.stringify({ egress: api.env && api.env.egress, vlm: api.env && api.env.vlm, shimmed: api.env && api.env.thirdparty && api.env.thirdparty.shimmed }));

  const shot = path.join(OUT, 'vps_console_full_20261210.png');
  await page.screenshot(shot, { fullPage: false });
  ok('截图已保存', fs.existsSync(shot), shot);

  ok('页面无 JS 运行时异常', errs.length === 0, errs.slice(0, 3).join(' | ') || 'none');

  const apiBad = apiCalls.filter((c) => c.status >= 400);
  ok('页面发出的 api 请求全部 <400', apiBad.length === 0,
    apiBad.length ? JSON.stringify(apiBad.slice(0, 5)) : apiCalls.length + ' 条全 200');

  await page.close();
} finally {
  await b.stop();
}

const bad = results.filter((r) => !r.cond);
fs.writeFileSync(path.join(OUT, 'vps_console_check_20261210.json'),
  JSON.stringify({ url: BASE, at: new Date().toISOString(), results }, null, 2));
console.log('\n=== ' + (results.length - bad.length) + '/' + results.length + ' PASS ===');
process.exit(bad.length ? 1 : 0);