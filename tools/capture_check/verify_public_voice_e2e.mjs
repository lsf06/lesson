/**
 * 公网「按住说话 → 识别 → 理解 → 回答」整条闭环验证。
 *
 * 【为什么还要这个脚本】
 *   verify_public_mic_flag.mjs 只证明了「音频进得去、服务端 ASR 出得了文字」。
 *   但实测第一次跑完就发现另一个断点：识别出的"现在几点了"送到 NLP 后，
 *   关键词表里没有时间类问法，直接回了一句"抱歉，我没理解您的意图"。
 *   对用户来说这就等于"语音没用" —— 他分不清是哪一层坏的。
 *   所以这里断言的是**最终对话内容**，不是中间状态。
 *
 * 【两个用例】
 *   A. 语音说"现在几点了"（假音频注入）→ 必须回出服务器时间
 *   B. 文字"帮我拍一张照片" → 必须回出拍照受理（含请求号），不能是"没理解"
 *      用文字是因为这两条验证的是 NLP 意图，跟音频来源无关；
 *      语音链路已由 A 用例证明。
 *
 * 用法：node tools/capture_check/verify_public_voice_e2e.mjs [url] [wav]
 */
import { existsSync, writeFileSync } from 'fs';
import { resolve } from 'path';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const URL_PUBLIC = process.argv[2] || 'http://123.58.43.162/groups/linsufan/';
const WAV = resolve(process.argv[3] || '_fake_zh.wav');
const ORIGIN = new URL(URL_PUBLIC).origin;
const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');

if (!existsSync(WAV)) { console.log('WAV 不存在: ' + WAV); process.exit(2); }

let fails = 0;
function ok(cond, name, detail) {
    if (cond) console.log('  PASS  ' + name);
    else { fails++; console.log('  FAIL  ' + name + (detail ? '  -> ' + detail : '')); }
}

const b = await launchChrome({
    basePort: 9450, width: 1440, height: 1000, headless: false,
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
    const r = await b.browser.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise }, sessionId);
    if (r.exceptionDetails) return { __err: JSON.stringify(r.exceptionDetails).slice(0, 400) };
    return r.result.value;
}

/* 切到自然语言助手页 */
console.log('=== 0. 准备 ===');
const switched = await ev(`(() => {
    var nodes=[].slice.call(document.querySelectorAll('[data-tab]'));
    for(var i=0;i<nodes.length;i++){
        if((nodes[i].textContent||'').indexOf('自然语言')>=0){ nodes[i].click(); return (nodes[i].textContent||'').trim(); }
    }
    return null;
})()`, false);
console.log('  标签页: ' + JSON.stringify(switched));
await sleep(1200);

const secure = await ev(`({secure: window.isSecureContext, mic: !!(navigator.mediaDevices&&navigator.mediaDevices.getUserMedia)})`, false);
console.log('  安全上下文: ' + JSON.stringify(secure));
ok(secure && secure.secure === true, '页面处于安全上下文（flag 生效）');

/* 取最后一条 bot 消息 */
async function lastBot() {
    return await ev(`(() => {
        var log=document.getElementById('chat-log');
        if(!log) return null;
        var msgs=[].slice.call(log.children);
        for(var i=msgs.length-1;i>=0;i--){
            var cls=msgs[i].className||'';
            if(cls.indexOf('bot')>=0||cls.indexOf('error')>=0){
                return { text:(msgs[i].textContent||'').replace(/\\s+/g,' ').trim(), cls:cls };
            }
        }
        return null;
    })()`, false);
}
const botCountBefore = await ev(`document.getElementById('chat-log')?document.getElementById('chat-log').children.length:0`, false);

/* ═══ 用例 A：按住说话说"现在几点了" ═══ */
console.log('\n=== A. 按住说话 → 期望回答服务器时间 ===');
await ev(`(() => {
    window.__lastAsr=null; window.__voiceEngine=null;
    var btn=document.getElementById('voice-btn');
    btn.dispatchEvent(new MouseEvent('mousedown',{bubbles:true,cancelable:true}));
    return true;
})()`, false);

let inRec = false;
for (let i = 0; i < 40; i++) {
    await sleep(250);
    const s = await ev(`(() => { var v=document.getElementById('voice-status'); return v?v.className:''; })()`, false);
    if (String(s).indexOf('recording') >= 0) { inRec = true; break; }
}
ok(inRec, '按下后进入录音态');

await sleep(4200);
await ev(`document.getElementById('voice-btn').dispatchEvent(new MouseEvent('mouseup',{bubbles:true,cancelable:true}))`, false);

/* 等识别 + NLP 回复。NLP 可能走 tool_query_latest 需要查库，给足时间 */
let aAsr = null, aBot = null;
for (let i = 0; i < 70; i++) {
    await sleep(500);
    const s = await ev(`({asr: window.__lastAsr||null, n: document.getElementById('chat-log')?document.getElementById('chat-log').children.length:0})`, false);
    if (s && s.asr) aAsr = s.asr;
    if (s && s.n > botCountBefore + 1) { aBot = await lastBot(); break; }
}
if (!aBot) aBot = await lastBot();
console.log('  识别: ' + JSON.stringify(aAsr));
console.log('  回答: ' + JSON.stringify(aBot && aBot.text));

ok(!!aAsr && aAsr.ok === true, 'ASR 返回 ok=true');
ok(String((aAsr && aAsr.text) || '').indexOf('几点') >= 0, '识别文本含"几点"', String(aAsr && aAsr.text));
ok(!!aBot && String(aBot.text).indexOf('现在是') >= 0,
    '助手回答里给出服务器时间（不是"没理解"）', aBot && aBot.text);
ok(!aBot || String(aBot.text).indexOf('没理解您的意图') < 0,
    '没有出现"抱歉，我没理解您的意图"', aBot && aBot.text);

/* ═══ 用例 B：文字说"帮我拍一张照片" ═══ */
console.log('\n=== B. 说"帮我拍一张照片" → 期望受理拍照 ===');
const nBeforeB = await ev(`document.getElementById('chat-log').children.length`, false);
await ev(`(() => {
    var i=document.getElementById('nlp-input');
    i.value='帮我拍一张照片';
    sendNlp();
    return true;
})()`, false);

let bBot = null;
for (let i = 0; i < 40; i++) {
    await sleep(500);
    const n = await ev(`document.getElementById('chat-log').children.length`, false);
    if (n > nBeforeB + 1) { bBot = await lastBot(); break; }
}
if (!bBot) bBot = await lastBot();
console.log('  回答: ' + JSON.stringify(bBot && bBot.text));

ok(!!bBot && (String(bBot.text).indexOf('拍照') >= 0),
    '回复里确认已受理拍照', bBot && bBot.text);
ok(!!bBot && String(bBot.text).indexOf('请求号') >= 0,
    '回复里带真实请求号（说明真的写了任务记录）', bBot && bBot.text);
ok(!bBot || String(bBot.text).indexOf('没理解您的意图') < 0,
    '没有出现"没理解您的意图"', bBot && bBot.text);

/* ═══ 证据 ═══ */
const out = {
    tested_at: new Date().toISOString(),
    url: URL_PUBLIC,
    origin: ORIGIN,
    secure_context: secure && secure.secure,
    假音频: 'Chrome --use-file-for-fake-audio-capture 注入 WAV（与真实麦克风同一条 Web Audio 链路）',
    case_a_asr: aAsr,
    case_a_reply: aBot && aBot.text,
    case_b_reply: bBot && bBot.text,
    pass: fails === 0,
};
try {
    const p = resolve('evidence/week13/12_public_voice_e2e.json');
    writeFileSync(p, JSON.stringify(out, null, 2));
    console.log('\n  已写: ' + p);
} catch (e) { console.log('  写证据失败: ' + e.message); }

try {
    await b.browser.send('Page.bringToFront', {}, sessionId);
    const shot = await b.browser.send('Page.captureScreenshot', { format: 'png' }, sessionId);
    const sp = resolve('evidence/week13/13_public_voice_e2e.png');
    writeFileSync(sp, Buffer.from(shot.data, 'base64'));
    console.log('  已写: ' + sp);
} catch (e) { console.log('  截图失败: ' + e.message); }

await b.stop();
console.log('\n' + (fails === 0 ? '结果: 全部 PASS —— 按住说话到回答整条闭环可用' : '结果: ' + fails + ' 项 FAIL'));
process.exit(fails === 0 ? 0 : 1);
