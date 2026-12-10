/**
 * 第1周公网页面检查：平台入口在 /groups/linsufan/ 子路径下，且有 Basic 认证。
 * Chrome 访问带认证的 URL 会触发 Fetch.authRequired —— 必须订阅并应答，
 * 否则请求一直挂着，页面永远白屏（第一版就是踩了这个，9/9 全 FAIL）。
 */
import path from 'node:path';
import fs from 'node:fs';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';
import { Page } from '../ui_evidence/page.mjs';

const BASE = process.argv[2] || 'http://123.58.43.162/groups/linsufan/';
const OUT = process.argv[3] || '_local_scratch/w1browse';
const USER = 'linsufan';
const PWD = 'bGbGECpQIvIhoGsMCMWY7efp';

const b = await launchChrome({ basePort: 9421 });
const results = [];
const ok = (n, c, d) => { results.push({ name: n, cond: c, detail: d || '' }); console.log((c ? 'PASS' : 'FAIL') + ' | ' + n + ' | ' + (d || '')); };

try {
  const page = await Page.create(b.browser, { width: 1440, height: 1000 });
  await page.init({ width: 1440, height: 1000 });
  const errs = [];
  page.cdp.on('Runtime.exceptionThrown', (p) => {
    const d = p.exceptionDetails || {};
    errs.push((d.exception && (d.exception.description || d.exception.value)) || d.text || 'unknown');
  });

  // 关键：启用 Fetch 域以接管 401 认证挑战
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

  await page.goto(BASE, { timeoutMs: 40000 });
  await sleep(4000);

  ok('收到并应答了 Basic 认证挑战', authCount > 0, 'authRequired 次数=' + authCount);
  ok('页面标题正常', (await page.evaluate('document.title')).length > 0, JSON.stringify(await page.evaluate('document.title')));
  ok('echarts 已从相对路径 static/echarts.min.js 加载', (await page.evaluate('typeof echarts !== "undefined"')) === true, '');
  const cv = await page.evaluate(`(() => { const c = document.querySelector('canvas'); return c ? { w: c.width, h: c.height } : null; })()`);
  ok('图表 canvas 已渲染', !!cv && cv.w > 0, JSON.stringify(cv));

  const series = await page.evaluate(`(() => {
    const all = document.querySelectorAll('div');
    for (let i = 0; i < all.length; i++) {
      const g = echarts.getInstanceByDom(all[i]);
      if (g) { const o = g.getOption(); return { ok: true, x: (o.xAxis[0].data || []).length,
        s: (o.series || []).map((z) => ({ name: z.name, n: (z.data || []).length })) }; }
    }
    return { ok: false };
  })()`);
  ok('ECharts 实例里有公网数据点', series.ok && series.x > 0, JSON.stringify(series));

  const api = await page.evaluate(`(async () => {
    const a = await fetch('api/count').then(r => r.json());
    const l = await fetch('api/latest').then(r => r.json());
    return { count: a.total, latest: l };
  })()`);
  ok('页面内相对路径 fetch("api/...") 在子路径下可用', typeof api.count === 'number' && api.count > 0, JSON.stringify(api.count));
  // 注意：device_id 由固件里的 DEVICE_ID 决定，现为 'group01_esp32s3eye'，
// 断言不该写死某个名字，只要求「是真实上报的设备、不是 waiting 占位」。
ok('页面读到的是真实上报设备（非 waiting 占位）',
  !!api.latest && !!api.latest.device_id && api.latest.device_id !== 'waiting',
  JSON.stringify(api.latest.device_id));

  const shown = await page.evaluate(`(() => ({
    total: (document.getElementById('total-records')||{}).textContent,
    hasEsp: /esp32/i.test(document.body.innerText),
    overlay: document.getElementById('no-data-overlay') ? document.getElementById('no-data-overlay').style.display : null,
  }))()`);
  ok('页面显示真实总记录数', /^\s*\d+\s*$/.test(shown.total || ''), 'total=' + shown.total);
  ok('页面出现 ESP32 设备标识（大小写不敏感）', shown.hasEsp === true, '');
  ok('无数据遮罩已隐藏', shown.overlay === 'none' || shown.overlay === '', 'display=' + shown.overlay);

  const ss = path.join(OUT, 'vps_live_20261210.png');
  await page.screenshot(ss, { fullPage: false });
  ok('截图已保存', fs.existsSync(ss), ss);
  ok('页面无 JS 运行时异常', errs.length === 0, errs.join(' | ') || 'none');

  await page.close();
} finally {
  await b.stop();
}

const bad = results.filter((r) => !r.cond);
fs.writeFileSync(path.join(OUT, 'vps_live_page_check_20261210.json'), JSON.stringify({ url: BASE, at: new Date().toISOString(), results }, null, 2));
console.log('\n=== ' + (results.length - bad.length) + '/' + results.length + ' PASS ===');
process.exit(bad.length ? 1 : 0);
