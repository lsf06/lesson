/**
 * 截一张公网页「自然语言查询」面板的图，让人直接看到语音入口现在长什么样。
 * 同时把语音栏文字与文件入口是否可见写成 JSON，避免"看着像好了"。
 */
import { writeFileSync } from 'fs';
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const URL = process.argv[2] || 'http://123.58.43.162/groups/linsufan/';
const OUT = process.argv[3] || 'evidence/week13/09_public_voice_panel.png';
const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');

const b = await launchChrome({ basePort: 9435, width: 1440, height: 1000 });
const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Network.enable', {}, sessionId);
await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);
await b.browser.send('Page.navigate', { url: URL }, sessionId);
await sleep(4500);

async function ev(expr, awaitPromise = false) {
    const r = await b.browser.send('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise }, sessionId);
    if (r.exceptionDetails) return { __err: JSON.stringify(r.exceptionDetails).slice(0, 300) };
    return r.result.value;
}

// 切到「自然语言查询」所在的对话页
const tabs = await ev(`(() => {
    var out=[];
    document.querySelectorAll('[data-tab]').forEach(function(el){ out.push(el.getAttribute('data-tab')); });
    return out;
})()`);
console.log('可用 tab: ' + JSON.stringify(tabs));

const switched = await ev(`(() => {
    var cands=['tab-chat','tab-nlp','tab-assistant','tab-voice'];
    for(var i=0;i<cands.length;i++){
        var el=document.querySelector('[data-tab="'+cands[i]+'"]');
        if(el){ el.click(); return cands[i]; }
    }
    var nodes=[].slice.call(document.querySelectorAll('[data-tab]'));
    for(var j=0;j<nodes.length;j++){
        if((nodes[j].textContent||'').indexOf('自然语言')>=0 ||
           (nodes[j].textContent||'').indexOf('助手')>=0 ||
           (nodes[j].textContent||'').indexOf('查询')>=0){ nodes[j].click(); return nodes[j].getAttribute('data-tab'); }
    }
    return null;
})()`);
console.log('切换 tab: ' + switched);
await sleep(1500);

const info = await ev(`(() => {
    var vs=document.getElementById('voice-status');
    var row=document.querySelector('.asr-file-row');
    var a=document.getElementById('asr-file-link');
    var r=row? row.getBoundingClientRect():null;
    return {
        statusText: vs? vs.textContent.replace(/\\s+/g,' ').trim():null,
        statusLines: vs? Math.round(vs.getBoundingClientRect().height / 24):null,
        fileRowVisible: !!(r && r.height>0),
        fileRowTop: r? Math.round(r.top):null,
        fileLink: a? a.textContent.trim():null,
        voiceBtnDisabled: (document.getElementById('voice-btn')||{}).disabled
    };
})()`);
console.log('页面信息: ' + JSON.stringify(info));

// 滚到语音栏可见位置
await ev(`(() => {
    var el=document.getElementById('voice-status') || document.querySelector('.asr-file-row');
    if(el) el.scrollIntoView({block:'center'});
    return true;
})()`);
await sleep(800);

const shot = await b.browser.send('Page.captureScreenshot', { format: 'png' }, sessionId);
writeFileSync(OUT, Buffer.from(shot.data, 'base64'));
writeFileSync('evidence/week13/09_public_voice_panel.json', JSON.stringify({
    url: URL, tabs: tabs, switched: switched, info: info, at: new Date().toISOString(),
}, null, 2));
console.log('截图: ' + OUT);
await b.stop();
process.exit(0);
