/**
 * diag_sr_roundtrip.mjs -- 关键验证：浏览器 SpeechRecognition 到底能不能用。
 *
 * 之前（v2.0.6）我断定「即使在 127.0.0.1 安全上下文下也必然 not-allowed，
 * 因为要连 Google」。这个结论决定了我把主控制台改成「本机 Vosk 优先、
 * 公网直接禁用语音按钮」——如果结论是错的，那用户说的
 * 「以前插有线耳机能识别」就是真的，而我把他能用的路给堵死了。
 *
 * 这里分两件事测，不能混：
 *   ① SR 只是「能 start」 → 不代表能识别
 *   ② 真的等一次结果/错误     → 才能判断是不是网络问题（error=network）
 *
 * 另外单独量公网页的安全上下文（明文 http + 非 localhost）。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const PUB = 'http://123.58.43.162/groups/linsufan';
const LOC = 'http://127.0.0.1:5000';

const b = await launchChrome({
    basePort: 9402, width: 1280, height: 900,
    extraArgs: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'],
});

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true, userGesture: true }, sid);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.text + ' :: ' + (r.exceptionDetails.exception?.description || '') };
    return r.result?.value;
}

async function probe(url, label, auth) {
    const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
    await b.browser.send('Page.enable', {}, sessionId);
    await b.browser.send('Runtime.enable', {}, sessionId);
    await b.browser.send('Network.enable', {}, sessionId);
    if (auth) await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);

    console.log('\n--- ' + label + ' ---');
    await b.browser.send('Page.navigate', { url }, sessionId);
    await sleep(5000);

    const basic = await ev(sessionId, `(() => ({
        location: location.href,
        isSecureContext: window.isSecureContext,
        hasMediaDevices: !!navigator.mediaDevices,
        hasGetUserMedia: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
        hasSR: !!(window.SpeechRecognition || window.webkitSpeechRecognition),
        hasAudioContext: !!(window.AudioContext || window.webkitAudioContext),
    }))()`);
    console.log('基础能力: ' + JSON.stringify(basic));

    /* 真的走一次识别，等最终结果或错误（最多 12s） */
    const rt = await ev(sessionId, `(async () => {
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        if(!SR) return { stage: 'no-constructor' };
        const events = [];
        return await new Promise((resolve) => {
            let done = false;
            const fin = (v) => { if(!done){ done = true; resolve(v); } };
            let rec;
            try { rec = new SR(); } catch(e){ return fin({ stage: 'ctor-threw', error: String(e) }); }
            rec.lang = 'zh-CN'; rec.interimResults = false; rec.continuous = false;
            rec.onstart   = () => events.push('start');
            rec.onaudiostart = () => events.push('audiostart');
            rec.onspeechstart = () => events.push('speechstart');
            rec.onresult  = (e) => { events.push('result'); fin({ stage: 'result', text: [...e.results].map(r=>r[0].transcript).join(''), events }); };
            rec.onerror   = (e) => { events.push('error:'+e.error); fin({ stage: 'error', error: e.error, message: e.message, events }); };
            rec.onend     = () => { events.push('end'); fin({ stage: 'end-no-result', events }); };
            try { rec.start(); } catch(e){ return fin({ stage: 'start-threw', error: String(e) }); }
            setTimeout(() => { try{ rec.abort(); }catch(e){} fin({ stage: 'timeout-12s', events }); }, 12000);
        });
    })()`);
    console.log('识别往返: ' + JSON.stringify(rt));

    await b.browser.send('Target.closeTarget', { targetId });
    return { basic, rt };
}

const loc = await probe(LOC + '/', '本机页 127.0.0.1（安全上下文）', false);
const pub = await probe(PUB + '/', '公网页 123.58.43.162（明文 http）', true);

console.log('\n==== 汇总 ====');
console.log('本机: isSecureContext=%s | SR往返=%s', loc.basic.isSecureContext, JSON.stringify(loc.rt));
console.log('公网: isSecureContext=%s | hasMediaDevices=%s | SR往返=%s', pub.basic.isSecureContext, pub.basic.hasMediaDevices, JSON.stringify(pub.rt));
process.exit(0);
