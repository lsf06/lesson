/**
 * 第12周：多事件互不干扰 + snooze(30s/5min) 真实按钮验证 + stub 模型 uncertain 驱动弹窗
 *
 * 口径声明：
 *   - C7 多事件：忽略/稍后事件 A 后，事件 B 仍正常弹窗；后端偏好键按 event_key 隔离。
 *   - C8 snooze：真实点击 #btn-pro-snooze30 / #btn-pro-snooze300，核对 expires_at−created_at
 *     约等于 30s/300s；窗口期内同一事件不再弹；30s 那次真等到过期后再触发，弹窗恢复。
 *   - C9 uncertain：用**本地 stub（OpenAI 兼容 /chat/completions）**返回低置信度结果
 *     （label=画面模糊, score=0.35），让 /api/infer_image 产出 status=uncertain、
 *     页面「🔍 推理」按钮真实点击后自动弹窗。model_version 明写 stub-vlm-uncertain，
 *     **不冒充真实模型**；真实云端/本机模型目前产不出 uncertain 的现状不变。
 *   - 服务跑在临时副本上（_local_scratch/week12_multi_tmp），不动原库。
 *
 * 用法：node tools/ui_evidence/week12_multi_event_snooze.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import { launchChrome, sleep } from './cdp.mjs';
import { Page } from './page.mjs';
import { startFlask, REPO_ROOT } from './servers.mjs';
import { get, post } from './http.mjs';

const OUT_DIR = path.join(REPO_ROOT, 'evidence', 'week12');
const TMP_DIR = path.join(REPO_ROOT, '_local_scratch', 'week12_multi_tmp');
const SRC_SERVER = path.join(REPO_ROOT, 'week12_feedback_preferences', 'server');
const PORT = 5015;
const STUB_PORT = 5016;

const nowIso = () => new Date().toISOString();

function copyDir(src, dst) {
  fs.mkdirSync(dst, { recursive: true });
  for (const ent of fs.readdirSync(src, { withFileTypes: true })) {
    const s = path.join(src, ent.name);
    const d = path.join(dst, ent.name);
    if (ent.isDirectory()) copyDir(s, d);
    else fs.copyFileSync(s, d);
  }
}

function prepareTempServer() {
  fs.rmSync(TMP_DIR, { recursive: true, force: true });
  const dstServer = path.join(TMP_DIR, 'server');
  fs.mkdirSync(dstServer, { recursive: true });
  fs.copyFileSync(path.join(SRC_SERVER, 'app.py'), path.join(dstServer, 'app.py'));
  copyDir(path.join(SRC_SERVER, 'templates'), path.join(dstServer, 'templates'));
  copyDir(path.join(SRC_SERVER, 'static'), path.join(dstServer, 'static'));
  fs.rmSync(path.join(dstServer, 'sensor_data.db'), { force: true });
  return dstServer;
}

function startStubModel() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      let body = '';
      req.on('data', (c) => { body += c; });
      req.on('end', () => {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({
          id: 'chatcmpl-stub-uncertain',
          object: 'chat.completion',
          created: Math.floor(Date.now() / 1000),
          model: 'stub-vlm-uncertain',
          choices: [{
            index: 0,
            message: { role: 'assistant', content: '{"label":"画面模糊","score":0.35,"reason":"stub 低置信度"}' },
            finish_reason: 'stop',
          }],
          usage: { prompt_tokens: 12, completion_tokens: 18, total_tokens: 30 },
        }));
      });
    });
    srv.listen(STUB_PORT, '127.0.0.1', () => resolve(srv));
  });
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  prepareTempServer();
  const logFile = path.join(OUT_DIR, 'server_week12_multi.log');
  const result = {
    case: 'week12_multi_event_snooze',
    title: '第12周 多事件互不干扰 / snooze 30s+5min 按钮 / stub uncertain 驱动弹窗',
    startedAt: nowIso(),
    assertions: [],
    steps: [],
    screenshots: [],
    env: {},
  };
  const add = (name, pass, detail) => {
    result.assertions.push({ name, pass: !!pass, detail: detail == null ? '' : String(detail) });
  };

  let stub = null, server = null, chrome = null, page = null;
  try {
    stub = await startStubModel();
    server = await startFlask({
      key: 'week12-multi',
      dir: path.relative(REPO_ROOT, TMP_DIR).replace(/\\/g, '/'),
      port: PORT,
      logFile,
      env: {
        DEEPSEEK_API_KEY: 'stub-key-not-a-secret',
        DEEPSEEK_BASE_URL: 'http://127.0.0.1:' + STUB_PORT + '/v1',
        VLM_MODEL: 'stub-vlm-uncertain',
        // 本机 NO_PROXY 含 "[::1]"，httpx2 解析该条目会报 Invalid port，清掉以便连本地 stub
        NO_PROXY: '',
        no_proxy: '',
      },
    });
    result.env = { base: server.base, stub_port: STUB_PORT, db: path.join(TMP_DIR, 'server', 'sensor_data.db'), server_log: logFile };

    chrome = await launchChrome({ basePort: 9335 });
    page = await Page.create(chrome.browser, { width: 1440, height: 1000 });
    await page.goto(server.base + '/');
    await page.waitForSelector('#prefs-toggle-btn', { timeoutMs: 15000 });
    await page.evaluate('(() => { try { localStorage.removeItem("proactiveCooldownUntil"); } catch(e){} proactiveCooldownUntil = 0; return true; })()');

    const resetPrefs = async () => {
      await post(server.base + '/api/preferences/reset', {});
      await page.evaluate('(() => { try { localStorage.removeItem("proactiveCooldownUntil"); } catch(e){} proactiveCooldownUntil = 0; if (typeof closeProactive === "function") closeProactive(); return true; })()');
    };
    const prefsOf = async () => {
      const r = await get(server.base + '/api/preferences');
      const list = ((r.json && r.json.preferences) || []).filter((p) => p.key !== '_RESET_');
      return { version: r.json && r.json.config_version, list };
    };
    const trigger = (resultId, eventKey) => page.evaluate(`(async () => {
      proactiveCooldownUntil = 0;
      try { localStorage.removeItem('proactiveCooldownUntil'); } catch(e) {}
      if (typeof closeProactive === 'function') closeProactive();
      const t0 = Date.now();
      showProactiveInquiry(${resultId}, ${JSON.stringify(eventKey)});
      while (Date.now() - t0 < 2000) {
        if (document.getElementById('proactive-overlay')) break;
        await new Promise((r) => setTimeout(r, 40));
      }
      await new Promise((r) => setTimeout(r, 120));
      const shown = !!document.getElementById('proactive-overlay');
      const toastEl = document.getElementById('prefs-toast');
      const toast = toastEl ? String(toastEl.innerText || '').trim() : '';
      return { shown, toast };
    })()`);
    const closeModal = () => page.evaluate('(() => { if (typeof closeProactive === "function") closeProactive(); proactiveCooldownUntil = 0; return true; })()');
    const findKey = (list, key) => list.find((p) => p.key === key);

    // ══════════ C8-a：snooze 30s 真实点击 ══════════
    await resetPrefs();
    let r = await trigger(910001, 'evt_snooze30_test');
    add('snooze30 前弹窗正常出现', r.shown, JSON.stringify(r));
    await page.click('#btn-pro-snooze30');
    await sleep(400);
    let pr = await prefsOf();
    let row = findKey(pr.list, 'event_snooze_evt_snooze30_test');
    let d30 = row && row.expires_at && row.created_at
      ? (new Date(row.expires_at) - new Date(row.created_at)) / 1000 : null;
    result.steps.push({ step: 'click #btn-pro-snooze30', pref: row });
    add('snooze30 写入 event_snooze_<event_key> 且有效期≈30s',
      !!row && row.value === 'snooze' && d30 !== null && d30 >= 27 && d30 <= 32, 'delta=' + d30 + 's pref=' + JSON.stringify(row));
    r = await trigger(910002, 'evt_snooze30_test');
    add('snooze30 窗口内同一事件不再弹窗（提示已稍后）', !r.shown && /已稍后/.test(r.toast), JSON.stringify(r));
    r = await trigger(910003, 'evt_other_event_B');
    add('C7 稍后事件 A 不压制事件 B（B 仍弹窗）', r.shown, JSON.stringify(r));
    await page.screenshot(path.join(OUT_DIR, '12_multi_event_B_after_snooze_A.png'));
    result.screenshots.push('evidence/week12/12_multi_event_B_after_snooze_A.png');
    await closeModal();

    // ══════════ C8-b：snooze 5min 真实点击 ══════════
    await resetPrefs();
    r = await trigger(911001, 'evt_snooze300_test');
    add('snooze300 前弹窗正常出现', r.shown, JSON.stringify(r));
    await page.click('#btn-pro-snooze300');
    await sleep(400);
    pr = await prefsOf();
    row = findKey(pr.list, 'event_snooze_evt_snooze300_test');
    const d300 = row && row.expires_at && row.created_at
      ? (new Date(row.expires_at) - new Date(row.created_at)) / 1000 : null;
    result.steps.push({ step: 'click #btn-pro-snooze300', pref: row });
    add('snooze300 写入偏好且有效期≈300s', !!row && row.value === 'snooze' && d300 !== null && d300 >= 295 && d300 <= 310,
      'delta=' + d300 + 's pref=' + JSON.stringify(row));
    r = await trigger(911002, 'evt_snooze300_test');
    add('snooze300 窗口内同一事件不再弹窗', !r.shown && /已稍后/.test(r.toast), JSON.stringify(r));

    // ══════════ C7：忽略事件 A 不压制事件 B，且只写一条偏好（D1 联动） ══════════
    await resetPrefs();
    r = await trigger(913001, 'evt_ignore_A');
    add('ignore 前弹窗正常出现', r.shown, JSON.stringify(r));
    await page.click('#btn-pro-ignore');
    await sleep(500);
    pr = await prefsOf();
    result.steps.push({ step: 'click #btn-pro-ignore', prefs: pr.list });
    add('D1 忽略一次只写 1 条偏好（event_ignore_<event_key>，无 result_id 键）',
      pr.list.length === 1 && pr.list[0].key === 'event_ignore_evt_ignore_A' && !pr.list.some((p) => p.key.indexOf('913001') >= 0),
      JSON.stringify(pr.list.map((p) => p.key)));
    r = await trigger(913002, 'evt_ignore_A');
    add('忽略事件 A 后同事件不再弹窗（提示已忽略）', !r.shown && /已忽略/.test(r.toast), JSON.stringify(r));
    r = await trigger(913003, 'evt_ignore_B');
    add('C7 忽略事件 A 不压制事件 B（B 仍弹窗）', r.shown, JSON.stringify(r));
    const chkB = await get(server.base + '/api/check_preference?key=event_ignore_evt_ignore_B');
    add('C7 后端 event_ignore_evt_ignore_B 不存在（键按事件隔离）', !(chkB.json && chkB.json.preference_exists), JSON.stringify(chkB.json));
    await closeModal();

    // ══════════ C8-c：30s 过期后弹窗恢复（真实等待） ══════════
    await resetPrefs();
    r = await trigger(912001, 'evt_snooze_expire_test');
    add('过期测试：snooze 前弹窗出现', r.shown, JSON.stringify(r));
    await page.click('#btn-pro-snooze30');
    await sleep(300);
    pr = await prefsOf();
    row = findKey(pr.list, 'event_snooze_evt_snooze_expire_test');
    const expAt = row && row.expires_at ? new Date(row.expires_at).getTime() : Date.now() + 30000;
    r = await trigger(912002, 'evt_snooze_expire_test');
    add('过期测试：窗口内不弹', !r.shown && /已稍后/.test(r.toast), JSON.stringify(r));
    const waitMs = Math.max(0, expAt - Date.now()) + 1200;
    result.steps.push({ step: 'wait for snooze expiry', waitMs });
    await sleep(waitMs);
    r = await trigger(912003, 'evt_snooze_expire_test');
    add('过期测试：30s 窗口到期后同一事件恢复弹窗', r.shown, JSON.stringify(r) + ' waitedMs=' + Math.round(waitMs));
    await closeModal();

    // ══════════ C9：stub 模型返回低置信度 → /api/infer_image 产出 uncertain → 页面推理按钮真实弹窗 ══════════
    await resetPrefs();
    await page.click('.tab-btn[data-tab="camera"]');
    await page.waitFor('document.querySelector("#tab-camera").classList.contains("active")', { timeoutMs: 5000 });
    // 推理按钮区默认 display:none（没有历史图片时），先让它可见（等同已有图片后的状态），再真实点击按钮
    await page.evaluate('(() => { document.getElementById("vision-btns").style.display = ""; proactiveCooldownUntil = 0; if (typeof closeProactive === "function") closeProactive(); return true; })()');
    await page.click('#infer-btn');
    let overlayShown = false;
    const tStub = Date.now();
    while (Date.now() - tStub < 10000) {
      const st = await page.evaluate('!!document.getElementById("proactive-overlay")');
      if (st) { overlayShown = true; break; }
      await sleep(150);
    }
    const uiState = await page.evaluate(`(function(){
      var g = function(id){ var e = document.getElementById(id); return e ? String(e.innerText || e.textContent || '').trim() : null; };
      return {
        label: g('vr-label'), status: g('vr-status'), version: g('vr-version'), score: g('vr-score'),
        lastEventKey: (typeof lastEventKey !== 'undefined') ? lastEventKey : null,
        lastVisionResultId: (typeof lastVisionResultId !== 'undefined') ? lastVisionResultId : null,
        overlay: !!document.getElementById('proactive-overlay')
      };
    })()`);
    result.steps.push({ step: 'click #infer-btn with stub model', elapsedMs: Date.now() - tStub, uiState });
    add('C9 stub 模型经 /api/infer_image 产出 status=uncertain 并回显在页面',
      !!uiState.status && uiState.status.indexOf('uncertain') >= 0 && uiState.label === '画面模糊' && uiState.version === 'stub-vlm-uncertain',
      JSON.stringify(uiState));
    add('C9 页面真实点击「🔍 推理」后自动弹出主动询问（不是直接调 _showProactiveModal）',
      overlayShown && uiState.overlay, 'overlay=' + overlayShown + ' lastEventKey=' + uiState.lastEventKey);
    add('C9 event_key 来自图片内容哈希并传入弹窗', !!uiState.lastEventKey && uiState.lastEventKey.indexOf('evt_') === 0, String(uiState.lastEventKey));
    await page.screenshot(path.join(OUT_DIR, '11_uncertain_stub_modal.png'));
    result.screenshots.push('evidence/week12/11_uncertain_stub_modal.png');
    await closeModal();

    result.summary = {
      passed: result.assertions.filter((a) => a.pass).length,
      total: result.assertions.length,
      stub_note: 'C9 的分数来自本地 stub（stub-vlm-uncertain），仅验证 status=uncertain → 弹窗代码路径，不代表真实模型能力',
    };
    result.status = result.assertions.every((a) => a.pass) ? 'PASS' : 'FAIL';
  } catch (e) {
    result.status = 'ERROR';
    result.error = (e && e.stack) ? e.stack : String(e);
  } finally {
    result.finishedAt = nowIso();
    try { if (page) await page.close(); } catch { /* ignore */ }
    try { if (chrome) await chrome.stop(); } catch { /* ignore */ }
    try { if (server) await server.stop(); } catch { /* ignore */ }
    try { if (stub) await new Promise((r) => stub.close(r)); } catch { /* ignore */ }
    fs.writeFileSync(path.join(OUT_DIR, 'MULTI_EVENT_SNOOZE_20261216.json'), JSON.stringify(result, null, 2), 'utf8');
    console.log(JSON.stringify({ status: result.status, summary: result.summary, error: result.error,
      assertions: result.assertions }, null, 2));
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
