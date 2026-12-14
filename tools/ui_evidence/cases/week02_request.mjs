/**
 * 第2周：点「采集一次最新数据」后的状态链（已提交 → 等待板子 → 超时/完成）
 * 服务：week2_request_collection / 端口 5002（库里没有板子完成的数据：本机没有 ESP32）
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week02_request_collection',
  week: 'week2',
  title: '第2周 采集请求状态链（已提交 / 设备接收 / 完成 或 超时）',
  evidenceSubdir: 'week02',
  server: { dir: 'week2_request_collection', port: 5002 },
  meta: {
    '设备条件': '本机没有连接 ESP32-S3-EYE，没有任何进程会 GET /api/pending_request，因此状态链预期停在「超时」',
    '数据来源': '请求行是本用例通过真实按钮点击新建的；页面其余数值来自库内既有数据（本次运行前库为空）',
  },

  async run({ page, rec, server, http, probeDb }) {
    await page.goto(server.base + '/');
    await page.waitForSelector('#chart canvas', { timeoutMs: 15000 });
    const bodyText = await page.evaluate('document.body.innerText');
    rec.assert('页面真实渲染（canvas + 可见文本）', (bodyText || '').trim().length > 200, 'innerText 长度=' + (bodyText || '').trim().length);

    // 探针：记录页面自己发出的采集请求与轮询响应（用于拿到完整 request_id）
    await page.evaluate([
      '(() => {',
      '  if (window.__reqProbe) return true;',
      '  window.__reqProbe = { collection: [], status: [], cancel: [] };',
      '  const orig = window.fetch;',
      '  window.fetch = function (input, init) {',
      '    const url = (typeof input === "string") ? input : ((input && input.url) || "");',
      '    const p = orig.apply(this, arguments);',
      '    try {',
      '      if (url.indexOf("/api/request_collection") >= 0) {',
      '        p.then((r) => r.clone().json()).then((j) => window.__reqProbe.collection.push({ url: url, at: performance.now(), json: j })).catch(() => {});',
      '      } else if (url.indexOf("/api/request_status/") >= 0) {',
      '        p.then((r) => r.clone().json()).then((j) => window.__reqProbe.status.push({ url: url, at: performance.now(), json: j })).catch(() => {});',
      '      }',
      '    } catch (e) { /* ignore */ }',
      '    return p;',
      '  };',
      '  return true;',
      '})()',
    ].join('\n'));

    // ── 1. 真实点击按钮 ──
    const t0 = Date.now();
    rec.step('点击 #req-btn', '真实 Input.dispatchMouseEvent');
    await page.click('#req-btn');

    // ── 2. 「已提交」态 ──
    await page.waitFor('document.getElementById("req-status").textContent.indexOf("已提交") >= 0', { timeoutMs: 8000, label: '已提交' });
    const tSubmitted = Date.now();
    const submittedText = ((await page.text('#req-status')) || '').trim();
    const submittedClass = await page.className('#req-status');
    rec.step('状态变为「已提交」', (tSubmitted - t0) + ' ms: ' + submittedText + ' [' + submittedClass + ']');
    rec.metric('点击→已提交 时延', tSubmitted - t0, 'ms');
    rec.assert('状态文案出现「已提交: <request_id 后 13 位>」', /^已提交: /.test(submittedText), submittedText);
    rec.assert('状态样式为 pending（等待板子）', /pending/.test(submittedClass || ''), 'class=' + submittedClass);
    await page.screenshot(path.join(rec.outDir, '01_submitted.png'));
    rec.screenshots.push({ file: 'evidence/week02/01_submitted.png', bytes: fs.statSync(path.join(rec.outDir, '01_submitted.png')).size, at: new Date().toISOString() });

    // ── 3. 完整 request_id 与 DOM 对齐 ──
    await page.waitFor('window.__reqProbe.collection.length > 0', { timeoutMs: 5000 });
    const probe = await page.evaluate('window.__reqProbe');
    const created = probe.collection[probe.collection.length - 1].json;
    const rid = created.request_id;
    rec.step('POST /api/request_collection 返回', JSON.stringify(created));
    rec.assert('后端返回新 request_id（PENDING）', !!rid && created.status === 'PENDING', 'request_id=' + rid + ' status=' + created.status);
    rec.assert('新 request_id 出现在 DOM 状态条里（后 13 位）', submittedText.indexOf(String(rid).slice(-13)) >= 0, 'DOM=' + submittedText + ' | 期望包含 ' + String(rid).slice(-13));

    // ── 4. 终态：完成 或 超时 ──
    // 口径说明（2026-12-14 核对）：本用例被测的是 week2 目录下**独立**服务，
    // 它的 REQUEST_TIMEOUT_S=5（week2_request_collection/server/app.py:59），所以 5s 就转 TIMEOUT。
    // 第13–15周合并服务的阈值是 40s（app.py:373），两者不是一个服务，别混用。
    // 这里把等待从 12s 放宽到 50s：只影响"最多等多久"，不改判定；以后两处阈值统一时不必再改用例。
    let finalText = '';
    try {
      await page.waitFor('/(完成|超时)/.test(document.getElementById("req-status").textContent)', { timeoutMs: 50000, intervalMs: 200, label: '终态' });
    } catch (e) { rec.step('等待终态超时', e.message); }
    finalText = ((await page.text('#req-status')) || '').trim();
    const finalClass = await page.className('#req-status');
    rec.step('状态终态', finalText + ' [' + finalClass + ']');
    await page.screenshot(path.join(rec.outDir, '02_final_state.png'));
    rec.screenshots.push({ file: 'evidence/week02/02_final_state.png', bytes: fs.statSync(path.join(rec.outDir, '02_final_state.png')).size, at: new Date().toISOString() });

    const done = /完成/.test(finalText);
    const timeout = /超时/.test(finalText);
    rec.assert('状态链走到终态（完成 或 超时），没有卡在等待', done || timeout, '终态=' + finalText);
    if (!done) {
      rec.assert('无设备时页面显示超时而非伪造成「完成」', timeout, finalText + ' (class=' + finalClass + ')');
      const lastStatus = probe.status.length ? probe.status[probe.status.length - 1].json : null;
      rec.assert('轮询接口返回的也是 PENDING/TIMEOUT（没有假的 COMPLETED）', !!lastStatus && /PENDING|TIMEOUT|RECEIVED/.test(String(lastStatus.status)), '最后一次 /api/request_status = ' + JSON.stringify(lastStatus));
    } else {
      rec.assert('页面显示完成且带 AX/AY/AZ 数值', /AX=/.test(finalText), finalText);
    }

    // ── 5. 落库核对：这条 request 在数据库里的真实状态 ──
    const db = await probeDb(['--db', 'week2', '--sql', 'SELECT request_id, status, created_at, completed_at FROM collection_requests ORDER BY created_at DESC, rowid DESC LIMIT 5']);
    fs.writeFileSync(path.join(rec.outDir, 'db_snapshot.json'), JSON.stringify(db, null, 2), 'utf8');
    const row = (db.rows || []).find((r) => r.request_id === rid);
    rec.assert('数据库里能查到本次请求行', !!row, row ? JSON.stringify(row) : '库里没有 ' + rid);
    rec.assert('该请求在库里没有 COMPLETED（本机无设备上报）', !!row && row.status !== 'COMPLETED', row ? 'db.status=' + row.status : 'N/A');
    rec.metric('点击→终态 总耗时', Date.now() - t0, 'ms', '终态=' + finalText);

    rec.assert('全程无 JS 控制台错误', page.consoleErrors.length === 0, page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');
    rec.note('本机没有 ESP32 在轮询 /api/pending_request，所以「设备接收」「完成」两态无法在真机条件下出现；页面如实显示「⏰ 超时」，这不是界面缺陷。');
    rec.note('数据库该行为 PENDING/TIMEOUT（见 db_snapshot.json），可以交叉证明页面没有伪造完成态。');
  },
};
