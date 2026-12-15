/**
 * 第3周水位线改动的回归测试（不是取证，是代码回归）。
 *
 * 背景：2026-12-15 修了 /api/trigger_status 的「拿旧事件冒充本次已收到」缺陷
 * （改成 since 水位线）。改完必须确认没把正向路径弄坏：
 *   A. 无新事件时，页面显示「待机（无远端证据）」，不得显示「远端已确认」
 *   B. 出现新事件后，页面必须能显示「远端已确认」
 *   C. 新事件之后若再无事件，页面必须停在该新事件上，不退回待机
 *
 * 说明：B 步用 HTTP POST 直接打 /api/trigger，payload 与板子固件
 * （week3_key_feedback/esp32_firmware/main/main.c 的 trigger_http_task）
 * 发出的完全一致。这是为了测代码，**不是**冒充一次真按键取证；
 * 真按键证据见 facts_*.json 与串口日志。
 *
 * 用法：node tools/ui_evidence/week03_watermark_regression.mjs [--base http://127.0.0.1:5001]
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
const getJson = (p) => fetch(BASE + p).then((r) => r.json());
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const readTriggerText = (page) =>
  page.evaluate('(()=>{const e=document.querySelector("#trigger-text");return e?e.innerText.trim():"";})()');

const results = [];
const check = (name, pass, detail) => {
  results.push({ name, pass, detail });
  console.log((pass ? '  PASS  ' : '  FAIL  ') + name + (detail ? '  → ' + detail : ''));
};

const chrome = await launchChrome({ port: 9448 });
const page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
const facts = { at: new Date().toISOString(), base: BASE, kind: 'watermark_regression' };

try {
  await page.goto(BASE + '/');
  await page.waitForSelector('#trigger-text', { timeoutMs: 30000 });
  await sleep(2500);   // 让页面完成首轮轮询、建立水位线

  // ── A. 无新事件：不得宣称远端已收到 ──
  const textA = await readTriggerText(page);
  facts.step_a_text = textA;
  check('A 无新事件时不显示"远端已确认"', !/远端已确认|对方已收到|已送达/.test(textA), textA);
  check('A 无新事件时显示待机/无证据', /待机|无远端证据/.test(textA), textA);

  // ── B. 造一条新事件（payload 与固件一致），页面应转为"远端已确认" ──
  const eid = 'REG' + Date.now().toString().slice(-10);
  const payload = { device_id: 'group01_esp32s3eye', event_id: eid };
  const post = await fetch(BASE + '/api/trigger', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }).then((r) => r.json());
  facts.step_b_payload = payload;
  facts.step_b_response = post;

  await sleep(2000);   // 等页面 500ms 轮询捕获
  const textB = await readTriggerText(page);
  facts.step_b_text = textB;
  check('B 新事件到达后显示"远端已确认"', /远端已确认/.test(textB), textB);

  // ── C. 新事件之后无新事件：应稳定停在这条，不退回待机 ──
  await sleep(3000);
  const textC = await readTriggerText(page);
  facts.step_c_text = textC;
  check('C 静止 3s 后仍显示该新事件的确认态', /远端已确认/.test(textC), textC);

  const api = await getJson('/api/trigger_status?since=2000-01-01%2000:00:00');
  facts.api_latest = api;

  await page.screenshot(path.join(OUT, `02_watermark_regression_${stamp}.png`));

  const passed = results.filter((r) => r.pass).length;
  facts.results = results;
  facts.summary = { total: results.length, passed, failed: results.length - passed };
  console.log('\n=== 回归汇总: ' + passed + '/' + results.length + ' PASS ===');
} finally {
  fs.writeFileSync(path.join(OUT, `facts_watermark_regression_${stamp}.json`),
    JSON.stringify(facts, null, 2), 'utf-8');
  console.log('已保存: evidence/week3/facts_watermark_regression_' + stamp + '.json');
  await page.close().catch(() => {});
  await chrome.stop().catch(() => {});
}