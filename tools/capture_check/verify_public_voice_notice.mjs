/**
 * verify_public_voice_notice.mjs -- 在**真实的公网地址**上核对语音提示的排版与措辞。
 *
 * 为什么不在本地模拟了事：
 *   本地模拟只能证明"给了这个返回值，页面会这样渲染"。公网还要经过
 *   nginx 反代 + /groups/<账号>/ 子路径 + miniweb 的模板改写，任何一环都可能不同。
 *   用户就是在公网页截的图，所以必须对公网真渲染一次。
 *
 * 【认证方式（踩过的坑，别再犯）】
 *   ✗ 把 user:pass 写进 URL：document.baseURI 会带凭据，浏览器禁止用带凭据的
 *     URL 构造 Request，页面里每个 fetch 都抛 TypeError —— 接口看起来全挂了，
 *     但那是测试方法造出来的假象。
 *   ✓ 用 CDP Network.setExtraHTTPHeaders 注入 Authorization: Basic，
 *     页面访问干净 URL。这与真实用户"浏览器登录后复用凭据"更接近。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';
import { writeFileSync } from 'node:fs';

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const BASE = 'http://123.58.43.162/groups/linsufan';

const b = await launchChrome({ basePort: 9397, width: 1440, height: 1000 });

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, sid);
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
await b.browser.send('Network.enable', {}, sessionId);
await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);

await b.browser.send('Page.navigate', { url: BASE + '/' }, sessionId);
await sleep(7000);

const loaded = await ev(sessionId, `(() => ({
    title: document.title,
    hasTab: !!document.querySelector('[data-tab="nlp"]'),
    baseHasCred: document.baseURI.indexOf('@') >= 0,
}))()`);
console.log('   页面加载: ' + JSON.stringify(loaded));
ok(loaded.hasTab === true, '公网页加载成功（找到「自然语言助手」标签）', JSON.stringify(loaded));
ok(loaded.baseHasCred === false, '页面 URL 不含凭据（认证走请求头，不是 URL）');

/* miniweb 会把模板里的 '/api/' 改写成 'api/'，这里顺手证一下改写确实生效 */
const pathCheck = await ev(sessionId, `(async () => {
    const seen = [];
    const real = window.fetch;
    window.fetch = function(u){ seen.push(String(u)); return real.apply(window, arguments); };
    await ASR.probe();
    window.fetch = real;
    return { seen };
})()`);
ok(pathCheck.seen.every(p => !p.startsWith('/')), '页面实际请求是相对路径（miniweb 子路径改写生效）', JSON.stringify(pathCheck.seen));

await ev(sessionId, `(() => { try{ switchTab('nlp'); }catch(e){ return 'fail:'+e; } return true; })()`);
await sleep(1200);

const info = await ev(sessionId, `(() => {
    const el = document.getElementById('voice-status');
    const vb = document.getElementById('voice-btn');
    if(!el) return { __missing: true };
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const lh = parseFloat(cs.lineHeight) || 0;
    const kids = [...el.children].map(c => ({ tag: c.tagName, top: Math.round(c.getBoundingClientRect().top) }));
    return {
        text: el.textContent.replace(/\\s+/g,' ').trim(),
        display: cs.display,
        height: Math.round(r.height),
        lines: lh ? Math.round(r.height / lh) : 0,
        tops: [...new Set(kids.map(k => k.top))],
        btnDisabled: !!vb.disabled,
        btnTitle: vb.title,
        available: (typeof ASR !== 'undefined') ? ASR.available : 'no-obj',
        reason: (typeof ASR !== 'undefined' && ASR.detail) ? ASR.detail.reason : null,
        egress: (typeof ASR !== 'undefined' && ASR.detail) ? ASR.detail.egress : null,
        total: (document.getElementById('total-records')||{}).textContent,
        connState: (document.getElementById('connection-state')||{}).textContent,
    };
})()`);
console.log('   ' + JSON.stringify(info));

console.log('=== 公网页语音提示断言 ===');
ok(info.__missing !== true, '找得到 #voice-status');
ok(info.available === false, '公网页如实探测到本机 ASR 不可用');
ok(info.reason === 'public-deployment', 'reason=public-deployment（后端新字段公网已生效）', String(info.reason));
ok(info.egress === 'blocked-by-platform', '同时回报 egress=blocked-by-platform');
ok(info.display === 'block', '容器 display=block（flex 排版 bug 已修）', String(info.display));
ok(info.lines >= 2, '提示至少 2 行（长句正常换行）', 'lines=' + info.lines + ' height=' + info.height);
ok(info.tops.length >= 2, '子元素分布在多行（不再横向摊开）', JSON.stringify(info.tops));
ok(info.text.indexOf('public deployment') < 0, '可见文字不含原始英文技术串');
ok(info.text.indexOf('公网演示版') >= 0, '明确说明这是公网演示版');
ok(info.text.indexOf('127.0.0.1:5000') >= 0, '给出本机地址');
/* 2026-12-11 改：上一版断言「按钮必须禁用」，那是错的 ——
 * 禁用会把浏览器识别一起堵死，而用户能用的正是它。
 * 现在断言：按钮必须保持可点，并说明会改用浏览器识别。 */
ok(info.text.indexOf('浏览器语音识别') >= 0, '说明会改用浏览器语音识别');
ok(info.btnDisabled === false, '麦克风按钮保持可点（没有把浏览器识别堵死）', 'disabled=' + info.btnDisabled);
/* 防止"修提示把数据弄坏"：公网仪表盘必须仍有真实数据 */
ok(info.connState && info.connState.indexOf('READY') >= 0, '公网仪表盘仍是 READY', String(info.connState));
ok(Number(info.total) > 0, '公网仍有真实记录数（不是 0）', String(info.total));

const shot = await b.browser.send('Page.captureScreenshot', { format: 'png' }, sessionId);
writeFileSync('evidence/week13/02_voice_notice_public_live.png', Buffer.from(shot.data, 'base64'));
console.log('   截图: evidence/week13/02_voice_notice_public_live.png');

console.log(`\n==== 汇总: ${fails === 0 ? '全部通过' : fails + ' 项失败'} ====`);
process.exit(fails === 0 ? 0 : 1);
