/**
 * 第12周：同一事件「弹窗 → 忽略 → 再触发（应不弹） → 看偏好版本 → 恢复默认 → 再触发（应弹）」
 *
 * ⚠️ 口径声明（务必与文档一致）：
 *   本脚本是**自动化回放**，不是真人操作。产物记录里的 participant 一律写
 *   "AUTO-REPLAY（非真人）"，不得冒充同伴参与。
 *   若之后有真人按同样步骤操作过，应另出一份 HUMAN_SESSION 文档，不要把这份改标成真人。
 *
 * 为什么要有这份脚本：
 *   任务要求「同伴走一遍」，但自动化回放可以先把**链路是否真的成立**验证清楚，
 *   并且把每步的 config_version 精确抓下来（人手抄容易错）。
 *
 * 设计要点：
 *   - 每一步都走**页面真实的按钮路径**（点击 #btn-pro-ignore、点击偏好面板的恢复默认），
 *     不是直接调后端 API。这样验的才是用户实际会遇到的路径。
 *   - 每步都抓 config_version（从 /api/preferences 读），并截图。
 *   - 用临时库副本，不动 week12_feedback_preferences/server/sensor_data.db。
 *
 * 用法：node tools/ui_evidence/human_session_week12.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import { launchChrome, sleep } from './cdp.mjs';
import { Page } from './page.mjs';
import { startFlask, REPO_ROOT } from './servers.mjs';
import { get, post } from './http.mjs';

const OUT_DIR = path.join(REPO_ROOT, 'evidence', 'week12');
const TMP_DIR = path.join(REPO_ROOT, '_local_scratch', 'week12_human_tmp');
const PORT = 5014;
const EVENT_KEY = 'evt_humansession_20261214';
const PARTICIPANT = 'AUTO-REPLAY（非真人，自动化回放）';

const nowIso = () => new Date().toISOString();

/** 从后端读当前 config_version（唯一权威来源，不从页面猜） */
async function versionOf(base) {
  const r = await get(base + '/api/preferences');
  return {
    status: r.status,
    config_version: r.json && r.json.config_version,
    prefs: r.json && r.json.preferences,
  };
}

/** 读取页面当前可见的版本号文本（验证前端确实显示出来了） */
async function pageVersionText(page) {
  return page.evaluate(`(function(){
    var el = document.getElementById('prefs-version')
          || document.querySelector('[data-prefs-version]')
          || document.querySelector('#prefs-list');
    if (!el) return null;
    var m = String(el.innerText || el.textContent || '').match(/v?(\\d{1,6})/);
    return { text: String(el.innerText || el.textContent || '').slice(0, 120), firstNumber: m ? m[1] : null };
  })()`);
}

/** 触发一次弹窗（走页面自身函数），返回是否真的弹了 + toast 文案 + event key
 *  关键：toast 3 秒后自动隐藏，所以**在轮询过程中**就抓它的可见状态，
 *  不能等函数返回后再抓（那时可能已隐藏，第一版就是这么踩坑的）。
 */
async function triggerOnce(page, resultId) {
  return page.evaluate(`(async () => {
    proactiveCooldownUntil = 0;
    try { localStorage.removeItem('proactiveCooldownUntil'); } catch (e) {}
    if (typeof closeProactive === 'function') closeProactive();
    var toastEl = document.getElementById('prefs-toast');
    if (toastEl) { toastEl.textContent = ''; toastEl.style.display = 'none'; }
    var r = await new Promise(function (resolve) {
      var t0 = Date.now();
      var done = false;
      showProactiveInquiry(${resultId}, ${JSON.stringify(EVENT_KEY)});
      (function poll() {
        if (done) return;
        if (document.getElementById('proactive-overlay')) {
          var te = document.getElementById('prefs-toast');
          done = true;
          return resolve({ shown: true, toast: te ? String(te.innerText||'').trim() : '',
                           toast_visible: te ? (getComputedStyle(te).display !== 'none') : false,
                           waited_ms: Date.now() - t0 });
        }
        var te2 = document.getElementById('prefs-toast');
        if (te2 && getComputedStyle(te2).display !== 'none' && String(te2.innerText||'').trim()) {
          done = true;
          return resolve({ shown: false, toast: String(te2.innerText||'').trim(),
                           toast_visible: true, waited_ms: Date.now() - t0 });
        }
        if (Date.now() - t0 > 2500) {
          done = true;
          return resolve({ shown: false, toast: '', toast_visible: false, waited_ms: Date.now() - t0,
                           note: 'timeout: neither overlay nor toast appeared' });
        }
        setTimeout(poll, 40);
      })();
    });
    r.event_key = ${JSON.stringify(EVENT_KEY)};
    r.result_id = ${resultId};
    r.at = new Date().toISOString();
    return r;
  })()`);
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const logFile = path.join(OUT_DIR, 'server_week12_human.log');
  const dbFile = path.join(TMP_DIR, 'server', 'sensor_data.db');
  if (fs.existsSync(dbFile)) fs.unlinkSync(dbFile);

  let server = null, chrome = null, page = null;

  const result = {
    case: 'week12_human_session',
    title: '同一事件：弹窗 → 忽略 → 再触发（应不弹）→ 看版本 → 恢复默认 → 再触发（应弹）',
    participant: PARTICIPANT,
    is_human: false,
    human_note: '自动化回放，非真人。原任务要求的「同伴走一遍」尚未由真人完成。',
    design: '1 人份流程 / 形成性测试 / 不外推',
    startedAt: nowIso(),
    event_key: EVENT_KEY,
    steps: [],
    assertions: [],
    screenshots: [],
    env: {},
  };

  const pushStep = (o) => { result.steps.push(o); return o; };
  const add0 = (name, pass, detail) => result.assertions.push({ name, pass, detail });

  try {
    server = await startFlask({
      key: 'week12-human',
      dir: path.relative(REPO_ROOT, path.join(TMP_DIR)).replace(/\\/g, '/'),
      port: PORT,
      logFile,
    });
    chrome = await launchChrome({ basePort: 9336 });
    page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
    await page.goto(server.base + '/');
    await page.waitForSelector('#prefs-panel', { timeoutMs: 15000 });
    await sleep(600);

    const v0 = await versionOf(server.base);
    result.env = {
      base: server.base,
      temp_db: path.relative(REPO_ROOT, dbFile).replace(/\\/g, '/'),
      server_log: path.relative(REPO_ROOT, logFile).replace(/\\/g, '/'),
      chrome: chrome.version && chrome.version.Browser,
      node: process.version,
      config_version_initial: v0.config_version,
    };

    // ── 步骤 1：基线触发，应弹窗 ─────────────────────────────
    const s1 = await triggerOnce(page, 910001);
    const v1 = await versionOf(server.base);
    await page.screenshot(path.join(OUT_DIR, '06_human_step1_modal.png'));
    result.screenshots.push('evidence/week12/06_human_step1_modal.png');
    pushStep({
      step: 1, action: '触发同一事件（基线，无偏好）',
      config_version_before: v0.config_version, config_version_after: v1.config_version,
      ...s1, expect_shown: true, pass: s1.shown === true,
    });

    // ── 步骤 2：点「忽略」按钮（真实点击，非 API） ───────────
    const clickIgnore = await page.evaluate(`(function(){
      var b = document.getElementById('btn-pro-ignore');
      if (!b) return { clicked: false, reason: 'no #btn-pro-ignore' };
      b.click();
      return { clicked: true, at: new Date().toISOString() };
    })()`);
    await sleep(900); // 等两个 fetch（record_user_action + preference）落库
    const v2 = await versionOf(server.base);
    const overlayGone = await page.evaluate(`!document.getElementById('proactive-overlay')`);
    pushStep({
      step: 2, action: '点击弹窗里的「忽略」按钮',
      config_version_before: v1.config_version, config_version_after: v2.config_version,
      clicked: clickIgnore.clicked, overlay_closed: overlayGone,
      prefs_after: v2.prefs, pass: clickIgnore.clicked === true && overlayGone === true,
    });

    // ── 步骤 3：同一事件再触发，应不弹 ───────────────────────
    // toast 元素 #prefs-toast 在隐藏的 #tab-context 页里，先切过去，
    // 否则覆盖层虽没弹、toast 也"显示了"，但用户在仪表盘页根本看不到——
    // 这本身也是要记录的产品问题（提示在用户当前视野外）。
    const switchToContext = await page.evaluate(`(function(){
      var tabs = Array.from(document.querySelectorAll('[data-tab], .tab, .tab-btn, nav a, nav button'));
      var target = tabs.find(function(x){ return /交互上下文/.test(String(x.innerText||x.textContent||'')); });
      if (target) { target.click(); return { clicked:true }; }
      var pg = document.getElementById('tab-context');
      if (pg) { pg.classList.add('active'); pg.style.display=''; return { clicked:false, forced:true }; }
      return { clicked:false, forced:false };
    })()`);
    await sleep(500);
    const s3 = await triggerOnce(page, 910002);
    // toast 3 秒后自动隐藏：立即截图，不 sleep
    await page.screenshot(path.join(OUT_DIR, '07_human_step3_blocked_toast.png'));
    const v3 = await versionOf(server.base);
    result.screenshots.push('evidence/week12/07_human_step3_blocked_toast.png');
    add0('步骤3 toast 可见并被截图（触发瞬间抓取）',
      s3.toast_visible === true, JSON.stringify({ toast: s3.toast, visible: s3.toast_visible, waited_ms: s3.waited_ms }));
    pushStep({
      step: 3, action: '再触发同一事件（应被偏好拦截，不弹）',
      config_version_before: v2.config_version, config_version_after: v3.config_version,
      switched_to_context_tab: switchToContext,
      ...s3,
      expect_shown: false, pass: s3.shown === false,
      toast_matches: s3.toast.indexOf('已忽略') >= 0,
    });

    // ── 步骤 4：打开偏好面板看版本 ───────────────────────────
    // 注意：偏好面板在 #tab-context 这个**默认隐藏**的标签页里，
    // 必须先点「交互上下文」标签把面板切出来，截图才拍得到（否则拍到的是仪表盘）。
    const openPanel = await page.evaluate(`(function(){
      var tabs = Array.from(document.querySelectorAll('[data-tab], .tab, .tab-btn, nav a, nav button'));
      var target = tabs.find(function(x){ return /交互上下文/.test(String(x.innerText||x.textContent||'')); });
      if (!target) {
        var byId = document.getElementById('tab-context');
        if (byId && byId.tagName !== 'DIV') target = byId;
      }
      if (target) {
        target.click();
      } else {
        var pg = document.getElementById('tab-context');
        if (pg) { pg.classList.add('active'); pg.style.display = ''; }
      }
      return { clicked: !!target, how: target ? String(target.innerText||target.textContent||'').trim().slice(0,20) : 'fallback' };
    })()`);
    await sleep(900);
    // 面板隐藏时 visible=false，据此判断是否真的切出来了
    const panelVisible = await page.evaluate(`(function(){
      var p = document.getElementById('prefs-panel');
      if (!p) return { exists:false };
      var r = p.getBoundingClientRect();
      var st = getComputedStyle(p);
      return { exists:true, w:Math.round(r.width), h:Math.round(r.height),
               display:st.display, visibility:st.visibility,
               inViewport: r.top < innerHeight && r.bottom > 0 };
    })()`);
    const pv = await pageVersionText(page);
    const v4 = await versionOf(server.base);
    await page.screenshot(path.join(OUT_DIR, '08_human_step4_prefs_version.png'));
    result.screenshots.push('evidence/week12/08_human_step4_prefs_version.png');
    add0('步骤4 偏好面板可见且拍进截图',
      !!(panelVisible && panelVisible.exists && panelVisible.h > 0 && panelVisible.display !== 'none'),
      JSON.stringify(panelVisible));
    pushStep({
      step: 4, action: '打开偏好面板查看当前版本',
      config_version_before: v3.config_version, config_version_after: v4.config_version,
      panel_opened: openPanel.clicked, panel_how: openPanel.how,
      panel_visible: panelVisible, panel_page_text: pv,
      prefs_list: v4.prefs,
      pass: openPanel.clicked === true && !!(panelVisible && panelVisible.h > 0),
    });

    // ── 步骤 5：点「恢复默认」（真实点击） ───────────────────
    const clickReset = await page.evaluate(`(function(){
      var b = document.getElementById('prefs-reset')
           || document.querySelector('[data-action="reset-prefs"]')
           || Array.from(document.querySelectorAll('button')).find(function(x){
                return /恢复默认|重置/.test(String(x.innerText||''));
              });
      if (!b) return { clicked: false, reason: 'no reset button' };
      b.click();
      return { clicked: true, label: String(b.innerText||'').slice(0,20), at: new Date().toISOString() };
    })()`);
    await sleep(1000);
    const v5 = await versionOf(server.base);
    await page.screenshot(path.join(OUT_DIR, '09_human_step5_after_reset.png'));
    result.screenshots.push('evidence/week12/09_human_step5_after_reset.png');
    pushStep({
      step: 5, action: '点击「恢复默认」',
      config_version_before: v4.config_version, config_version_after: v5.config_version,
      clicked: clickReset.clicked, button_label: clickReset.label,
      prefs_after: v5.prefs, pass: clickReset.clicked === true,
    });

    // ── 步骤 6：再触发同一事件，应恢复弹窗 ───────────────────
    const s6 = await triggerOnce(page, 910003);
    const v6 = await versionOf(server.base);
    await page.screenshot(path.join(OUT_DIR, '10_human_step6_modal_again.png'));
    result.screenshots.push('evidence/week12/10_human_step6_modal_again.png');
    pushStep({
      step: 6, action: '恢复默认后再触发同一事件（应恢复弹窗）',
      config_version_before: v5.config_version, config_version_after: v6.config_version,
      ...s6, expect_shown: true, pass: s6.shown === true,
    });

    // ── 汇总断言 ─────────────────────────────────────────────
    const add = (name, pass, detail) => result.assertions.push({ name, pass, detail });
    add('步骤1 基线触发弹窗', s1.shown === true, 'shown=' + s1.shown);
    add('步骤2 「忽略」按钮可点击且弹窗关闭', clickIgnore.clicked && overlayGone,
      'clicked=' + clickIgnore.clicked + ' closed=' + overlayGone);
    add('步骤3 同一事件再触发被拦截（不弹）', s3.shown === false, 'shown=' + s3.shown);
    add('步骤3 提示文案含「已忽略」', s3.toast.indexOf('已忽略') >= 0, JSON.stringify(s3.toast));
    add("步骤4 偏好面板可打开", openPanel.clicked === true && !!(panelVisible && panelVisible.h > 0), String(openPanel.how));
    add('步骤5 「恢复默认」可点击', clickReset.clicked === true, String(clickReset.label || clickReset.reason));
    add('步骤6 恢复默认后重新弹窗', s6.shown === true, 'shown=' + s6.shown);
    add('config_version 单调不减（6 步）',
      [v0, v1, v2, v3, v4, v5, v6].every((v, i, a) => i === 0 || Number(v.config_version) >= Number(a[i - 1].config_version)),
      [v0, v1, v2, v3, v4, v5, v6].map((v) => v.config_version).join(' → '));
    add('忽略后写入了 event_ignore_<event_key> 偏好',
      (v2.prefs || []).some((p) => p.key === 'event_ignore_' + EVENT_KEY && p.value === 'ignore'),
      JSON.stringify((v2.prefs || []).map((p) => p.key)));

    result.summary = {
      baseline_shown: s1.shown,
      after_ignore_shown: s3.shown,
      after_reset_shown: s6.shown,
      version_chain: [v0, v1, v2, v3, v4, v5, v6].map((v) => v.config_version),
      conclusion: (s1.shown && !s3.shown && s6.shown)
        ? '链路成立：基线弹 → 忽略后不弹 → 恢复默认后又弹'
        : '链路未完全成立，见 steps/assertions',
    };
    result.status = result.assertions.every((x) => x.pass) ? 'PASS' : 'FAIL';
  } catch (e) {
    result.status = 'ERROR';
    result.error = e && e.stack ? e.stack : String(e);
  } finally {
    result.finishedAt = nowIso();
    try {
      if (dbFile && fs.existsSync(dbFile)) {
        const keep = path.join(OUT_DIR, 'human_session_db_20261214.sqlite');
        fs.copyFileSync(dbFile, keep);
        result.temp_db_archived = 'evidence/week12/human_session_db_20261214.sqlite';
      }
    } catch (e) { result.db_archive_error = String(e); }
    try { if (page) await page.close(); } catch {}
    try { if (chrome) await chrome.stop(); } catch {}
    try { if (server) await server.stop(); } catch {}
    fs.writeFileSync(path.join(OUT_DIR, 'HUMAN_SESSION_20261214.json'), JSON.stringify(result, null, 2), 'utf8');
    console.log(JSON.stringify({
      status: result.status,
      summary: result.summary,
      assertions: result.assertions.map((a) => (a.pass ? 'PASS ' : 'FAIL ') + a.name + ' | ' + a.detail),
    }, null, 2));
  }
}

main().catch((e) => { console.error(e); process.exit(1); });