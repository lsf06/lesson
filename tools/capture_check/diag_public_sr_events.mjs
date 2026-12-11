/**
 * 在**真实公网页**上严格测试浏览器语音识别能否真的出文本。
 *
 * 为什么必须这么测：
 *   上一轮只验证到「onstart 触发了」，就当成「识别可用」。这是错的 ——
 *   onstart 之后可以立刻 onerror(not-allowed / network)，用户最终还是拿不到文本。
 *   这里收集完整事件序列 + 最终 transcript，才算证据。
 *
 * 假音频要点：
 *   · --use-fake-ui-for-media-stream  自动允许麦克风（否则弹窗/直接拒绝）
 *   · --use-file-for-fake-audio-capture 让浏览器"听到"一段真实中文语音
 *   两者缺一，测出来的都是「没说话」，会被误读成「识别坏了」。
 */
import { writeFileSync } from 'fs';
import { existsSync } from 'fs';
import { resolve } from 'path';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const HEADED = process.argv.includes('--headed');
const argvUrl = process.argv.slice(2).find(a => a.startsWith('http'));
const URL_PUBLIC = argvUrl || 'http://123.58.43.162/groups/linsufan/';
const NEED_AUTH = URL_PUBLIC.indexOf('123.58.43.162') >= 0;
const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const argvWav = process.argv.slice(2).find(a => a.endsWith('.wav'));
const WAV = resolve(argvWav || '_fake_zh.wav');
if (!existsSync(WAV)) { console.log('WAV 不存在: ' + WAV); process.exit(2); }
console.log('测试地址: ' + URL_PUBLIC + (HEADED ? '  [有头模式]' : '  [headless]'));
console.log('假音频文件: ' + WAV);

let fails = 0;
function ok(cond, name, detail) {
    if (cond) { console.log('  PASS  ' + name); }
    else { fails++; console.log('  FAIL  ' + name + (detail ? '  -> ' + detail : '')); }
}

const b = await launchChrome({
    basePort: 9421, width: 1280, height: 900,
    headless: !HEADED,
    extraArgs: [
        '--use-fake-ui-for-media-stream',
        // 必须同时给 fake-device，否则 --use-file-for-fake-audio-capture 不生效，
        // 拿到的仍是真实麦克风（静音）→ 表现为 no-speech，会被误判成「识别坏了」。
        '--use-fake-device-for-media-stream',
        '--use-file-for-fake-audio-capture=' + WAV,
        '--autoplay-policy=no-user-gesture-required',
    ],
});

const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Network.enable', {}, sessionId);
if (NEED_AUTH) {
    await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);
}
await b.browser.send('Page.navigate', { url: URL_PUBLIC }, sessionId);
await sleep(4500);

async function ev(expr) {
    const r = await b.browser.send('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise: true }, sessionId);
    if (r.exceptionDetails) return { __err: JSON.stringify(r.exceptionDetails).slice(0, 300) };
    return r.result.value;
}

console.log('=== 1. 页面环境 ===');
const env = await ev(`(() => ({
    href: location.href,
    secure: window.isSecureContext,
    hasSR: !!window.SpeechRecognition,
    hasWebkitSR: !!window.webkitSpeechRecognition,
    hasMediaDevices: !!navigator.mediaDevices,
    hasGetUserMedia: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
    pageVoiceEngine: window.__voiceEngine || null,
    statusText: (document.getElementById('voice-status')||{}).textContent || null
}))()`);
console.log('  ' + JSON.stringify(env));

console.log('\n=== 2. 直接驱动 SpeechRecognition（收集完整事件） ===');
await ev(`(() => {
    window.__srlog = [];
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    window.__sr = null;
    if(!SR){ window.__srlog.push(['ctor','missing']); return 'no-ctor'; }
    var r = new SR();
    window.__sr = r;
    r.lang = 'zh-CN';
    r.interimResults = true;
    r.continuous = false;
    r.maxAlternatives = 3;
    ['start','audiostart','soundstart','speechstart','speechend','soundend','audioend','end','nomatch','error','result']
      .forEach(function(k){
          r['on'+k] = function(e){
              var rec = {ev:k, t:Date.now()};
              if(k==='error'){ rec.error = e.error; rec.message = e.message; }
              if(k==='result'){
                  rec.final = e.results[e.results.length-1].isFinal;
                  var alts=[];
                  for(var i=0;i<e.results.length;i++){
                      var R=e.results[i];
                      for(var j=0;j<R.length;j++){ alts.push(R[j].transcript); }
                  }
                  rec.text = alts.join('|');
              }
              window.__srlog.push(rec);
          };
      });
    try{ r.start(); window.__srlog.push(['start-called','ok']); }
    catch(err){ window.__srlog.push(['start-threw', String(err)]); }
    return 'started';
})()`);

for (let i = 0; i < 12; i++) {
    await sleep(2000);
    const done = await ev(`(() => {
        var l = window.__srlog || [];
        return l.some(function(x){ return x.ev==='end' || x.ev==='error'; });
    })()`);
    if (done) break;
}

const srlog = await ev(`window.__srlog || []`);
console.log('  事件序列:');
for (const e of srlog) {
    if (Array.isArray(e)) console.log('    [array] ' + e.join(' : '));
    else console.log('    ' + e.ev + (e.error ? ' error=' + e.error : '') +
        (e.text ? ' text=' + JSON.stringify(e.text) : '') +
        (e.final !== undefined ? ' final=' + e.final : ''));
}

const finalText = await ev(`(() => {
    var l = window.__srlog || [];
    var t = '';
    for (var i=0;i<l.length;i++){ if(l[i].ev==='result' && l[i].text) t = l[i].text; }
    return t;
})()`);
const hadError = await ev(`(() => {
    var l = window.__srlog || [];
    for (var i=0;i<l.length;i++){ if(l[i].ev==='error') return l[i].error; }
    return null;
})()`);

console.log('\n=== 3. 结论断言 ===');
ok(env.hasWebkitSR || env.hasSR, '公网页存在 SpeechRecognition 构造函数',
    'hasSR=' + env.hasSR + ' hasWebkit=' + env.hasWebkitSR);
ok(finalText && String(finalText).length > 0,
    '公网页拿到了真实识别文本', 'text=' + JSON.stringify(finalText) + ' error=' + hadError);
ok(String(finalText).indexOf('几点') >= 0,
    '识别文本与播放的语音（"现在几点了"）一致', 'text=' + JSON.stringify(finalText));

const out = {
    url: URL_PUBLIC,
    isSecureContext: env.secure,
    hasWebkitSR: env.hasWebkitSR,
    hasMediaDevices: env.hasMediaDevices,
    events: srlog,
    finalText: finalText,
    errorCode: hadError,
    at: new Date().toISOString(),
};
writeFileSync('evidence/week13/06_public_sr_probe.json', JSON.stringify(out, null, 2));

console.log('\n' + (fails === 0 ? '全部通过' : '失败 ' + fails + ' 项'));
await b.stop();
process.exit(fails === 0 ? 0 : 1);
