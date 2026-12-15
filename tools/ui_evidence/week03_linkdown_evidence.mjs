/**
 * 第3周「无远端证据」正式取证：把板子本地已触发、远端未收到这一刻的页面状态抓下来。

前置条件（由外部准备好，本脚本只取证）：
  - 5000 上是 no-ack 替身（板子能连上但拿不到 200/ack）
  - 5001 上是第3周真实服务（提供页面 + 库）
  - 板子刚按过键，串口已打印 LOCAL_TRIGGERED

本脚本不做的事：不按按钮（物理按键只能人按）。

* 用法：node tools/ui_evidence/week03_linkdown_evidence.mjs --base http://127.0.0.1:5001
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

const BASE = argOf('base', 'http://127.0.0.1:5001');
const OUT = path.join(REPO_ROOT, 'evidence', 'week3');
fs.mkdirSync(OUT, { recursive: true });
const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
const getJson = (p) => fetch(BASE + p).then((r) => r.json()).catch((e) => ({ error: String(e) }));

const chrome = await launchChrome({ port: 9447 });
const page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
const facts = { at: new Date().toISOString(), base: BASE };

try {
  await page.goto(BASE + '/');
  await page.waitForSelector('#trigger-text', { timeoutMs: 30000 });
  await new Promise((r) => setTimeout(r, 2500));   // 等至少两轮 500ms 轮询

  facts.page = await page.evaluate([
    '(() => {',
    '  const q=(s)=>{const e=document.querySelector(s);return e?e.innerText.trim():"";};',
    '  const dot=document.querySelector("#trigger-dot");',
    '  return { trigger_text:q("#trigger-text"), dot_class:dot?dot.className:"",',
    '           body_text:document.body.innerText.replace(/\\s+/g," ").trim().slice(0,600) };',
    '})()',
  ].join('\n'));

  facts.api = await getJson('/api/trigger_status');
  await page.screenshot(path.join(OUT, `01_linkdown_page_${stamp}.png`));

  // 判定：页面是否在"远端没有本次事件"的情况下仍宣称已收到
  const txt = facts.page.trigger_text || '';
  const claims_acked = /远端已确认|对方已收到|已送达/.test(txt);
  const shows_pending = /本地触发|等待确认|未确认|待确认/.test(txt);
  const api_status = facts.api.status || 'UNKNOWN';

  facts.verdict = {
    api_latest_event: facts.api.event_id || null,
    api_latest_status: api_status,
    page_trigger_text: txt,
    page_claims_remote_acked: claims_acked,
    page_shows_local_pending: shows_pending,
    // 核心判定：远端最新事件若仍是 REMOTE_ACKED（旧事件），
    // 而板子本地刚触发的是另一个 event_id（未入库），
    // 那么页面显示"远端已确认"就是把旧证据当成了本次结果 → 违规
    violation: claims_acked,
    note: '',
  };

  if (claims_acked) {
    facts.verdict.note =
      '页面在"本次事件未到达远端"时显示「远端已确认」。注意：该文案来自旧事件 '
      + (facts.api.event_id || '?') + '（' + (facts.api.created_at || '?') + '），'
      + '而板子本次触发的新 event_id 根本没入库。这正是第3周当堂验证禁止的情形：'
      + '「无远端接收证据时不得显示"对方已收到"」。';
  } else if (shows_pending) {
    facts.verdict.note = '页面显示「本地触发/等待确认」，未冒充远端已收（符合大纲要求）。';
  } else {
    facts.verdict.note = '页面显示待机/其它状态，未宣称远端已收。';
  }

  console.log('\n=== 第3周「无远端证据」页面取证 ===');
  console.log('  页面 #trigger-text : ' + txt);
  console.log('  dot class          : ' + facts.page.dot_class);
  console.log('  API 最新事件       : ' + facts.verdict.api_latest_event + ' (' + api_status + ')');
  console.log('  页面宣称已收到?    : ' + (claims_acked ? '是 ⚠️' : '否'));
  console.log('  页面显示本地待确认?: ' + (shows_pending ? '是' : '否'));
  console.log('\n  判定: ' + facts.verdict.note);

  if (facts.page.body_text) {
    console.log('\n  页面全文: ' + facts.page.body_text.slice(0, 400));
  }
} finally {
  fs.writeFileSync(path.join(OUT, `facts_linkdown_${stamp}.json`),
    JSON.stringify(facts, null, 2), 'utf-8');
  console.log('\n已保存: evidence/week3/facts_linkdown_' + stamp + '.json');
  await page.close().catch(() => {});
  await chrome.stop().catch(() => {});
}