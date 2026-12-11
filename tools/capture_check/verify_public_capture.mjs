/**
 * verify_public_capture.mjs —— 在真实公网页上按一次「📷 拍照」，看页面是否真出图。
 *
 * 背景：此前用 curl 打 `POST /api/capture_image`，在设备离线时等 45 s 后拿到
 * nginx 的 405 HTML 页面（不是应用返回的 JSON）。接口能通不等于用户点得动，
 * 所以这里必须**在页面里真按按钮**，从 DOM 上确认：
 *   1. 图片元素 src 变成 data:image/jpeg;base64,...（真的渲染出来了）
 *   2. 状态栏不再是「采集中」，说明请求有正常收尾
 *   3. 没有落到 mock 横幅（拍照不是模拟）
 *
 * 认证用 CDP 注入请求头，绝不把账号密码写进 URL。
 */
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const AUTH = 'Basic ' + Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const BASE = 'http://123.58.43.162/groups/linsufan';

const b = await launchChrome({ basePort: 9406, width: 1440, height: 1000 });

async function ev(sid, expression) {
    const r = await b.browser.send('Runtime.evaluate',
        { expression, returnByValue: true, awaitPromise: true, userGesture: true }, sid);
    if (r.exceptionDetails) return { __error: r.exceptionDetails.text };
    return r.result?.value;
}
let fails = 0;
const ok = (c, m, d = '') => {
    console.log((c ? '  PASS  ' : '  FAIL  ') + m + (c || !d ? '' : '  <- ' + d));
    if (!c) fails++;
};

const { targetId } = await b.browser.send('Target.createTarget', { url: 'about:blank' });
const { sessionId } = await b.browser.send('Target.attachToTarget', { targetId, flatten: true });
await b.browser.send('Page.enable', {}, sessionId);
await b.browser.send('Runtime.enable', {}, sessionId);
await b.browser.send('Network.enable', {}, sessionId);
await b.browser.send('Network.setExtraHTTPHeaders', { headers: { Authorization: AUTH } }, sessionId);

await b.browser.send('Page.navigate', { url: BASE + '/' }, sessionId);
await sleep(3500);

// 记录拍照接口的响应，避免只看 DOM 猜
await ev(sessionId, `(() => {
    window.__capResp = null;
    const _f = window.fetch;
    window.fetch = function(u, o){
        const p = _f.apply(this, arguments);
        if(String(u).indexOf('capture_image') >= 0){
            p.then(r => r.clone().json().then(j => { window.__capResp = {code:r.status, success:j.success, source:j.source, bytes:j.bytes, err:j.error}; }).catch(()=>{}));
        }
        return p;
    };
    return true;
})()`);

// 切到「图像」面板再点按钮
const clicked = await ev(sessionId, `(() => {
    if(typeof switchTab === 'function'){ switchTab('camera'); }
    const btn = document.getElementById('capture-btn');
    if(!btn) return {err:'no capture-btn'};
    btn.click();
    return {ok:true};
})()`);
ok(clicked && clicked.ok, '找到并点击了「📷 拍照」按钮', JSON.stringify(clicked));

// 等待出图（拍照链路实测 4 s 左右，给 30 s 余量）
let info = null;
for (let i = 0; i < 30; i++) {
    await sleep(1000);
    info = await ev(sessionId, `(() => {
        const img = document.getElementById('cam-img') || document.querySelector('#tab-camera img');
        const st  = document.getElementById('cam-status');
        return {
            srcHead: img ? String(img.src).slice(0, 40) : null,
            srcLen:  img ? String(img.src).length : 0,
            status:  st ? st.textContent.trim().slice(0, 60) : null,
            resp: window.__capResp
        };
    })()`);
    if (info && info.srcHead && info.srcHead.startsWith('data:image/jpeg')) break;
}

ok(!!info, '页面状态可读');
ok(info && String(info.srcHead).startsWith('data:image/jpeg'), '图片元素真的拿到了 JPEG data URL', JSON.stringify(info && info.srcHead));
ok(info && info.srcLen > 5000, '图片数据长度足够（不是空壳）', 'len=' + (info && info.srcLen));
ok(info && info.resp && info.resp.code === 200, '拍照接口返回 HTTP 200', JSON.stringify(info && info.resp));
ok(info && info.resp && info.resp.source === 'esp32_camera', '来源是 esp32_camera（真机拍的新图，不是缓存）', JSON.stringify(info && info.resp));
ok(info && info.resp && info.resp.bytes > 3000, '后端记录的图片字节数合理', 'bytes=' + (info && info.resp && info.resp.bytes));

const banner = await ev(sessionId, `(() => {
    const m = document.getElementById('mock-banner');
    return m ? { shown: m.style.display !== 'none', text: m.textContent.trim().slice(0,40) } : null;
})()`);
ok(banner && banner.shown === false, '拍照流程没有落到「模拟推理」横幅（拍照本身不是模拟）', JSON.stringify(banner));

const shot = await b.browser.send('Page.captureScreenshot', { format: 'png' }, sessionId);
const { writeFileSync } = await import('node:fs');
writeFileSync('evidence/week13/05_public_capture_click_20261211.png', Buffer.from(shot.data, 'base64'));
console.log('\n截图: evidence/week13/05_public_capture_click_20261211.png');
console.log(fails === 0 ? '\n全部通过' : `\n失败 ${fails} 项`);
await b.stop();
process.exit(fails === 0 ? 0 : 1);
