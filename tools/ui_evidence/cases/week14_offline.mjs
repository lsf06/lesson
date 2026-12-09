/**
 * 第14周：断网态离线横幅 + 「本地缓存后补传」双状态（补传 / 实时、原始观测时间）
 * 服务：week13_14_15_edge_inference / 端口 5014（与 week13 用例共用，ENABLE_CLOUD_INFER=false）
 *
 * 顺序很关键：source_states 只保存「最后一次投递状态」，所以先在补传注入后验证「📦 补传」，
 * 再注入一条实时上行验证「✅ 实时」，两者互斥切换，正好构成双状态对照。
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { PYTHON } from '../servers.mjs';

const execFileAsync = promisify(execFile);

const PY_ENV = () => ({ ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' });

export const uiCase = {
  id: 'week14_offline',
  week: 'week1314',
  title: '第14周断网态：离线横幅 + 本地缓存后补传的双状态渲染',
  evidenceSubdir: 'week14',
  server: { dir: 'week13_14_15_edge_inference', port: 5014, env: { ENABLE_CLOUD_INFER: 'false' } },
  meta: {
    '断网态注入方式': '启动服务时 ENABLE_CLOUD_INFER=false（app.py:1915-1931 的既有开关，等价于无可用云端），非拔网线',
    '补传数据': '用仓库自带 tools/backfill_fixture.py 通过真实 POST /api/upload 注入，data_origin=simulated，页面打「🧪 注入样例」',
    '实时对照': '再 POST 一条 original_ts≈now 的上行，服务端判 delivery_status=live，用于对照“实时”分支',
  },

  async run({ page, rec, server, http, repoRoot }) {
    // ── 1. 后端断网态 ──
    const off = await http.get(server.base + '/api/offline_status');
    rec.step('/api/offline_status', JSON.stringify(off.json));
    rec.assert('/api/offline_status 报告 offline_mode=true', off.status === 200 && off.json && off.json.offline_mode === true, JSON.stringify(off.json));
    rec.assert('cloud_available=false 且 banner_text 非空', !!(off.json && off.json.cloud_available === false && off.json.banner_text), 'banner_text=' + JSON.stringify(off.json && off.json.banner_text));

    // ── 2. 页面离线横幅 ──
    await page.goto(server.base + '/');
    await page.waitForSelector('#offline-banner', { timeoutMs: 15000 });
    await page.waitFor('document.querySelector("#offline-banner").classList.contains("visible")', { timeoutMs: 8000, label: 'banner visible' });
    const bannerClass = await page.className('#offline-banner');
    const bannerText = ((await page.text('#offline-banner')) || '').trim();
    const bannerRect = await page.evaluate('(() => { const el = document.querySelector("#offline-banner"); const r = el.getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height), display: getComputedStyle(el).display }; })()');
    rec.step('读取离线横幅', bannerClass + ' | ' + bannerText + ' | ' + JSON.stringify(bannerRect));
    rec.assert('离线横幅 class 含 visible', /visible/.test(bannerClass || ''), 'class=' + bannerClass);
    rec.assert('横幅在视口中真实可见（宽高 > 0 且 display 非 none）', bannerRect.w > 100 && bannerRect.h > 0 && bannerRect.display !== 'none', JSON.stringify(bannerRect));
    rec.assert('横幅文案说明已切到本地推理', /本地安全推理/.test(bannerText), bannerText);
    const shot1 = await page.screenshot(path.join(rec.outDir, '01_offline_banner.png'));
    rec.screenshots.push({ file: 'evidence/week14/01_offline_banner.png', bytes: shot1.bytes, at: new Date().toISOString() });

    // ── 3. 用仓库自带工具注入「补传」数据（真实 HTTP /api/upload）──
    const py = fs.existsSync(PYTHON) ? PYTHON : 'python';
    const fixScript = path.join(repoRoot, 'week13_14_15_edge_inference', 'tools', 'backfill_fixture.py');
    let inject = { ok: false, out: '' };
    try {
      const r = await execFileAsync(py, [fixScript, '--url', server.base, '--count', '2', '--delay', '45'],
        { cwd: repoRoot, maxBuffer: 4 * 1024 * 1024, env: PY_ENV() });
      inject = { ok: true, out: r.stdout };
    } catch (e) {
      inject = { ok: false, out: (e.stdout || '') + '\n' + (e.stderr || '') + '\n' + e.message };
    }
    fs.writeFileSync(path.join(rec.outDir, 'backfill_fixture_output.txt'), inject.out, 'utf8');
    rec.step('运行 tools/backfill_fixture.py', inject.out.split('\n').slice(-4).join(' | '));
    rec.assert('补传注入工具返回 PASS（recovered + simulated）', inject.ok && /PASS/.test(inject.out), inject.out.split('\n').filter((l) => /PASS|FAIL|FATAL/.test(l)).join(' / '));

    const hist = await http.get(server.base + '/api/history?count=100');
    const recs = (hist.json && hist.json.records) || [];
    const injected = recs.filter((r) => r.data_origin === 'simulated' && r.delivery_status === 'recovered' && r.original_ts && r.retransmit_ts);
    const delays = injected.map((r) => r.retransmit_ts - r.original_ts);
    rec.assert('/api/history 中存在 data_origin=simulated + delivery_status=recovered 的行', injected.length > 0, '行数=' + injected.length + '，延迟(s)=' + JSON.stringify(delays.slice(0, 6)));
    rec.assert('补传行的「原始观测时刻」与「补传接收时刻」相差 >= 30s（本地缓存后才送达）', delays.some((d) => d >= 30), 'delays=' + JSON.stringify(delays.slice(0, 6)));

    // ── 4. 多源卡片：补传态（原始时间）──
    const readCards = () => page.evaluate([
      '(() => [...document.querySelectorAll("#sources-grid .source-card")].map((c) => ({',
      '  name: (c.querySelector(".source-card-name") || {}).innerText || "",',
      '  badge: (c.querySelector(".source-card-badge") || {}).innerText || "",',
      '  delay: (c.querySelector(".source-card-delay") || {}).innerText || "",',
      '  age: (c.querySelector(".sc-age") || {}).innerText || "",',
      '  text: c.innerText.replace(/\\s+/g, " ").trim().slice(0, 240),',
      '})))()',
    ].join('\n'));
    await page.goto(server.base + '/');
    await page.waitForSelector('#sources-grid .source-card', { timeoutMs: 15000 });
    await page.click('.tab-btn[data-tab="sources"]');
    await page.waitFor('document.querySelector("#sources-grid").innerText.indexOf("补传") >= 0', { timeoutMs: 15000, label: 'sources 补传' });
    const cards = await readCards();
    fs.writeFileSync(path.join(rec.outDir, 'source_cards_backfill.json'), JSON.stringify(cards, null, 2), 'utf8');
    const delayCard = cards.find((c) => /补传/.test(c.delay));
    rec.assert('多源卡片显示「📦 已接收（补传）+ 原始时间」（= 本地缓存时的观测时刻）',
      !!delayCard && /原始时间：/.test(delayCard.delay),
      delayCard ? delayCard.delay : JSON.stringify(cards.map((c) => c.delay)));
    rec.assert('多源卡片同时显示数据年龄（⏱ x秒前 / x分x秒前）', cards.some((c) => /前|刚刚/.test(c.age)), JSON.stringify(cards.map((c) => c.age)));
    const shot2 = await page.screenshot(path.join(rec.outDir, '02_sources_backfill_card.png'));
    rec.screenshots.push({ file: 'evidence/week14/02_sources_backfill_card.png', bytes: shot2.bytes, at: new Date().toISOString() });

    // ── 5. 历史表：📦 补传 + 🧪 注入样例 ──
    await page.click('.tab-btn[data-tab="history"]');
    await page.waitFor('document.querySelectorAll("#sensor-tbody tr").length > 0', { timeoutMs: 10000 });
    // 2026-12-09 修：表格只在 DOMContentLoaded 拉一次 /api/sensor_history（index.html:1541），
    // 而补传注入发生在本用例开页之后，不刷新就还是注入前的旧快照。
    // 这里直接调页面自身的 loadSensorHistory()（与点「🔄 刷新」按钮同一函数）。
    await page.evaluate('(() => { loadSensorHistory(); return true; })()');
    await page.waitFor('document.querySelectorAll("#sensor-tbody tr").length > 0', { timeoutMs: 15000 });
    // 注意：/api/sensor_history 是 ORDER BY id DESC LIMIT 200 之后 result.reverse()（app.py:1138），
    // 即**按时间正序**返回，最新行在表格底部。原来只取前 12 行（slice(0,12)）看到的是最老的
    // 真机数据，永远看不到刚注入的 simulated 行——那是取行姿势错了，不是页面没打标记。
    // 这里扫全部行，并额外断言「最新一行就在末尾」。
    const histRows = await page.evaluate([
      '(() => {', 
      '  const rows = [...document.querySelectorAll("#sensor-tbody tr")];',
      '  return rows.map((tr) => ({',
      '    text: tr.innerText.replace(/\\s+/g, " ").trim(),',
      '    badges: [...tr.querySelectorAll(".origin-badge")].map((b) => ({ cls: b.className, text: b.innerText.trim() })),',
      '  }));',
      '})()',
    ].join('\n'));
    fs.writeFileSync(path.join(rec.outDir, 'history_rows.json'), JSON.stringify(histRows, null, 2), 'utf8');
    rec.step('历史表行数', histRows.length + ' 行；首行=' + (histRows[0] || {}).text + '；末行=' + ((histRows[histRows.length - 1] || {}).text));
    const recBadges = histRows.flatMap((r) => r.badges).filter((b) => /\brec\b/.test(b.cls));
    const simBadges = histRows.flatMap((r) => r.badges).filter((b) => /\bsim\b/.test(b.cls));
    rec.assert('历史表出现「📦 补传」徽章', recBadges.length > 0, JSON.stringify(recBadges.slice(0, 3)));
    rec.assert('补传行同时标注「🧪 注入样例」（诚实标注，未冒充真机）', simBadges.length > 0,
      'sim 徽章数=' + simBadges.length + '；含注入样例的行数=' + histRows.filter((r) => /注入样例/.test(r.text)).length);
    rec.assert('表格按时间正序展示（最新一行为刚注入的样例，在表末）',
      /注入样例/.test((histRows[histRows.length - 1] || {}).text || ''),
      '末行=' + ((histRows[histRows.length - 1] || {}).text));
    const shot3 = await page.screenshot(path.join(rec.outDir, '03_history_backfill_badges.png'));
    rec.screenshots.push({ file: 'evidence/week14/03_history_backfill_badges.png', bytes: shot3.bytes, at: new Date().toISOString() });

    // ── 6. 实时的上行 → 卡片切到「✅ 已接收（实时）」（双状态对照）──
    const nowD = new Date();
    const pad2 = (n) => String(n).padStart(2, '0');
    const dtStr = nowD.getFullYear() + '-' + pad2(nowD.getMonth() + 1) + '-' + pad2(nowD.getDate()) + ' ' +
      pad2(nowD.getHours()) + ':' + pad2(nowD.getMinutes()) + ':' + pad2(nowD.getSeconds());
    const nowSec = Math.floor(Date.now() / 1000);
    const liveRes = await http.post(server.base + '/api/upload', {
      device_id: 'group01_esp32s3eye', ax: 0.05, ay: -0.02, az: 9.79,
      device_time: dtStr, original_ts: nowSec, retransmit_ts: nowSec,
      data_origin: 'simulated',
      device_inference: { label: 'still', source: 'device', computed_at: dtStr },
    });
    rec.step('[注入] 实时上行', 'status=' + liveRes.status + ' ' + JSON.stringify(liveRes.json));
    rec.assert('[注入] 实时上行被服务端判为 delivery_status=live 并返回 ok', liveRes.status === 200 && liveRes.json && liveRes.json.status === 'ok', JSON.stringify(liveRes.json));
    const hist2 = await http.get(server.base + '/api/history?count=100');
    const recs2 = (hist2.json && hist2.json.records) || [];
    const liveRows = recs2.filter((r) => r.data_origin === 'simulated' && r.delivery_status === 'live');
    rec.assert('/api/history 同时存在 live 与 recovered 两种投递状态的注入行（双状态数据源）', liveRows.length > 0 && injected.length > 0, 'live=' + liveRows.length + ' / recovered=' + injected.length);

    await page.goto(server.base + '/');
    await page.waitForSelector('#sources-grid .source-card', { timeoutMs: 15000 });
    await page.click('.tab-btn[data-tab="sources"]');
    await page.waitFor('document.querySelector("#sources-grid").innerText.indexOf("已接收（实时）") >= 0', { timeoutMs: 15000, label: 'sources 实时' });
    const cardsLive = await readCards();
    fs.writeFileSync(path.join(rec.outDir, 'source_cards_live.json'), JSON.stringify(cardsLive, null, 2), 'utf8');
    const liveCard = cardsLive.find((c) => /已接收（实时）/.test(c.text));
    rec.assert('收到实时上行后卡片显示「✅ 已接收（实时）」（与补传态互斥切换）', !!liveCard, liveCard ? liveCard.text : JSON.stringify(cardsLive.map((c) => c.delay)));
    rec.assert('同一页面既呈现过「补传」也呈现过「实时」两种投递状态（双状态渲染已验证）', !!delayCard && !!liveCard, JSON.stringify({ 补传: !!delayCard, 实时: !!liveCard }));
    const shot4 = await page.screenshot(path.join(rec.outDir, '04_sources_live_card.png'));
    rec.screenshots.push({ file: 'evidence/week14/04_sources_live_card.png', bytes: shot4.bytes, at: new Date().toISOString() });

    // ── 7. 控制台错误 ──
    rec.assert('整个过程无 JS 控制台错误', page.consoleErrors.length === 0, page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');
    rec.metric('资源加载 error 日志数（含 favicon 404，仅记录）', page.networkErrors.length, '条');

    rec.note('「断网」是用 app.py 既有开关 ENABLE_CLOUD_INFER=false 构造的配置级离线（OFFLINE_REASON=no_api_key），不是真的拔网线；横幅文案因此是「云端大模型不可用：已切换至本地安全推理」。');
    rec.note('页面里不存在「本地已保存、远端待接收」这句字面文案：服务端只收到已补传成功的数据，没有「待接收」这个状态。等价语义由「📦 已接收（补传）+ 原始时间」「✅ 已接收（实时）」两种卡片状态承担（本用例已断言两者互斥切换）。真机断网环形队列本身需实物复测，不在本证据范围内。');
    rec.note('补传行与实时行都用 data_origin=simulated 注入，页面打了「🧪 注入样例」标记；不能当成真机断网补传。');
    rec.note('注意：该库同时被主代理会话的真机联调写入（accelerometer 里有真实设备行），本用例的注入行已用 data_origin=simulated 区分。');
  },
};
