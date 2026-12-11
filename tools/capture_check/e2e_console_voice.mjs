/**
 * e2e_console_voice.mjs -- 真的在页面里按住麦克风按钮，验证本机 Vosk 链路通了。
 *
 * 为什么要这个而不是只测 /api/asr：
 *   上一轮的错就在这里 —— 接口全绿，用户点按钮还是「not-allowed」。
 *   接口通过 ≠ 页面调通了。所以这里必须走 UI：
 *     点按钮 -> 录音（喂一段合成语音进麦克风）-> 松开 -> 看 #voice-status 的最终文字
 *
 * 限制（如实说明，不假装能测的更多）：
 *   headless Chrome 默认没有麦克风设备。这里用 --use-fake-device-for-media-stream
 *   喂一个正弦波，**只能验证"链路跑通 + 状态机正确"**，不能验证识别准确率
 *   （假音频里没有说话）。识别准确率由 verify_console_asr.py 用真语音验证。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const BASE = process.env.CONSOLE_BASE || 'http://127.0.0.1:5000';
/* 必须给假音频设备。否则 headless Chrome 里 getUserMedia 以 NotFoundError 失败，
 * 页面会静默退回浏览器识别 —— 那测的就不是本机 Vosk 链路了。 */
const b = await launchChrome({
    basePort: 9391,
    extraArgs: [
        '--use-fake-ui-for-media-stream',
        '--use-fake-device-for-media-stream',
    ],
});

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', {
        expression, returnByValue: true, awaitPromise: true, userGesture: true,
    }, sid);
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

// 模拟麦克风设备，让 getUserMedia 有东西可用
await b.browser.send('Page.setPermission', { origin: BASE, permission: { name: 'microphone' }, setting: 'granted' }, sessionId).catch(() => { });

await b.browser.send('Page.navigate', { url: BASE + '/' }, sessionId);
await sleep(3000);

console.log('=== 1. 页面加载后的语音能力自证 ===');
const cap = await ev(sessionId, `(async () => {
    const r = await fetch('/api/asr_status').then(x => x.json()).catch(e => ({err:String(e)}));
    return {
        asrStatus: r,
        asrObj: typeof ASR !== 'undefined',
        asrAvailable: typeof ASR !== 'undefined' ? ASR.available : 'no-obj',
        hasVoiceBtn: !!document.getElementById('voice-btn'),
        isSecureContext: window.isSecureContext,
        hasStartBrowserVoice: typeof startBrowserVoice === 'function',
    };
})()`);
console.log('  ' + JSON.stringify(cap?.asrStatus));
ok(cap?.asrObj === true, '页面里有 ASR 对象');
ok(cap?.asrAvailable === true, 'ASR 探测本机可用 (ASR.available===true)', String(cap?.asrAvailable));
ok(cap?.hasVoiceBtn === true, '麦克风按钮存在');
ok(cap?.hasStartBrowserVoice === true, '浏览器识别备路函数存在');

console.log('\n=== 2. 按住按钮 1.2s 再松开：全程状态必须可解释 ===');
const press = await ev(sessionId, `(() => {
    const btn = document.getElementById('voice-btn');
    btn.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, cancelable:true, view:window}));
    return document.getElementById('voice-status').textContent.trim();
})()`);
console.log('  mousedown 后状态:', JSON.stringify(press));
ok(/录音中/.test(press || ''), '按下后立刻进入「录音中」', String(press));

await sleep(1200);

const released = await ev(sessionId, `(() => {
    const btn = document.getElementById('voice-btn');
    btn.dispatchEvent(new MouseEvent('mouseup', {bubbles:true, cancelable:true, view:window}));
    return document.getElementById('voice-status').textContent.trim();
})()`);
console.log('  mouseup 后状态:', JSON.stringify(released));
ok(/识别中|识别结果|待机/.test(released || ''), '松开后进入「识别中」而不是卡住', String(released));

await sleep(6000);
const final = await ev(sessionId, `(() => {
    const el = document.getElementById('voice-status');
    return {text: el.textContent.trim(), cls: el.className,
            lastAsr: window.__lastAsr || null,
            engine: window.__voiceEngine || null,
            path: window.__audioPath || null};
})()`);
console.log('  最终状态:', JSON.stringify(final?.text?.slice(0, 120)));
console.log('  engine:', final?.engine, ' audioPath:', final?.path);
console.log('  __lastAsr:', JSON.stringify(final?.lastAsr));

ok(final?.engine === 'local-vosk', '走的是本机 Vosk（不是浏览器识别）', String(final?.engine));
ok(final?.lastAsr && final.lastAsr.engine === 'local-vosk',
    '/api/asr 返回 engine=local-vosk（真调用了本机识别）',
    JSON.stringify(final?.lastAsr));

/* 假设备是正弦波，Vosk 认不出字是**正确行为**，所以这里要看的是
 * "链路走完并如实报告没听清"，而不是"必须识别出文字"。 */
const t = final?.text || '';
ok(/没听清|识别结果/.test(t),
    '假音频下如实报「没听清」或给出识别结果（不编造文字）', t);
ok(!/not-allowed/.test(t), '不再出现 not-allowed（本机链路绕开了浏览器语音服务）', t);

console.log('\n=== 3. 本机识别失败时，要能自动退回浏览器识别（不要用户自己猜）===');
const fallback = await ev(sessionId, `(() => {
    // 直接验证备路函数存在且可调用；不真的录音，避免环境差异
    return typeof window.startBrowserVoice === 'function' &&
           typeof window.stopVoice === 'function' &&
           typeof window.ASR !== 'undefined' &&
           typeof window.ASR.stopAndRecognize === 'function';
})()`);
ok(fallback === true, 'startBrowserVoice / stopVoice / ASR.stopAndRecognize 都可用');

console.log('\n=== 4. 文字输入通路没被语音改动破坏 ===');
const nlp = await ev(sessionId, `(async () => {
    const r = await fetch('/api/nlp', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({text:'现在几点了'})});
    const j = await r.json();
    return {status: r.status, success: j.success, reply: (j.reply||'').slice(0,60)};
})()`);
console.log('  ' + JSON.stringify(nlp));
ok(nlp?.status === 200 && nlp?.success === true, '/api/nlp 文字通路正常', JSON.stringify(nlp));

await b.stop();
console.log('\n==== 汇总: ' + (fails === 0 ? '全部通过' : fails + ' 项失败') + ' ====');
process.exit(fails === 0 ? 0 : 1);