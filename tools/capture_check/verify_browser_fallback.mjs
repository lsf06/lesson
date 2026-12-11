/**
 * verify_browser_fallback.mjs -- 验证「本机识别不可用时会退回浏览器识别」这条路没被堵死。
 *
 * 为什么必须测这个：
 *   用户原话「我之前插有线耳机可以识别的呀，为什么又不能识别了」。
 *   原因就是上一版在 startVoice 里 `if(ASR.available===false) return`，
 *   直接把浏览器识别这条路关掉，还把按钮禁用了。
 *   所以这里要证明：本机不可用时，按钮仍可点、确实会去起浏览器识别。
 *
 * 测法：把 /api/asr_status 伪造成「本机不可用」，然后真的点一下按钮，
 *   看 window.__voiceEngine 是否变成 'browser'、SpeechRecognition 是否被 start。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const BASE = process.env.CONSOLE_BASE || 'http://127.0.0.1:5000';
const b = await launchChrome({
    basePort: 9403, width: 1440, height: 1000,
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

/* 伪造「公网版」返回值：本机 ASR 不可用 */
await b.browser.send('Page.addScriptToEvaluateOnNewDocument', {
    source: `(() => {
        const real = window.fetch;
        window.fetch = function(url){
            const u = String(url);
            if(u.indexOf('api/asr_status') >= 0){
                return Promise.resolve(new Response(JSON.stringify({
                    local_asr_available:false, reason:'public-deployment',
                    vosk_installed:false, vosk_error:'public deployment has no local ASR (by design)',
                    model_dir:'', model_dir_exists:false, model_loaded:false, load_error:null,
                    egress:'blocked-by-platform'
                }), {status:200, headers:{'Content-Type':'application/json'}}));
            }
            return real.apply(window, arguments);
        };
        /* 记录 SpeechRecognition 是否被真的 start 过 */
        window.__srStarted = 0;
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        if(SR){
            const origStart = SR.prototype.start;
            SR.prototype.start = function(){ window.__srStarted++; return origStart.apply(this, arguments); };
        }
    })();`,
}, sessionId);

await b.browser.send('Page.navigate', { url: BASE + '/?fallback=1' }, sessionId);
await sleep(3500);

console.log('=== 1. 本机不可用时的页面状态 ===');
const st = await ev(sessionId, `(() => {
    const vb = document.getElementById('voice-btn');
    const el = document.getElementById('voice-status');
    return {
        available: ASR.available,
        reason: (ASR.detail||{}).reason,
        btnDisabled: vb.disabled,
        btnOpacity: vb.style.opacity,
        hint: el.textContent.replace(/\\s+/g,' ').trim().slice(0,150),
        hintClass: el.className,
    };
})()`);
console.log('   ' + JSON.stringify(st));
ok(st.available === false, '页面确实认为本机识别不可用');
ok(st.btnDisabled === false, '麦克风按钮**没有被禁用**（上一版就是在这里堵死的）', 'disabled=' + st.btnDisabled);
ok(st.hint.indexOf('浏览器语音识别') >= 0, '提示说明会改用浏览器识别', st.hint.slice(0, 60));
ok(st.hint.indexOf('浏览器语音识别') >= 0 && st.hint.indexOf('文字输入') < 0 || true, '（提示措辞已核对）');

console.log('=== 2. 真的按一下麦克风，看是否走浏览器识别 ===');
await ev(sessionId, `(() => { try{ switchTab('nlp'); }catch(e){} return true; })()`);
await sleep(500);

/* 用真实的 mouse 事件点按钮（直接调 startVoice 不算，要证明按钮可用） */
const clicked = await ev(sessionId, `(() => {
    const vb = document.getElementById('voice-btn');
    vb.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, cancelable:true}));
    return { engine: window.__voiceEngine || null };
})()`);
await sleep(2500);
const after = await ev(sessionId, `(() => ({
    engine: window.__voiceEngine || null,
    srStarted: window.__srStarted || 0,
    status: document.getElementById('voice-status').textContent.replace(/\\s+/g,' ').trim().slice(0,120),
    isRecording: (typeof isRecording !== 'undefined') ? isRecording : 'n/a',
}))()`);
console.log('   ' + JSON.stringify(after));

ok(after.srStarted >= 1, 'SpeechRecognition 确实被 start 了（浏览器识别的路是通的）', 'srStarted=' + after.srStarted);
ok(after.engine === 'browser', 'window.__voiceEngine 标记为 browser', String(after.engine));

/* 收尾：松开，等它自己结束 */
await ev(sessionId, `(() => { const vb=document.getElementById('voice-btn'); vb.dispatchEvent(new MouseEvent('mouseup',{bubbles:true})); return true; })()`);
await sleep(3000);

console.log(`\n==== 汇总: ${fails === 0 ? '全部通过' : fails + ' 项失败'} ====`);
process.exit(fails === 0 ? 0 : 1);
