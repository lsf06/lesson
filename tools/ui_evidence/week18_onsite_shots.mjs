/**
 * 第18周现场证据：连已运行的 5000 实例，截取「历史表补传徽标」与「多源状态」
 *
 * 独立脚本（不走 run.mjs），因为 run.mjs 会强制 startFlask 且拒绝端口被占用，
 * 而 5000 正被任务要求的实例占用、板子也连着它——不能重启。
 *
 * 用法：node tools/ui_evidence/week18_onsite_shots.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import { launchChrome } from './cdp.mjs';
import { Page } from './page.mjs';
import { REPO_ROOT } from './servers.mjs';

const BASE = 'http://127.0.0.1:5000';
const OUT = path.join(REPO_ROOT, 'evidence', 'week18');

const chrome = await launchChrome({ port: 9444 });
const page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
fs.mkdirSync(OUT, { recursive: true });

try {
  // ── 多源状态页 ──
  await page.goto(BASE + '/');
  await page.waitForSelector('#sources-grid .source-card', { timeoutMs: 25000 });
  await page.click('.tab-btn[data-tab="sources"]');
  await page.waitFor('document.querySelector("#sources-grid").innerText.length > 0',
    { timeoutMs: 20000, label: 'sources' });
  await new Promise((r) => setTimeout(r, 2500));

  const cards = await page.evaluate([
    '(() => [...document.querySelectorAll("#sources-grid .source-card")].map((c) => ({',
    '  name: (c.querySelector(".source-card-name") || {}).innerText || "",',
    '  badge: (c.querySelector(".source-card-badge") || {}).innerText || "",',
    '  delay: (c.querySelector(".source-card-delay") || {}).innerText || "",',
    '  age: (c.querySelector(".sc-age") || {}).innerText || "",',
    '})))()',
  ].join('\n'));
  console.log('多源卡片 ' + cards.length + ' 个：');
  cards.forEach((c) => console.log('  ' + c.name + ' | ' + c.badge + ' | ' + c.delay + ' | ' + c.age));

  const s2 = await page.screenshot(path.join(OUT, '02_sources_state.png'));
  console.log('已保存 02_sources_state.png (' + s2.bytes + ' B)');

  // ── 历史表 ──
  await page.click('.tab-btn[data-tab="history"]');
  await page.waitFor('document.querySelectorAll("#sensor-tbody tr").length > 0', { timeoutMs: 20000 });
  await page.evaluate('(() => { loadSensorHistory(); return true; })()');
  await page.waitFor('document.querySelectorAll("#sensor-tbody tr").length > 0', { timeoutMs: 20000 });
  await new Promise((r) => setTimeout(r, 1500));

  const tbl = await page.evaluate([
    '(() => {',
    '  const tb = document.getElementById("sensor-tbody");',
    '  tb.querySelectorAll("tr").forEach((tr) => { tr.style.fontSize = "17px"; });',
    '  tb.querySelectorAll(".origin-badge").forEach((b) => { b.style.fontSize = "14px"; b.style.padding = "3px 8px"; });',
    '  const rows = [...tb.querySelectorAll("tr")];',
    '  let recN = 0, devN = 0, simN = 0;',
    '  rows.forEach((tr) => {',
    '    tr.querySelectorAll(".origin-badge").forEach((b) => {',
    '      if (/\\brec\\b/.test(b.className)) recN++;',
    '      if (/\\bdev\\b/.test(b.className)) devN++;',
    '      if (/\\bsim\\b/.test(b.className)) simN++;',
    '    });',
    '  });',
    '  const rect = tb.getBoundingClientRect();',
    '  return { rows: rows.length, rec: recN, dev: devN, sim: simN,',
    '           box: { x: Math.max(0, rect.x - 6), y: Math.max(0, rect.y - 34),',
    '                  w: Math.min(rect.width + 12, window.innerWidth), h: 400 } };',
    '})()',
  ].join('\n'));
  console.log('历史表 ' + tbl.rows + ' 行 | 真实设备徽标 ' + tbl.dev + ' | 补传徽标 ' + tbl.rec + ' | 注入样例 ' + tbl.sim);

  const s3 = await page.screenshot(path.join(OUT, '03_history_badges.png'));
  console.log('已保存 03_history_badges.png (' + s3.bytes + ' B)');

  // 放大表格区域
  if (tbl.box && tbl.box.w > 50) {
    const { data } = await page.cdp.send('Page.captureScreenshot', {
      format: 'png',
      clip: { x: tbl.box.x, y: tbl.box.y, width: tbl.box.w, height: tbl.box.h, scale: 1.5 },
      captureBeyondViewport: true,
    }, page.sessionId, { timeoutMs: 30000 });
    const buf = Buffer.from(data, 'base64');
    fs.writeFileSync(path.join(OUT, '04_history_zoom.png'), buf);
    console.log('已保存 04_history_zoom.png (' + buf.length + ' B)');
  }

  console.log('\n控制台错误：' + (page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 3)) : '0 条'));
  fs.writeFileSync(path.join(OUT, 'shoot_stats.json'),
    JSON.stringify({ cards, table: tbl, consoleErrors: page.consoleErrors }, null, 2), 'utf8');
} finally {
  try { await page.close(); } catch { /* ignore */ }
  try { await chrome.stop(); } catch { /* ignore */ }
}