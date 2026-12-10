/** 第1周页面渲染检查：直接开 Chrome 看图表是否真的画出来。不进入 CASE_FILES 白名单。 */
import path from 'node:path';
import fs from 'node:fs';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';
import { Page } from '../ui_evidence/page.mjs';

const BASE = process.argv[2] || 'http://127.0.0.1:5099';
const OUT = process.argv[3] || '_local_scratch/w1browse';

const b = await launchChrome({ basePort: 9411 });
const results = [];
const ok = (name, cond, detail) => { results.push({ name, cond, detail }); console.log((cond ? 'PASS' : 'FAIL') + ' | ' + name + ' | ' + (detail || '')); };

try {
  const page = await Page.create(b.browser, { width: 1440, height: 1000 });
  await page.init({ width: 1440, height: 1000 });
  const errs = [];
  page.cdp.on('Runtime.exceptionThrown', (p) => {
    const d = p.exceptionDetails || {};
    errs.push((d.exception && (d.exception.description || d.exception.value)) || d.text || 'unknown');
  });
  await page.goto(BASE + '/', { timeoutMs: 20000 });
  await sleep(2500);

  const title = await page.evaluate('document.title');
  ok('页面标题正常', !!title && title.length > 0, JSON.stringify(title));

  // echarts 是否加载
  const hasEcharts = await page.evaluate('typeof echarts !== "undefined"');
  ok('echarts 库已加载（相对路径 static/echarts.min.js 生效）', hasEcharts === true, 'typeof echarts=' + hasEcharts);

  // canvas 是否渲染
  const cv = await page.evaluate(`(() => {
    const c = document.querySelector('canvas');
    if (!c) return { found: false };
    return { found: true, w: c.width, h: c.height };
  })()`);
  ok('图表 canvas 已创建且有尺寸', cv.found && cv.w > 0 && cv.h > 0, JSON.stringify(cv));

  // 数据是否进入页面
  const shown = await page.evaluate(`(() => ({
    total: (document.getElementById('total-records') || {}).textContent,
    device: (document.querySelector('[data-device], #device-id, .device-id') || {}).textContent,
    overlay: (document.getElementById('no-data-overlay') || {}).style ? document.getElementById('no-data-overlay').style.display : null,
    bodyHasData: document.body.innerText.indexOf('ESP32') >= 0,
  }))()`);
  ok('总记录数已从 /api/count 取到', /^\s*\d+\s*$/.test(shown.total || ''), JSON.stringify(shown.total));
  ok('页面出现设备标识 ESP32（说明 /api/latest 已接通）', shown.bodyHasData === true, 'bodyHasData=' + shown.bodyHasData);
  ok('无数据遮罩已隐藏（有真实数据）', shown.overlay === 'none' || shown.overlay === '', 'display=' + shown.overlay);

  // 图表 series 实际点数（从 echarts 实例里读，最硬的证据）
  // 注意：echarts 的挂载点不一定是 canvas 的直接父节点（页面用的是自定义 div 容器），
  // 所以遍历所有元素找「持有 echarts 实例」的那一个，而不是猜父节点。
  const series = await page.evaluate(`(() => {
    try {
      let inst = null;
      const all = document.querySelectorAll('div');
      for (let i = 0; i < all.length; i++) {
        const got = echarts.getInstanceByDom(all[i]);
        if (got) { inst = got; break; }
      }
      if (!inst) return { ok: false, reason: 'no instance in ' + all.length + ' divs' };
      const o = inst.getOption();
      return { ok: true, x: (o.xAxis && o.xAxis[0] && o.xAxis[0].data || []).length,
               s: (o.series || []).map((z) => ({ name: z.name, n: (z.data || []).length })) };
    } catch (e) { return { ok: false, reason: String(e) }; }
  })()`);
  ok('ECharts 实例内有真实数据点', series.ok && series.x > 0, JSON.stringify(series));

  const ss = path.join(OUT, 'vps_local_render_20261210.png');
  await page.screenshot(ss, { fullPage: false });
  ok('截图已保存', fs.existsSync(ss), ss);
  ok('页面无 JS 运行时异常', errs.length === 0, errs.join(' | ') || 'none');

  await page.close();
} finally {
  await b.stop();
}

const bad = results.filter((r) => !r.cond);
fs.writeFileSync(path.join(OUT, 'vps_local_render_20261210.json'), JSON.stringify({ base: BASE, at: new Date().toISOString(), results }, null, 2));
console.log('\n=== ' + (results.length - bad.length) + '/' + results.length + ' PASS ===');
process.exit(bad.length ? 1 : 0);
