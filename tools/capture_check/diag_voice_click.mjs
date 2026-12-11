/**
 * diag_voice_click.mjs -- 真的按一下麦克风按钮，看页面到底报什么。
 *
 * 为什么不能只看 isSecureContext：
 *   上一轮只查了 secure context，就断定"换成 127.0.0.1 就好了"。
 *   但用户的报错是 not-allowed，这**至少**有四种来源，只查一个条件就是猜：
 *     ① 非安全上下文（局域网 IP / http）
 *     ② 用户把地址栏麦克风图标点成了"阻止"
 *     ③ 系统层面没给浏览器麦克风权限
 *     ④ 浏览器是 Chromium 裸构建 / 缺少语音后端，API 存在但一调就拒
 *   这个脚本要的是**实测结果**：点下去之后 #voice-status 里到底写着什么字。
 *
 * 跑法：node tools/capture_check/diag_voice_click.mjs
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const TARGETS = [
    { label: '127.0.0.1', url: 'http://127.0.0.1:5000/' },
    { label: 'localhost', url: 'http://localhost:5000/' },
    { label: '局域网IP', url: 'http://10.1.41.43:5000/' },
];

const b = await launchChrome({ basePort: 9366 });

async function evalIn(sessionId, expression) {
    const r = await b.browser.send('Runtime.evaluate', {
        expression,
        returnByValue: true,
        awaitPromise: true,
        userGesture: true,   // 关键：没有用户手势，麦克风会直接被拒，测出来的东西是假的
    }, sessionId);
    if (r.exceptionDetails) {
        return { __error: r.exceptionDetails.text + ' :: ' + (r.exceptionDetails.exception?.description || '') };
    }
    return r.result?.value;
}

let failures = 0;
const results = [];

for (const t of TARGETS) {
    console.log('\n=== ' + t.label + '  ' + t.url + ' ===');
    const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });

    await b.browser.send('Page.enable', {}, sessionId);
    await b.browser.send('Runtime.enable', {}, sessionId);

    try {
        await b.browser.send('Page.navigate', { url: t.url }, sessionId);
    } catch (e) {
        console.log('  导航失败:', e.message);
        failures++;
        continue;
    }
    await sleep(2500);

    // 页面基础状态
    const base = await evalIn(sessionId, `(() => {
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        return {
            isSecureContext: window.isSecureContext,
            hasSpeechRecognition: !!SR,
            hasGetUserMedia: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
            host: location.host,
            ua: navigator.userAgent,
            hasVoiceBtn: !!document.getElementById('voice-btn'),
            hasVoiceStatus: !!document.getElementById('voice-status'),
        };
    })()`);

    if (base && base.__error) {
        console.log('  取值失败:', base.__error);
        failures++;
        continue;
    }
    console.log('  isSecureContext  :', base.isSecureContext);
    console.log('  SpeechRecognition:', base.hasSpeechRecognition);
    console.log('  getUserMedia     :', base.hasGetUserMedia);
    console.log('  按钮存在          :', base.hasVoiceBtn);

    // 真按一下：走 onmousedown -> startVoice()
    const clicked = await evalIn(sessionId, `(() => {
        const btn = document.getElementById('voice-btn');
        if (!btn) return { ok: false, why: 'no button' };
        btn.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
        return { ok: true };
    })()`);
    if (!clicked?.ok) {
        console.log('  点不到按钮:', clicked?.why);
        failures++;
        continue;
    }

    // 等状态稳定（安全上下文守卫是同步的；SpeechRecognition 的 onerror 是异步的）
    await sleep(3000);

    const status = await evalIn(sessionId, `(() => {
        const el = document.getElementById('voice-status');
        return el ? { cls: el.className, text: (el.textContent || '').trim() } : null;
    })()`);

    console.log('  状态 class       :', status?.cls);
    console.log('  状态文字         :', JSON.stringify(status?.text));

    // 判定：是不是我们新加的守卫在起作用
    const text = status?.text || '';
    let verdict;
    if (!base.isSecureContext) {
        verdict = text.includes('安全上下文')
            ? 'PASS  非安全上下文，守卫已给出可操作指引'
            : 'FAIL  非安全上下文但页面没提示（守卫没生效）';
    } else {
        if (text.includes('安全上下文')) {
            verdict = 'FAIL  是安全上下文却被守卫拦住了（守卫条件写错）';
        } else if (text.includes('not-allowed') && text.includes('排查')) {
            verdict = 'PASS  安全上下文，走了 not-allowed 三因排查提示';
        } else if (text.includes('识别结果')) {
            verdict = 'PASS  识别成功（本机麦克风可用）';
        } else {
            verdict = 'INFO  其他状态: ' + text.slice(0, 80);
        }
    }
    const bad = verdict.startsWith('FAIL');
    if (bad) failures++;
    console.log('  判定             :', verdict);

    results.push({ target: t.label, isSecureContext: base.isSecureContext, statusText: text, verdict });

    try { await b.browser.send('Target.closeTarget', { targetId }); } catch { /* ignore */ }
}

await b.stop();

console.log('\n==== 汇总 ====');
for (const r of results) {
    console.log(' ' + (r.verdict.startsWith('FAIL') ? '✗' : '✓') + ' ' + r.target +
        '  secure=' + r.isSecureContext + '  -> ' + JSON.stringify(r.statusText.slice(0, 60)));
}
console.log(failures === 0 ? '\n全部符合预期（failures=0）' : '\n有 ' + failures + ' 项不符合预期');
process.exit(failures === 0 ? 0 : 1);