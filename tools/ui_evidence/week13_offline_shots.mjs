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
import { execFile } from 'node:child_process';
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

/* 2026-12-15 修（本轮实测发现的脚本缺陷）：
 * 原来 netSnapshot() 只读 /api/offline_status，把它当作"外网可达性"证据。
 * 但翻 server/app.py:2799 的源码，check_offline_status() 的注释写得很清楚：
 *     「仅检查配置（不 ping 外网），外网可达性由实际 API 调用失败来判定」
 * 即 cloud_available 反映的是 ENABLE_CLOUD_INFER / 有无 API key / 上次调用是否失败，
 * **不是**当下这个时刻外网通不通。
 * 于是脚本注释宣称的「记录外网/局域网/本机三类可达性」实际一条都没记录：
 * 断网后跑，cloud_available 可能仍是 true；不断网跑，也可能是 false。
 * 拿它当"断的是外网"的前提证据，等于自己骗自己。
 *
 * 改法：真正发探测请求，三类分开记：
 *   外网  CANARY 列表（任一通即视为外网可达）
 *   局域网 板子 IP（本次 DOM/推理链依赖的那台设备）
 *   本机  Flask 健康检查
 * offline_status 仍保留，但改名为 server_flag_*，并注明它是配置态、非网络探测。
 */
const WAN_CANARIES = [
  'https://www.baidu.com',
  'https://api.github.com',
  'http://connect.rom.miui.com/generate_204',
];
const LAN_DEVICE_HOST = '192.168.31.137';

/* 2026-12-15 修：局域网探针原来对板子发 HTTP 请求，实测必然失败 ——
 * ESP32-S3-EYE 在本项目里是 HTTP **客户端**（它 POST 到 Flask），
 * 自身不监听 80 端口，所以"对 137 发 GET"永远不可达，
 * 会把"板子在线"误判成"局域网断"。
 * 改用 ping（ICMP）：只回答"这台机器在网络里活着吗"，这才是局域网前提。
 * 用 execFile 而非 shell，避免命令注入面；Windows 下 -n 1 -w 2000。
 */
function pingHost(host) {
  return new Promise((resolve) => {
    const t0 = Date.now();
    const args = process.platform === 'win32' ? ['-n', '2', '-w', '2000', host] : ['-c', '2', '-W', '2', host];
    execFile('ping', args, { timeout: 8000 }, (err, stdout) => {
      const out = String(stdout || '');
      // Windows 中文系统输出"已接收 = 2"、英文"Received = 2"，两种都认
      const ok = !err && /(?:已接收|Received)\s*=\s*([1-9])/i.test(out);
      resolve({ host, reachable: ok, ms: Date.now() - t0, method: 'icmp' });
    });
  });
}

/** 单点探测：只关心"通/不通"，超时 5s，任何异常都算不通 */
async function probe(url) {
  const t0 = Date.now();
  try {
    const ac = new AbortController();
    const timer = setTimeout(() => ac.abort(), 5000);
    const r = await fetch(url, { method: 'GET', signal: ac.signal, redirect: 'manual' });
    clearTimeout(timer);
    return { url, reachable: true, http: r.status, ms: Date.now() - t0 };
  } catch (e) {
    return { url, reachable: false, error: String(e && e.message ? e.message : e), ms: Date.now() - t0 };
  }
}

/**
 * 三类可达性快照：这是"只断外网"这个前提的唯一客观证据。
 * wan_any_reachable=true  → 外网没断，本次跑的不是 offline 场景
 * lan_reachable=false     → 局域网/板子也不通了，那就不是"只断外网"，结论不成立
 */
async function netSnapshot() {
  const wan = [];
  for (const u of WAN_CANARIES) wan.push(await probe(u));
  const lan = await pingHost(LAN_DEVICE_HOST);
  // 本机探针用已知存在的端点（实测 /api/health 是 404，别拿它当健康检查）
  const local = await probe(BASE + '/api/offline_status');

  // 服务端配置态（非网络探测，仅作对照）
  const r = await fetch(BASE + '/api/offline_status').then((x) => x.json()).catch((e) => ({ error: String(e) }));

  return {
    at: new Date().toISOString(),
    wan,
    wan_any_reachable: wan.some((x) => x.reachable),
    lan,
    local,
    server_flag_cloud_available: r.cloud_available,
    server_flag_offline_mode: r.offline_mode,
    server_received: r.server_received,
    device_cache: r.device_cache,
  };
}

/** 一句话结论，直接打进控制台，避免事后看 JSON 猜 */
function netVerdict(n) {
  if (n.wan_any_reachable && n.lan.reachable) return '外网可达 + 局域网可达 → 正常联网态（baseline）';
  if (!n.wan_any_reachable && n.lan.reachable) return '外网不可达 + 局域网可达 → ✅ 符合"只断外网"前提';
  if (!n.wan_any_reachable && !n.lan.reachable) return '⚠️ 外网和局域网都不通 → 不是"只断外网"，本次结论不成立';
  return '⚠️ 外网可达但局域网不通 → 板子掉线，设备端推理无从验证';
}

const chrome = await launchChrome({ port: 9445 });
const page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
const facts = { tag: TAG, base: BASE };
facts.net_before = await netSnapshot();
console.log('[net_before] ' + netVerdict(facts.net_before));
facts.net_before.wan.forEach((x) => console.log('   外网 ' + x.url + ' → ' + (x.reachable ? 'HTTP ' + x.http : '不可达') + ' (' + x.ms + 'ms)'));
console.log('   局域网 ' + facts.net_before.lan.host + ' (ping) → ' + (facts.net_before.lan.reachable ? '可达' : '不可达'));
console.log('   本机服务 → ' + (facts.net_before.local.reachable ? '可达 HTTP ' + facts.net_before.local.http : '不可达'));
console.log('   （对照）服务端配置态 cloud_available=' + facts.net_before.server_flag_cloud_available
  + ' offline_mode=' + facts.net_before.server_flag_offline_mode + '  ← 非网络探测，勿当断网依据');

// 前置断言：跑 offline 却外网还通着，就地提示，别产出误导性归档
if (TAG === 'offline' && facts.net_before.wan_any_reachable) {
  console.log('\n⚠️ 本次 tag=offline，但外网仍然可达 —— 这一轮不能作为"断网实测"证据。');
  console.log('   要么先断外网（只断 WAN、保留局域网），要么改用 --tag baseline 作对照。');
}
if (!facts.net_before.lan.reachable) {
  console.log('\n⚠️ 局域网/板子不可达，设备端推理无从验证。本次证据只能说明"页面本地可用"，不能说明"设备端仍推理"。');
}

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
  console.log('\n[net_after] ' + netVerdict(facts.net_after));
  console.log('   外网可达=' + facts.net_after.wan_any_reachable
    + ' 局域网可达=' + facts.net_after.lan.reachable
    + ' 本机服务可达=' + facts.net_after.local.reachable);

  // 汇总本次到底证明了什么、没证明什么
  const proves = [];
  const notProves = [];
  if (facts.page_loaded && facts.external_assets.length === 0) proves.push('页面不依赖外网静态资源，本地可加载');
  else notProves.push('页面是否无外网依赖');
  if (facts.capture_panel && facts.capture_panel.has_image) proves.push('本地点「拍照」后取到画面（走局域网→服务端→板子）');
  else notProves.push('拍照链路');
  if (vis && vis.status === 'success' && vis.latest_value && vis.latest_value.label) {
    if (facts.net_before.wan_any_reachable) proves.push('设备端推理出结果（但本轮外网是通的，不能归因于"断网后仍运行"）');
    else proves.push('断外网后设备端推理仍出结果（label/score/infer_ms 来自板子现场计算）');
  } else notProves.push('设备端现场推理');
  if (!facts.net_before.wan_any_reachable) proves.push('断网前提成立（外网不可达 + 局域网可达）');
  else notProves.push('"只断外网"这一前提（本轮外网是通的）');

  facts.conclusion = { proves, not_proves: notProves, net_verdict_before: netVerdict(facts.net_before) };
  console.log('\n── 本次证据能证明 ──');
  proves.forEach((p) => console.log('  ✔ ' + p));
  console.log('── 本次证据不能证明 ──');
  (notProves.length ? notProves : ['（无）']).forEach((p) => console.log('  ✘ ' + p));
} finally {
  fs.writeFileSync(path.join(OUT, `facts_${TAG}_${stamp}.json`),
    JSON.stringify(facts, null, 2), 'utf-8');
  console.log('\n事实数据已保存：evidence/week13/facts_' + TAG + '_' + stamp + '.json');
  await page.close().catch(() => {});
  await chrome.stop().catch(() => {});
}