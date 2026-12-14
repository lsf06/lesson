/**
 * 本机「按住说话」端到端实测：识别速度 + 识别结果 + 回复速度。
 *
 * 为什么要有这个脚本：
 *   用户报「本地识别太差、识别非常久」。上一轮实测只测了 /api/asr 单点
 *   （0.8s），但用户感受到的是「按下 → 松手 → 看到回复」的全过程，
 *   中间还夹着一次 /api/nlp。只测单点会把最慢的那一段漏掉。
 *
 * 这里测的是真实链路：真实 mousedown/mouseup + 真实 WASAPI 假设备音频
 * （--use-file-for-fake-audio-capture），并记录每一段的墙钟时间。
 *
 * 用法:
 *   node tools/capture_check/verify_local_voice_speed.mjs [wav] [--headed]
 */
import path from 'path';
import { existsSync, writeFileSync, mkdirSync } from 'fs';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const argv = process.argv.slice(2);
const HEADED = argv.includes('--headed');
const wavArg = argv.find(a => a.endsWith('.wav'));
const URL = argv.find(a => a.startsWith('http')) || 'http://127.0.0.1:5000/';
const WAV = path.resolve(wavArg || '_fake_zh.wav');
if (!existsSync(WAV)) { console.log('WAV 不存在: ' + WAV); process.exit(2); }

const extraArgs = ['--autoplay-policy=no-user-gesture-required'];
if (HEADED) {
    extraArgs.push(
        '--use-fake-ui-for-media-stream',
        // 必须同时给 fake-device，否则 --use-file-for-fake-audio-capture 不生效
        '--use-fake-device-for-media-stream',
        '--use-file-for-fake-audio-capture=' + WAV
    );
}

console.log('地址: ' + URL + (HEADED ? '  [有头 + 假麦克风]' : '  [headless]'));
console.log('音频: ' + WAV);

const b = await launchChrome({ basePort: 9561, width: 1400, height: 950, headless: !HEADED, extraArgs });
const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Page.navigate', { url: URL }, sessionId);
await sleep(4500);

const ev = async (expr) => {
    const r = await b.browser.send('Runtime.evaluate', {
        expression: expr, returnByValue: true, awaitPromise: true
    }, sessionId);
    return r.exceptionDetails ? { err: String(r.exceptionDetails.text).slice(0, 160) } : r.result.value;
};

// 切到「自然语言助手」
await ev(`(() => {
    var n = [].slice.call(document.querySelectorAll('[data-tab]'));
    for (var i = 0; i < n.length; i++) {
        if ((n[i].textContent || '').indexOf('自然语言') >= 0) { n[i].click(); return 1; }
    }
    return 0;
})()`);
await sleep(1500);

const loaded = await ev(`(() => ({
    hasBtn: !!document.getElementById('voice-btn'),
    hasMeter: typeof voiceMeter !== 'undefined',
    hasLevel: typeof ASR !== 'undefined' && typeof ASR.level === 'function',
    secure: window.isSecureContext,
    mic: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
    asrAvailable: (typeof ASR !== 'undefined') ? ASR.available : null
}))()`);
console.log('\n1) 页面新代码: ' + JSON.stringify(loaded));

if (!loaded.hasMeter || !loaded.hasLevel) {
    console.log('   页面还是旧代码（没有电平仪表 / 归一化函数），先刷新或重启服务');
}

// 真实按住
const HOLD_MS = 3200;
const t0 = Date.now();
await ev(`document.getElementById('voice-btn').dispatchEvent(new MouseEvent('mousedown',{bubbles:true,cancelable:true}))`);

const samples = [];
const tStart = Date.now();
while (Date.now() - tStart < HOLD_MS) {
    await sleep(400);
    const s = await ev(`(() => {
        var el = document.getElementById('vlv');
        var vs = document.getElementById('voice-status');
        return {
            meter: el ? el.textContent : null,
            status: vs ? vs.textContent.replace(/\\s+/g, ' ').trim().slice(0, 90) : null,
            engine: window.__voiceEngine || null
        };
    })()`);
    samples.push(s);
}
console.log('\n2) 录音期间电平（每 400ms）:');
samples.forEach((s, i) => console.log('   [' + (i + 1) + '] ' + JSON.stringify(s.meter) + '  engine=' + s.engine));

const tRelease = Date.now();
await ev(`document.getElementById('voice-btn').dispatchEvent(new MouseEvent('mouseup',{bubbles:true,cancelable:true}))`);

// 等识别 + 回复
let final = null, tAsr = null, tReply = null;
for (let i = 0; i < 120; i++) {
    await sleep(250);
    const s = await ev(`(() => {
        var log = document.getElementById('chat-log');
        var msgs = log ? [].slice.call(log.querySelectorAll('.chat-msg')) : [];
        var last = msgs.length ? msgs[msgs.length - 1].textContent : null;
        return {
            asr: window.__lastAsr || null,
            meta: window.__audioMeta || null,
            gain: window.__lastGain || null,
            path: window.__audioPath || null,
            reply: last,
            status: (document.getElementById('voice-status') || {}).textContent
        };
    })()`);
    if (s && s.asr && tAsr === null) { tAsr = Date.now(); }
    if (s && s.asr && s.reply && s.reply !== (final && final.reply)) {
        // 等到出现机器人回复（不是用户那句）
        if (String(s.reply).indexOf('🙋') < 0) { tReply = Date.now(); final = s; break; }
    }
    final = s;
}

console.log('\n3) 结果:');
console.log('   ASR      : ' + JSON.stringify(final && final.asr));
console.log('   音频元数据: ' + JSON.stringify(final && final.meta));
console.log('   增益      : ' + JSON.stringify(final && final.gain));
console.log('   路径      : ' + JSON.stringify(final && final.path));
console.log('   回复      : ' + JSON.stringify(final && final.reply));
console.log('\n4) 墙钟耗时:');
if (tAsr) console.log('   松手 -> 识别返回 : ' + ((tAsr - tRelease) / 1000).toFixed(2) + 's');
if (tReply) console.log('   松手 -> 回复出现 : ' + ((tReply - tRelease) / 1000).toFixed(2) + 's');
console.log('   按住时长        : ' + (HOLD_MS / 1000).toFixed(1) + 's');

const out = {
    tested_at: new Date().toISOString(),
    url: URL,
    headed: HEADED,
    page_loaded_new_code: loaded,
    hold_ms: HOLD_MS,
    meter_samples: samples,
    asr: final && final.asr,
    audio_meta: final && final.meta,
    gain: final && final.gain,
    path: final && final.path,
    reply: final && final.reply,
    release_to_asr_s: tAsr ? +((tAsr - tRelease) / 1000).toFixed(2) : null,
    release_to_reply_s: tReply ? +((tReply - tRelease) / 1000).toFixed(2) : null
};
try {
    mkdirSync('evidence/week13', { recursive: true });
    const p = path.resolve('evidence/week13/16_local_voice_speed.json');
    writeFileSync(p, JSON.stringify(out, null, 2));
    console.log('\n   已写: ' + p);
} catch (e) { console.log('\n   写证据失败: ' + e.message); }

await b.stop();
