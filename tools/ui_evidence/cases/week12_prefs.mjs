/**
 * 第12周：用户偏好 —— 可改 / 可恢复默认 / DOM 体现版本与状态
 * 服务：week12_feedback_preferences / 端口 5012
 *
 * 写偏好的真实 UI 路径是「主动询问弹窗」里的 ⏰ 稍后 / ❌ 忽略 按钮；
 * 本用例用页面自身的 _showProactiveModal() 打开弹窗（没有接真实低置信度推理），
 * 然后真实点击按钮写入偏好。这一点在报告里标注。
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week12_preferences',
  week: 'week12',
  title: '第12周 偏好设置：可修改 / 可恢复默认 / 版本与状态可见',
  evidenceSubdir: 'week12',
  server: { dir: 'week12_feedback_preferences', port: 5012 },
  meta: {
    '弹窗来源': '用页面自身的 _showProactiveModal(resultId, eventId) 打开（未接真实低置信度推理链路），按钮点击是真实的',
    '会改库': '会写入 user_preferences（写入后立刻点「恢复默认」清空；库为 .gitignore 的运行时文件）',
    '数据来源': '偏好面板初始内容为上次运行残留的偏好行（键名随上次操作而变，不固定）',
    '已修用例缺陷': '2026-12-09：原调用 _showProactiveModal(900001) 少传第二个参数 eventId，导致真实写入的键是 ' +
                    'event_snooze_undefined，而断言去找 event_snooze_900001，必然超时。已改为传两个参数。',
  },

  async run({ page, rec, server, http, probeDb }) {
    const prefs0 = await http.get(server.base + '/api/preferences');
    rec.step('/api/preferences（初始）', 'version=' + (prefs0.json && prefs0.json.config_version) + ' 条数=' + ((prefs0.json && prefs0.json.preferences) || []).length);

    await page.goto(server.base + '/');
    await page.waitForSelector('#prefs-toggle-btn', { timeoutMs: 15000 });
    // 2026-12-16 修 D3：偏好面板不再藏在「交互上下文」标签里，仪表盘上直接点页头按钮即可打开
    const activeBefore = await page.evaluate('document.querySelector(".tab-page.active").id');
    await page.click('#prefs-toggle-btn');
    await page.waitFor('getComputedStyle(document.getElementById("prefs-panel")).display !== "none"', { timeoutMs: 5000, label: '偏好抽屉打开' });
    await page.waitForSelector('#prefs-version', { timeoutMs: 5000 });
    const ver0Text = ((await page.text('#prefs-version')) || '').trim();
    const list0 = ((await page.text('#prefs-list')) || '').trim();
    rec.step('偏好面板初始状态', '初始标签=' + activeBefore + ' 版本=' + ver0Text + ' | 列表=' + list0.replace(/\n/g, ' / ').slice(0, 200));
    rec.assert('偏好面板在任何标签页都可见并显示配置版本（v数字）', /^v\d+$/.test(ver0Text) && activeBefore === 'tab-dashboard', 'prefs-version=' + ver0Text + ' active=' + activeBefore);
    // 切到其他标签后抽屉仍然打开（固定浮层，不随标签页隐藏）
    await page.click('.tab-btn[data-tab="context"]');
    await page.waitFor('document.querySelector("#tab-context").classList.contains("active")', { timeoutMs: 5000 });
    const stillOpen = await page.evaluate('getComputedStyle(document.getElementById("prefs-panel")).display !== "none"');
    rec.assert('切换标签页后偏好面板仍保持打开', stillOpen, 'stillOpen=' + stillOpen);
    const ver0 = parseInt(ver0Text.replace('v', ''), 10);
    await page.screenshot(path.join(rec.outDir, '01_prefs_initial.png'));
    rec.screenshots.push({ file: 'evidence/week12/01_prefs_initial.png', bytes: fs.statSync(path.join(rec.outDir, '01_prefs_initial.png')).size, at: new Date().toISOString() });

    // ── 1. 改偏好：走真实弹窗按钮 ──
    // 注意 _showProactiveModal(resultId, eventId) 是两参数：真实链路 showProactiveInquiry()
    // 会传 eventId = eventKey || resultId，弹窗里的偏好键是 'event_snooze_' + eventId。
    // 2026-12-09 修：原用例只传了 resultId，eventId 为 undefined，键被写成
    // event_snooze_undefined（服务端日志实证：Preference set: event_snooze_undefined=snooze ver=4），
    // 断言却找 event_snooze_900001，于是必然超时。这是用例调用错，不是产品缺陷。
    await page.evaluate('(() => { _showProactiveModal(900001, 900001); return true; })()');
    await page.waitForSelector('#proactive-overlay', { timeoutMs: 5000 });
    rec.step('打开主动询问弹窗', '#proactive-overlay 出现');
    await page.click('#btn-pro-snooze30');
    await page.waitFor('document.getElementById("proactive-overlay") === null', { timeoutMs: 5000, label: '弹窗关闭' });
    const toast = ((await page.text('#prefs-toast')) || '').trim();
    rec.step('点击「⏰ 稍后(30s)」', 'toast=' + toast);
    rec.assert('点击后出现「本次偏好已记录（30秒）」提示', /偏好已记录/.test(toast), toast);
    // 2026-12-16 修 D4：toast 固定在视口、6 秒不消失（原 3 秒且藏在隐藏标签里）
    await new Promise((r) => setTimeout(r, 3500));
    const toastStill = await page.evaluate('(() => { var t = document.getElementById("prefs-toast"); return t ? getComputedStyle(t).display !== "none" && String(t.innerText || "").trim() : ""; })()');
    rec.assert('toast 在 3.5 秒后仍可见，且固定在视口（position:fixed）而不是藏在偏好面板里', /偏好已记录/.test(toastStill) && !(await page.evaluate('!!document.getElementById("prefs-panel").contains(document.getElementById("prefs-toast"))')), 'after3.5s=' + toastStill);

    // 偏好面板 3s 自动刷新
    await page.waitFor('document.querySelector("#prefs-list").innerText.indexOf("event_snooze_900001") >= 0', { timeoutMs: 10000, label: '偏好列表出现新行' });
    const list1 = ((await page.text('#prefs-list')) || '').trim();
    const ver1Text = ((await page.text('#prefs-version')) || '').trim();
    const ver1 = parseInt(ver1Text.replace('v', ''), 10);
    fs.writeFileSync(path.join(rec.outDir, 'prefs_after_set.txt'), 'toast: ' + toast + '\nversion: ' + ver1Text + '\nlist:\n' + list1, 'utf8');
    rec.step('偏好写入后的面板', '版本=' + ver1Text + ' | 列表=' + list1.replace(/\n/g, ' / ').slice(0, 300));
    rec.assert('偏好列表出现新键 event_snooze_900001', /event_snooze_900001/.test(list1), list1.replace(/\n/g, ' / ').slice(0, 200));
    rec.assert('列表显示该偏好的过期时间（30 秒后过期）', /过期:/.test(list1), list1.replace(/\n/g, ' / ').slice(0, 200));
    rec.assert('配置版本号递增（写偏好会 +1）', Number.isFinite(ver1) && ver1 > ver0, ver0Text + ' -> ' + ver1Text);
    const api1 = await http.get(server.base + '/api/preferences');
    rec.assert('后端 /api/preferences 与 DOM 版本一致', !!(api1.json && api1.json.config_version === ver1), 'API=' + (api1.json && api1.json.config_version) + ' DOM=' + ver1);
    await page.screenshot(path.join(rec.outDir, '02_prefs_after_set.png'));
    rec.screenshots.push({ file: 'evidence/week12/02_prefs_after_set.png', bytes: fs.statSync(path.join(rec.outDir, '02_prefs_after_set.png')).size, at: new Date().toISOString() });

    // ── 2. 恢复默认：真实点击按钮 ──
    await page.click('#prefs-reset-btn');
    await page.waitFor('document.querySelector("#prefs-toast").innerText.indexOf("恢复默认") >= 0', { timeoutMs: 8000, label: '恢复默认 toast' });
    const toast2 = ((await page.text('#prefs-toast')) || '').trim();
    await page.waitFor('document.querySelector("#prefs-list").innerText.indexOf("event_snooze_900001") < 0', { timeoutMs: 12000, label: '新键被清除' });
    const list2 = ((await page.text('#prefs-list')) || '').trim();
    const ver2Text = ((await page.text('#prefs-version')) || '').trim();
    const ver2 = parseInt(ver2Text.replace('v', ''), 10);
    rec.step('点击「🔄 恢复默认」', 'toast=' + toast2 + ' 版本=' + ver2Text + ' 列表=' + list2);
    fs.writeFileSync(path.join(rec.outDir, 'prefs_after_reset.txt'), 'toast: ' + toast2 + '\nversion: ' + ver2Text + '\nlist:\n' + list2, 'utf8');
    rec.assert('点击「恢复默认」后提示「已恢复默认」', /恢复默认/.test(toast2), toast2);
    rec.assert('恢复默认后该偏好被清除（列表不再含 event_snooze_900001）', !/event_snooze_900001/.test(list2), list2.replace(/\n/g, ' / '));
    rec.assert('列表只剩 _RESET_ 标记行（后端 reset 会写一条内部标记，页面把它也显示成一条偏好；不是缺陷但不美观）', /_RESET_/.test(list2) || /暂无偏好记录/.test(list2), list2.replace(/\n/g, ' / '));
    rec.assert('恢复默认后版本号继续递增', Number.isFinite(ver2) && ver2 > ver1, ver1Text + ' -> ' + ver2Text);
    await page.screenshot(path.join(rec.outDir, '03_prefs_after_reset.png'));
    rec.screenshots.push({ file: 'evidence/week12/03_prefs_after_reset.png', bytes: fs.statSync(path.join(rec.outDir, '03_prefs_after_reset.png')).size, at: new Date().toISOString() });

    // ── 3. 落库核对 ──
    const db = await probeDb(['--db', 'week12', '--sql', 'SELECT id, preference_key, preference_value, config_version, expires_at FROM user_preferences ORDER BY id DESC LIMIT 6']);
    fs.writeFileSync(path.join(rec.outDir, 'db_snapshot.json'), JSON.stringify(db, null, 2), 'utf8');
    rec.assert('库内只剩 _RESET_ 标记行（偏好已清空）', !!(db.rows && db.rows.length === 1 && db.rows[0].preference_key === '_RESET_'), JSON.stringify((db.rows || []).map((r) => r.preference_key)));

    rec.assert('全程无 JS 控制台错误', page.consoleErrors.length === 0, page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');
    rec.note('偏好写入走的是页面真实的「主动询问弹窗」按钮（⏰ 稍后(30s)），但弹窗是用页面自身 _showProactiveModal() 打开的，没有接真实低置信度推理链路。');
    rec.note('「恢复默认」是真实点击 #prefs-panel 里的按钮，走 POST /api/preferences/reset，版本号 +1 并在 DOM 体现。');
    rec.note('初始列表里的历史偏好行是之前运行留下的（键名随运行而变，不写死），本次「恢复默认」会把它们清掉（清空是预期的默认行为）。');
    rec.note('2026-12-09 用例修正：原用例调用 _showProactiveModal(900001) 时漏传 eventId，页面真实写入的键是 event_snooze_undefined（服务端日志可证），断言却在找 event_snooze_900001，属用例调用错误而非产品缺陷；改为 _showProactiveModal(900001, 900001) 后键名与断言一致。');
  },
};
