// 诊断「语音识别 not-allowed」：真开 Chrome，检查安全上下文与麦克风权限。
//
// 依顺序判断：
//   1. localhost / 127.0.0.1 打开 -> isSecureContext 应为 true（Chromium 把回环当安全）
//   2. 局域网 IP 打开 -> false（非回环的 http 不算安全上下文，麦克风被拒）
//   3. SpeechRecognition.start() 在未授权时的实际错误码
import { launchChrome, sleep } from '../ui_evidence/cdp.mjs';

const targets = [
  { name: '127.0.0.1（桌面图标的地址）', url: 'http://127.0.0.1:5000/' },
  { name: 'localhost', url: 'http://localhost:5000/' },
  { name: '局域网 IP 10.1.41.43', url: 'http://10.1.41.43:5000/' },
];

const b = await launchChrome({ basePort: 9344 });
const browser = b.browser;
try {
  // 新开一个标签页
  const { targetId } = await browser.send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await browser.send('Target.attachToTarget', { targetId, flatten: true });
  const send = (m, p) => browser.send(m, p, sessionId);
  await send('Runtime.enable');
  await send('Page.enable');

  for (const t of targets) {
    await send('Page.navigate', { url: t.url });
    await sleep(2000);

    const r = await send('Runtime.evaluate', {
      expression: `(async () => {
        const hasAPI = !!(window.SpeechRecognition || window.webkitSpeechRecognition);
        let perm = 'unknown';
        try { perm = (await navigator.permissions.query({name:'microphone'})).state; } catch(e) { perm = 'query-failed:'+e.name; }
        return JSON.stringify({
          href: location.href,
          secure: window.isSecureContext,
          speechAPI: hasAPI,
          mediaDevices: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
          micPermission: perm
        });
      })()`,
      awaitPromise: true, returnByValue: true,
    });
    let info = {};
    try { info = JSON.parse(r.result.value); } catch { info = { raw: r.result.value }; }

    console.log('\n=== ' + t.name + ' ===');
    console.log('  实际地址        : ' + info.href);
    console.log('  isSecureContext : ' + info.secure + (info.secure ? '' : '   <<< 不满足安全上下文，麦克风必被拒'));
    console.log('  有 SpeechRecognition : ' + info.speechAPI);
    console.log('  有 getUserMedia      : ' + info.mediaDevices);
    console.log('  麦克风权限      : ' + info.micPermission);
  }
} finally {
  try { await b.stop(); } catch { /* ignore */ }
}