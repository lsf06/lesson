/**
 * verify_voice_notice_layout.mjs -- 验证「语音不可用」提示的排版与措辞。
 *
 * 为什么单独写这个：
 *   用户截了一张公网页的图，提示文字被摊成一条横向碎片
 *   （「请…入…过」散在两头），而且里面直接印着
 *   public deployment has no local ASR (by design) 这种开发者才懂的串。
 *   接口是对的不代表页面是对的 —— 这类问题只有真的渲染出来才看得见。
 *
 * 做法：不部署公网也能测。在页面里把 /api/asr_status 换成公网版的返回，
 *   重新加载，然后量 #voice-status 的实际几何：
 *     - computed display 必须是 block（flex 会把每个 <br> 当成横向子项）
 *     - 容器高度必须明显大于单行（说明真的换行了，没摊成一行）
 *     - 可见文字里不许出现原始英文技术串
 *     - 按钮必须被禁用，且 title 说明原因
 *   再验本机正常路径没被改坏（提示仍是待机、按钮可点）。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const BASE = process.env.CONSOLE_BASE || 'http://127.0.0.1:5000';
const b = await launchChrome({ basePort: 9395 });

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate', {
        expression, returnByValue: true, awaitPromise: true, userGesture: true,
    }, sid);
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

/* ── 1. 先看本机正常路径：提示应保持待机，按钮可点 ── */
await b.browser.send('Page.navigate', { url: BASE + '/' }, sessionId);
await sleep(2500);

console.log('=== 1. 本机正常路径（有 Vosk）===');
const local = await ev(sessionId, `(() => {
    const el = document.getElementById('voice-status');
    const vb = document.getElementById('voice-btn');
    return {
        text: el.textContent.trim(),
        display: getComputedStyle(el).display,
        btnDisabled: !!vb.disabled,
        available: ASR.available,
        reason: (ASR.detail || {}).reason,
    };
})()`);
console.log('   ' + JSON.stringify(local));
ok(local.available === true, '本机探测到 local_asr_available=true');
ok(local.reason === 'ok', 'reason 字段为 ok（新加的机器可读原因）', JSON.stringify(local.reason));
ok(local.btnDisabled === false, '本机页麦克风按钮可点（没被误禁用）');
ok(local.display === 'block', '提示容器 display=block（不再是 flex 横向排版）', local.display);

/* ── 2. 换成公网版的返回值，再看提示 ── */
console.log('=== 2. 模拟公网页（reason=public-deployment）===');
await ev(sessionId, `(() => {
    const real = window.fetch;
    window.fetch = function(url, opt){
        const u = String(url);
        if(u.indexOf('/api/asr_status') >= 0){
            return Promise.resolve(new Response(JSON.stringify({
                local_asr_available: false,
                reason: 'public-deployment',
                vosk_installed: false,
                vosk_error: 'public deployment has no local ASR (by design)',
                model_dir: '', model_dir_exists: false,
                model_loaded: false, load_error: null,
                note: '公网版不提供本机 ASR',
            }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        }
        return real.apply(window, arguments);
    };
    return true;
})()`);
await b.browser.send('Page.navigate', { url: BASE + '/?public_sim=1' }, sessionId);
await sleep(2500);
/* 导航会重建上下文，上面的 fetch 覆写失效，所以用 Page.addScriptToEvaluateOnNewDocument 再挂一次 */
await b.browser.send('Page.addScriptToEvaluateOnNewDocument', {
    source: `(() => {
        const real = window.fetch;
        window.fetch = function(url, opt){
            const u = String(url);
            if(u.indexOf('/api/asr_status') >= 0){
                return Promise.resolve(new Response(JSON.stringify({
                    local_asr_available: false,
                    reason: 'public-deployment',
                    vosk_installed: false,
                    vosk_error: 'public deployment has no local ASR (by design)',
                    model_dir: '', model_dir_exists: false,
                    model_loaded: false, load_error: null
                }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
            }
            return real.apply(window, arguments);
        };
    })();`,
}, sessionId);
await b.browser.send('Page.navigate', { url: BASE + '/?public_sim=2' }, sessionId);
await sleep(3000);

const pub = await ev(sessionId, `(() => {
    const el = document.getElementById('voice-status');
    const vb = document.getElementById('voice-btn');
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const text = el.textContent.replace(/\\s+/g, ' ').trim();
    // 数一下渲染出的行数：把容器高度除以行高，判断是否真的换行了
    const lh = parseFloat(cs.lineHeight) || 0;
    return {
        text,
        display: cs.display,
        height: Math.round(r.height),
        lineHeight: lh,
        lines: lh ? Math.round(r.height / lh) : 0,
        fontSize: cs.fontSize,
        btnDisabled: !!vb.disabled,
        btnTitle: vb.title,
        available: ASR.available,
        reason: (ASR.detail || {}).reason,
        hasHtml: el.innerHTML.indexOf('<br>') >= 0,
    };
})()`);
console.log('   ' + JSON.stringify(pub, null, 0));

ok(pub.available === false, '模拟公网返回值后 available=false');
ok(pub.reason === 'public-deployment', 'reason=public-deployment 被正确识别');
ok(pub.display === 'block', '公网提示容器 display=block', pub.display);
ok(pub.height > 40, '提示容器高度 > 40px（真的换了行，没摊成一行）', 'height=' + pub.height);
ok(pub.lines >= 2, '至少渲染出 2 行文字', 'lines=' + pub.lines + ' (height=' + pub.height + ', lh=' + pub.lineHeight + ')');
ok(pub.text.indexOf('public deployment') < 0, '可见文字里不再出现原始英文技术串');
ok(pub.text.indexOf('公网演示版') >= 0, '明确告诉用户「这一页是公网演示版」');
ok(pub.text.indexOf('127.0.0.1:5000') >= 0, '给出可执行建议：本机地址');
/* 2026-12-11 改：上一版这里断言「按钮必须被禁用」——那是错的。
 * 禁用等于把浏览器识别这条路一起关掉，而用户"以前插有线耳机能识别"走的正是它。
 * 正确行为：按钮保持可点，点了就退回浏览器识别。 */
ok(pub.text.indexOf('浏览器语音识别') >= 0, '说明会改用浏览器语音识别（不是"不能用"）');
ok(pub.btnDisabled === false, '麦克风按钮**保持可点**（不能把浏览器识别这条路堵死）', 'disabled=' + pub.btnDisabled);

/* ── 3. 关键：文字没有被横向摊开 ── */
console.log('=== 3. 排版细节（对比 flex 会出现的症状）===');
const geom = await ev(sessionId, `(() => {
    const el = document.getElementById('voice-status');
    const cs = getComputedStyle(el);
    const kids = [...el.children].map(c => {
        const r = c.getBoundingClientRect();
        return { tag: c.tagName, top: Math.round(r.top), left: Math.round(r.left), w: Math.round(r.width) };
    });
    return {
        whiteSpace: cs.whiteSpace,
        textAlign: cs.textAlign,
        // flex 下子项 top 全相同（同一行）；block 下 <br> 之后子项 top 会下移
        tops: [...new Set(kids.map(k => k.top))],
        kidCount: kids.length,
        kids: kids.slice(0, 8),
    };
})()`);
console.log('   ' + JSON.stringify(geom));

ok(geom.tops.length >= 2, '子元素 top 值不止一个（说明确实分了行，不是全部挤在一行）', JSON.stringify(geom.tops));

console.log(`\n==== 汇总: ${fails === 0 ? '全部通过' : fails + ' 项失败'} ====`);
await b.close?.();
process.exit(fails === 0 ? 0 : 1);
