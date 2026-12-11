/**
 * verify_public_mic_click.mjs -- 在真实公网页上按一次麦克风，看它到底做了什么。
 *
 * 这是回应用户质问的关键一测。
 * 用户说「以前插有线耳机可以识别」——那条路是浏览器 SpeechRecognition。
 * 上一版我在公网页上把它堵死了（按钮禁用 + 直接 return）。
 * 这一版恢复了回落，所以要证明：公网页按下去，真的会去起浏览器识别，
 * 而不是弹一句「本页不支持」。
 *
 * 认证用 CDP 注入请求头，**绝不把账号密码写进 URL**（那会让 baseURI 带凭据，
 * 页面所有 fetch 直接抛错，测出来的结论是假的）。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';
import { writeFileSync } from 'node:fs';

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const BASE = 'http://123.58.43.162/groups/linsufan';

const b = await launchChrome({
    basePort: 9404, width: 1440, height: 1000,
    extraArgs: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'],
});

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true, userGesture: true }, sid);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.text + ' :: ' + (r.exceptionDetails.exception?.description || '') };
    return r.result?.value;
}
let fails = 0;
function ok(cond, msg, detail = '') {
    console.log((cond ? '  PASS  ' : '  FAIL  ') + msg + (cond || !detail ? '' : '  <- ' + detail));
    if (!cond) fails++;
}

const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Network.enable', {}, sessionId);
await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);

await b.browser.send('Page.addScriptToEvaluateOnNewDocument', {
    source: `(() => {
        window.__srStarted = 0;
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        if(SR){
            const orig = SR.prototype.start;
            SR.prototype.start = function(){ window.__srStarted++; return orig.apply(this, arguments); };
        }
    })();`,
}, sessionId);

await b.browser.send('Page.navigate', { url: BASE + '/' }, sessionId);
await sleep(7000);

const pre = await ev(sessionId, `(() => ({
    isSecureContext: window.isSecureContext,
    hasMediaDevices: !!navigator.mediaDevices,
    available: (typeof ASR !== 'undefined') ? ASR.available : 'no-obj',
    reason: (typeof ASR !== 'undefined' && ASR.detail) ? ASR.detail.reason : null,
    btnDisabled: document.getElementById('voice-btn').disabled,
    hint: document.getElementById('voice-status').textContent.replace(/\\s+/g,' ').trim().slice(0,140),
}))()`);
console.log('=== 1. 公网页打开时的状态 ===');
console.log('   ' + JSON.stringify(pre));
ok(pre.isSecureContext === false, '公网页确实是**非安全上下文**（明文 http）', String(pre.isSecureContext));
ok(pre.hasMediaDevices === false, '因此 navigator.mediaDevices 不存在（浏览器收走了麦克风 API）');
ok(pre.btnDisabled === false, '麦克风按钮**没有被禁用**（上一版在这里堵死）', 'disabled=' + pre.btnDisabled);
ok(pre.hint.indexOf('浏览器语音识别') >= 0, '提示说明会改用浏览器识别', pre.hint.slice(0, 60));

console.log('=== 2. 真的按一下麦克风 ===');
await ev(sessionId, `(() => { try{ switchTab('nlp'); }catch(e){} return true; })()`);
await sleep(600);
await ev(sessionId, `(() => {
    const vb = document.getElementById('voice-btn');
    vb.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, cancelable:true}));
    return true;
})()`);
await sleep(2500);

const mid = await ev(sessionId, `(() => ({
    engine: window.__voiceEngine || null,
    srStarted: window.__srStarted || 0,
    status: document.getElementById('voice-status').textContent.replace(/\\s+/g,' ').trim().slice(0,150),
    isRecording: (typeof isRecording !== 'undefined') ? isRecording : 'n/a',
}))()`);
console.log('   按下后: ' + JSON.stringify(mid));
ok(mid.srStarted >= 1, '浏览器 SpeechRecognition 真的被启动了（这条路是通的）', 'srStarted=' + mid.srStarted);
ok(mid.engine === 'browser', 'engine 标记为 browser', String(mid.engine));

await ev(sessionId, `(() => { const vb=document.getElementById('voice-btn'); vb.dispatchEvent(new MouseEvent('mouseup',{bubbles:true})); return true; })()`);
await sleep(6000);

const fin = await ev(sessionId, `(() => ({
    status: document.getElementById('voice-status').textContent.replace(/\\s+/g,' ').trim().slice(0,160),
    cls: document.getElementById('voice-status').className,
}))()`);
console.log('   结束后: ' + JSON.stringify(fin));
ok(fin.cls.indexOf('idle') >= 0 || fin.cls.indexOf('error') >= 0, '状态机已收尾（没有卡在"录音中"）', fin.cls);

const shot = await b.browser.send('Page.captureScreenshot', { format: 'png' }, sessionId);
writeFileSync('evidence/week13/03_public_mic_click.png', Buffer.from(shot.data, 'base64'));

console.log(`\n==== 汇总: ${fails === 0 ? '全部通过' : fails + ' 项失败'} ====`);
process.exit(fails === 0 ? 0 : 1);
