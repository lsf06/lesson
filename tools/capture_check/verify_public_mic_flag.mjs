/**
 * 在**真实公网页**上验证「按住说话就能识别」在浏览器放宽限制后是否真的成立。
 *
 * 【要证明的命题】
 *   公网是明文 http + 非 localhost，浏览器判为非安全上下文，
 *   navigator.mediaDevices 直接不存在 —— 这是按住说话拿不到麦克风的唯一原因。
 *   Chrome 提供了 `--unsafely-treat-insecure-origin-as-secure=<origin>`，
 *   把指定 origin 当安全上下文对待（等同 chrome://flags 里那一项）。
 *   本脚本要实测：加了这个参数之后，
 *     isSecureContext -> true、getUserMedia 可用、
 *     按 mousedown/mouseup 真的把音频送到服务器 Vosk 并拿回文字。
 *
 * 【测试方法为什么可信】
 *   1. 触发的是页面真实的 UI 事件（dispatchEvent mousedown/mouseup 打在 #voice-btn 上），
 *      不是直接调 startVoice()/ASR.start() —— 后者会绕过事件绑定和状态机。
 *   2. 麦克风输入用 Chrome 的假设备注入真实 WAV（三个 flag 缺一不生效，见 README）；
 *      走的是与真麦克风完全相同的 getUserMedia -> ScriptProcessor 链路，
 *      只是采样来源换成了文件。真机麦克风由用户本人按一次即可，脚本无法代按。
 *   3. 断言看的是 window.__lastAsr（服务端 /api/asr 的真实响应），不看页面文案。
 *
 * 用法：
 *   node tools/capture_check/verify_public_mic_flag.mjs
 *   node tools/capture_check/verify_public_mic_flag.mjs <页面URL> <wav路径> <期望文字> [--headed]
 */
import { existsSync, writeFileSync } from 'fs';
import { resolve } from 'path';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const URL_PUBLIC = process.argv[2] || 'http://123.58.43.162/groups/linsufan/';
const WAV = resolve(process.argv[3] || '_fake_zh.wav');
const EXPECT = process.argv[4] || '现在几点了';
const HEADED = process.argv.includes('--headed');

/* origin 必须是「协议+主机+端口」，不能带路径。填成 .../groups/linsufan 是不生效的，
 * 这是最容易踩的坑，所以这里从 URL 里精确切出来，只喂 origin。 */
const ORIGIN = new URL(URL_PUBLIC).origin;

if (!existsSync(WAV)) { console.log('WAV 不存在: ' + WAV); process.exit(2); }

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');

let fails = 0;
function ok(cond, name, detail) {
    if (cond) console.log('  PASS  ' + name);
    else { fails++; console.log('  FAIL  ' + name + (detail ? '  -> ' + detail : '')); }
}

console.log('页面   : ' + URL_PUBLIC);
console.log('origin : ' + ORIGIN + '  （flag 只认这一串）');
console.log('假音频 : ' + WAV);
console.log('模式   : ' + (HEADED ? '有头' : 'headless=new'));

const b = await launchChrome({
    basePort: 9440, width: 1440, height: 1000, headless: !HEADED,
    extraArgs: [
        '--unsafely-treat-insecure-origin-as-secure=' + ORIGIN,
        '--use-fake-ui-for-media-stream',
        '--use-fake-device-for-media-stream',
        '--use-file-for-fake-audio-capture=' + WAV,
    ],
});

const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Network.enable', {}, sessionId);
await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);
await b.browser.send('Page.navigate', { url: URL_PUBLIC }, sessionId);
await sleep(5000);

async function ev(expr, awaitPromise = true) {
    const r = await b.browser.send('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise }, sessionId);
    if (r.exceptionDetails) return { __err: JSON.stringify(r.exceptionDetails).slice(0, 500) };
    return r.result.value;
}

console.log('\n=== 1. flag 是否真的把这个 origin 当安全上下文 ===');

/* 先切到「自然语言助手」页再测：真实用户就是在这一页按麦克风的，
 * 而且后面的截图要能看见对话区和语音状态栏，停在仪表盘/上下文页什么都看不到。
 * 注意「交互上下文」是另一页（原始观测/已知事实），不是语音对话页，别点错。 */
const switched = await ev(`(() => {
    var nodes=[].slice.call(document.querySelectorAll('[data-tab]'));
    var want=['自然语言','助手'];
    for(var w=0;w<want.length;w++){
        for(var i=0;i<nodes.length;i++){
            var t=(nodes[i].textContent||'');
            if(t.indexOf(want[w])>=0){ nodes[i].click(); return t.replace(/\\s+/g,' ').trim(); }
        }
    }
    return null;
})()`, false);
console.log('  已切标签页: ' + JSON.stringify(switched));
await sleep(1200);
const env = await ev(`(() => ({
    secure: window.isSecureContext,
    hasMediaDevices: !!navigator.mediaDevices,
    hasGetUserMedia: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
    host: location.host,
    protocol: location.protocol
}))()`, false);
console.log('  ' + JSON.stringify(env));
ok(env && env.secure === true, 'isSecureContext 为 true（flag 生效）', JSON.stringify(env));
ok(env && env.hasGetUserMedia === true, 'navigator.mediaDevices.getUserMedia 存在');

console.log('\n=== 2. 实际申请麦克风（与用户按住时同一条调用）===');
const gum = await ev(`(async () => {
    try {
        var s = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1}});
        var t = s.getAudioTracks()[0];
        var info = { ok:true, label: t ? t.label : '', state: t ? t.readyState : '' };
        s.getTracks().forEach(function(x){x.stop();});
        return info;
    } catch (e) { return { ok:false, name:e.name, message:e.message }; }
})()`);
console.log('  ' + JSON.stringify(gum));
ok(gum && gum.ok === true, 'getUserMedia 成功拿到麦克风轨道', gum && (gum.name + ': ' + gum.message));

console.log('\n=== 3. 真按一次「按住说话」（mousedown -> 说 4 秒 -> mouseup）===');
const before = await ev(`(() => {
    var btn = document.getElementById('voice-btn');
    var vs = document.getElementById('voice-status');
    return { hasBtn: !!btn, status: vs ? vs.textContent.replace(/\\s+/g,' ').trim().slice(0,200) : null };
})()`, false);
console.log('  按下前状态: ' + JSON.stringify(before.status));
ok(before && before.hasBtn === true, '页面存在 #voice-btn');

/* 真实 UI 事件：mousedown 会命中 onmousedown="startVoice()" */
await ev(`(() => {
    window.__voiceEngine = null; window.__lastAsr = null; window.__audioPath = null;
    var btn = document.getElementById('voice-btn');
    btn.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, cancelable:true}));
    return true;
})()`, false);

/* 轮询等待真的进入录音态（getUserMedia 是异步的，按下去不一定立刻录） */
let recState = null;
for (let i = 0; i < 40; i++) {
    await sleep(250);
    const s = await ev(`(() => {
        var vs = document.getElementById('voice-status');
        return {
            cls: vs ? vs.className : '',
            text: vs ? vs.textContent.replace(/\\s+/g,' ').trim().slice(0,160) : '',
            engine: window.__voiceEngine || null
        };
    })()`, false);
    if (s && String(s.cls).indexOf('recording') >= 0) { recState = s; break; }
    if (s && String(s.cls).indexOf('error') >= 0) { recState = s; break; }
}
console.log('  录音态: ' + JSON.stringify(recState));
ok(recState && String(recState.cls).indexOf('recording') >= 0,
    '按下后进入录音中（未报错）', recState && recState.text);
ok(recState && recState.engine === 'local-vosk',
    "选择的是 local-vosk 路径（服务器识别，不联网）", recState && String(recState.engine));

/* 说 4 秒。假音频设备是循环播放同一段 WAV，语音内容就在这段里。 */
await sleep(4200);
await ev(`(() => {
    document.getElementById('voice-btn')
        .dispatchEvent(new MouseEvent('mouseup', {bubbles:true, cancelable:true}));
    return true;
})()`, false);

console.log('\n=== 4. 等服务器 Vosk 返回文字 ===');
/* 注意这里为什么只等 __lastAsr，不等状态栏停在"识别结果"：
 * 识别成功后会立刻 sendNlp() 把文字发下去执行，状态栏随即变成
 * "⚡ 任务执行中" / 播报降级提示 —— 这是正常的后续流程，不是失败。
 * 之前把断言写成"最终状态栏仍显示识别结果"，必然误判为 FAIL。
 * 真正该断言的是：服务端返回了识别文本，且这段文字进了对话区。 */
let result = null, last = null, sawRecognizing = false;
for (let i = 0; i < 60; i++) {
    await sleep(500);
    const s = await ev(`(() => {
        var vs = document.getElementById('voice-status');
        return {
            cls: vs ? vs.className : '',
            text: vs ? vs.textContent.replace(/\\s+/g,' ').trim().slice(0,300) : '',
            asr: window.__lastAsr || null,
            engine: window.__voiceEngine || null,
            path: window.__audioPath || null
        };
    })()`, false);
    last = s;
    if (s && String(s.text).indexOf('识别结果') >= 0) sawRecognizing = true;
    if (s && s.asr) { result = s; break; }
    if (s && String(s.cls).indexOf('error') >= 0) { result = s; break; }
}
console.log('  状态栏曾显示识别结果: ' + sawRecognizing);
console.log('  voice-status 最终: ' + JSON.stringify(last && last.text));
console.log('  __lastAsr   : ' + JSON.stringify(last && last.asr));
console.log('  __audioPath : ' + JSON.stringify(last && last.path));

const asr = (result && result.asr) || {};
ok(!!asr && asr.ok === true, '服务端 /api/asr 返回 ok=true', JSON.stringify(asr).slice(0, 300));
ok(asr && (asr.text || '').indexOf(EXPECT) >= 0,
    '识别文本包含「' + EXPECT + '」', String(asr.text));
ok(asr && typeof asr.elapsed_s === 'number', '返回了真实耗时 elapsed_s', String(asr.elapsed_s));
ok(asr && asr.engine === 'public-vosk', 'engine 为 public-vosk（公网服务器识别）', String(asr.engine));

/* 识别文字要真的进了对话日志，才算跑完整条链路 */
const chat = await ev(`(() => {
    var nodes = document.querySelectorAll('.chat-msg, #chat-log .msg, .msg');
    var lastUser = null;
    document.querySelectorAll('*').forEach(function(n){});
    var log = document.getElementById('chat-log') || document.body;
    return { hasText: (log.innerText || '').indexOf(${JSON.stringify(EXPECT)}) >= 0 };
})()`, false);
ok(chat && chat.hasText === true, '识别文字出现在对话区', JSON.stringify(chat));

console.log('\n=== 5. 保留证据 ===');
const out = {
    tested_at: new Date().toISOString(),
    url: URL_PUBLIC,
    origin: ORIGIN,
    mode: HEADED ? 'headed' : 'headless',
    假音频输入: 'Chrome --use-file-for-fake-audio-capture 注入（与真实麦克风同一条 Web Audio 链路）',
    secure_context: env && env.secure,
    has_get_user_media: env && env.hasGetUserMedia,
    gum: gum,
    voice_engine: result && result.engine,
    audio_path: result && result.path,
    asr: asr,
    voice_status_showed_result: sawRecognizing,
    voice_status_final: result && result.text,
    pass: fails === 0,
};
const p = resolve('evidence/week13/10_public_hold_to_talk_flag.json');
try {
    writeFileSync(p, JSON.stringify(out, null, 2));
    console.log('  已写: ' + p);
} catch (e) { console.log('  写证据失败: ' + e.message); }

/* 截图留档：这次要证明的是「按下去真的能用」，
 * 光有 JSON 说服力不够，页面当时的对话区也要看得见。 */
try {
    await b.browser.send('Page.bringToFront', {}, sessionId);
    const shot = await b.browser.send('Page.captureScreenshot',
        { format: 'png', captureBeyondViewport: false }, sessionId);
    const sp = resolve('evidence/week13/11_public_hold_to_talk_flag.png');
    writeFileSync(sp, Buffer.from(shot.data, 'base64'));
    console.log('  已写: ' + sp);
} catch (e) { console.log('  截图失败: ' + e.message); }

await b.stop();
console.log('\n' + (fails === 0 ? '结果: 全部 PASS —— 公网按住说话在浏览器放宽后真的可用' : '结果: ' + fails + ' 项 FAIL'));
process.exit(fails === 0 ? 0 : 1);
