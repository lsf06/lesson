/**
 * 第12周「真人纠错/偏好对话」会话工具（2026-12-15 新增）
 *
 * 为什么需要这份
 * --------------
 * 大纲第12周要求「同伴走一遍」——这必须**真人**参与，自动化回放不能冒充
 * （仓库已有 human_session_week12.mjs，但它自称 AUTO-REPLAY（非真人），
 * 用途是先把链路验通，不能顶替真人这一步）。
 *
 * 本工具的定位：**把真人这一步变得省事、可留痕、可核对**。
 *   - 页面由脚本自动打开、自动截图、自动读库，人只需要"点"和"说/填"；
 *   - 每一步都记下时间点、当时的 config_version、截图；
 *   - 最后生成一份会话记录 JSON + Markdown，必须由**在场者本人签名确认**才算数。
 *
 * 本工具**不做**的事（红线）
 * -------------------------
 *   - 不代替任何人填答案：填什么由人自己决定；
 *   - 不把自动化行为伪装成真人行为：会话记录里 participant 字段必须由本人填写真实姓名/昵称；
 *   - 不因为"脚本跑完了"就宣称真人验证通过：必须有签名 + 时间。
 *
 * 用法
 * ----
 *   # 1) 先起第12周服务（脚本会自己起，也可以自己起）
 *   node tools/ui_evidence/week12_human_session_kit.mjs --name "张三"
 *
 * 参数
 * ----
 *   --name    参与人姓名/昵称（必填，写进证据，不许写"测试"）
 *   --role    参与人角色（默认"同学"）
 *   --out     输出目录（默认 evidence/week12）
 *   --port    服务端口（默认 5015，避开已有的 5012/5013/5014）
 *
 * 交互方式：脚本用 headless Chrome 打开页面，等你在**看得到画面**的情况下操作。
 * 因此请加 --headed 用有头模式；默认就是有头（这是给人用的）。
 */
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { spawn } from 'node:child_process';
import { launchChrome, sleep } from './cdp.mjs';
import { Page } from './page.mjs';
import { REPO_ROOT } from './servers.mjs';
import { get } from './http.mjs';

const argOf = (name, dft) => {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : dft;
};

const NAME = argOf('name', '');
const ROLE = argOf('role', '同学');
const OUT_DIR = path.resolve(argOf('out', path.join(REPO_ROOT, 'evidence', 'week12')));
const PORT = Number(argOf('port', '5015'));
const HEADLESS = !process.argv.includes('--headed-off');   // 默认有头，人能看见

if (!NAME) {
  console.error('\n✗ 必须提供 --name（参与人真实姓名/昵称）。');
  console.error('  这是硬要求：证据必须能追溯到具体的人，不许写"测试""unknown"。\n');
  process.exit(2);
}

const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14);
fs.mkdirSync(OUT_DIR, { recursive: true });

/* 2026-12-15 修：原来直接用 startFlask 跑第12周，会用仓库里的真实库。
   真人会话会真的改偏好、推高 config_version，把证据库改乱（冒烟测试已踩到：
   库里多出一条 _RESET_ v74）。改走 tools/_week12_serve_isolated.py，
   它在临时副本上跑，原始 sensor_data.db 不动。 */
const PYTHON = 'C:\\Users\\user\\AppData\\Local\\Python310\\python.exe';
const TMP_DB_DIR = path.join(REPO_ROOT, '_local_scratch', 'week12_human_db_' + stamp);

function startIsolatedServer() {
  const script = path.join(REPO_ROOT, 'tools', '_week12_serve_isolated.py');
  const logFile = path.join(OUT_DIR, `human_session_server_${stamp}.log`);
  const out = fs.openSync(logFile, 'w');
  const proc = spawn(fs.existsSync(PYTHON) ? PYTHON : 'python',
    ['-u', script, String(PORT), TMP_DB_DIR],
    { cwd: REPO_ROOT, env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
      stdio: ['ignore', out, out], windowsHide: true });

  const base = 'http://127.0.0.1:' + PORT;
  return {
    base, logFile, proc,
    async ready(timeoutMs = 30000) {
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        try {
          const r = await fetch(base + '/');
          if (r.status < 500) return true;
        } catch { /* not up */ }
        await sleep(250);
      }
      throw new Error('第12周隔离服务未就绪（端口 ' + PORT + '），看日志 ' + logFile);
    },
    async stop() {
      try { proc.kill(); } catch { /* ignore */ }
      await sleep(600);
    },
  };
}

/** 命令行问答：readline 关闭时（如管道输入用尽）不抛异常。
 *  2026-12-15 修：原来管道喂完输入就 "readline was closed" 崩溃。 */
let rlOpen = true;
const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
rl.on('close', () => { rlOpen = false; });
const ask = (q) => new Promise((res) => {
  if (!rlOpen) { res(''); return; }
  try { rl.question(q, (a) => res(String(a || ''))); }
  catch { res(''); }
});

const session = {
  kind: 'WEEK12_HUMAN_SESSION',
  participant: { name: NAME, role: ROLE },
  started_at: new Date().toISOString(),
  machine: { node: process.version, port: PORT, headless: HEADLESS },
  steps: [],
  notes: [],
  is_human: true,
  disclaimer: '本记录由在场真人操作产生。participant.name 由本人在开始时输入，非脚本生成。',
};

const logStep = (name, detail) => {
  const s = { name, detail, at: new Date().toISOString() };
  session.steps.push(s);
  console.log('\n[' + s.at.slice(11, 19) + '] ' + name);
  if (detail) console.log('    ' + JSON.stringify(detail));
  return s;
};

const versionOf = async (base) => {
  const r = await get(base + '/api/preferences');
  return {
    config_version: r.json && r.json.config_version,
    prefs: r.json && r.json.preferences,
  };
};

let server = null;
let chrome = null;
let page = null;
let exitCode = 0;

try {
  // ── 0. 起服务（隔离副本，不动原始库）──
  server = startIsolatedServer();
  await server.ready();
  session.server = { base: server.base, log: server.logFile, isolated_db_dir: TMP_DB_DIR };

  chrome = await launchChrome({ port: 9450, headless: HEADLESS });
  page = await Page.create(chrome.browser, { width: 1400, height: 950 });

  await page.goto(server.base + '/');
  await page.waitForSelector('#trigger-text', { timeoutMs: 30000 }).catch(() => {});
  await sleep(1500);

  console.log('\n' + '='.repeat(64));
  console.log('  第12周 真人会话      参与人: ' + NAME + '（' + ROLE + '）');
  console.log('  浏览器窗口已打开，请按屏幕上的页面操作。');
  console.log('  每一步完成后回到这个窗口按回车继续。');
  console.log('='.repeat(64));

  // ── 1. 基线：记录操作前的偏好版本 ──
  const base0 = await versionOf(server.base);
  await page.screenshot(path.join(OUT_DIR, `human_${stamp}_00_baseline.png`));
  logStep('基线快照', base0);

  // ── 2. 让人自己操作：改一个偏好 ──
  console.log('\n【第 1 步】请在页面上**自行**修改任意一个偏好项（例如把某个提醒关掉或打开）。');
  console.log('          怎么改、改成什么，由你自己决定，脚本不干预。');
  await ask('          改完后按回车继续... ');

  const afterChange = await versionOf(server.base);
  await page.screenshot(path.join(OUT_DIR, `human_${stamp}_01_after_change.png`));
  logStep('本人修改偏好后', afterChange);

  const changed = afterChange.config_version !== base0.config_version;
  if (!changed) {
    session.notes.push('注意：修改后 config_version 未变化，可能没有真的改动成功，请复核。');
    console.log('\n  ⚠ config_version 没变（' + base0.config_version + ' → ' + afterChange.config_version + '）');
  } else {
    console.log('\n  ✓ 版本已变：' + base0.config_version + ' → ' + afterChange.config_version);
  }

  // ── 3. 让人描述感受（这是真人的判断，脚本不能代填）──
  console.log('\n【第 2 步】请用一句话说说：这次修改后，系统的行为符合你的预期吗？');
  const opinion = (await ask('          你的原话（直接输入，会原样写进证据）: ')).trim();
  logStep('本人评价（原话）', { text: opinion });

  // ── 4. 让人自己恢复默认 ──
  console.log('\n【第 3 步】请自行把偏好**恢复默认**（页面上有对应按钮）。');
  await ask('          恢复后按回车继续... ');
  const afterReset = await versionOf(server.base);
  await page.screenshot(path.join(OUT_DIR, `human_${stamp}_02_after_reset.png`));
  logStep('本人恢复默认后', afterReset);

  // ── 5. 签名确认（关键：这一步证明"是本人做的"）──
  console.log('\n【第 4 步】确认签名。');
  console.log('          下面这句话会写进证据文件，请确认内容属实再输入 y：');
  console.log('            「以上操作由我本人 ' + NAME + ' 在 ' + new Date().toLocaleString('zh-CN') + ' 完成。」');
  const consent = (await ask('          输入 y 确认，其它任意键取消: ')).trim().toLowerCase();

  session.participant.confirmed = consent === 'y';
  session.participant.confirmed_at = consent === 'y' ? new Date().toISOString() : null;
  session.verdict = {
    version_changed_on_edit: changed,
    version_after_edit: afterChange.config_version,
    version_after_reset: afterReset.config_version,
    reset_back_to_baseline: String(afterReset.config_version) === String(base0.config_version),
    opinion_verbatim: opinion,
    signed: consent === 'y',
  };

  if (consent !== 'y') {
    session.notes.push('参与人未签名确认，本记录不能作为真人验证证据。');
    console.log('\n  ✗ 未签名。记录仍会保存，但标记为"未确认"，不可当真人证据用。');
    exitCode = 3;
  } else {
    console.log('\n  ✓ 已签名。');
  }

  await page.screenshot(path.join(OUT_DIR, `human_${stamp}_03_final.png`));
} catch (e) {
  session.error = String(e && e.stack || e);
  console.error('\n✗ 出错: ' + e.message);
  exitCode = 1;
} finally {
  rl.close();
  session.ended_at = new Date().toISOString();
  session.duration_s = Math.round((new Date(session.ended_at) - new Date(session.started_at)) / 1000);

  const jsonPath = path.join(OUT_DIR, `human_session_${stamp}.json`);
  fs.writeFileSync(jsonPath, JSON.stringify(session, null, 2), 'utf8');

  // 同时给人看一份 Markdown
  const md = [
    '# 第12周 真人会话记录',
    '',
    `- 参与人：**${NAME}**（${ROLE}）`,
    `- 时间：${session.started_at} → ${session.ended_at}（${session.duration_s}s）`,
    `- 签名确认：${session.participant.confirmed ? '✅ 已确认 ' + session.participant.confirmed_at : '❌ 未确认（不可当真人证据）'}`,
    '',
    '## 步骤',
    '',
    '| 时间 | 步骤 | 内容 |',
    '|------|------|------|',
    ...session.steps.map((s) => `| ${s.at.slice(11, 19)} | ${s.name} | \`${JSON.stringify(s.detail)}\` |`),
    '',
    '## 结论',
    '',
    '```json',
    JSON.stringify(session.verdict || {}, null, 2),
    '```',
    '',
    session.notes.length ? '## 备注\n\n' + session.notes.map((n) => '- ' + n).join('\n') : '',
    '',
    '> 本记录由 `tools/ui_evidence/week12_human_session_kit.mjs` 生成。',
    '> 页面操作、评价原话、签名均由在场本人完成；脚本只负责记录与截图，不代替人做判断。',
  ].join('\n');
  fs.writeFileSync(path.join(OUT_DIR, `human_session_${stamp}.md`), md, 'utf8');

  console.log('\n已保存:');
  console.log('  ' + jsonPath);
  console.log('  ' + path.join(OUT_DIR, `human_session_${stamp}.md`));

  if (page) await page.close().catch(() => {});
  if (chrome) await chrome.stop().catch(() => {});
  if (server) await server.stop().catch(() => {});
  process.exit(exitCode);
}