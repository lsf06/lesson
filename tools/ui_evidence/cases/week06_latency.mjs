/**
 * 第6周：文字入口时延实测（>=5 次）+ 取消后迟到结果隔离 + 语音入口 shim 对照 + 真实 HTTP 往返
 * 服务：week6_voice_interaction / 端口 5006
 *
 * 时延口径（全部基于页面内 performance.now()，同一条时间轴）：
 *   t_enter        按回车那一刻（document 捕获阶段监听 keydown，早于页面内联处理）
 *   submit         sendNlp() 开始（页面埋点 uiPerfMark('submit')）
 *   first_response 首次拿到 /api/nlp 响应（页面埋点 'first_response'）
 *   task_complete  回复已渲染进 #chat-log、TTS 已发起（页面埋点 'task_complete'）
 *   (a) 首次反馈 = first_response - t_enter    (b) 任务完成 = task_complete - t_enter
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { PYTHON } from '../servers.mjs';
import { stats } from '../report.mjs';

const execFileAsync = promisify(execFile);

/* headless Chrome 没有音频设备，用一个可观测的 TTS shim 记录播报调用。
 *
 * 2026-12-09 修正：第5/6周的真实播报链路是 `POST /api/tts` → `new Audio(url).play()`，
 * speechSynthesis 只作为服务端 TTS 失败时的回退（见 week6 index.html 的 window.speakText）。
 * 原 shim 只统计 speechSynthesis.speak，所以在 headless 里永远数到 0 次，
 * 「只播放了 1 次 TTS」这条断言必然 FAIL——这是**度量口径过时**，不是功能缺失。
 * 现在两条路径都计数：__tts.speaks 统一记一次「真的播报了一次」。
 */
const TTS_SHIM = `
(() => {
  window.__tts = { speaks: [], cancels: 0, viaServerTts: 0, viaSpeechSynthesis: 0, serverTtsCalls: 0 };
  // ① 真实链路：new Audio(url).play() —— 包一层 Audio，记录每次真实播放
  const RealAudio = window.Audio;
  window.Audio = function (src) {
    const a = new RealAudio(src);
    const realPlay = a.play.bind(a);
    a.play = function () {
      window.__tts.viaServerTts++;
      window.__tts.speaks.push({ text: '[server-tts] ' + String(src || ''), at: performance.now() });
      // headless 下真实音频可能因自动播放策略 reject，吞掉异常但仍算「发起过播放」
      try { const p = realPlay(); if (p && p.catch) p.catch(() => {}); } catch (e) { /* ignore */ }
      // 模拟播放结束，让 onended 回调（页面靠它回到待机态）能触发
      setTimeout(() => { try { a.onended && a.onended(); } catch (e) {} }, 40);
      return Promise.resolve();
    };
    return a;
  };
  window.Audio.prototype = RealAudio.prototype;
  // ② 统计 /api/tts 请求次数（服务端合成是否被调用），不改变响应
  const realFetch = window.fetch;
  window.fetch = function (u, opt) {
    try {
      const url = typeof u === 'string' ? u : (u && u.url) || '';
      if (/\\/api\\/tts(\\?|$)/.test(url)) window.__tts.serverTtsCalls++;
    } catch (e) { /* ignore */ }
    return realFetch.apply(this, arguments);
  };
  // ③ 回退链路：speechSynthesis.speak
  const fake = {
    speak(u) {
      window.__tts.viaSpeechSynthesis++;
      window.__tts.speaks.push({ text: (u && u.text) || '', at: performance.now() });
      setTimeout(() => { try { u && u.onstart && u.onstart(); } catch (e) {} }, 5);
      setTimeout(() => { try { u && u.onend && u.onend(); } catch (e) {} }, 40);
    },
    cancel() { window.__tts.cancels++; },
    pause() {}, resume() {}, getVoices() { return []; },
    addEventListener() {}, removeEventListener() {},
    speaking: false, pending: false, paused: false,
  };
  try { Object.defineProperty(window, 'speechSynthesis', { value: fake, configurable: true, writable: true }); }
  catch (e) { window.speechSynthesis = fake; }
  window.SpeechSynthesisUtterance = function (t) {
    this.text = t; this.lang = ''; this.rate = 1; this.pitch = 1; this.volume = 1;
    this.onstart = null; this.onend = null; this.onerror = null;
  };
})();
`;

/* 语音入口专用：headless 没有麦克风/语音识别，用 shim 驱动页面状态机 */
const SR_SHIM = `
(() => {
  window.__sr = { starts: 0, stops: 0, nextText: '查看最新数据', resultDelayMs: 280 };
  function FakeRecognition() {
    this.lang = ''; this.interimResults = false; this.continuous = false;
    this.onstart = null; this.onresult = null; this.onerror = null; this.onend = null;
    this._timer = null; this._done = false;
  }
  FakeRecognition.prototype.start = function () {
    const self = this;
    window.__sr.starts++;
    setTimeout(() => { try { self.onstart && self.onstart(); } catch (e) {} }, 30);
    this._timer = setTimeout(() => {
      if (self._done) return;
      self._done = true;
      try { self.onresult && self.onresult({ results: [[{ transcript: window.__sr.nextText }]] }); } catch (e) {}
    }, window.__sr.resultDelayMs);
  };
  FakeRecognition.prototype.stop = function () { window.__sr.stops++; this._finish(); };
  FakeRecognition.prototype.abort = function () { window.__sr.stops++; this._finish(); };
  FakeRecognition.prototype._finish = function () {
    if (this._timer) { clearTimeout(this._timer); this._timer = null; }
    const self = this;
    setTimeout(() => { try { self.onend && self.onend(); } catch (e) {} }, 0);
  };
  window.SpeechRecognition = FakeRecognition;
  window.webkitSpeechRecognition = FakeRecognition;
  window.__voiceShimNote = 'SpeechRecognition 是注入的 shim（headless 无麦克风），本段时延只代表前端状态机';
})();
`;

/* 装在页面里的独立探针：记录回车时刻 + 聊天区/状态条 DOM 变更时刻（与页面埋点同一时间轴） */
const PROBE_INSTALL = `
(() => {
  window.__probe = { enterAt: null, chatMutations: [], statusMutations: [] };
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && e.target && e.target.id === 'nlp-input') window.__probe.enterAt = performance.now();
  }, true);
  const log = document.getElementById('chat-log');
  if (log) new MutationObserver(function () {
    window.__probe.chatMutations.push({ t: performance.now(), n: log.querySelectorAll('.chat-msg').length });
  }).observe(log, { childList: true, subtree: true });
  const vs = document.getElementById('voice-status');
  if (vs) new MutationObserver(function () {
    window.__probe.statusMutations.push({ t: performance.now(), text: vs.innerText });
  }).observe(vs, { childList: true, subtree: true, characterData: true });
  return true;
})()
`;

const CLEAR = `
(() => {
  if (window.__uiPerf) window.__uiPerf.marks.length = 0;
  if (window.__probe) { window.__probe.enterAt = null; window.__probe.chatMutations.length = 0; window.__probe.statusMutations.length = 0; }
  if (window.__tts) { window.__tts.speaks.length = 0; window.__tts.cancels = 0; window.__tts.viaServerTts = 0; window.__tts.viaSpeechSynthesis = 0; window.__tts.serverTtsCalls = 0; }
  return true;
})()
`;

const READ = `
(() => ({
  marks: (window.__uiPerf && window.__uiPerf.marks) || [],
  enterAt: window.__probe ? window.__probe.enterAt : null,
  chat: window.__probe ? window.__probe.chatMutations : [],
  status: window.__probe ? window.__probe.statusMutations : [],
  tts: window.__tts ? window.__tts.speaks : [],
  ttsKind: window.__tts ? { viaServerTts: window.__tts.viaServerTts, viaSpeechSynthesis: window.__tts.viaSpeechSynthesis, serverTtsCalls: window.__tts.serverTtsCalls } : null,
  cancels: window.__tts ? window.__tts.cancels : 0,
  chatText: [...document.querySelectorAll('#chat-log .chat-msg')].map((e) => e.className + ' | ' + e.innerText),
  stopDisabled: (document.getElementById('stop-btn') || {}).disabled,
  voiceStatus: (document.getElementById('voice-status') || {}).innerText,
}))()
`;

const WAIT_DONE = '(() => { const m = (window.__uiPerf && window.__uiPerf.marks) || []; return m.some((x) => x.name === "task_complete" || x.name === "late_cancelled" || x.name === "stale_ignored"); })()';

const sleepMs = (ms) => new Promise((r) => setTimeout(r, ms));

export const uiCase = {
  id: 'week06_voice_latency',
  week: 'week6',
  title: '第6周 文字入口时延实测（>=5 次）+ 取消后迟到结果隔离',
  evidenceSubdir: 'week06',
  server: { dir: 'week6_voice_interaction', port: 5006 },
  meta: {
    '被测路径': '文字输入框 #nlp-input -> 回车 -> POST /api/nlp（页面自身状态机，未改业务逻辑）',
    '页面埋点': '模板新增 15 行 uiPerfMark 埋点（performance.now 时间轴），业务逻辑 0 改动',
    'TTS': 'headless 无声卡。真实链路是 POST /api/tts → new Audio(url).play()，shim 包一层 Audio 统计「真正播放次数」，' +
           '同时统计 speechSynthesis 回退路径（2026-12-09 修正：原 shim 只统计 speechSynthesis，导致次数恒为 0）',
    '设备条件': '本机没有 ESP32，采集类意图会走满服务端 10s 轮询后返回「设备无响应」',
  },

  async run({ page, rec, server, http, repoRoot }) {
    // ── 0. 打开页面（先注入 TTS shim）──
    const ttsId = await page.addInitScript(TTS_SHIM);
    await page.goto(server.base + '/');
    await page.waitForSelector('#nlp-input', { timeoutMs: 15000 });
    await page.waitForSelector('#chat-log', { timeoutMs: 5000 });
    await page.evaluate(PROBE_INSTALL);
    const bodyText = await page.evaluate('document.body.innerText');
    rec.assert('页面真实渲染（文字输入框 / 语音按钮 / 聊天区齐全）',
      (await page.exists('#nlp-input')) && (await page.exists('#voice-btn')) && (await page.exists('#chat-log')) && (bodyText || '').length > 300,
      'innerText 长度=' + (bodyText || '').trim().length);

    // ── 1. 文字入口：快速意图（查询）跑 6 次 ──
    const runsFast = [];
    for (let i = 0; i < 6; i++) {
      await page.waitFor('!document.getElementById("nlp-send-btn").disabled', { timeoutMs: 20000 });
      await page.evaluate(CLEAR);
      const tWall = Date.now();
      await page.type('#nlp-input', '查看最新数据', { pressEnter: true });
      await page.waitFor(WAIT_DONE, { timeoutMs: 20000, intervalMs: 20, label: '第 ' + (i + 1) + ' 次文字查询完成' });
      const p = await page.evaluate(READ);
      const submit = p.marks.find((m) => m.name === 'submit');
      const fr = p.marks.find((m) => m.name === 'first_response');
      const tc = p.marks.find((m) => m.name === 'task_complete');
      const enter = p.enterAt != null ? p.enterAt : (submit ? submit.t : null);
      const httpReq = page.requests.filter((r) => /\/api\/nlp$/.test(r.url) && r.wall >= tWall - 100).slice(-1)[0];
      const row = {
        i: i + 1, intent: 'query',
        a_firstFeedbackMs: fr && enter != null ? Math.round((fr.t - enter) * 10) / 10 : null,
        b_taskCompleteMs: tc && enter != null ? Math.round((tc.t - enter) * 10) / 10 : null,
        submit_offset_ms: submit && enter != null ? Math.round((submit.t - enter) * 10) / 10 : null,
        httpDurationMs: httpReq ? httpReq.durationMs : null,
        marks: p.marks.map((m) => ({ name: m.name, t: Math.round(m.t * 10) / 10 })),
        chatMsgs: p.chatText.length,
        tts: p.tts.length,
      };
      runsFast.push(row);
      rec.step('文字查询 #' + (i + 1),
        '首次反馈=' + row.a_firstFeedbackMs + 'ms 完成=' + row.b_taskCompleteMs + 'ms HTTP=' + row.httpDurationMs + 'ms');
    }
    rec.assert('快速意图（查询）6 次都拿到「首次反馈 + 任务完成」两个测点',
      runsFast.every((r) => r.a_firstFeedbackMs != null && r.b_taskCompleteMs != null),
      JSON.stringify(runsFast.map((r) => [r.a_firstFeedbackMs, r.b_taskCompleteMs])));

    // ── 2. 文字入口：慢意图（采集，服务端 10s 轮询）跑 3 次 ──
    const runsSlow = [];
    for (let i = 0; i < 3; i++) {
      await page.waitFor('!document.getElementById("nlp-send-btn").disabled', { timeoutMs: 30000 });
      await page.evaluate(CLEAR);
      const tWall = Date.now();
      await page.type('#nlp-input', '帮我采集一次', { pressEnter: true });
      await page.waitFor(WAIT_DONE, { timeoutMs: 30000, intervalMs: 50, label: '第 ' + (i + 1) + ' 次采集完成' });
      const p = await page.evaluate(READ);
      const submit = p.marks.find((m) => m.name === 'submit');
      const fr = p.marks.find((m) => m.name === 'first_response');
      const tc = p.marks.find((m) => m.name === 'task_complete');
      const enter = p.enterAt != null ? p.enterAt : (submit ? submit.t : null);
      const httpReq = page.requests.filter((r) => /\/api\/nlp$/.test(r.url) && r.wall >= tWall - 100).slice(-1)[0];
      const row = {
        i: i + 1, intent: 'collection',
        a_firstFeedbackMs: fr && enter != null ? Math.round((fr.t - enter) * 10) / 10 : null,
        b_taskCompleteMs: tc && enter != null ? Math.round((tc.t - enter) * 10) / 10 : null,
        httpDurationMs: httpReq ? httpReq.durationMs : null,
        lastChat: p.chatText[p.chatText.length - 1] || '',
      };
      runsSlow.push(row);
      rec.step('文字采集 #' + (i + 1),
        '首次反馈=' + row.a_firstFeedbackMs + 'ms 完成=' + row.b_taskCompleteMs + 'ms');
    }
    rec.assert('慢意图（采集）3 次都记录到完整测点', runsSlow.every((r) => r.b_taskCompleteMs != null),
      JSON.stringify(runsSlow.map((r) => r.b_taskCompleteMs)));
    rec.assert('无设备时采集类回复是「设备无响应」而不是伪造成功',
      runsSlow.every((r) => /设备无响应|采集失败/.test(r.lastChat)),
      JSON.stringify(runsSlow.map((r) => (r.lastChat || '').slice(0, 40))));

    // ── 3. 中位数 / 最小 / 最大 ──
    const sA = stats(runsFast.map((r) => r.a_firstFeedbackMs).filter((v) => v != null));
    const sB = stats(runsFast.map((r) => r.b_taskCompleteMs).filter((v) => v != null));
    const sC = stats(runsSlow.map((r) => r.a_firstFeedbackMs).filter((v) => v != null));
    const sD = stats(runsSlow.map((r) => r.b_taskCompleteMs).filter((v) => v != null));
    const sHttp = stats(runsFast.map((r) => r.httpDurationMs).filter((v) => v != null));
    rec.metric('(a) 首次反馈 · 快速意图', 'n=' + sA.n + ' 中位 ' + sA.median + ' / 最小 ' + sA.min + ' / 最大 ' + sA.max, 'ms', '样本=' + JSON.stringify(sA.samples));
    rec.metric('(b) 任务完成 · 快速意图', 'n=' + sB.n + ' 中位 ' + sB.median + ' / 最小 ' + sB.min + ' / 最大 ' + sB.max, 'ms', '样本=' + JSON.stringify(sB.samples));
    rec.metric('(a) 首次反馈 · 慢意图(采集)', 'n=' + sC.n + ' 中位 ' + sC.median + ' / 最小 ' + sC.min + ' / 最大 ' + sC.max, 'ms', '样本=' + JSON.stringify(sC.samples));
    rec.metric('(b) 任务完成 · 慢意图(采集)', 'n=' + sD.n + ' 中位 ' + sD.median + ' / 最小 ' + sD.min + ' / 最大 ' + sD.max, 'ms', '样本=' + JSON.stringify(sD.samples));
    rec.metric('浏览器侧 HTTP 往返 /api/nlp（Network.loadingFinished）', 'n=' + sHttp.n + ' 中位 ' + sHttp.median + ' / 最小 ' + sHttp.min + ' / 最大 ' + sHttp.max, 'ms', '样本=' + JSON.stringify(sHttp.samples));
    rec.assert('(a) 首次反馈：快速意图 6 次样本中位数 < 1000ms（本机 localhost）', sA.median != null && sA.median < 1000, '中位=' + sA.median + 'ms');
    rec.assert('(b) 任务完成：慢意图 3 次样本中位数 >= 9000ms（服务端 10s 轮询未连设备）', sD.median != null && sD.median >= 9000, '中位=' + sD.median + 'ms');

    await page.screenshot(path.join(rec.outDir, '01_text_latency_chat.png'));
    rec.screenshots.push({ file: 'evidence/week06/01_text_latency_chat.png', bytes: fs.statSync(path.join(rec.outDir, '01_text_latency_chat.png')).size, at: new Date().toISOString() });

    // ── 4. 取消：中途点停止，迟到结果不得再播放/触发动作 ──
    await page.evaluate(CLEAR);
    const chatCountBeforeCancel = await page.count('#chat-log .chat-msg');
    await page.type('#nlp-input', '帮我采集一次', { pressEnter: true });
    await page.waitFor('!document.getElementById("stop-btn").disabled', { timeoutMs: 10000, label: '停止按钮可用' });
    const tCancelStart = Date.now();
    await sleepMs(1200);
    const ttsBeforeCancel = await page.evaluate('(window.__tts ? window.__tts.speaks.length : 0)');
    await page.click('#stop-btn');
    const tCancelClick = Date.now();
    await page.waitFor('document.getElementById("chat-log").innerText.indexOf("已取消") >= 0', { timeoutMs: 10000, label: '取消文案' });
    rec.step('点击 #stop-btn 取消', '+' + (tCancelClick - tCancelStart) + 'ms 后点击；页面出现取消文案');
    // 等服务端 10s 轮询窗口过去：迟到结果必须被丢弃
    await sleepMs(13000);
    const after = await page.evaluate(READ);
    const newChat = after.chatText.slice(chatCountBeforeCancel).join('\n');   // 只看本轮新增消息
    fs.writeFileSync(path.join(rec.outDir, 'cancel_chat_state.json'), JSON.stringify({ newChat, all: after }, null, 2), 'utf8');
    rec.assert('取消后页面出现「已取消」提示', /已取消/.test(newChat), newChat.split('\n').slice(-3).join(' | '));
    rec.assert('取消后本轮没有被渲染出「采集成功」', !/采集成功|已上报/.test(newChat), '本轮新增消息=' + newChat.slice(-300));
    const ttsAfter = after.tts.length;
    rec.assert('取消后 TTS 没有被迟到结果触发（speak 调用数未增加）', ttsAfter === ttsBeforeCancel, 'cancel 前 ' + ttsBeforeCancel + ' 次，13s 后 ' + ttsAfter + ' 次');
    rec.assert('取消后 #stop-btn 回到 disabled（前端状态机回到空闲）', after.stopDisabled === true, 'stop-btn.disabled=' + after.stopDisabled);
    const cancelMarks = after.marks.map((m) => m.name);
    rec.assert('取消路径下没有 task_complete 埋点（任务没有被当成完成）', !cancelMarks.includes('task_complete'), JSON.stringify(cancelMarks));
    rec.assert('取消场景无 JS 控制台错误', page.consoleErrors.length === 0, JSON.stringify(page.consoleErrors.slice(0, 5)));
    await page.screenshot(path.join(rec.outDir, '02_cancel_state.png'));
    rec.screenshots.push({ file: 'evidence/week06/02_cancel_state.png', bytes: fs.statSync(path.join(rec.outDir, '02_cancel_state.png')).size, at: new Date().toISOString() });

    // ── 5. 取消后「迟到结果」是否真的到达过？→ 用独立客户端探一下 /api/nlp 还活不活 ──
    // 注意：week6/server/app.py 的 _cancel_collection() 在**已持有 task_lock 的情况下**再次
    //      with task_lock: —— threading.Lock 不可重入 → 该请求线程死锁并永久占住锁。
    //      结果：取消后 /api/nlp 永不返回（前端收不到任何迟到结果），后续 NLP 请求也全部挂起。
    //      这是服务端缺陷，与前端埋点无关，必须单独记录，不能用「没迟到结果」冒充隔离通过。
    let deadlock = false;
    try {
      await http.post(server.base + '/api/nlp', { text: '查看最新数据' }, { timeoutMs: 6000 });
      rec.step('取消后探测 /api/nlp', '6s 内正常返回');
    } catch (e) {
      deadlock = true;
      rec.step('取消后探测 /api/nlp', '6s 超时/失败：' + e.message);
    }
    rec.assert('取消后服务端 /api/nlp 仍可用（未死锁）', !deadlock,
      deadlock
        ? 'BLOCKED：取消后 /api/nlp 6s 不返回。根因在 week6/server/app.py 的 _cancel_collection()：调用处在 with task_lock: 内 return，而该函数内部再次 with task_lock:；threading.Lock 不可重入 → 请求线程死锁并永久占锁，之后所有 NLP 请求挂起。'
        : '正常返回');
    rec.assert('「迟到结果到达后被丢弃」端到端可验证（需要服务端把迟到结果正常返回）', !deadlock && cancelMarks.includes('late_cancelled'),
      deadlock
        ? 'BLOCKED：因服务端死锁，迟到结果根本没有返回，无法证明「到达后是否被丢弃」。前端取消后不再播放/渲染这一段已通过（上面几条）。'
        : '埋点 ' + JSON.stringify(cancelMarks));

    // ── 6. stale（被顶替的结果）隔离：长任务在跑时提交新任务 ──
    if (deadlock) {
      rec.assert('stale（被顶替结果）隔离验证', false, 'BLOCKED：取消死锁后 /api/nlp 已不可用（服务端 task_lock 未释放），本段无法执行');
    } else {
      await page.evaluate(CLEAR);
      await page.type('#nlp-input', '帮我采集一次', { pressEnter: true });
      await page.waitFor('document.getElementById("voice-status").innerText.indexOf("执行中") >= 0', { timeoutMs: 10000, label: '长任务执行中' });
      await sleepMs(1000);
      // 2026-12-09 修：原断言在**整段聊天记录**里搜「设备无响应」，会把取消之前就已合法返回的
      // 更早超时消息也算作「旧任务的迟到结果」——这是断言口径错，不是隔离失效。
      // 改为只检查「提交第二个任务之后新增的那几条消息」。
      const chatCountBeforeStale = await page.count('#chat-log .chat-msg');
      await page.type('#nlp-input', '查看最新数据', { pressEnter: true });
      await page.waitFor('(() => { const m = (window.__uiPerf && window.__uiPerf.marks) || []; return m.filter((x) => x.name === "task_complete").length >= 1; })()', { timeoutMs: 20000, intervalMs: 50, label: '第二个任务完成' });
      rec.step('长任务进行中提交第二个任务（查询）', '收到第二个任务的 task_complete 埋点；基线消息数=' + chatCountBeforeStale);
      await sleepMs(12000);
      const stale = await page.evaluate(READ);
      fs.writeFileSync(path.join(rec.outDir, 'stale_chat_state.json'), JSON.stringify(stale, null, 2), 'utf8');
      const staleChatAll = stale.chatText.join('\n');
      const staleChatNew = stale.chatText.slice(chatCountBeforeStale).join('\n');   // 只看第二个任务之后新增的消息
      const staleMarks = stale.marks.map((m) => m.name);
      rec.assert('被后发任务顶替的旧任务返回 stale 并被忽略（埋点 stale_ignored）', staleMarks.includes('stale_ignored'), JSON.stringify(staleMarks));
      rec.assert('旧任务的迟到结果没有出现在聊天区（只看第二个任务之后新增的消息）', !/设备无响应|采集成功/.test(staleChatNew), '新增消息=' + (staleChatNew || '(无)').slice(-300));
      rec.assert('新任务的回复正常渲染', /最新数据/.test(staleChatAll), staleChatAll.slice(-200));
      rec.assert('整个 stale 场景只播放了 1 次 TTS（只播新任务回复）', stale.tts.length === 1,
        'speak 次数=' + stale.tts.length + '（服务端 /api/tts 调用 ' + ((stale.ttsKind && stale.ttsKind.serverTtsCalls) || 0) + ' 次，' +
        '真正播放 ' + ((stale.ttsKind && stale.ttsKind.viaServerTts) || 0) + ' 次，回退 speechSynthesis ' + ((stale.ttsKind && stale.ttsKind.viaSpeechSynthesis) || 0) + ' 次）');
    }

    // ── 6. 语音入口（SpeechRecognition shim）：只代表前端状态机时延 ──
    await page.addInitScript(SR_SHIM);
    await page.goto(server.base + '/');
    await page.waitForSelector('#voice-btn', { timeoutMs: 15000 });
    await page.evaluate(PROBE_INSTALL);
    const shimNote = await page.evaluate('window.__voiceShimNote || null');
    rec.assert('语音路径已注入 SpeechRecognition shim（headless 无麦克风）', !!shimNote, String(shimNote));
    await page.evaluate(CLEAR);
    const box = await page.box('#voice-btn');
    await page.cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: box.x, y: box.y }, page.sessionId);
    await page.cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: box.x, y: box.y, button: 'left', buttons: 1, clickCount: 1 }, page.sessionId);
    await sleepMs(400);
    await page.cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: box.x, y: box.y, button: 'left', buttons: 0, clickCount: 1 }, page.sessionId);
    await page.waitFor(WAIT_DONE, { timeoutMs: 20000, intervalMs: 25, label: '语音路径完成' });
    const vp = await page.evaluate(READ);
    const vSubmit = vp.marks.find((m) => m.name === 'submit');
    const vFr = vp.marks.find((m) => m.name === 'first_response');
    const vTc = vp.marks.find((m) => m.name === 'task_complete');
    const voiceRow = {
      a_firstFeedbackMs: vSubmit && vFr ? Math.round((vFr.t - vSubmit.t) * 10) / 10 : null,
      b_taskCompleteMs: vSubmit && vTc ? Math.round((vTc.t - vSubmit.t) * 10) / 10 : null,
      marks: vp.marks.map((m) => m.name),
      chatText: vp.chatText,
    };
    rec.step('语音入口（shim）', JSON.stringify(voiceRow).slice(0, 400));
    rec.assert('语音入口能走完 识别->提交->完成 状态机', !!(vSubmit && vFr && vTc), JSON.stringify(voiceRow.marks));
    rec.metric('(语音 shim) 提交->首次反馈', voiceRow.a_firstFeedbackMs, 'ms', '识别器为 shim，仅代表前端状态机');
    rec.metric('(语音 shim) 提交->任务完成', voiceRow.b_taskCompleteMs, 'ms', '识别器为 shim，仅代表前端状态机');
    rec.assert('语音识别结果进入聊天区（用户消息）', vp.chatText.some((t) => /查看最新数据/.test(t)), JSON.stringify(vp.chatText).slice(0, 300));
    await page.screenshot(path.join(rec.outDir, '03_voice_path_shim.png'));
    rec.screenshots.push({ file: 'evidence/week06/03_voice_path_shim.png', bytes: fs.statSync(path.join(rec.outDir, '03_voice_path_shim.png')).size, at: new Date().toISOString() });

    // ── 7. 真实 HTTP 往返（独立 Python 客户端，含服务端处理）──
    const py = fs.existsSync(PYTHON) ? PYTHON : 'python';
    let httpRows = [];
    try {
      const r = await execFileAsync(py, [path.join(repoRoot, 'tools', 'ui_evidence', 'http_probe.py'),
        '--url', server.base, '--text', '查看最新数据', '--n', '3'], { cwd: repoRoot, maxBuffer: 4 * 1024 * 1024, env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' } });
      const lines = r.stdout.split('\n').filter((l) => l.trim().startsWith('{')).map((l) => JSON.parse(l));
      httpRows = lines.filter((x) => x.i !== undefined);
      fs.writeFileSync(path.join(rec.outDir, 'http_roundtrip.json'), r.stdout, 'utf8');
    } catch (e) {
      rec.step('http_probe.py 失败', e.message);
    }
    const httpStat = stats(httpRows.map((r) => r.elapsed_ms).filter((v) => typeof v === 'number'));
    rec.metric('真实 HTTP 往返 /api/nlp（Python 客户端，含服务端处理）',
      httpStat.n ? ('n=' + httpStat.n + ' 中位 ' + httpStat.median + ' / 最小 ' + httpStat.min + ' / 最大 ' + httpStat.max) : 'n/a',
      'ms', JSON.stringify(httpRows.map((r) => (r.reply_head || r.error || '').slice(0, 30))));
    rec.assert('真实 HTTP 往返能取到 200 + completed 响应', httpRows.length >= 1 && httpRows.every((r) => r.status === 200), JSON.stringify(httpRows.map((r) => ({ s: r.status, ts: r.task_state, ms: r.elapsed_ms }))));

    // ── 8. 原始样本落盘 ──
    fs.writeFileSync(path.join(rec.outDir, 'latency_samples.json'),
      JSON.stringify({ fast: runsFast, slow: runsSlow, stats: { sA, sB, sC, sD, sHttp, httpStat }, voice: voiceRow, httpRoundTrip: httpRows }, null, 2), 'utf8');

    rec.note('所有时延都用页面内 performance.now() 同一条时间轴计算；t_enter 由 document 捕获阶段 keydown 监听记录，早于页面内联 onkeydown 处理。');
    rec.note('(a) 首次反馈 = /api/nlp 响应到达（等价页面 firstFeedbackTime）；(b) 任务完成 = 回复已 addChatMsg 进聊天区、TTS 已发起（等价页面 taskCompleteTime）。');
    rec.note('语音入口那段用的是注入的 SpeechRecognition shim（headless 无麦克风/无语音识别），所以那两个数字只代表**前端状态机**时延，不是语音识别时延。真实识别时延需人工在带麦克风的 Chrome 里复测（步骤见 tools/ui_evidence/README.md）。');
    rec.note('TTS 同样用 shim 记录（headless 无音频输出），只影响「正在播报」字样，不影响测点。');
    rec.note('聊天区里的数据（AX/AY/AZ、设备时间）来自库内 2026-09-30 的历史批次，不是本次实测。');
    rec.note('页面埋点仅为 15 行 uiPerfMark，diff 见 evidence/week06/page_instrumentation.diff。');
  },
};