/**
 * 第3周「按键本地确认 vs 远端确认」现场取证（两轮对比）
 *
 * 为什么必须两轮：
 *   设备端 trigger 的目标是 http://192.168.31.214:5000/api/trigger，
 *   也就是本机 Flask —— 和板子同在局域网。所以「只关路由器 WAN」时
 *   局域网完好，板子照样能 POST 成功、服务端照样回 {"ack": true}、
 *   LCD 照样变绿、页面照样显示「远端已确认」。
 *   要让远端收不到，必须断「板子 → 本机 Flask」这一段（停服务）。
 *
 *   两轮合起来才能说清一件事：本地确认不依赖网络，远端确认才依赖链路。
 *
 * 用法：
 *   node tools/ui_evidence/week03_button_shots.mjs --round wan_only --wait 60
 *   node tools/ui_evidence/week03_button_shots.mjs --round link_down --wait 60
 *
 * 说明：本脚本不按按钮（物理按键只能人按）。它负责
 *   - 记录按下前的状态基线（page 上的 trigger-text / DB 里的最新事件）
 *   - 等操作者按按钮后，抓页面状态变化
 *   - 把「按下前 / 按下后」两组事实落盘，供与串口日志对齐
 */
import fs from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { launchChrome } from './cdp.mjs';
import { Page } from './page.mjs';
import { REPO_ROOT } from './servers.mjs';

const argOf = (name, dft) => {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : dft;
};

const BASE = 'http://127.0.0.1:5000';
const ROUND = argOf('round', 'wan_only');       // wan_only / link_down
const WAIT_S = Number(argOf('wait', '60'));     // 等操作者按按钮的窗口
const OUT = path.join(REPO_ROOT, 'evidence', 'week3');

fs.mkdirSync(OUT, { recursive: true });
const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
const shot = (n) => path.join(OUT, `${n}_${ROUND}_${stamp}.png`);

const getJson = (p) => fetch(BASE + p).then((r) => r.json()).catch((e) => ({ error: String(e) }));

/** 远端视角：服务端到底有没有收到这条事件 */
async function remoteView() {
  const st = await getJson('/api/trigger_status');
  return {
    at: new Date().toISOString(),
    has_event: st.has_event,
    event_id: st.event_id,
    status: st.status,               // REMOTE_ACKED 表示远端确实收到了
    created_at: st.created_at,
    acknowledged_at: st.acknowledged_at,
  };
}

/** 页面视角：用户肉眼看到的那行字 */
async function pageView(page) {
  return page.evaluate([
    '(() => {',
    '  const q = (s) => { const e = document.querySelector(s); return e ? e.innerText.trim() : ""; };',
    '  const dot = document.querySelector("#trigger-dot");',
    '  return {',
    '    text: q("#trigger-text"),',
    '    dot_class: dot ? dot.className : "",',
    '    sync_text: q("#sync-text"),',
    '  };',
    '})()',
  ].join('\n'));
}

const chrome = await launchChrome({ port: 9446 });
const page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
const facts = { round: ROUND, base: BASE, net_before: await getJson('/api/offline_status') };

try {
  await page.goto(BASE + '/');
  await page.waitForSelector('#trigger-text', { timeoutMs: 30000 });
  await sleep(1500);

  // ── 按下前基线：这是判断"状态确实变了"的对照 ──
  facts.before = { page: await pageView(page), remote: await remoteView() };
  console.log('【按下前】页面: ' + JSON.stringify(facts.before.page));
  console.log('【按下前】远端: ' + JSON.stringify(facts.before.remote));
  await page.screenshot(shot('01_before_press'));

  // ── 等操作者按按钮 ──
  console.log('\n>>> 请现在按下板子上的按键（KEY/GPIO0），我有 ' + WAIT_S + ' 秒窗口观察变化...');
  const t0 = Date.now();
  let changed = false;
  let last = facts.before.page.text;
  while (Date.now() - t0 < WAIT_S * 1000) {
    await sleep(500);                                  // 页面每 500ms 轮询一次 trigger_status
    const cur = await pageView(page);
    if (cur.text !== last) {
      console.log('  [' + new Date().toLocaleTimeString() + '] 页面变为: ' + cur.text +
        '  (dot=' + cur.dot_class + ')');
      last = cur.text;
      changed = true;
    }
  }
  facts.page_changed = changed;

  // ── 按下后终态 ──
  facts.after = { page: await pageView(page), remote: await remoteView() };
  console.log('\n【按下后】页面: ' + JSON.stringify(facts.after.page));
  console.log('【按下后】远端: ' + JSON.stringify(facts.after.remote));
  await page.screenshot(shot('02_after_press'));

  // ── 结论判定（按本轮条件给出，不美化）──
  // 关键陷阱：/api/trigger_status 返回的是"最新一条事件"，可能是几小时前的旧事件。
  // 若只看 status 是不是 REMOTE_ACKED，旧的 ACK 会被误当成本次按键的结果。
  // 因此必须比对 event_id / created_at 是否真的变了。
  const p = facts.after.page.text;
  const r = facts.after.remote;
  const b = facts.before.remote;
  const event_is_new = r.event_id !== b.event_id;
  facts.verdict = {
    event_is_new,
    new_event_id: event_is_new ? r.event_id : null,
    lcd_expected: /本地触发|远端已确认/.test(p),
    remote_acked: r.status === 'REMOTE_ACKED' && event_is_new,
    note: '',
  };
  if (!event_is_new) {
    facts.verdict.note = '窗口内没有新事件产生（按键未被捕获，或按键未生效）。' +
      '远端显示的 REMOTE_ACKED 来自旧事件 ' + b.event_id + '（' + b.created_at + '），不能当本轮结果。';
  } else if (ROUND === 'wan_only') {
    facts.verdict.note = '本轮只断外网。远端仍 REMOTE_ACKED 是正确现象——远端在本机局域网内，与外网无关。';
  } else {
    facts.verdict.note = '本轮断「板子→本机 Flask」链路。期望：本地触发可见、远端不 ACK。';
  }
  console.log('\n本轮结论: ' + JSON.stringify(facts.verdict, null, 2));

  facts.net_after = await getJson('/api/offline_status');
  console.log('\n网络/离线状态（结束后）: cloud_available=' + facts.net_after.cloud_available +
    ' offline_mode=' + facts.net_after.offline_mode);
} finally {
  fs.writeFileSync(path.join(OUT, `facts_${ROUND}_${stamp}.json`),
    JSON.stringify(facts, null, 2), 'utf-8');
  console.log('\n事实数据已保存：evidence/week3/facts_' + ROUND + '_' + stamp + '.json');
  await page.close().catch(() => {});
  await chrome.stop().catch(() => {});
}