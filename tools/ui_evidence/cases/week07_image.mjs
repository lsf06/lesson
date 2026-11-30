/**
 * 第7周：图像采集页 —— 采集时间 / 本次 vs 历史 区分 / 失败态文案
 * 服务：week7_image_capture / 端口 5007
 *
 * 两段证据：
 *  A. 真实失败态：本机没有 ESP32，点「拍照」后服务端 30s 无新图 → 前端自动重试 2 次 → 总计约 95s 后进入失败态
 *  B. 渲染逻辑：用 CDP Fetch 域替换 /api/capture_image 的响应，验证「本次/历史缓存」两套文案分支
 *     （B 段响应是注入的，不是后端真实返回，报告里逐条标注）
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week07_image_capture',
  week: 'week7',
  title: '第7周 图像采集：采集时间 / 本次 vs 历史区分 / 失败态文案',
  evidenceSubdir: 'week07',
  server: { dir: 'week7_image_capture', port: 5007 },
  meta: {
    '设备条件': '本机没有 ESP32-CAM，真实路径最终必然失败（30s x 3 次轮询后超时）',
    'B 段说明': '本次/历史缓存两条分支的后端响应由 CDP Fetch 注入，仅用于验证前端渲染逻辑',
    '数据来源': '图像历史列表来自库内既有记录（2026-10-01 ~ 2026-11-02 批次），不是本次拍摄',
  },

  async run({ page, rec, server, http }) {
    await page.goto(server.base + '/');
    await page.waitForSelector('#capture-btn', { timeoutMs: 15000 });
    await page.click('.tab-btn[data-tab="camera"]');
    await page.waitFor('document.querySelector("#tab-camera").classList.contains("active")', { timeoutMs: 5000 });

    // ── A. 真实失败态（约 95s）──
    const t0 = Date.now();
    await page.click('#capture-btn');
    await page.waitFor('document.querySelector("#cam-status").innerText.indexOf("正在采集") >= 0', { timeoutMs: 8000, label: '采集进行中' });
    rec.step('点击「📷 拍照」', '页面进入 正在采集...');
    const shot1 = await page.screenshot(path.join(rec.outDir, '01_capturing.png'));
    rec.screenshots.push({ file: 'evidence/week07/01_capturing.png', bytes: shot1.bytes, at: new Date().toISOString() });
    const inProgress = await page.evaluate('(() => { const a = document.querySelector("#image-area"); return { text: a ? a.innerText : "", imgs: a ? a.querySelectorAll("img").length : -1 }; })()');
    rec.assert('点击后立即清空上一张图并提示「采集进行中」（反作弊：不拿旧图充新图）', /采集进行中/.test(inProgress.text) && inProgress.imgs === 0, JSON.stringify(inProgress));

    // 第一次 30s 超时后会进入前端自动重试
    await page.waitFor('document.querySelector("#cam-status").innerText.indexOf("重试") >= 0', { timeoutMs: 45000, label: '自动重试提示' });
    const retryText = ((await page.text('#cam-status')) || '').trim();
    rec.step('前端自动重试', '+' + Math.round((Date.now() - t0) / 1000) + 's: ' + retryText);
    rec.assert('首次超时后前端进入自动重试（不静默吞错）', /等待ESP32拍照重试/.test(retryText), retryText);
    const shot2 = await page.screenshot(path.join(rec.outDir, '02_retry.png'));
    rec.screenshots.push({ file: 'evidence/week07/02_retry.png', bytes: shot2.bytes, at: new Date().toISOString() });

    // 等最终失败（3 次 x 30s）
    await page.waitFor('!!document.querySelector("#image-area .capture-error")', { timeoutMs: 120000, intervalMs: 300, label: '最终失败态' });
    await page.waitFor('document.querySelector("#cam-badge").innerText.indexOf("失败") >= 0', { timeoutMs: 5000, label: '失败徽章' });
    const elapsed = Math.round((Date.now() - t0) / 1000);
    const failState = await page.evaluate('(() => ({ status: document.querySelector("#cam-status").innerText, badge: document.querySelector("#cam-badge").innerText, err: (document.querySelector("#image-area .capture-error") || {}).innerText || "", cls: (document.querySelector("#cam-status") || {}).className, area: document.querySelector("#image-area").innerText }))()');
    rec.step('真实失败态', elapsed + 's 后: ' + JSON.stringify(failState));
    rec.metric('点拍照→最终失败态 耗时', elapsed, 's', '3 次 x 30s 服务端轮询 + 2 次 2s 重试间隔');
    fs.writeFileSync(path.join(rec.outDir, 'failure_state.json'), JSON.stringify(failState, null, 2), 'utf8');
    rec.assert('失败态文案出现在图像区（.capture-error）', /no images|⚠️/.test(failState.err), failState.err);
    rec.assert('状态条显示 ❌ 失败文案', /^❌/.test(failState.status), failState.status);
    rec.assert('徽章变为「❌ 采集失败」', /采集失败/.test(failState.badge), failState.badge);
    rec.assert('失败态下图像区没有新图片（没有拿缓存冒充本次）', await page.count('#image-area img') === 0, 'img 数=' + (await page.count('#image-area img')));
    const shot3 = await page.screenshot(path.join(rec.outDir, '03_capture_failed.png'));
    rec.screenshots.push({ file: 'evidence/week07/03_capture_failed.png', bytes: shot3.bytes, at: new Date().toISOString() });

    // ── 采集时间 + 本次/历史（真实 DOM，来自 /api/image_history）──
    const histApi = await http.get(server.base + '/api/image_history');
    const histItems = (histApi.json && histApi.json.history) || [];
    rec.step('/api/image_history', 'status=' + histApi.status + ' 条数=' + histItems.length);
    rec.assert('/api/image_history 返回历史图片列表', histApi.status === 200 && histItems.length > 0, '条数=' + histItems.length);
    // 该列表只在「采集成功后」才由页面自己刷新，这里显式展开 <details> 并调用页面自身的 loadImageHistory()
    await page.evaluate('(() => { const d = document.getElementById("image-history-section"); if (d) d.open = true; if (typeof loadImageHistory === "function") loadImageHistory(); return true; })()');
    await page.waitFor('document.querySelectorAll("#camera-image-history-list .history-item").length > 0', { timeoutMs: 12000, label: '图像历史项渲染' });
    const histDom = await page.evaluate([
      '(() => [...document.querySelectorAll("#camera-image-history-list .history-item")].slice(0, 8).map((el) => ({',
      '  time: (el.querySelector(".h-time") || {}).innerText || "",',
      '  src: (el.querySelector(".h-src") || {}).innerText || "",',
      '  thumb: (el.querySelector("img") || {}).src || "",',
      '})))()',
    ].join('\n'));
    fs.writeFileSync(path.join(rec.outDir, 'history_dom.json'), JSON.stringify({ api: histItems.slice(0, 5), dom: histDom }, null, 2), 'utf8');
    rec.assert('图像历史列表显示「采集时间」（h-time 为日期时间）', histDom.length > 0 && histDom.every((h) => /^\d{4}-\d{2}-\d{2}/.test(h.time)), JSON.stringify(histDom.map((h) => h.time).slice(0, 4)));
    rec.assert('图像历史列表区分「本次/历史」来源（📷 实时 / 📁 预存（回放））', histDom.length > 0 && histDom.every((h) => /实时|预存/.test(h.src)), JSON.stringify(histDom.map((h) => h.src).slice(0, 4)));

    // ── B. 渲染分支（CDP 注入响应，非后端真实返回）──
    let injectedMode = 'none';
    const offIntercept = await page.enableInterception(['*/api/capture_image*'], async (p) => {
      if (injectedMode === 'replay') {
        return { code: 200, json: { success: true, image: '/static/captured/latest.jpg', source: 'precaptured' } };
      }
      if (injectedMode === 'cache') {
        return { code: 200, json: { success: false, source: 'recent_cache', image: '/static/captured/latest.jpg', captured_at: '2026-10-09 11:10:22', age_seconds: 4321.5 } };
      }
      return null;
    });

    injectedMode = 'replay';
    await page.click('#capture-btn');
    await page.waitFor('document.querySelector("#cam-badge").innerText.indexOf("预存") >= 0', { timeoutMs: 10000, label: '预存图片分支' });
    const replayState = await page.evaluate('(() => ({ badge: document.querySelector("#cam-badge").innerText, status: document.querySelector("#cam-status").innerText, srcBadge: (document.querySelector("#image-area .source-badge") || {}).innerText || "", imgs: document.querySelectorAll("#image-area img").length }))()');
    fs.writeFileSync(path.join(rec.outDir, 'injected_replay_state.json'), JSON.stringify(replayState, null, 2), 'utf8');
    rec.step('[注入] 预存图片分支', JSON.stringify(replayState));
    rec.assert('[注入响应] 非实时来源被明确标为「📁 预存图片（回放）」而不是实时拍摄', /预存图片（回放）/.test(replayState.badge) && /预存图片（回放）/.test(replayState.srcBadge), JSON.stringify(replayState));
    rec.assert('[注入响应] 状态条提示摄像头不可用（本次不是实时）', /摄像头不可用，使用预存图片/.test(replayState.status), replayState.status);
    rec.assert('[注入响应] 本次采集的图片确实进了图像区', replayState.imgs === 1, 'img 数=' + replayState.imgs);
    const shot4 = await page.screenshot(path.join(rec.outDir, '04_injected_precaptured.png'));
    rec.screenshots.push({ file: 'evidence/week07/04_injected_precaptured.png', bytes: shot4.bytes, at: new Date().toISOString() });

    injectedMode = 'cache';
    await page.click('#capture-btn');
    await page.waitFor('!!document.querySelector("#image-area .cache-warning")', { timeoutMs: 10000, label: '历史缓存分支' });
    const cacheState = await page.evaluate('(() => ({ badge: document.querySelector("#cam-badge").innerText, status: document.querySelector("#cam-status").innerText, warn: (document.querySelector("#image-area .cache-warning") || {}).innerText || "" }))()');
    fs.writeFileSync(path.join(rec.outDir, 'injected_cache_state.json'), JSON.stringify(cacheState, null, 2), 'utf8');
    rec.step('[注入] 历史缓存分支', JSON.stringify(cacheState));
    rec.assert('[注入响应] 历史缓存带「非本次实时拍摄」警示条', /非本次实时拍摄/.test(cacheState.warn), cacheState.warn);
    rec.assert('[注入响应] 警示条写出该图的采集时间（后端 captured_at）', /2026-10-09 11:10:22/.test(cacheState.warn), cacheState.warn);
    rec.assert('[注入响应] 缓存图不会被算作本次采集', /历史缓存/.test(cacheState.badge), cacheState.badge);
    const shot5 = await page.screenshot(path.join(rec.outDir, '05_injected_cache_warning.png'));
    rec.screenshots.push({ file: 'evidence/week07/05_injected_cache_warning.png', bytes: shot5.bytes, at: new Date().toISOString() });
    await offIntercept();

    // ── 控制台错误 ──
    rec.assert('全程无 JS 控制台错误', page.consoleErrors.length === 0, page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');
    rec.metric('资源加载 error 日志数（含预期内的 404，仅记录）', page.networkErrors.length, '条');

    rec.note('A 段是真实失败：服务端 30s 内没有收到 ESP32 上传的新图，前端重试 2 次后进入失败态，耗时约 ' + elapsed + 's。');
    rec.note('B 段两条文案分支的后端响应由 CDP Fetch 注入（source=precaptured / source=recent_cache），只证明前端渲染逻辑，不能证明后端真的产生过这两类响应。');
    rec.note('图像历史列表与缩略图来自库内 2026-10-01 ~ 2026-11-02 的既有批次，不是本次拍摄。');
  },
};
