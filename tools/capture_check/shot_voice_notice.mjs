/**
 * shot_voice_notice.mjs -- 给「语音不可用」提示截图（用于核对排版与措辞）。
 *
 * 上一版截空了：clip 用的是视口坐标，而这个提示条在长页面底部，
 * 落在视口之外就截不到。这版改成「先滚到提示条，再整视口截图」，
 * 并且把元素的页面坐标一起打印出来核对。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';
import { writeFileSync } from 'node:fs';

const BASE = process.env.CONSOLE_BASE || 'http://127.0.0.1:5000';
const b = await launchChrome({ basePort: 9396, height: 1000, width: 1440 });

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', {
        expression, returnByValue: true, awaitPromise: true,
    }, sid);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.text };
    return r.result?.value;
}

const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);

const STUB = `(() => {
    const real = window.fetch;
    window.fetch = function(url){
        const u = String(url);
        if(u.indexOf('/api/asr_status') >= 0){
            return Promise.resolve(new Response(JSON.stringify({
                local_asr_available:false, reason:'public-deployment',
                vosk_installed:false, vosk_error:'public deployment has no local ASR (by design)',
                model_dir:'', model_dir_exists:false, model_loaded:false, load_error:null
            }), {status:200, headers:{'Content-Type':'application/json'}}));
        }
        return real.apply(window, arguments);
    };
})();`;

async function shoot(url, out, stub) {
    const { identifier } = await b.browser.send('Page.addScriptToEvaluateOnNewDocument', { source: stub || '' }, sessionId);
    await b.browser.send('Page.navigate', { url }, sessionId);
    await sleep(3000);
    /* 提示条在「自然语言助手」这个标签页里。不切过去它根本不在视口内，
     * 上一版就是这样截了一张空白图。 */
    await ev(sessionId, `(() => { try{ switchTab('nlp'); }catch(e){ return 'switchTab failed: '+e; } return true; })()`);
    await sleep(800);
    await ev(sessionId, `(() => {
        const el = document.getElementById('voice-status');
        if(el) el.scrollIntoView({block:'center'});
        return true;
    })()`);
    await sleep(600);
    const info = await ev(sessionId, `(() => {
        const el = document.getElementById('voice-status');
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        const panel = el.closest('.tab-panel, .panel, section, div[id^="tab-"]');
        return { top: Math.round(r.top), height: Math.round(r.height), display: cs.display,
                 text: el.textContent.replace(/\\s+/g,' ').trim().slice(0,140),
                 visible: r.width > 0 && r.height > 0,
                 panelClass: panel ? panel.className : null };
    })()`);
    console.log(out + ' -> ' + JSON.stringify(info));
    const shot = await b.browser.send('Page.captureScreenshot', { format: 'png' }, sessionId);
    writeFileSync(out, Buffer.from(shot.data, 'base64'));
    await b.browser.send('Page.removeScriptToEvaluateOnNewDocument', { identifier }, sessionId);
}

await shoot(BASE + '/?shot=public', 'evidence/week13/01_voice_notice_public.png', STUB);
await shoot(BASE + '/?shot=local', 'evidence/week13/01_voice_notice_local_ok.png', '');
process.exit(0);
