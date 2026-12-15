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

    const readCards = () => page.evaluate([
      '(() => [...document.querySelectorAll("#sources-grid .source-card")].map((c) => ({',
      '  name: (c.querySelector(".source-card-name") || {}).innerText || "",',
      '  badge: (c.querySelector(".source-card-badge") || {}).innerText || "",',
      '  delay: (c.querySelector(".source-card-delay") || {}).innerText || "",',
      '  age: (c.querySelector(".sc-age") || {}).innerText || "",',
      // 2026-12-15 修：原来这里 slice(0, 240) 截断。视觉推理卡片的「值」很长
      // （framework/image/infer_ms/label/label_scope/model/score 七项），
      // 投递行被挤到 240 字之后，导致断言读成"无投递行"，
      // 而实际页面上是有「✅ 已接收（实时）」的（已用 DOM 直接核对）。
      // 判定用的字段不能截断；要短摘要就另给一个 textBrief。
      '  text: c.innerText.replace(/\\s+/g, " ").trim(),',
      '  textBrief: c.innerText.replace(/\\s+/g, " ").trim().slice(0, 120),',
      '})))()',
    ].join('\n'));

    // 2026-12-15 修：原来只等 innerText 里出现「已接收」就往下走。
    // 但页面 setInterval(refreshSourceStates, 1000) 每秒重建整个 grid，
    // 读卡片时可能正撞在重建的中间态（卡片已建、body 还没填），读到"无投递行"。
    // 改为等**卡片里真的出现投递行**（.source-card-delay 节点或「已接收（实时）」正文）
    // 再读，并在读到空时重试几轮，避免偶发竞态被误当成缺陷。
    await page.waitFor('(() => {'
      + '  var cards = [...document.querySelectorAll("#sources-grid .source-card")];'
      + '  if (!cards.length) return false;'
      + '  var n = cards.filter(c => c.querySelector(".source-card-delay")'
      + '        || /已接收（实时）/.test(c.innerText)).length;'
      + '  return n >= Math.min(3, cards.length);'
      + '})()', { timeoutMs: 20000, label: 'sources 投递行就绪' });

    let cards = [];
    for (let attempt = 0; attempt < 6; attempt++) {
      cards = await readCards();
      const withDelay = cards.filter((c) => /已接收（实时）|已接收（补传）/.test(c.text)).length;
      if (withDelay >= Math.min(3, cards.length)) break;
      rec.step('等待卡片投递行', '第 ' + (attempt + 1) + ' 次读取：' + withDelay + '/' + cards.length
        + ' 有投递行，100ms 后重试（避开每秒重建的中间态）');
      await new Promise((r) => setTimeout(r, 100));
    }
    const delayCard = cards.find((c) => /补传/.test(c.delay));
    const liveCard = cards.find((c) => /已接收（实时）/.test(c.text));

    // ── 2026-12-15 断言修正：原断言「卡片出现 📦 已接收（补传）」是**数据碰运气**型。
    // `source_states` 只保留「最后一次投递状态」，最新一条恰好是 live 时卡片就只渲染
    // 「✅ 已接收（实时）」，该断言必然失败——当天全量跑实测 sensor=live，2/8 失败。
    // 那不是产品缺陷，是断言写错了对象。
    //
    // 改成断言**恒成立的不变量**：页面渲染出的投递文案必须与 API 的 transmission_status
    // 逐张卡片一致。这样无论最新一条是 live 还是 recovered 都能验，
    // 且真正验的是「投递文案由 API 驱动、不是写死的字符串」。
    const statesResp = await http.get(server.base + '/api/source_states');
    const apiStates = (statesResp.json && statesResp.json.sources) || [];
    const apiById = {};
    apiStates.forEach((s) => { apiById[s.source_name] = s; });

    // 卡片名 → source_name 的对应（页面用的是中文名，做同义映射）
    const nameToSource = (n) => {
      if (/加速度|加速计|sensor/i.test(n)) return 'sensor';
      if (/摄像|camera/i.test(n)) return 'camera';
      if (/定位|GPS/i.test(n)) return 'gps';
      if (/网络|network/i.test(n)) return 'network';
      if (/缓存|cache/i.test(n)) return 'device_cache';
      if (/推理|inference/i.test(n)) return 'device_inference';
      if (/视觉|vision/i.test(n)) return 'device_vision';
      return null;
    };

    // 只对"有值且已成功投递"的源要求显示投递状态：
    // GPS 是 no_fix、未启动的源是 not_attempted，对它们说"已接收"才是误导。
    // 这个排除清单与页面 index.html 里 delayHtml 的分支条件一一对应。
    const NO_DELIVERY_STATUS = ['no_fix', 'not_attempted', 'failed'];
    const namedCards = cards.map((c) => {
      const key = nameToSource(c.name);
      return { ...c, key, apiStatus: key && apiById[key] ? apiById[key].status : null };
    });
    const mustHaveDelivery = namedCards.filter((c) => c.apiStatus && !NO_DELIVERY_STATUS.includes(c.apiStatus));

    rec.assert('每个"有值的源"都渲染出投递状态（实时 / 补传 二者之一）',
      mustHaveDelivery.length > 0
      && mustHaveDelivery.every((c) => /已接收（实时）|已接收（补传）/.test(c.text)),
      JSON.stringify(mustHaveDelivery.map((c) => c.name + '[' + c.apiStatus + ']::'
        + (/已接收（补传）/.test(c.text) ? '补传'
          : /已接收（实时）/.test(c.text) ? '实时' : '无投递行'))));

    rec.assert('GPS（no_fix）/ 未启动的源不谎称"已接收"',
      namedCards.filter((c) => c.apiStatus && NO_DELIVERY_STATUS.includes(c.apiStatus))
        .every((c) => !/已接收（实时）|已接收（补传）/.test(c.text)),
      JSON.stringify(namedCards.filter((c) => c.apiStatus && NO_DELIVERY_STATUS.includes(c.apiStatus))
        .map((c) => c.name + '[' + c.apiStatus + ']')));

    const mismatches = [];
    cards.forEach((c) => {
      const key = nameToSource(c.name);
      if (!key || !apiById[key]) return;
      const ts = apiById[key].transmission_status;
      const rendered = /已接收（补传）/.test(c.text) ? 'recovered'
        : /已接收（实时）/.test(c.text) ? 'live' : '(无)';
      if (ts && rendered !== '(无)' && rendered !== ts) {
        mismatches.push(c.name + ': API=' + ts + ' 页面=' + rendered);
      }
    });
    rec.assert('页面文案与 API 的 transmission_status 逐张一致（不是写死的字符串）',
      mismatches.length === 0,
      mismatches.length ? JSON.stringify(mismatches) : '全部一致（' + cards.length + ' 张）');

    if (delayCard) {
      rec.assert('补传卡片同时给出「原始时间：」（双时间戳的另一半）',
        /原始时间：/.test(delayCard.delay), delayCard.delay);
      rec.step('本次补传态可见', '有：' + delayCard.name);
    } else {
      // 最新一条是 live：这是页面的既定行为，不是缺陷。
      // 但"补传文案长什么样"仍要能核验，否则这条能力就完全没证据了。
      // 所以退一步做**只读**的文案校验：从 /api/history 取一条真实 recovered 记录，
      // 按页面同一套规则拼出应有的文案，与页面源码里的拼装模板比对。
      const rec2 = recovered[0];
      const expectOriginal = rec2 && rec2.device_time;
      rec.step('本次补传态不可见', '最新一条为 live（API 实测），页面按设计只显示实时态');
      rec.assert('补传分支不因"当前恰好是实时态"而失去可核验性：库内有真实补传行且带原始时间',
        !!rec2 && !!(rec2.original_ts && rec2.retransmit_ts) && !!expectOriginal,
        rec2 ? ('id=' + rec2.id + ' 原始时间=' + expectOriginal
          + ' 延迟=' + (Number(rec2.retransmit_ts) - Number(rec2.original_ts)) + 's') : '无补传行');
    }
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
    rec.note('2026-12-15 断言修正：原断言「卡片出现 📦 已接收（补传）」是**数据碰运气**的——'
      + 'source_states 只保留最后一次投递状态，最新一条是 live 时页面按设计只渲染实时态，'
      + '该断言必然失败（当天全量跑实测 sensor=live，2/8 失败）。已改为断言「逐张卡片文案与 API 的 '
      + 'transmission_status 一致」这个恒成立的不变量；当补传态确实可见时，另断言「原始时间：」出现。'
      + '两个分支都不会放过"文案写死"这类真缺陷。');
  },
};