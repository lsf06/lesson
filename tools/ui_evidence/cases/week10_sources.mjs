/**
 * 第10周：多源状态卡片 —— 数据年龄/陈旧态 + no_fix 不得写成「设备故障」
 * 服务：week10_multi_source_state / 端口 5010
 *
 * 只读取证：不改库、不调注入接口。库内 gps 源当前就是 no_fix 状态（此前人工测试留下的演示态），
 * 正好用来验证「无有效解 != 故障」这条红线。
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week10_multi_source_states',
  week: 'week10',
  title: '第10周 多源卡片：数据年龄/陈旧态 + no_fix 不写成故障',
  evidenceSubdir: 'week10',
  server: { dir: 'week10_multi_source_state', port: 5010 },
  meta: {
    '数据来源': '库内既有 source_states（sensor/camera/network 为 2026-10-09 批次；gps 为演示态 no_fix + 回放坐标）',
    '是否改库': '否（本用例只读；未调用 /api/simulate_no_fix）',
  },

  async run({ page, rec, server, http, probeDb }) {
    const api = await http.get(server.base + '/api/source_states');
    rec.step('/api/source_states', 'status=' + api.status);
    const apiSources = (api.json && api.json.sources) || [];
    rec.assert('/api/source_states 返回 4 个数据源', api.status === 200 && apiSources.length >= 4, '源=' + JSON.stringify(apiSources.map((s) => s.source_name)));
    const gpsApi = apiSources.find((s) => s.source_name === 'gps');
    rec.assert('后端把 gps 标为 no_fix（不是 failed）', !!gpsApi && gpsApi.status === 'no_fix', gpsApi ? 'status=' + gpsApi.status : 'N/A');

    await page.goto(server.base + '/');
    await page.waitForSelector('#sources-grid', { timeoutMs: 15000 });
    await page.click('.tab-btn[data-tab="sources"]');
    await page.waitFor('document.querySelector("#tab-sources").classList.contains("active")', { timeoutMs: 5000 });
    await page.waitFor('document.querySelectorAll("#sources-grid .source-card").length >= 4', { timeoutMs: 10000, label: '4 张源卡片' });

    const cards = await page.evaluate([
      '(() => [...document.querySelectorAll("#sources-grid .source-card")].map((c) => ({',
      '  name: ((c.querySelector(".source-card-name") || {}).innerText || "").trim(),',
      '  badge: ((c.querySelector(".source-card-badge") || {}).innerText || "").trim(),',
      '  badgeClass: (c.querySelector(".source-card-badge") || {}).className || "",',
      '  cls: c.className,',
      '  age: ((c.querySelector(".sc-age") || {}).innerText || "").trim(),',
      '  ageClass: (c.querySelector(".sc-age") || {}).className || "",',
      '  previous: ((c.querySelector(".source-card-previous") || {}).innerText || "").trim(),',
      '  text: c.innerText.replace(/\s+/g, " ").trim(),',
      '})))()',
    ].join('\n'));
    fs.writeFileSync(path.join(rec.outDir, 'source_cards.json'), JSON.stringify(cards, null, 2), 'utf8');
    rec.step('读取多源卡片', JSON.stringify(cards.map((c) => [c.name, c.badge, c.age])).slice(0, 600));

    rec.assert('4 张数据源卡片都渲染出来', cards.length >= 4, '卡片数=' + cards.length + ' 名称=' + JSON.stringify(cards.map((c) => c.name)));
    rec.assert('每张卡片都显示数据年龄（x秒前 / x分x秒前 / 刚刚 / --）', cards.length > 0 && cards.every((c) => /前|刚刚|--/.test(c.age)), JSON.stringify(cards.map((c) => c.age)));
    rec.assert('存在「已过期」陈旧态标注（.sc-age.stale 或 [已过期]）', cards.some((c) => /sc-age stale/.test(c.ageClass) || /已过期/.test(c.age)), JSON.stringify(cards.map((c) => [c.age, c.ageClass])));
    rec.assert('陈旧卡片带 stale 样式（左侧橙色边框 / 徽章 🟡 过期）', cards.some((c) => /source-card stale/.test(c.cls) || /🟡 过期/.test(c.badge)), JSON.stringify(cards.map((c) => [c.cls, c.badge])));

    const gps = cards.find((c) => /位置|GPS/.test(c.name));
    rec.assert('GPS 卡片存在（no_fix 用例载体）', !!gps, JSON.stringify(cards.map((c) => c.name)));
    rec.assert('no_fix 显示为「无有效解（非故障）」', !!gps && /无有效解/.test(gps.badge) && /非故障/.test(gps.badge), gps ? gps.badge : 'N/A');
    rec.assert('no_fix 没有被写成设备故障（无「❌ 失败」、无 failed 样式）', !!gps && !/失败/.test(gps.badge) && !/ failed/.test(gps.cls) && !/failed/.test(gps.badgeClass), gps ? JSON.stringify({ badge: gps.badge, cls: gps.cls, badgeClass: gps.badgeClass }) : 'N/A');
    rec.assert('no_fix 卡片仍保留上次成功的回放坐标（标注为陈旧数据）', !!gps && /陈旧数据/.test(gps.previous) && /31\.2304/.test(gps.previous), gps ? gps.previous : 'N/A');

    await page.screenshot(path.join(rec.outDir, '01_sources_stale_and_no_fix.png'));
    rec.screenshots.push({ file: 'evidence/week10/01_sources_stale_and_no_fix.png', bytes: fs.statSync(path.join(rec.outDir, '01_sources_stale_and_no_fix.png')).size, at: new Date().toISOString() });
    fs.writeFileSync(path.join(rec.outDir, 'dom_snapshot.txt'), await page.evaluate('document.body.innerText'), 'utf8');

    const db = await probeDb(['--db', 'week10', '--sql', 'SELECT source_name, status, latest_value, previous_value, last_observation_time FROM source_states ORDER BY source_name']);
    fs.writeFileSync(path.join(rec.outDir, 'db_snapshot.json'), JSON.stringify(db, null, 2), 'utf8');
    const dbGps = (db.rows || []).find((r) => r.source_name === 'gps');
    rec.assert('库内 gps 行与 DOM 一致（status=no_fix 且有 previous_value）', !!dbGps && dbGps.status === 'no_fix' && !!dbGps.previous_value, dbGps ? 'status=' + dbGps.status : 'N/A');

    rec.assert('页面无 JS 控制台错误', page.consoleErrors.length === 0, page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');
    rec.note('gps 的坐标是库内 seed 的「回放数据-仅供演示」，无真实 GNSS 硬件；设备时间停留在 2026-10-29 演示批次。');
    rec.note('sensor/camera/network 卡片的数据来自 2026-10-09 的历史批次，年龄显示为「分钟级/小时级前 + 已过期」，这是真实年龄而不是新采集。');
    rec.note('本用例没有调用 /api/simulate_no_fix，避免改库；no_fix 状态是库内既有状态（上次人工测试留下）。');
  },
};
