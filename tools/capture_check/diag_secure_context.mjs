/**
 * diag_secure_context.mjs -- 区分「公网明文 HTTP」和「本机 127.0.0.1」的语音权限。
 *
 * 要回答的问题（用户质问："我之前插有线耳机可以识别的呀，为什么又不能识别了"）：
 *   · 公网 http://123.58.43.162 是不是安全上下文？
 *   · 本机 http://127.0.0.1:5000 是不是安全上下文？
 *   · 两者的 SpeechRecognition 分别报什么错？
 *
 * 注意：headless Chrome 对 Web Speech API 的支持可能和真实浏览器不同，
 * 所以这里同时记录 headless 标记，结论要分开看，不能一概而论。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const PUB = 'http://123.58.43.162/groups/linsufan';
const LOC = 'http://127.0.0.1:5000';

const b = await launchChrome({
    basePort: 9401, width: 1280, height: 900,
    extraArgs: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'],
});

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true, userGesture: true }, sid);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.text + ' :: ' + (r.exceptionDetails.exception?.description || '') };
    return r.result?.value;
}

async function inspect(url, label, auth) {
    const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
    await b.browser.send('Page.enable', {}, sessionId);
    await b.browser.send('Runtime.enable', {}, sessionId);
    await b.browser.send('Network.enable', {}, sessionId);
    if (auth) await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);

    await b.browser.send('Page.navigate', { url }, sessionId);
    await sleep(4000);

    const out = await ev(sessionId, `(async () => {
        const R = {
            location: location.href,
            protocol: location.protocol,
            isSecureContext: window.isSecureContext,
            isLocalhost: ['127.0.0.1','localhost','[::1]'].indexOf(location.hostname) >= 0,
            hasSpeechRecognition: !!(window.SpeechRecognition || window.webkitSpeechRecognition),
            hasGetUserMedia: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
            hasMediaDevices: !!navigator.mediaDevices,
            hasAudioContext: !!(window.AudioContext || window.webkitAudioContext),
        };
        // 试 getUserMedia：这是录音的第一步
        try{
            const st = await navigator.mediaDevices.getUserMedia({audio:true});
            R.gum = { ok: true, tracks: st.getAudioTracks().length };
            st.getTracks().forEach(t => t.stop());
        }catch(e){ R.gum = { ok: false, name: e.name, message: e.message }; }

        // 试 SpeechRecognition.start()：浏览器识别能不能起
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        if(!SR){ R.sr = { ok: false, reason: 'no constructor' }; }
        else{
            R.sr = await new Promise((resolve) => {
                let done = false;
                const rec = new SR();
                rec.lang = 'zh-CN';
                rec.interimResults = false;
                rec.continuous = false;
                rec.onstart = () => { if(!done){ done = true; resolve({ ok: true, event: 'onstart' }); try{rec.stop();}catch(e){} } };
                rec.onerror = (ev) => { if(!done){ done = true; resolve({ ok: false, error: ev.error, message: ev.message }); } };
                rec.onend   = () => { if(!done){ done = true; resolve({ ok: false, error: 'ended-without-start' }); } };
                try{ rec.start(); }catch(e){ if(!done){ done = true; resolve({ ok: false, thrown: String(e) }); } }
                setTimeout(() => { if(!done){ done = true; resolve({ ok: false, error: 'timeout-4s' }); } }, 4000);
            });
        }
        return R;
    })()`);
    console.log('--- ' + label + ' ---');
    console.log(JSON.stringify(out, null, 2));
    await b.browser.send('Target.closeTarget', { targetId });
    return out;
}

const pub = await inspect(PUB + '/', '公网页 (newgong wang)');
const loc = await inspect(LOC + '/', '本机页');

console.log('\n==== 结论对比 ====');
console.log('公网 isSecureContext =', pub.isSecureContext, '| getUserMedia =', JSON.stringify(pub.gum), '| SpeechRecognition =', JSON.stringify(pub.sr));
console.log('本机 isSecureContext =', loc.isSecureContext, '| getUserMedia =', JSON.stringify(loc.gum), '| SpeechRecognition =', JSON.stringify(loc.sr));
process.exit(0);
