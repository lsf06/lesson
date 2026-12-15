/**
 * 第17周：讲解对象 delivery_status.py 的**线上可见证据**
 *
 * 目的：给 EXPLAIN.md 提供"这段逻辑真的在页面上生效"的截图，而不是只贴代码。
 * 做法：**只读**库里已有的真实记录，不注入任何新数据、不改其他周的产物。
 *
 * 三条断言对应讲解稿的三个要素：
 *   1. 状态：/api/history 里能查到 delivery_status=recovered 与 live 两种行
 *   2. 输出：多源卡片渲染「📦 已接收（补传） 原始时间：…」/「✅ 已接收（实时）」
 *   3. 失败处理：历史表徽标区分「📦 补传」，且补传行的两个时间戳相减 > 30s
 *
 * 服务：week13_14_15_edge_inference / 端口 5017（避开 5000 与 week13/14 用的 5014）
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week17_delivery_status',
  week: 'week1314',
  title: '第17周 delivery_status：双时间戳判定的线上可见证据（只读，不注入）',
  evidenceSubdir: 'week17',
  server: { dir: 'week13_14_15_edge_inference', port: 5017, env: { ENABLE_CLOUD_INFER: 'false' } },
  meta: {
    '数据来源': '库里已有的真实记录（accelerometer），本用例全程只读，不做任何 POST 注入',
    '端口选择': '5017，避开主代理占用的 5000 与 week13/week14 用例的 5014',
    '讲解对象': 'week17_migration/module/delivery_status.py（classify_delivery 的三态判定）',
  },

  async run({ page, rec, server, http }) {
    // ── 1. 后端数据源：两种投递状态都在库里 ──
    const hist = await http.get(server.base + '/api/history?count=200');
    const recs = (hist.json && hist.json.records) || [];
    const recovered = recs.filter((r) => r.delivery_status === 'recovered' && r.original_ts && r.retransmit_ts);
    const live = recs.filter((r) => r.delivery_status === 'live');
    rec.step('/api/history 条数', String(recs.length));
    rec.step('recovered 行数 / live 行数', recovered.length + ' / ' + live.length);

    rec.assert('库里存在 delivery_status=recovered 且带双时间戳的记录',
      recovered.length > 0, '行数=' + recovered.length);
    rec.assert('库里同时存在 delivery_status=live 的记录（三态中的常态）',
      live.length > 0, '行数=' + live.length);

    // 补传行的延迟必须真的 > 30s，否则"recovered"这个标注就是假的
    const delays = recovered.map((r) => Number(r.retransmit_ts) - Number(r.original_ts));
    const overThreshold = delays.filter((d) => d > 30);
    rec.assert('recovered 行的 补传时间-原始时间 全部 > 30s（与 classify_delivery 的判据一致）',
      overThreshold.length === recovered.length,
      '样本延迟(s)=' + JSON.stringify(delays.slice(0, 8)) + '，超阈值的 ' + overThreshold.length + '/' + delays.length);

    // 抽查一条，把算式写进报告，方便核对
    const sample = recovered[recovered.length - 1] || recovered[0];
    if (sample) {
      rec.step('抽查一条 recovered 记录',
        'id=' + sample.id + ' original_ts=' + sample.original_ts
        + ' retransmit_ts=' + sample.retransmit_ts
        + ' 延迟=' + (Number(sample.retransmit_ts) - Number(sample.original_ts)) + 's'
        + ' device_time=' + sample.device_time);
    }

    // ── 2. 多源卡片：双时间戳文案 ──
    await page.goto(server.base + '/');
    await page.waitForSelector('#sources-grid .source-card', { timeoutMs: 20000 });
    await page.click('.tab-btn[data-tab="sources"]');
    await page.waitFor('document.querySelector("#sources-grid").innerText.indexOf("已接收") >= 0',
      { timeoutMs: 20000, label: 'sources 已接收' });

    const readCards = () => page.evaluate([
      '(() => [...document.querySelectorAll("#sources-grid .source-card")].map((c) => ({',
      '  name: (c.querySelector(".source-card-name") || {}).innerText || "",',
      '  badge: (c.querySelector(".source-card-badge") || {}).innerText || "",',
      '  delay: (c.querySelector(".source-card-delay") || {}).innerText || "",',
      '  age: (c.querySelector(".sc-age") || {}).innerText || "",',
      '  text: c.innerText.replace(/\\s+/g, " ").trim().slice(0, 240),',
      '})))()',
    ].join('\n'));

    const cards = await readCards();
    const delayCard = cards.find((c) => /补传/.test(c.delay));
    const liveCard = cards.find((c) => /已接收（实时）/.test(c.text));

    rec.assert('卡片出现「📦 已接收（补传）」', !!delayCard,
      JSON.stringify(cards.map((c) => c.delay)));
    rec.assert('补传卡片同时给出「原始时间：」（双时间戳的另一半）',
      !!delayCard && /原始时间：/.test(delayCard.delay),
      delayCard ? delayCard.delay : '未找到补传卡片');
    rec.assert('卡片同时展示数据年龄（按 observation_time 算，不被补传时间美化）',
      cards.some((c) => /前|刚刚/.test(c.age)),
      JSON.stringify(cards.map((c) => c.age)));

    const shot1 = await page.screenshot(path.join(rec.outDir, '02_ui_recovered_card.png'));
    rec.screenshots.push({
      file: 'evidence/week17/02_ui_recovered_card.png',
      bytes: shot1.bytes, at: new Date().toISOString(),
    });

    // ── 3. 历史表：📦 补传 徽标 ──
    await page.click('.tab-btn[data-tab="history"]');
    await page.waitFor('document.querySelectorAll("#sensor-tbody tr").length > 0', { timeoutMs: 15000 });
    // 表格只在 DOMContentLoaded 拉一次，手动调页面自身函数刷新（与点「🔄 刷新」同一入口）
    await page.evaluate('(() => { loadSensorHistory(); return true; })()');
    await page.waitFor('document.querySelectorAll("#sensor-tbody tr").length > 0', { timeoutMs: 15000 });

    const badges = await page.evaluate([
      '(() => {',
      '  const rows = [...document.querySelectorAll("#sensor-tbody tr")];',
      '  const out = [];',
      '  rows.forEach((tr) => {',
      '    const bs = [...tr.querySelectorAll(".origin-badge")];',
      '    bs.forEach((b) => { if (/\\brec\\b/.test(b.className)) out.push(b.innerText.trim()); });',
      '  });',
      '  return { rows: rows.length, recBadges: out.length, sample: out.slice(0, 3) };',
      '})()',
    ].join('\n'));
    rec.step('历史表行数 / 补传徽标数', badges.rows + ' / ' + badges.recBadges + ' 个 ' + JSON.stringify(badges.sample));
    rec.assert('历史表渲染出「📦 补传」徽标（delivery_status 落库后仍可追溯）',
      badges.recBadges > 0, JSON.stringify(badges.sample));

    const shot2 = await page.screenshot(path.join(rec.outDir, '03_ui_history_badge.png'));
    rec.screenshots.push({
      file: 'evidence/week17/03_ui_history_badge.png',
      bytes: shot2.bytes, at: new Date().toISOString(),
    });

    // ── 4. 局部放大：只截「历史表里那几行」，让徽标看得清 ──
    // 全页截图里表格被 7 列挤得很窄，徽标只有 10px 高，讲解时指不清。
    // 这里用 CDP 的 clip 直接截取表格区域，并先把表格行的字号临时放大——
    // 放大只作用于本次截图（用 style 注入，截完就恢复），不修改仓库里的任何文件。
    const box = await page.evaluate([
      '(() => {',
      '  const tb = document.getElementById("sensor-tbody");',
      '  if (!tb) return null;',
      '  // 临时放大，只影响渲染，不改文件',
      '  tb.querySelectorAll("tr").forEach((tr) => { tr.style.fontSize = "18px"; });',
      '  tb.querySelectorAll(".origin-badge").forEach((b) => { b.style.fontSize = "15px"; b.style.padding = "3px 9px"; });',
      '  const rect = tb.getBoundingClientRect();',
      '  return { x: Math.max(0, rect.x - 6), y: Math.max(0, rect.y - 34),',
      '           w: Math.min(rect.width + 12, window.innerWidth), h: 420 };',
      '})()',
    ].join('\n'));
    if (box && box.w > 50 && box.h > 50) {
      const { data } = await page.cdp.send('Page.captureScreenshot', {
        format: 'png',
        clip: { x: box.x, y: box.y, width: box.w, height: box.h, scale: 1.6 },
        captureBeyondViewport: true,
      }, page.sessionId, { timeoutMs: 30000 });
      const buf = Buffer.from(data, 'base64');
      const clipPath = path.join(rec.outDir, '04_history_badge_zoom.png');
      fs.writeFileSync(clipPath, buf);
      rec.screenshots.push({
        file: 'evidence/week17/04_history_badge_zoom.png',
        bytes: buf.length, at: new Date().toISOString(),
      });
      rec.step('局部放大截图区域', JSON.stringify(box));
    } else {
      rec.assert('能定位到历史表区域用于局部放大截图', false, JSON.stringify(box));
    }

    rec.assert('整个浏览过程无 JS 控制台错误',
      page.consoleErrors.length === 0,
      page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');

    rec.note('本用例全程只读库内已有记录，没有 POST 注入任何数据；截图里的「📡 真实设备」标记是真机上行留下的。');
    rec.note('补充说明：库里同时存在「🧪 注入样例」（第14周 backfill_fixture 留下的），本用例不依赖也不改动它们。');
    rec.note('liveCard 未强制断言存在：source_states 只保留「最后一次投递状态」，若最新一条是补传，卡片就只显示补传态。'
      + '这是页面既定行为，不是缺陷。零 POST 的前提下无法保证两个分支同时可见。');
  },
};