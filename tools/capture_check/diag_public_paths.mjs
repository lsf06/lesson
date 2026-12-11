/**
 * diag_public_paths.mjs -- 公网页到底能不能调通接口？根路径 vs 相对路径实测。
 *
 * 【重要：不要再用 URL 里嵌凭据的方式测】
 *   把 user:pass 写进 URL 会让 document.baseURI 带凭据，
 *   而浏览器禁止用带凭据的 URL 构造 Request —— 页面里每个 fetch 都会抛
 *     TypeError: Request cannot be constructed from a URL that includes credentials
 *   结果就是"接口全挂"，但这是**测试方法**造出来的假象，不是应用的问题。
 *   正确做法：用 CDP Network.setExtraHTTPHeaders 注入 Authorization 头，
 *   页面本身访问不带凭据的干净 URL —— 这也更贴近真实用户（浏览器登录后复用凭据）。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const BASE = 'http://123.58.43.162/groups/linsufan';

const b = await launchChrome({ basePort: 9398, width: 1440, height: 1000 });

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', {
        expression, returnByValue: true, awaitPromise: true,
    }, sid);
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

const res = await ev(sessionId, `(async () => {
    async function probe(p){
        try{
            const r = await fetch(p);
            const t = await r.text();
            return { path: p, status: r.status, ok: r.ok, len: t.length, head: t.slice(0, 70) };
        }catch(e){ return { path: p, error: String(e) }; }
    }
    return {
        location: location.href,
        baseURI: document.baseURI,
        provesCredentials: document.baseURI.indexOf('@') >= 0,
        probes: [
            await probe('/api/asr_status'),
            await probe('api/asr_status'),
            await probe('/api/latest'),
            await probe('api/latest'),
            await probe('api/count'),
        ],
    };
})()`);
console.log(JSON.stringify(res, null, 2));

const ui = await ev(sessionId, `(() => ({
    total: (document.getElementById('total-records')||{}).textContent,
    connState: (document.getElementById('connection-state')||{}).textContent,
    asrAvailable: (typeof ASR !== 'undefined') ? ASR.available : 'no-obj',
    asrReason: (typeof ASR !== 'undefined' && ASR.detail) ? ASR.detail.reason : null,
    voiceText: (document.getElementById('voice-status')||{}).textContent,
}))()`);
console.log('页面显示: ' + JSON.stringify(ui));
process.exit(0);
