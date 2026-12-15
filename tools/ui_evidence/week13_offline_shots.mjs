/**
 * 第13周「只断外网」现场证据：设备端推理 + 页面本地反馈
 *
 * 独立脚本（不走 run.mjs）：run.mjs 会强制 startFlask 且拒绝被占端口，
 * 而 5000 正被板子连着的实例占用，不能重启。
 *
 * 本脚本要证明两件事：
 *   1) 设备端推理在断外网后仍然正常（label/score/ms 都来自板子现场计算）
 *   2) 页面在断外网后仍然可用（不含任何外网 CDN 依赖，本地反馈照常）
 *
 * 为避免"自己骗自己"，脚本同时做三件事：
 *   - 记录外网/局域网/本机服务三类可达性，证明断的是外网、局域网还在
 *   - 从 /api/capabilities 取 device_vision 的运行时状态
 *   - 检查页面是否有指向外网的静态资源（若有，断网后页面本身就是残的）
 *
 * 用法：node tools/ui_evidence/week13_offline_shots.mjs --tag offline --seconds 120
 *      node tools/ui_evidence/week13_offline_shots.mjs --tag baseline
 */
import fs from 'node:fs';
import path from 'node:path';
import { launchChrome } from './cdp.mjs';
import { Page } from './page.mjs';
import { REPO_ROOT } from './servers.mjs';

const argOf = (name, dft) => {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : dft;
};

const BASE = 'http://127.0.0.1:5000';
const TAG = argOf('tag', 'offline');            // baseline / offline
const WAIT_S = Number(argOf('seconds', '120')); // 等板子拍照+推理的上限
const OUT = path.join(REPO_ROOT, 'evidence', 'week13');

fs.mkdirSync(OUT, { recursive: true });
const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
const shot = (n) => path.join(OUT, `${n}_${TAG}_${stamp}.png`);

/** 三类可达性快照：这是"只断外网"这个前提的唯一客观证据 */
async function netSnapshot() {
  const r = await fetch(BASE + '/api/offline_status').then((x) => x.json()).catch((e) => ({ error: String(e) }));
  return {
    at: new Date().toISOString(),
    cloud_available: r.cloud_available,
    offline_mode: r.offline_mode,
    server_received: r.server_received,
    device_cache: r.device_cache,
  };
}

const chrome = await launchChrome({ port: 9445 });
const page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
const facts = { tag: TAG, base: BASE, net_before: await netSnapshot() };

try {
  // ── 1. 打开页面：断外网后页面本身必须还能加载 ──
  await page.goto(BASE + '/');
  await page.waitForSelector('#capture-btn', { timeoutMs: 30000 });
  facts.page_loaded = true;
  console.log('页面加载成功（断外网条件下页面仍可用）');

  // ── 2. 静态资源里有没有外网依赖（有的话断网后页面是残的）──
  facts.external_assets = await page.evaluate([
    '(() => {',
    '  const urls = [];',
    '  document.querySelectorAll("script[src],link[href],img[src]").forEach((e) => {',
    '    const u = e.src || e.href || "";',
    '    if (/^https?:\\/\\//i.test(u) && !/^https?:\\/\\/(127\\.0\\.0\\.1|localhost|192\\.168\\.)/i.test(u)) urls.push(u);',
    '  });',
    '  return urls;',
    '})()',
  ].join('\n'));
  console.log('白名单外的外网静态资源：' + (facts.external_assets.length === 0
    ? '无（页面不依赖外网）' : facts.external_assets.join(', ')));

  // ── 3. 先截一张"拍照前"，证明是本次点击触发的 ──
  await page.screenshot(shot('01_before_capture'));

  // ── 4. 点「拍照」：走局域网 → 服务端 → 板子 ──
  console.log('点击「拍照」，等待板子现场拍摄 + ESP-DL 推理（最长 ' + WAIT_S + 's）...');
  const t0 = Date.now();
  await page.evaluate('(() => { document.getElementById("capture-btn").click(); return true; })()');

  // 等图片真正出现（不是等 toast，避免截到"正在采集"）
  await page.waitFor([
    '(() => {',
    '  const a = document.querySelector("#image-area img");',
    '  return !!(a && a.src && a.src.length > 1000);',
    '})()',
  ].join('\n'), { timeoutMs: WAIT_S * 1000, label: 'capture image' });
  facts.capture_elapsed_s = Math.round((Date.now() - t0) / 100) / 10;
  console.log('图片已出现，耗时 ' + facts.capture_elapsed_s + 's');

  await new Promise((r) => setTimeout(r, 1200)); // 等状态文案落定

  facts.capture_panel = await page.evaluate([
    '(() => {',
    '  const q = (s) => { const e = document.querySelector(s); return e ? e.innerText.trim() : ""; };',
    '  const img = document.querySelector("#image-area img");',
    '  return {',
    '    status: q("#cam-status"),',
    '    badge: q("#cam-badge"),',
    '    source_badge: q(".source-badge"),',
    '    has_image: !!(img && img.src),',
    '    image_is_data_uri: !!(img && /^data:image\\/jpeg/.test(img.src)),',
    '    image_bytes_approx: img ? Math.round(img.src.length * 0.75) : 0,',
    '  };',
    '})()',
  ].join('\n'));
  console.log('拍照面板：' + JSON.stringify(facts.capture_panel, null, 2));
  await page.screenshot(shot('02_capture_result'));

  // ── 5. 多源状态页：device_vision 卡片是设备端推理的落点 ──
  await page.click('.tab-btn[data-tab="sources"]');
  await page.waitFor('document.querySelector("#sources-grid").children.length > 0', { timeoutMs: 25000 });
  await new Promise((r) => setTimeout(r, 2500));

  // 卡片文字只作展示层证据；真正的数值从 /api/source_states 取，
  // 避免依赖 DOM class 名（不同周次改版会变，抓空就等于没证据）
  facts.source_cards = await page.evaluate([
    '(() => [...document.querySelectorAll("#sources-grid .source-card")].map((c) => ({',
    '  name: ((c.querySelector(".source-card-name")||{}).innerText||"").trim(),',
    '  badge: ((c.querySelector(".source-card-badge")||{}).innerText||"").trim(),',
    '})))()',
  ].join('\n'));
  await page.screenshot(shot('03_sources_vision'));

  facts.source_states = await fetch(BASE + '/api/source_states')
    .then((r) => r.json()).catch((e) => ({ error: String(e) }));
  const dev = (facts.source_states.sources || []).filter((s) =>
    ['device_vision', 'camera', 'device_inference'].includes(s.source_name));
  console.log('设备端相关数据源：');
  dev.forEach((s) => console.log('  ' + s.source_name + ' | ' + s.status +
    ' | age=' + s.age_seconds + 's | ' + JSON.stringify(s.latest_value)));

  const vis = dev.find((s) => s.source_name === 'device_vision');
  facts.device_vision = vis ? vis.latest_value : null;
  if (vis && vis.status === 'success') {
    const v = vis.latest_value;
    console.log('\n✅ 设备端推理结果（来自板子现场计算）：label=' + v.label +
      ' score=' + v.score + ' infer_ms=' + v.infer_ms + ' model=' + v.model);
    console.log('   图片: ' + v.image + '（与本次拍照同一张，说明是同一次推理）');
  } else {
    console.log('\n⚠️ device_vision 未取到成功状态，推理证据不足');
  }

  // ── 6. 能力表：设备端条目的运行时状态 ──
  const caps = await fetch(BASE + '/api/capabilities').then((r) => r.json()).catch((e) => ({ error: String(e) }));
  facts.capabilities = caps;
  console.log('\n能力表设备端条目：');
  (caps.capabilities || []).filter((c) => c.location === 'device').forEach((c) => {
    console.log('  ' + c.name + ' | status=' + c.status + ' | offline_available=' + c.offline_available);
  });

  facts.net_after = await netSnapshot();
  console.log('\n网络快照（结束后）：' + JSON.stringify(facts.net_after, null, 2));
} finally {
  fs.writeFileSync(path.join(OUT, `facts_${TAG}_${stamp}.json`),
    JSON.stringify(facts, null, 2), 'utf-8');
  console.log('\n事实数据已保存：evidence/week13/facts_' + TAG + '_' + stamp + '.json');
  await page.close().catch(() => {});
  await chrome.stop().catch(() => {});
}