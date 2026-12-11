/**
 * diag_asr_detail.mjs -- 查清公网页 ASR.detail 到底是哪份返回。
 *   detail 里有 egress 字段 => 拿到的是应用真返回（相对路径）
 *   detail 里有 error 字段 => 拿到的是网关 401
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const BASE = 'http://123.58.43.162/groups/linsufan';

const b = await launchChrome({ basePort: 9399, width: 1440, height: 1000 });
async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, sid);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.text };
    return r.result?.value;
}
const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Network.enable', {}, sessionId);
await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);
await b.browser.send('Page.navigate', { url: BASE + '/' }, sessionId);
await sleep(7000);

const out = await ev(sessionId, `(async () => {
    const detail = (typeof ASR !== 'undefined') ? ASR.detail : null;
    // 再手动打一次，看它落在哪个路径上
    const a = await fetch('/api/asr_status').then(r => ({ status: r.status, text: r.text() })).catch(e => ({ err: String(e) }));
    const b2 = await fetch('api/asr_status').then(r => ({ status: r.status, text: r.text() })).catch(e => ({ err: String(e) }));
    return {
        detailKeys: detail ? Object.keys(detail) : null,
        detail: detail,
        slashAbs: { status: a.status, text: a.text ? (await a.text).slice(0,120) : a.err },
        slashRel: { status: b2.status, text: b2.text ? (await b2.text).slice(0,120) : b2.err },
        serviceWorker: !!navigator.serviceWorker,
    };
})()`);
console.log(JSON.stringify(out, null, 2));

/* 把页面里 probe 的实际请求 URL 抓出来：包一层 fetch 再手动调 probe */
const traced = await ev(sessionId, `(async () => {
    const seen = [];
    const real = window.fetch;
    window.fetch = function(u, o){ seen.push(String(u)); return real.apply(window, arguments); };
    await ASR.probe();
    window.fetch = real;
    return { seen, available: ASR.available, reason: (ASR.detail||{}).reason };
})()`);
console.log('probe 实际请求: ' + JSON.stringify(traced));
process.exit(0);
