/**
 * 在**真实公网页**上验证「选择音频文件 → 服务器本地 Vosk 识别 → 得到文字」。
 *
 * 为什么这条证据最关键：
 *   用户要的是「公网就能语音识别」。公网是明文 http，浏览器不给麦克风
 *   （navigator.mediaDevices 不存在），浏览器识别又要连在线语音服务（本机实测 network）。
 *   剩下唯一稳定可用的路，就是「选文件 → 上传 → 服务器本地识别」。
 *   这条如果真能出文字，说明公网的识别能力是**真的存在**，不是写在页面上的。
 *
 * 用 CDP 的 DOM.setFileInputFiles 直接给 input 塞文件，
 * 走的是浏览器真实的 change 事件链路，不是直接调 JS 函数 ——
 * 后者会绕过 UI，测出来的"能用"没有说服力。
 */
import { writeFileSync, existsSync } from 'fs';
import { resolve } from 'path';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const URL_PUBLIC = process.argv[2] || 'http://123.58.43.162/groups/linsufan/';
const WAV = resolve(process.argv[3] || '_fake_zh.wav');
const EXPECT = process.argv[4] || '现在几点了';
if (!existsSync(WAV)) { console.log('WAV 不存在: ' + WAV); process.exit(2); }

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');

let fails = 0;
function ok(cond, name, detail) {
    if (cond) console.log('  PASS  ' + name);
    else { fails++; console.log('  FAIL  ' + name + (detail ? '  -> ' + detail : '')); }
}

const b = await launchChrome({ basePort: 9431, width: 1440, height: 1000 });
const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('DOM.enable', {}, sessionId);
await b.browser.send('Network.enable', {}, sessionId);
await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);
await b.browser.send('Page.navigate', { url: URL_PUBLIC }, sessionId);
await sleep(5000);

async function ev(expr, awaitPromise = true) {
    const r = await b.browser.send('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise }, sessionId);
    if (r.exceptionDetails) return { __err: JSON.stringify(r.exceptionDetails).slice(0, 400) };
    return r.result.value;
}

console.log('测试地址: ' + URL_PUBLIC);
console.log('\n=== 1. 页面语音入口状态 ===');
const info = await ev(`(() => {
    var vs = document.getElementById('voice-status');
    var link = document.getElementById('asr-file');
    var a = document.getElementById('asr-file-link');
    return {
        secure: window.isSecureContext,
        hasGetUserMedia: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
        hasFileInput: !!link,
        fileLinkText: a ? a.textContent.trim() : null,
        statusText: vs ? vs.textContent.replace(/\\s+/g,' ').trim().slice(0,220) : null,
        statusClass: vs ? vs.className : null,
        asrAvailable: (window.ASR && window.ASR.available)
    };
})()`, false);
console.log('  ' + JSON.stringify(info));

ok(info.hasFileInput === true, '页面存在「选择音频文件」入口（#asr-file）');
ok(String(info.fileLinkText || '').indexOf('选择音频文件') >= 0, '入口文案可读', String(info.fileLinkText));

console.log('\n=== 2. 服务器识别能力自证（/api/asr_status）===');
const st = await ev(`fetch('api/asr_status').then(function(r){return r.json();})`);
console.log('  ' + JSON.stringify(st).slice(0, 400));
ok(st && st.local_asr_available === true, '服务器端 Vosk 报告可用',
    st ? ('reason=' + st.reason + ' err=' + (st.load_error || '')) : 'no-response');
/* 本机版 /api/asr_status 不报 lib_exists（它用 pip 装的 vosk，没有独立 .so 路径），
 * 所以这两个断言写成"不为 false 即可"，同一脚本能同时测本机与公网。 */
ok(st && st.lib_exists !== false, 'libvosk.so 存在于 /data（本机版无此项则跳过）',
    st ? String(st.lib_path || '(本机版不适用)') : '');
ok(st && st.model_dir_exists !== false, '模型目录存在', st ? String(st.model_dir) : '');

console.log('\n=== 3. 通过真实 input 事件上传音频并识别 ===');
const doc = await b.browser.send('DOM.getDocument', {}, sessionId);
const q = await b.browser.send('DOM.querySelector',
    { nodeId: doc.root.nodeId, selector: '#asr-file' }, sessionId);
ok(!!q.nodeId, '找到 #asr-file 节点', 'nodeId=' + q.nodeId);
if (!q.nodeId) { await b.stop(); process.exit(1); }

await b.browser.send('DOM.setFileInputFiles', { files: [WAV], nodeId: q.nodeId }, sessionId);
// 触发 change（部分 Chrome 版本 setFileInputFiles 已自动触发，重复触发无害）
await ev(`(() => {
    var el = document.getElementById('asr-file');
    if (el && el.files && el.files.length) {
        el.dispatchEvent(new Event('change', {bubbles:true}));
        return 'dispatched';
    }
    return 'no-files';
})()`, false);

let lastAsr = null, inputVal = '', statusText = '';
for (let i = 0; i < 20; i++) {
    await sleep(1500);
    lastAsr = await ev(`window.__lastAsr || null`, false);
    inputVal = await ev(`(document.getElementById('nlp-input')||{}).value || ''`, false);
    statusText = await ev(`((document.getElementById('voice-status')||{}).textContent||'').replace(/\\s+/g,' ').trim()`, false);
    if (lastAsr) break;
}
console.log('  __lastAsr = ' + JSON.stringify(lastAsr));
console.log('  输入框值 = ' + JSON.stringify(inputVal));
console.log('  状态栏 = ' + JSON.stringify(statusText));

ok(lastAsr && lastAsr.ok === true, '服务器返回识别成功', JSON.stringify(lastAsr).slice(0, 200));
/* 引擎名两种都算对：公网是 public-vosk，本机是 local-vosk，
 * 关键不在于名字，而在于它是**服务器本地识别**（不是浏览器的在线识别）。 */
const engine = (lastAsr && lastAsr.engine) || '';
ok(engine === 'public-vosk' || engine === 'local-vosk',
    '引擎为服务器本地 Vosk（public-vosk/local-vosk）', String(engine));
const text = (lastAsr && lastAsr.text) || '';
ok(!!text, '拿到了识别文本', JSON.stringify(text));
let hit = 0;
for (const c of EXPECT) if (text.indexOf(c) >= 0) hit++;
ok(hit === EXPECT.length, '识别文本与音频内容一致（' + EXPECT + '）',
    '命中 ' + hit + '/' + EXPECT.length + ' text=' + JSON.stringify(text));

/* 输入框会被 sendNlp() 主动清空（addChatMsg 之后 input.value=''），
 * 所以不能断言"输入框里有文字"——那是把正常流程当成故障。
 * 正确的证据是：这段文字作为**用户消息**进了对话，说明识别结果真的接上了任务流程。 */
const chatHit = await ev(`(() => {
    var log = document.getElementById('chat-log');
    if(!log) return {found:false};
    var t = log.textContent || '';
    return {found: t.indexOf(${JSON.stringify(EXPECT)}) >= 0,
            userMsgs: (t.match(/🙋/g) || []).length,
            tail: t.replace(/\\s+/g,' ').slice(-160)};
})()`, false);
console.log('  对话日志 = ' + JSON.stringify(chatHit));
ok(chatHit && chatHit.found === true, '识别文本已作为用户消息进入对话（接上任务流程）',
    JSON.stringify(chatHit));

writeFileSync('evidence/week13/08_public_asr_file.json', JSON.stringify({
    url: URL_PUBLIC, page: info, asr_status: st, last_asr: lastAsr,
    input_value: inputVal, status_text: statusText, expect: EXPECT,
    hit: hit, total: EXPECT.length, at: new Date().toISOString(),
}, null, 2));

console.log('\n' + (fails === 0 ? '全部通过' : '失败 ' + fails + ' 项'));
await b.stop();
process.exit(fails === 0 ? 0 : 1);
