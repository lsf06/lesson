/**
 * 第12周：同一事件重放 N 次，比较「偏好开启前后」的重复提醒次数。
 *
 * 为什么要这个：大纲后 2 学时要求「比较修改前后的重复提醒次数与任务结果」，
 * 而 evidence/week12 现有的 12 条断言只覆盖偏好面板（改/删/版本），没有次数对照。
 *
 * 口径（如实）：
 *   - 提醒由页面自身的 showProactiveInquiry(resultId, eventKey) 触发，这是真实的偏好拦截路径；
 *     不是低置信度推理自动触发（没有真模型在此链路）。
 *   - 每次试验前把 proactiveCooldownUntil 归零，避免 60 s 冷却与偏好效果混在一起。
 *   - 服务跑在 _local_scratch 的临时副本上，原库 week12_feedback_preferences/server/sensor_data.db 不动。
 *
 * 用法：node tools/ui_evidence/repeat_count_week12.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import { launchChrome, sleep } from './cdp.mjs';
import { Page } from './page.mjs';
import { startFlask, REPO_ROOT } from './servers.mjs';
import { get, post } from './http.mjs';

const OUT_DIR = path.join(REPO_ROOT, 'evidence', 'week12');
const TMP_DIR = path.join(REPO_ROOT, '_local_scratch', 'week12_repeat_tmp');
const PORT = 5013;
const N = 5;
const EVENT_KEY = 'evt_repeat_20261214';

function nowIso() { return new Date().toISOString(); }

async function oneTrial(page, i) {
  return page.evaluate(`(async () => {
    proactiveCooldownUntil = 0;
    try { localStorage.removeItem('proactiveCooldownUntil'); } catch (e) {}
    if (document.getElementById('proactive-overlay') && typeof closeProactive === 'function') closeProactive();
    const shown = await new Promise(function (resolve) {
      const t0 = Date.now();
      showProactiveInquiry(${900000 + i}, ${JSON.stringify(EVENT_KEY)});
      (function poll() {
        if (document.getElementById('proactive-overlay')) return resolve(true);
        if (Date.now() - t0 > 1500) return resolve(false);
        setTimeout(poll, 50);
      })();
    });
    const toastEl = document.getElementById('prefs-toast');
    const toast = toastEl ? String(toastEl.innerText || '').trim() : '';
    if (shown) closeProactive();
    return { trial: ${i}, shown: shown, toast: toast };
  })()`);
}

async function phase(page, label) {
  const trials = [];
  for (let i = 1; i <= N; i++) {
    const t = await oneTrial(page, i);
    trials.push({ ...t, at: nowIso() });
    await sleep(120);
  }
  return { label, trials, shown: trials.filter((t) => t.shown).length, total: trials.length };
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const logFile = path.join(OUT_DIR, 'server_week12_repeat.log');
  const dbFile = path.join(TMP_DIR, 'server', 'sensor_data.db');
  if (fs.existsSync(dbFile)) fs.unlinkSync(dbFile);

  let server = null;
  let chrome = null;
  let page = null;
  const result = {
    case: 'week12_repeat_count',
    title: '同一事件重放 5 次：偏好开启前后的重复提醒次数',
    startedAt: nowIso(),
    scope: 'showProactiveInquiry() 前端偏好拦截路径；临时库；冷却归零',
    event_key: EVENT_KEY,
    n_per_phase: N,
    phases: [],
    assertions: [],
    screenshots: [],
    env: {},
  };

  try {
    server = await startFlask({
      key: 'week12-repeat',
      dir: path.relative(REPO_ROOT, path.join(TMP_DIR)).replace(/\\/g, '/'),
      port: PORT,
      logFile,
    });
    chrome = await launchChrome({ basePort: 9334 });
    page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
    await page.goto(server.base + '/');
    await page.waitForSelector('#prefs-panel', { timeoutMs: 15000 });

    const prefs0 = await get(server.base + '/api/preferences');
    result.env = {
      base: server.base,
      db: dbFile,
      server_log: logFile,
      chrome: chrome.version && chrome.version.Browser,
      node: process.version,
      config_version_initial: prefs0.json && prefs0.json.config_version,
    };

    // A. 基线：无任何偏好
    result.phases.push(await phase(page, 'A_baseline_no_preference'));
    await page.screenshot(path.join(OUT_DIR, '04_repeat_baseline_modal.png'));
    result.screenshots.push('evidence/week12/04_repeat_baseline_modal.png');

    // B. 写入「忽略」偏好后，同一 event_key 再重放
    const setPref = await post(server.base + '/api/preference', {
      key: 'event_ignore_' + EVENT_KEY, value: 'ignore',
    });
    result.env.set_preference_status = setPref.status;
    result.env.config_version_after_set = setPref.json && setPref.json.config_version;
    result.phases.push(await phase(page, 'B_with_ignore_preference'));
    await page.screenshot(path.join(OUT_DIR, '05_repeat_preference_toast.png'));
    result.screenshots.push('evidence/week12/05_repeat_preference_toast.png');

    // C. 恢复默认后再重放
    const reset = await post(server.base + '/api/preferences/reset', {});
    result.env.reset_status = reset.status;
    result.env.config_version_after_reset = reset.json && reset.json.config_version;
    result.phases.push(await phase(page, 'C_after_reset'));

    const [a, b, c] = result.phases;
    const add = (name, pass, detail) => result.assertions.push({ name, pass, detail });
    add('基线 5 次全部弹出提醒', a.shown === N, a.shown + '/' + N);
    add('写入忽略偏好后 5 次全部不弹', b.shown === 0, b.shown + '/' + N);
    add('被拦截时提示「已忽略（偏好生效中）」', b.trials.every((t) => t.toast.indexOf('已忽略') >= 0),
      JSON.stringify(b.trials.map((t) => t.toast)));
    add('恢复默认后 5 次恢复弹出', c.shown === N, c.shown + '/' + N);
    add('config_version 递增（写偏好 → 恢复默认）',
      Number(result.env.config_version_after_reset) > Number(result.env.config_version_after_set),
      result.env.config_version_after_set + ' -> ' + result.env.config_version_after_reset);

    result.summary = {
      baseline_shown: a.shown,
      with_preference_shown: b.shown,
      after_reset_shown: c.shown,
      delta: a.shown - b.shown,
      conclusion: a.shown === N && b.shown === 0 && c.shown === N
        ? '同一事件重放 5 次：无偏好弹 5 次，忽略偏好后 0 次，恢复默认后回到 5 次'
        : '未达到预期，见 trials',
    };
    result.status = result.assertions.every((x) => x.pass) ? 'PASS' : 'FAIL';
  } catch (e) {
    result.status = 'ERROR';
    result.error = (e && e.stack) ? e.stack : String(e);
  } finally {
    result.finishedAt = nowIso();
    try {
      if (dbFile && fs.existsSync(dbFile)) {
        const keepDb = path.join(OUT_DIR, 'repeat_count_db_20261214.sqlite');
        fs.copyFileSync(dbFile, keepDb);
        result.temp_db_archived = 'evidence/week12/repeat_count_db_20261214.sqlite';
      }
    } catch (e) { result.db_archive_error = String(e); }
    try { if (page) await page.close(); } catch { /* ignore */ }
    try { if (chrome) await chrome.stop(); } catch { /* ignore */ }
    try { if (server) await server.stop(); } catch { /* ignore */ }
    fs.writeFileSync(path.join(OUT_DIR, 'REPEAT_COUNT_20261214.json'), JSON.stringify(result, null, 2), 'utf8');
    console.log(JSON.stringify({ status: result.status, summary: result.summary, assertions: result.assertions }, null, 2));
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
