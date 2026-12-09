/**
 * page.mjs - 面向「证据采集」的页面封装
 * navigate / waitFor / click / type / 读 DOM / 截图 / 控制台错误收集 / 网络耗时
 */
import fs from 'node:fs';
import path from 'node:path';
import { sleep } from './cdp.mjs';

export class Page {
  constructor(cdp, sessionId, targetId) {
    this.cdp = cdp;
    this.sessionId = sessionId;
    this.targetId = targetId;
    this.consoleErrors = [];   // JS 层错误：console.error / 未捕获异常
    this.networkErrors = [];   // 资源加载失败 / Log 域 error
    this.requests = [];        // 网络请求时间线（含耗时）
    this.consoleAll = [];
    this._reqByTs = new Map();
    // 2026-12-09 新增：原生对话框自动应答。
    // 背景：第9周 openCorrection() 里用了原生 prompt()，CDP 默认不处理
    // Page.javascriptDialogOpening，页面线程被对话框阻塞，后续 evaluate 全部挂死
    // （实测表现为用例截图停在 02、进程被 kill，看不出任何报错）。
    // 这里统一记录 + 自动应答，避免用例静默卡死；promptText 决定 prompt 的返回值。
    this.dialogs = [];
    this.dialogPolicy = { accept: true, promptText: '' };
  }

  static async create(browser, { width = 1440, height = 1000 } = {}) {
    const { targetId } = await browser.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await browser.send('Target.attachToTarget', { targetId, flatten: true });
    const page = new Page(browser, sessionId, targetId);
    await page.init({ width, height });
    return page;
  }

  async init({ width, height }) {
    const ses = this.sessionId;
    await this.cdp.send('Page.enable', {}, ses);
    await this.cdp.send('Runtime.enable', {}, ses);
    await this.cdp.send('Log.enable', {}, ses);
    await this.cdp.send('Network.enable', {}, ses);
    await this.cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false }, ses);

    this.cdp.on('Runtime.consoleAPICalled', (p) => {
      const rec = {
        type: p.type,
        text: (p.args || []).map((a) => (a.value !== undefined ? String(a.value) : (a.description || a.type))).join(' '),
        t: Date.now(),
      };
      this.consoleAll.push(rec);
      if (p.type === 'error') this.consoleErrors.push({ kind: 'console.error', text: rec.text, t: rec.t });
    }, ses);

    this.cdp.on('Runtime.exceptionThrown', (p) => {
      const d = p.exceptionDetails || {};
      const text = (d.exception && (d.exception.description || d.exception.value)) || d.text || 'unknown exception';
      this.consoleErrors.push({ kind: 'uncaught', text: String(text).split('\n')[0], t: Date.now() });
    }, ses);

    this.cdp.on('Log.entryAdded', (p) => {
      const e = p.entry || {};
      if (e.level !== 'error') return;
      this.networkErrors.push({ source: e.source, text: e.text, url: e.url || '', t: Date.now() });
    }, ses);

    this.cdp.on('Network.requestWillBeSent', (p) => {
      this._reqByTs.set(p.requestId, {
        url: p.request.url, method: p.request.method, startTs: p.timestamp,
        wall: Date.now(), startWall: p.wallTime ? p.wallTime * 1000 : null,
      });
    }, ses);

    this.cdp.on('Network.responseReceived', (p) => {
      const r = this._reqByTs.get(p.requestId);
      if (r) { r.status = p.response.status; r.mime = p.response.mimeType; }
    }, ses);

    this.cdp.on('Network.loadingFinished', (p) => {
      const r = this._reqByTs.get(p.requestId);
      if (!r) return;
      r.endTs = p.timestamp;
      r.durationMs = Math.round((p.timestamp - r.startTs) * 1000 * 10) / 10;
      this.requests.push(r);
    }, ses);

    this.cdp.on('Network.loadingFailed', (p) => {
      const r = this._reqByTs.get(p.requestId);
      if (r) { r.failed = p.errorText; r.durationMs = Math.round((p.timestamp - r.startTs) * 1000 * 10) / 10; this.requests.push(r); }
    }, ses);

    // 2026-12-09 新增：原生 alert/confirm/prompt 一律自动应答，否则页面线程被阻塞
    this.cdp.on('Page.javascriptDialogOpening', async (p) => {
      const rec = { type: p.type, message: p.message || '', defaultPrompt: p.defaultPrompt || '', t: Date.now() };
      this.dialogs.push(rec);
      const accept = this.dialogPolicy.accept;
      const promptText = this.dialogPolicy.promptText || '';
      rec.accepted = accept;
      rec.promptText = p.type === 'prompt' ? promptText : '';
      try {
        await this.cdp.send('Page.handleJavaScriptDialog', {
          accept,
          ...(p.type === 'prompt' && accept ? { promptText } : {}),
        }, this.sessionId);
      } catch (e) { /* 对话框可能已被页面自己关掉 */ }
    }, ses);
  }

  resetDiagnostics() {
    this.consoleErrors = [];
    this.networkErrors = [];
    this.requests = [];
    this.consoleAll = [];
    this._reqByTs.clear();
  }

  async evaluate(expression, { awaitPromise = true, timeoutMs = 60000 } = {}) {
    const res = await this.cdp.send('Runtime.evaluate', {
      expression, awaitPromise, returnByValue: true, userGesture: true,
    }, this.sessionId, { timeoutMs });
    if (res.exceptionDetails) {
      const d = res.exceptionDetails;
      const msg = (d.exception && (d.exception.description || d.exception.value)) || d.text || 'evaluate failed';
      throw new Error('页面内执行失败: ' + String(msg).split('\n')[0] + ' | expr: ' + expression.slice(0, 200));
    }
    return res.result ? res.result.value : undefined;
  }

  async goto(url, { timeoutMs = 30000 } = {}) {
    const t = Date.now();
    const loaded = new Promise((resolve) => {
      const off = this.cdp.on('Page.loadEventFired', () => { off(); resolve(true); }, this.sessionId);
      setTimeout(() => { off(); resolve(false); }, timeoutMs);
    });
    await this.cdp.send('Page.navigate', { url }, this.sessionId, { timeoutMs });
    await loaded;
    return { url, ms: Date.now() - t };
  }

  async waitFor(expr, { timeoutMs = 10000, intervalMs = 100, label = '' } = {}) {
    const deadline = Date.now() + timeoutMs;
    let lastErr = null;
    while (Date.now() < deadline) {
      try { const v = await this.evaluate('!!(' + expr + ')'); if (v) return Date.now(); }
      catch (e) { lastErr = e; }
      await sleep(intervalMs);
    }
    throw new Error('waitFor 超时 ' + timeoutMs + 'ms' + (label ? ' [' + label + ']' : '') + ' :: ' + expr.slice(0, 200) +
      (lastErr ? ' (' + lastErr.message + ')' : ''));
  }

  async waitForSelector(sel, opts = {}) { return this.waitFor('document.querySelector(' + JSON.stringify(sel) + ')', { label: 'selector ' + sel, ...opts }); }
  async waitForText(text, opts = {}) { return this.waitFor('document.body && document.body.innerText.indexOf(' + JSON.stringify(text) + ') >= 0', { label: 'text ' + text, ...opts }); }

  async box(sel, index = 0) {
    const expr = '(() => {' +
      'const els = document.querySelectorAll(' + JSON.stringify(sel) + ');' +
      'const el = els[' + index + '];' +
      'if (!el) return null;' +
      'el.scrollIntoView({block:"center", inline:"center"});' +
      'const r = el.getBoundingClientRect();' +
      'return { x: r.x + r.width/2, y: r.y + r.height/2, w: r.width, h: r.height, visible: r.width > 0 && r.height > 0, disabled: !!el.disabled };' +
      '})()';
    return this.evaluate(expr);
  }

  /** 真实鼠标点击（Input.dispatchMouseEvent，而不是 element.click()） */
  async click(sel, { index = 0, timeoutMs = 10000 } = {}) {
    const deadline = Date.now() + timeoutMs;
    let b = null;
    while (Date.now() < deadline) {
      b = await this.box(sel, index);
      if (b && b.visible && !b.disabled) break;
      await sleep(100);
    }
    if (!b) throw new Error('click: 找不到元素 ' + sel + '[' + index + ']');
    if (!b.visible) throw new Error('click: 元素不可见 ' + sel);
    if (b.disabled) throw new Error('click: 元素被禁用 ' + sel);
    await this.cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: b.x, y: b.y }, this.sessionId);
    await this.cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: b.x, y: b.y, button: 'left', buttons: 1, clickCount: 1 }, this.sessionId);
    await sleep(20);
    await this.cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: b.x, y: b.y, button: 'left', buttons: 0, clickCount: 1 }, this.sessionId);
    return b;
  }

  /** 真实键盘输入：先点焦点，再 Input.insertText，可再回车 */
  async type(sel, text, { pressEnter = false } = {}) {
    await this.click(sel);
    await this.evaluate('(() => { const el = document.querySelector(' + JSON.stringify(sel) + '); if (el) { el.focus(); el.value = ""; } })()');
    await this.cdp.send('Input.insertText', { text }, this.sessionId);
    const actual = await this.value(sel);
    if (actual !== text) throw new Error('type: 输入未生效，期望 "' + text + '" 实际 "' + actual + '"');
    if (pressEnter) await this.pressEnter();
    return actual;
  }

  async pressEnter() {
    const key = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 };
    await this.cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', text: '\r', unmodifiedText: '\r', ...key }, this.sessionId);
    await sleep(15);
    await this.cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key }, this.sessionId);
  }

  async text(sel) {
    return this.evaluate('(() => { const el = document.querySelector(' + JSON.stringify(sel) + '); return el ? el.innerText : null; })()');
  }
  async value(sel) {
    return this.evaluate('(() => { const el = document.querySelector(' + JSON.stringify(sel) + '); return el ? el.value : null; })()');
  }
  async attr(sel, name) {
    return this.evaluate('(() => { const el = document.querySelector(' + JSON.stringify(sel) + '); return el ? el.getAttribute(' + JSON.stringify(name) + ') : null; })()');
  }
  async count(sel) { return this.evaluate('document.querySelectorAll(' + JSON.stringify(sel) + ').length'); }
  async exists(sel) { return this.evaluate('!!document.querySelector(' + JSON.stringify(sel) + ')'); }
  async className(sel) {
    return this.evaluate('(() => { const el = document.querySelector(' + JSON.stringify(sel) + '); return el ? el.className : null; })()');
  }
  async innerHTML(sel) {
    return this.evaluate('(() => { const el = document.querySelector(' + JSON.stringify(sel) + '); return el ? el.innerHTML : null; })()');
  }

  async screenshot(file, { fullPage = false } = {}) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const { data } = await this.cdp.send('Page.captureScreenshot',
      { format: 'png', captureBeyondViewport: fullPage }, this.sessionId, { timeoutMs: 30000 });
    const buf = Buffer.from(data, 'base64');
    fs.writeFileSync(file, buf);
    return { file, bytes: buf.length };
  }

  /** 在 document 开始执行前注入脚本（shim / 探针） */
  async addInitScript(source) {
    const { identifier } = await this.cdp.send('Page.addScriptToEvaluateOnNewDocument', { source }, this.sessionId);
    return identifier;
  }
  async removeInitScript(identifier) {
    await this.cdp.send('Page.removeScriptToEvaluateOnNewDocument', { identifier }, this.sessionId);
  }

  /** 用 Fetch 域拦截指定 URL，handler 返回 {code, json} 表示伪造响应；返回 null 表示放行 */
  async enableInterception(patterns, handler) {
    const off = this.cdp.on('Fetch.requestPaused', async (p) => {
      try {
        const out = await handler(p);
        if (!out) { await this.cdp.send('Fetch.continueRequest', { requestId: p.requestId }, this.sessionId); return; }
        await this.cdp.send('Fetch.fulfillRequest', {
          requestId: p.requestId,
          responseCode: out.code || 200,
          responseHeaders: [{ name: 'Content-Type', value: 'application/json; charset=utf-8' }],
          body: Buffer.from(JSON.stringify(out.json), 'utf8').toString('base64'),
        }, this.sessionId);
      } catch (e) {
        this.networkErrors.push({ source: 'interception', text: 'intercept error: ' + e.message, t: Date.now() });
        try { await this.cdp.send('Fetch.continueRequest', { requestId: p.requestId }, this.sessionId); } catch { /* ignore */ }
      }
    }, this.sessionId);
    await this.cdp.send('Fetch.enable', {
      patterns: patterns.map((pt) => ({ urlPattern: pt, requestStage: 'Request' })),
    }, this.sessionId);
    return async () => {
      try { await this.cdp.send('Fetch.disable', {}, this.sessionId); } catch { /* ignore */ }
      off();
    };
  }

  reqsMatching(re) { return this.requests.filter((r) => re.test(r.url)); }

  async close() {
    try { await this.cdp.send('Target.closeTarget', { targetId: this.targetId }); } catch { /* ignore */ }
  }
}
