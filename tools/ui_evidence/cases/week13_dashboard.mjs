/**
 * 第13周 仪表盘：真实渲染证据（ECharts canvas + 数值卡片 + 无 JS 控制台错误）
 * 服务：week13_14_15_edge_inference / 端口 5014
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week13_dashboard',
  week: 'week1314',
  title: '第13周仪表盘真实渲染（ECharts canvas / 数值卡片 / 无 JS 错误）',
  evidenceSubdir: 'week13',
  server: { dir: 'week13_14_15_edge_inference', port: 5014, env: { ENABLE_CLOUD_INFER: 'false' } },
  meta: {
    '数据来源': '各周 SQLite 库内历史数据（accelerometer 最新行为 2026-11-02 的实机批次）；不是本次实测',
    '服务启动开关': 'ENABLE_CLOUD_INFER=false（离线模式注入，见 week14 用例）',
  },

  async run({ page, rec, server, http, probeDb }) {
    rec.step('导航到仪表盘首页', server.base + '/');
    const nav = await page.goto(server.base + '/');
    rec.step('页面 load 事件', nav.ms + ' ms');
    const t0 = Date.now();
    await page.waitForSelector('#chart canvas', { timeoutMs: 15000 });
    rec.step('ECharts canvas 出现', (Date.now() - t0) + ' ms');

    // 等页面第一次 /api/latest 渲染完成（srv-time 从占位符变成真实时间），否则会读到 HTML 里的 0.00 占位值
    await page.waitFor('(() => { const el = document.getElementById("srv-time"); return !!el && el.innerText.indexOf("--") < 0; })()', { timeoutMs: 12000, label: '首帧数据渲染' });
    const title = await page.evaluate('document.title');
    const bodyText = await page.evaluate('document.body.innerText');
    rec.assert('页面标题为设备仪表盘（非错误页）', /EgoLink|仪表盘|DevBench/.test(title || '') || /Oscilloscope/.test(bodyText || ''), 'title=' + JSON.stringify(title));
    rec.assert('页面主体有可见文本（不是空白壳）', (bodyText || '').trim().length > 300, 'innerText 长度=' + (bodyText || '').trim().length);

    // ── ECharts canvas 确实画了像素（不只断言元素存在）──
    const canvas = await page.evaluate([
      '(() => {',
      '  const c = document.querySelector("#chart canvas");',
      '  if (!c) return null;',
      '  const info = { width: c.width, height: c.height, cssW: c.clientWidth, cssH: c.clientHeight };',
      '  try {',
      '    const ctx = c.getContext("2d");',
      '    const d = ctx.getImageData(0, 0, c.width, c.height).data;',
      '    let nonTransparent = 0, minX = 1e9, maxX = -1, minY = 1e9, maxY = -1;',
      '    const colors = new Set();',
      '    for (let y = 0; y < c.height; y++) {',
      '      for (let x = 0; x < c.width; x++) {',
      '        const i = (y * c.width + x) * 4;',
      '        const a = d[i + 3];',
      '        if (a > 8) {',
      '          nonTransparent++;',
      '          if (x < minX) minX = x; if (x > maxX) maxX = x;',
      '          if (y < minY) minY = y; if (y > maxY) maxY = y;',
      '          if (colors.size < 4000) colors.add(d[i] + "," + d[i + 1] + "," + d[i + 2]);',
      '        }',
      '      }',
      '    }',
      '    info.pixels = c.width * c.height;',
      '    info.nonTransparent = nonTransparent;',
      '    info.ratioPct = Math.round(nonTransparent / info.pixels * 10000) / 100;',
      '    info.colorCount = colors.size;',
      '    info.bbox = { minX: minX, maxX: maxX, minY: minY, maxY: maxY };',
      '  } catch (e) { info.error = String(e); }',
      '  return info;',
      '})()',
    ].join('\n'));
    rec.step('读取 canvas 像素统计', JSON.stringify(canvas));
    rec.assert('ECharts canvas 存在且有尺寸', !!canvas && canvas.width > 200 && canvas.height > 100, canvas ? canvas.width + 'x' + canvas.height + ' (css ' + canvas.cssW + 'x' + canvas.cssH + ')' : 'canvas 不存在');
    rec.assert('canvas 有实际绘制内容（非透明像素占比 > 1%）', !!canvas && canvas.ratioPct > 1, canvas ? '非透明像素 ' + canvas.nonTransparent + '/' + canvas.pixels + ' = ' + canvas.ratioPct + '%' : 'N/A');
    rec.assert('绘制内容横跨画布（bbox 宽度 > 画布 50%，说明真的画了曲线而不是一角的小点）', !!canvas && canvas.bbox && (canvas.bbox.maxX - canvas.bbox.minX) > canvas.width * 0.5, canvas ? JSON.stringify(canvas.bbox) + ' / canvas ' + canvas.width + 'x' + canvas.height : 'N/A');
    rec.assert('canvas 颜色数 > 3（画了曲线/网格，而不是纯色块）', !!canvas && canvas.colorCount > 3, canvas ? '颜色数=' + canvas.colorCount : 'N/A');

    const chartInfo = await page.evaluate([
      '(() => {',
      '  try {',
      '    if (typeof chart === "undefined" || !chart) return { ok: false, why: "页面上没有 chart 实例" };',
      '    const opt = chart.getOption();',
      '    const lens = (opt.series || []).map((s) => (s.data || []).length);',
      '    return { ok: true, series: (opt.series || []).length, dataLens: lens, xs: ((opt.xAxis || [{}])[0].data || []).length };',
      '  } catch (e) { return { ok: false, why: String(e) }; }',
      '})()',
    ].join('\n'));
    rec.assert('ECharts 实例已挂载且 series 有数据点', !!chartInfo && chartInfo.ok && Array.isArray(chartInfo.dataLens) && chartInfo.dataLens.some((n) => n > 0), JSON.stringify(chartInfo));

    // ── 数值卡片 ──
    const ax = ((await page.text('#ax')) || '').trim();
    const ay = ((await page.text('#ay')) || '').trim();
    const az = ((await page.text('#az')) || '').trim();
    const total = ((await page.text('#total-records')) || '').trim();
    rec.step('读取数值卡片', 'AX=' + ax + ' AY=' + ay + ' AZ=' + az + ' total=' + total);
    const numOk = /^-?\d+(\.\d+)?$/.test(ax) && /^-?\d+(\.\d+)?$/.test(ay) && /^-?\d+(\.\d+)?$/.test(az);
    rec.assert('AX/AY/AZ 卡片显示数值文本', numOk, 'AX=' + ax + ' / AY=' + ay + ' / AZ=' + az);
    rec.assert('累计记录数卡片显示数字', /^\d+$/.test(total) && parseInt(total, 10) > 0, 'total-records=' + total);

    const overlay = await page.evaluate('(() => { const el = document.querySelector("#no-data-overlay"); return el ? getComputedStyle(el).display : null; })()');
    rec.assert('无数据遮罩已隐藏（页面已进入有数据状态）', overlay === 'none' || overlay === null, 'no-data-overlay display=' + overlay);

    // ── DOM 与后端 API 对齐（证明不是写死的假文本）──
    const api = await http.get(server.base + '/api/latest');
    rec.step('/api/latest', 'status=' + api.status + ' body=' + JSON.stringify(api.json).slice(0, 200));
    const same = !!(api.json && Math.abs(Number(api.json.ax) - Number(ax)) < 0.006 && Math.abs(Number(api.json.ay) - Number(ay)) < 0.006);
    rec.assert('卡片数值与 /api/latest 返回一致（±0.006 四舍五入误差）', same, 'API ax=' + (api.json && api.json.ax) + ' ay=' + (api.json && api.json.ay) + ' vs DOM ' + ax + ' / ' + ay);

    // ── 截图 + 页面快照 ──
    const shot = await page.screenshot(path.join(rec.outDir, '01_dashboard_full.png'), { fullPage: true });
    rec.screenshots.push({ file: 'evidence/week13/01_dashboard_full.png', bytes: shot.bytes, at: new Date().toISOString() });
    fs.writeFileSync(path.join(rec.outDir, 'dom_snapshot.txt'), 'URL: ' + server.base + '/\nTITLE: ' + title + '\n\n' + bodyText, 'utf8');

    // ── 控制台错误 ──
    const jsErrors = page.consoleErrors.slice();
    rec.assert('无 JS 控制台错误（含未捕获异常）', jsErrors.length === 0, jsErrors.length ? JSON.stringify(jsErrors) : 'console.error / exceptionThrown 共 0 条');
    rec.metric('JS 控制台错误数', jsErrors.length, '条');
    rec.metric('资源加载 error 日志数（含 favicon 404，仅记录不判定）', page.networkErrors.length, '条', JSON.stringify(page.networkErrors.slice(0, 3)));

    // ── 数据库原始行交叉验证 ──
    const db = await probeDb(['--db', 'week1314', '--sql', 'SELECT id, device_id, ax, ay, az, device_time, server_time, delivery_status, data_origin FROM accelerometer ORDER BY id DESC LIMIT 3']);
    fs.writeFileSync(path.join(rec.outDir, 'db_snapshot.json'), JSON.stringify(db, null, 2), 'utf8');
    rec.assert('数据库中存在与页面同源的加速计行', !!(db.rows && db.rows.length > 0), '最新行 id=' + (db.rows && db.rows[0] && db.rows[0].id) + ' server_time=' + (db.rows && db.rows[0] && db.rows[0].server_time));
    const latestRow = (db.rows && db.rows[0]) || {};
    rec.note('数值卡片与图表的数字来自本机共享 SQLite 库（最新行 server_time=' + latestRow.server_time + ' / device_time=' + latestRow.device_time + '，见 db_snapshot.json）。该库可能同时被主代理会话的真机联调写入，所以本证据只主张「页面能把库里的数渲染出来」，不主张这些行是本证据运行期间采集的。');
    rec.note('页面是真实 Chrome 渲染：canvas 像素统计、series 数据点、DOM 文本都取自页面运行时，不是拼图。');
  },
};
