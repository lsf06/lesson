/**
 * verify_tts_fallback.mjs -- 验证播报兜底链路。
 *
 * 要证明两件事：
 *   ① 服务器本机 SAPI 合成的 wav 能真的被 <audio> 加载并解码
 *      （不能只看 /api/tts 返回 200 就算完 —— 上一轮的错就是"接口绿了但用户没声音"）
 *   ② 浏览器 speechSynthesis 失败时，speakText 会自己落到服务器合成
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const BASE = process.env.CONSOLE_BASE || 'http://127.0.0.1:5000';
const b = await launchChrome({ basePort: 9394 });

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', {
        expression, returnByValue: true, awaitPromise: true, userGesture: true,
    }, sid);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.text + ' :: ' + (r.exceptionDetails.exception?.description || '') };
    return r.result?.value;
}

let fails = 0;
const ok = (c, m, d = '') => {
    console.log((c ? '  PASS  ' : '  FAIL  ') + m + (c || !d ? '' : '  <- ' + d));
    if (!c) fails++;
};

const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Page.navigate', { url: BASE + '/' }, sessionId);
await sleep(2500);

console.log('=== 1. 服务器合成的 wav 能否被浏览器真正解码 ===');
const dec = await ev(sessionId, `(async () => {
    const r = await fetch('/api/tts', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({text:'播报链路测试'})});
    const j = await r.json();
    if (!j.ok) return {stage:'tts', status:r.status, j};
    const resp = await fetch(j.url);
    const ab = await resp.arrayBuffer();
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ctx = new Ctx();
    let decoded = null, err = null;
    try { decoded = await ctx.decodeAudioData(ab.slice(0)); } catch (e) { err = String(e); }
    const out = {
        stage:'ok', bytes: ab.byteLength, url: j.url,
        decoded: !!decoded,
        duration: decoded ? +decoded.duration.toFixed(2) : null,
        channels: decoded ? decoded.numberOfChannels : null,
        sampleRate: decoded ? decoded.sampleRate : null,
        decodeError: err,
    };
    try { ctx.close(); } catch(e){}
    return out;
})()`);
console.log('  ' + JSON.stringify(dec));
ok(dec?.stage === 'ok', '/api/tts 返回可用音频', JSON.stringify(dec));
ok(dec?.decoded === true, '浏览器能解码该 wav（不是坏文件）', String(dec?.decodeError));
ok((dec?.duration || 0) > 0.3, '解码后有实际时长 ' + dec?.duration + 's');

console.log('\n=== 2. 浏览器 TTS 失败时会自动落到服务器合成 ===');
/* 把 speechSynthesis 打哑，模拟"没有中文语音包"的真实情况，
 * 然后确认 speakText 不会静默失败，而是产生一个正在播放的 <audio>。 */
const fb = await ev(sessionId, `(async () => {
    // 打哑浏览器 TTS：speak 不触发任何回调（最恶劣的情况）
    const orig = window.speechSynthesis;
    try {
        Object.defineProperty(window, 'speechSynthesis', {
            configurable: true,
            value: {
                cancel(){}, 
                speak(){ /* 什么都不做，也不回调 */ },
                getVoices(){ return []; },
            },
        });
    } catch(e) { return {stage:'patch-failed', err:String(e)}; }

    let sawServerCall = false;
    window.__ttsProbe = {serverCall:false, audioCreated:false, played:false};
    const origFetch = window.fetch;
    window.fetch = function(u, o){
        if (typeof u === 'string' && u.indexOf('/api/tts') >= 0) window.__ttsProbe.serverCall = true;
        return origFetch.apply(this, arguments);
    };
    /* speakText 里用的是 new Audio(url)，不走 document.createElement，
     * 所以直接包一层 Audio 构造函数来观测。 */
    const OrigAudio = window.Audio;
    window.Audio = function(src){
        const el = new OrigAudio(src);
        window.__ttsProbe.audioCreated = true;
        const origPlay = el.play.bind(el);
        el.play = function(){
            window.__ttsProbe.played = true;
            window.__ttsProbe.src = el.src;
            return origPlay();
        };
        return el;
    };

    speakText('这是一次播报测试');
    // 等兜底的 2.5s 判定 + 合成 + 播放
    await new Promise(r => setTimeout(r, 8000));
    window.fetch = origFetch;
    window.Audio = OrigAudio;
    try { Object.defineProperty(window, 'speechSynthesis', {configurable:true, value: orig}); } catch(e){}
    return {
        stage:'ok',
        serverCalled: window.__ttsProbe.serverCall,
        audioCreated: window.__ttsProbe.audioCreated,
        played: window.__ttsProbe.played,
        status: document.getElementById('voice-status').textContent.trim(),
    };
})()`);
console.log('  ' + JSON.stringify(fb));
ok(fb?.stage === 'ok', '成功模拟浏览器 TTS 哑火', JSON.stringify(fb));
ok(fb?.serverCalled === true, '自动调用了 /api/tts 兜底（没有静默失败）', String(fb?.serverCalled));
ok(fb?.audioCreated === true, '确实创建了 audio 元素', String(fb?.audioCreated));
ok(fb?.played === true, '确实调用了 play() 播放', String(fb?.played));
ok(!/播报失败/.test(fb?.status || ''), '没有报播报失败（说明整条兜底链路走通）', String(fb?.status));

await b.stop();
console.log('\n==== 汇总: ' + (fails === 0 ? '全部通过' : fails + ' 项失败') + ' ====');
process.exit(fails === 0 ? 0 : 1);