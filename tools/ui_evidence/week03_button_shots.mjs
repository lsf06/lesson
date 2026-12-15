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
 *
 * 2026-12-15 修（原脚本的一个真实缺陷）：
 *   原来只记录 page_changed，并且在**没有新事件**时仍然把
 *   remote_acked 写成 true —— 因为 /api/trigger_status 返回的是
 *   "最新一条事件"，那条是 14:02 的旧事件，状态本来就是 REMOTE_ACKED。
 *   结果：人根本没按按钮，归档里却写着 remote_acked=true，
 *   读的人会以为"这一轮验证通过了"。
 *   实测证据：14:09 那轮 facts 里 page_changed=false、
 *   event_id 前后都是 20261215_140245_DADE、server_received 1939→1939。
 *
 *   改法：
 *     1) 加 pressed 判定：event_id 变了 或 server_received 涨了 或 页面文案变了，
 *        任一成立才算"检测到按键"；
 *     2) 没检测到按键时，remote_acked 强制为 false，并在 verdict 里写清
 *        "本轮无效：未观察到按键"；
 *     3) 把"旧事件"与"本轮事件"分开写进 verdict，不再混为一谈。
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

const BASE = process.env.W3_BASE || argOf('base', 'http://127.0.0.1:5000');
const ROUND = argOf('round', 'wan_only');       // wan_only / link_down
// 2026-12-15 加 --base：第3周第二轮要造「板子→Flask 的 5000 不通」这个条件。
// 做法是 Flask 改在 5001 提供页面，5000 空着不监听（板子固件写死打 5000），
// 于是页面照常可用、板子必然送达失败。此时脚本必须去 5001 取页面，
// 但"远端有没有收到"仍需看 5001 的库（它就是那个远端）。
const WAIT_S = Number(argOf('wait', '60'));     // 等操作者按按钮的窗口
const OUT = path.join(REPO_ROOT, 'evidence', 'week3');

fs.mkdirSync(OUT, { recursive: true });
const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
const shot = (n) => path.join(OUT, `${n}_${ROUND}_${stamp}.png`);

const getJson = (p) => fetch(BASE + p).then((r) => r.json()).catch((e) => ({ error: String(e) }));

/** 远端视角：服务端到底有没有收到这条事件 */
async function remoteView() {
  const st = await getJson('/api/trigger_status');
  const os = await getJson('/api/offline_status');
  return {
    at: new Date().toISOString(),
    has_event: st.has_event,
    event_id: st.event_id,
    status: st.status,               // REMOTE_ACKED 表示远端确实收到了
    created_at: st.created_at,
    acknowledged_at: st.acknowledged_at,
    server_received: os.server_received,   // 累计接收数，是"链路是否通"的独立指标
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
  const received_grew = Number(r.server_received) > Number(b.server_received);
  const text_changed = facts.page_changed;
  // 「检测到按键」的三条独立判据，任一成立即可（不同轮次链路状态不同，可用信号不同）
  const pressed = event_is_new || received_grew || text_changed;
  facts.detected = { event_is_new, received_grew, text_changed, pressed };

  facts.verdict = {
    round: ROUND,
    pressed_detected: pressed,
    event_is_new,
    received_grew,
    new_event_id: event_is_new ? r.event_id : null,
    old_event_id: event_is_new ? b.event_id : r.event_id,
    server_received_before: b.server_received,
    server_received_after: r.server_received,
    lcd_expected: /本地触发|远端已确认|已发送|未送达/.test(p),
    // 只有"确实发生了新按键"且"状态是 REMOTE_ACKED"才算远端确认。
    // 没按键却报 remote_acked=true 是原脚本的缺陷，会把无效轮次伪装成有效。
    remote_acked: pressed && r.status === 'REMOTE_ACKED',
    local_confirmed: pressed && /本地触发|远端已确认/.test(p),
    valid: pressed,
    note: '',
  };

  if (!pressed) {
    facts.verdict.note = '本轮无效：窗口 ' + WAIT_S + 's 内没有观察到按键。'
      + '（event_id 未变=' + b.event_id + '，server_received 未增=' + b.server_received
      + '，页面文案未变）。远端显示的 REMOTE_ACKED 来自旧事件 ' + b.created_at
      + '，不能当本轮结果。请确认按键已按下（KEY/GPIO0）后重跑。';
  } else if (ROUND === 'wan_only') {
    facts.verdict.note = '本轮只断外网。远端仍 REMOTE_ACKED 是正确现象——'
      + '触发目标是本机 Flask（局域网内），与外网无关。'
      + '本条证明：外网不可达时，本地确认与远端（局域网内）确认都照常工作。';
  } else {
    facts.verdict.note = '本轮断「板子→本机 Flask」链路（停服务）。'
      + '期望：本地确认可见、远端不 ACK（页面不得显示"对方已收到"）。';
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