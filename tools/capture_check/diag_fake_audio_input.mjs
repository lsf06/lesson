/**
 * 验证「假音频文件是否真的进入了麦克风」。
 *
 * 为什么要单独测这一步：
 *   识别返回 no-speech 有两种完全不同的原因 ——
 *     (a) 音频根本没进来（测试方法错）
 *     (b) 音频进来了但服务没识别（功能/环境问题）
 *   不区分这两者就会得出错误结论。本脚本用 getUserMedia 直接录音，
 *   算 RMS 并落盘 wav，用数据回答"到底有没有声音"。
 */
import { writeFileSync, existsSync } from 'fs';
import { resolve } from 'path';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const BASE = process.argv[2] || 'http://127.0.0.1:5000/';
const WAV = resolve(process.argv[3] || '_fake_zh.wav');
if (!existsSync(WAV)) { console.log('WAV 不存在'); process.exit(2); }

const b = await launchChrome({
    basePort: 9425, width: 1000, height: 700,
    extraArgs: [
        '--use-fake-ui-for-media-stream',
        '--use-fake-device-for-media-stream',
        '--use-file-for-fake-audio-capture=' + WAV,
    ],
});
const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Page.navigate', { url: BASE }, sessionId);
await sleep(3000);

async function ev(expr, awaitPromise = true) {
    const r = await b.browser.send('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise }, sessionId);
    if (r.exceptionDetails) return { __err: JSON.stringify(r.exceptionDetails).slice(0, 400) };
    return r.result.value;
}

const env = await ev(`({secure: isSecureContext, md: !!navigator.mediaDevices})`, false);
console.log('环境: ' + JSON.stringify(env));

const rec = await ev(`(async () => {
    var stream = await navigator.mediaDevices.getUserMedia({audio:true});
    var AC = window.AudioContext || window.webkitAudioContext;
    var ctx = new AC();
    var src = ctx.createMediaStreamSource(stream);
    var sp = ctx.createScriptProcessor(4096, 1, 1);
    var all = []; var peak = 0; var frames = 0;
    var sr = ctx.sampleRate;
    sp.onaudioprocess = function(e){
        var d = e.inputBuffer.getChannelData(0);
        frames += d.length;
        for(var i=0;i<d.length;i++){
            var v = d[i]; all.push(v);
            var a = v<0?-v:v; if(a>peak) peak=a;
        }
    };
    src.connect(sp); sp.connect(ctx.destination);
    await new Promise(function(r){ setTimeout(r, 3500); });
    sp.disconnect(); src.disconnect();
    stream.getTracks().forEach(function(t){t.stop()});
    // 取前 2.2 秒做 RMS，避免尾部静音稀释
    var n = Math.min(all.length, Math.floor(sr*2.2));
    var sum = 0, nz = 0;
    for (var i=0;i<n;i++){ sum += all[i]*all[i]; if (Math.abs(all[i])>0.005) nz++; }
    window.__pcm = all; window.__sr = sr;
    return {
        sampleRate: sr, captured: all.length,
        seconds: +(all.length/sr).toFixed(2),
        peak: +peak.toFixed(4),
        rms: +Math.sqrt(sum/Math.max(n,1)).toFixed(5),
        nonZeroRatio: +(nz/Math.max(n,1)).toFixed(3)
    };
})()`);
console.log('录音结果: ' + JSON.stringify(rec));

if (rec && rec.captured) {
    // 落盘成 wav 供人工/程序复核
    const b64 = await ev(`(() => {
        var s = window.__sr, pcm = window.__pcm;
        var buf = new ArrayBuffer(44 + pcm.length*2);
        var v = new DataView(buf);
        function w(o,str){ for(var i=0;i<str.length;i++) v.setUint8(o+i,str.charCodeAt(i)); }
        w(0,'RIFF'); v.setUint32(4, 36+pcm.length*2, true); w(8,'WAVE');
        w(12,'fmt '); v.setUint32(16,16,true); v.setUint16(20,1,true); v.setUint16(22,1,true);
        v.setUint32(24,s,true); v.setUint32(28,s*2,true); v.setUint16(32,2,true); v.setUint16(34,16,true);
        w(36,'data'); v.setUint32(40, pcm.length*2, true);
        for (var i=0;i<pcm.length;i++){
            var x = Math.max(-1, Math.min(1, pcm[i]));
            v.setInt16(44+i*2, x<0 ? x*0x8000 : x*0x7fff, true);
        }
        var bytes = new Uint8Array(buf); var out='';
        for (var i=0;i<bytes.length;i++) out += String.fromCharCode(bytes[i]);
        return btoa(out);
    })()`, false);
    writeFileSync('evidence/week13/07_fake_audio_captured.wav', Buffer.from(b64, 'base64'));
    console.log('已保存 evidence/week13/07_fake_audio_captured.wav');
}

const okAudio = rec && rec.peak > 0.02 && rec.nonZeroRatio > 0.05;
console.log('\n判定: ' + (okAudio
    ? '假音频确实进入了麦克风（peak=' + rec.peak + ', 非零占比=' + rec.nonZeroRatio + '）'
    : '假音频没有进入麦克风（peak=' + (rec && rec.peak) + '）—— 测试方法有问题，不能据此判断识别功能'));

await b.stop();
process.exit(okAudio ? 0 : 1);
