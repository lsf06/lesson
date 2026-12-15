/**
 * 第1周：平台页面截图（VPS 直传后，页面显示的必须是本组设备真实数据）
 *
 * 为什么要截：任务书「当堂验证」要求「对照采集值、VPS原始记录和页面变化」，
 * 前两项已用串口+API归档，缺的是"页面确实在动、且数值不是写死的"。
 *
 * 关键做法：截两张间隔几秒，比对数值是否变化。
 * 如果两张完全一样，页面可能写死了数字——那正是任务书要防的。
 *
 * 用法：node tools/ui_evidence/week1_vps_page_shots.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { launchChrome } from './cdp.mjs';
import { Page } from './page.mjs';
import { REPO_ROOT } from './servers.mjs';

const BASE = 'http://123.58.43.162/groups/linsufan/';
// 2026-12-15 改：原来这里明文写死 `linsufan` / 平台口令，而本仓库是公开的。
// 改为从环境变量读，缺了就明确报错退出，不猜、不用默认值。
//   PowerShell:  $env:VPS_USER='linsufan'; $env:VPS_PASS='<口令>'; node tools/ui_evidence/week1_vps_page_shots.mjs
//   bash:        VPS_USER=linsufan VPS_PASS='<口令>' node tools/ui_evidence/week1_vps_page_shots.mjs
// 注：仓库历史提交里仍有 26 个老脚本明文带着该口令（git grep 'bGbGE' 可查）。
// 改代码不等于销密；若该仓库对外公开，建议课程结束后更换平台口令。
const USER = process.env.VPS_USER || 'linsufan';
const PASS = process.env.VPS_PASS;
if (!PASS) {
  console.error('[中止] 未设置环境变量 VPS_PASS（平台 Basic 认证口令）。');
  console.error('       本脚本不再内置口令，用法：VPS_PASS=<口令> node tools/ui_evidence/week1_vps_page_shots.mjs');
  process.exit(2);
}
const OUT = path.join(REPO_ROOT, 'evidence', 'week1_vps');

fs.mkdirSync(OUT, { recursive: true });
const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
const shot = (n) => path.join(OUT, `${n}_${stamp}.png`);

const chrome = await launchChrome({ port: 9447 });
// 平台 nginx 强制 Basic 认证：CDP 里用 Network 层注入认证头
const page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
const facts = { url: BASE, at: new Date().toISOString() };

try {
  // 给当前页面所有请求带上 Basic 认证
  const token = Buffer.from(`${USER}:${PASS}`).toString('base64');
  await page.cdp.send('Network.enable', {}, page.sessionId);
  await page.cdp.send('Network.setExtraHTTPHeaders', {
    headers: { Authorization: `Basic ${token}` },
  }, page.sessionId);

  await page.goto(BASE);
  await sleep(4000);

  facts.title = await page.evaluate('document.title');
  console.log('页面标题: ' + facts.title);

  // 抓页面上的关键数值（多选择器兜底，避免某版改名就抓空）
  const readNums = [
    '(() => {',
    '  const out = {};',
    '  const grab = (sel, key) => {',
    '    const e = document.querySelector(sel);',
    '    if (e) out[key] = (e.innerText || e.textContent || "").trim().slice(0, 80);',
    '  };',
    '  grab("#last-update", "last_update");',
    '  grab("#device-status", "device_status");',
    '  grab("#data-count", "data_count");',
    '  grab("#total", "total");',
    '  grab(".header-right", "header_right");',
    '  grab("#sync-text", "sync_text");',
    '  // 兜底：抓所有含 ax/ay/az 的文本',
    '  const body = document.body.innerText;',
    '  const m = body.match(/ax[^\\n]{0,30}/gi);',
    '  if (m) out.ax_like = m.slice(0, 3);',
    '  return out;',
    '})()',
  ].join('\n');

  facts.read1 = await page.evaluate(readNums);
  console.log('第一次读数: ' + JSON.stringify(facts.read1, null, 1));
  await page.screenshot(shot('01_page_vps'));

  // 隔 6 秒再读一次：数值必须变化，否则页面可能是写死的
  await sleep(6000);
  facts.read2 = await page.evaluate(readNums);
  console.log('第二次读数: ' + JSON.stringify(facts.read2, null, 1));
  await page.screenshot(shot('02_page_vps_later'));

  // 判定：页面是不是活的
  const s1 = JSON.stringify(facts.read1);
  const s2 = JSON.stringify(facts.read2);
  facts.page_changed = s1 !== s2;
  console.log('\n两次读数是否不同: ' + (facts.page_changed ? '是（页面在实时更新）' : '否（可能写死，需人工确认）'));

  // 同时抓平台 API 的 total，作为页面数值的对照
  const auth = `Basic ${token}`;
  const cnt = await fetch('http://123.58.43.162/groups/linsufan/api/count', {
    headers: { Authorization: auth },
  }).then((r) => r.json()).catch((e) => ({ error: String(e) }));
  facts.api_count = cnt;
  console.log('平台 API total: ' + JSON.stringify(cnt));
} finally {
  fs.writeFileSync(path.join(OUT, `page_facts_${stamp}.json`),
    JSON.stringify(facts, null, 2), 'utf-8');
  console.log('\n已保存: evidence/week1_vps/page_facts_' + stamp + '.json');
  await page.close().catch(() => {});
  await chrome.stop().catch(() => {});
}