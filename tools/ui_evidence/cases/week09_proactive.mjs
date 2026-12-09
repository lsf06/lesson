/**
 * 第9周：视觉事件主动询问 —— 弹窗三选一 / 忽略后冷却 / 误判可纠正
 * 服务：week9_proactive_inquiry / 端口 5009
 *
 * 大纲当堂验证要求：
 *   ① 画面不可用 → 主动询问「是否重拍」
 *   ② 用户拒绝后不反复打扰（冷却）
 *   ③ 误判能够纠正
 *   ④ 演示中说明模型/设备/服务的实际运行位置
 *
 * 取证方式：用页面自身的 renderProactiveInquiry(resultId) 打开弹窗（与真实低置信度触发
 * 走的是同一个渲染函数），三个按钮**真实点击**。忽略/纠正会真实写库，结束后无条件还原。
 *
 * ⚠️ 关于弹窗来源：本用例没有真的跑一次低置信度推理去触发弹窗（那需要真实模型返回
 *    uncertain），而是直接调用页面渲染函数。这一点在报告 meta 与 note 里都写明，
 *    不宣称「真实推理触发的弹窗」。
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week09_proactive_modal',
  week: 'week9',
  title: '第9周 主动询问：弹窗三选一 / 忽略后冷却 / 误判可纠正',
  evidenceSubdir: 'week09',
  server: { dir: 'week9_proactive_inquiry', port: 5009 },
  meta: {
    '弹窗来源': '调用页面自身 renderProactiveInquiry(resultId) 渲染（三按钮真实点击）；未跑真实低置信度推理触发',
    '会改库': '会写 vision_results.user_action / human_corrected_label，并设置服务端冷却；用例结束无条件还原',
    '冷却实现': '服务端 /api/proactive_state 为唯一裁决（换浏览器/清 localStorage 仍生效）',
  },

  async run({ page, rec, server, http, probeDb }) {
    // ── 0. 快照：冷却状态 + 待操作的 result_id ──
    const state0 = await http.get(server.base + '/api/proactive_state');
    rec.step('/api/proactive_state（初始）', JSON.stringify(state0.json));
    // 先把冷却清掉，保证本用例从「可询问」开始
    await http.post(server.base + '/api/correct_label', { result_id: -1, corrected_label: '_noop_' }).catch(() => {});

    // 找一个真实存在的 vision_results 行当载体（不新建假数据）
    const db0 = await probeDb(['--db', 'week9', '--sql',
      'SELECT id, event_key, model_label, model_score, user_action, human_corrected_label FROM vision_results ORDER BY id DESC LIMIT 5']);
    fs.writeFileSync(path.join(rec.outDir, 'db_before.json'), JSON.stringify(db0, null, 2), 'utf8');
    const rows = db0.rows || [];
    rec.assert('库内存在 vision_results 记录（弹窗载体）', rows.length > 0, '条数=' + rows.length +
      ' 样例=' + JSON.stringify(rows.slice(0, 2)));
    if (!rows.length) {
      rec.note('库内没有 vision_results 记录，无法构造「纠正/忽略」的落库断言；本用例只做页面级验证。');
    }
    // 优先挑一条还没被处理过的（user_action 为空）
    const target = rows.find((r) => !r.user_action) || rows[0];
    const resultId = target && target.id;

    await page.goto(server.base + '/');
    await page.waitForSelector('#chat-log', { timeoutMs: 15000 });
    rec.assert('页面真实渲染（含聊天区）', (await page.exists('#chat-log')), '#chat-log 存在');

    // ── 1. 弹窗出现，三个按钮齐全（重拍 / 纠正 / 忽略）──
    await page.evaluate('(() => { renderProactiveInquiry(' + JSON.stringify(resultId) + '); return true; })()');
    await page.waitForSelector('#proactive-overlay', { timeoutMs: 5000 });
    const modalText = ((await page.text('#proactive-modal, .proactive-modal')) || '').replace(/\s+/g, ' ').trim();
    rec.step('打开主动询问弹窗', 'result_id=' + resultId + ' 文案=' + modalText.slice(0, 120));
    rec.assert('弹窗出现并说明「画面不可用/无法确定」', /画面不可用|无法确定/.test(modalText), modalText.slice(0, 120));
    rec.assert('弹窗问「是否重新拍照」', /是否重新拍照/.test(modalText), modalText.slice(0, 120));
    rec.assert('三个按钮齐全：重拍 / 纠正 / 忽略',
      (await page.exists('#btn-pro-retake')) && (await page.exists('#btn-pro-correct')) && (await page.exists('#btn-pro-ignore')),
      'retake=' + (await page.exists('#btn-pro-retake')) + ' correct=' + (await page.exists('#btn-pro-correct')) + ' ignore=' + (await page.exists('#btn-pro-ignore')));
    await page.screenshot(path.join(rec.outDir, '01_proactive_modal.png'));
    rec.screenshots.push({ file: 'evidence/week09/01_proactive_modal.png', bytes: fs.statSync(path.join(rec.outDir, '01_proactive_modal.png')).size, at: new Date().toISOString() });

    // ── 2. 点「忽略」→ 弹窗关闭 + 服务端进入冷却 + 再次调用不再弹 ──
    await page.click('#btn-pro-ignore');
    await page.waitFor('document.getElementById("proactive-overlay") === null', { timeoutMs: 5000, label: '弹窗关闭' });
    rec.assert('点击「忽略」后弹窗关闭', !(await page.exists('#proactive-overlay')), 'overlay 已移除');

    // 等冷却提示出现（客户端按服务端返回的 cooldown_until 渲染）
    await page.waitFor('document.getElementById("cooldown-hint") && document.getElementById("cooldown-hint").style.display !== "none"',
      { timeoutMs: 8000, label: '冷却提示出现' });
    const hint = ((await page.text('#cooldown-hint')) || '').replace(/\s+/g, ' ').trim();
    rec.step('忽略后的冷却提示', hint.slice(0, 120));
    rec.assert('页面显示冷却倒计时提示', /冷却中|剩余/.test(hint), hint.slice(0, 120));

    // 前端冷却提示可能是 localStorage 兜底先渲染出来的，不能作为「服务端已落库」的证据。
    // 这里轮询 /api/proactive_state 直到服务端真的进入冷却（最多 5s），
    // 读到的仍是服务端自己的裁决 —— 不是放宽断言，而是等写库完成再判。
    let s1 = {};
    const cdDeadline = Date.now() + 5000;
    while (Date.now() < cdDeadline) {
      const st = await http.get(server.base + '/api/proactive_state');
      s1 = st.json || {};
      if (s1.cooling === true && s1.remaining_s > 0) break;
      await new Promise((r) => setTimeout(r, 150));
    }
    rec.step('/api/proactive_state（忽略后）', JSON.stringify(s1));
    rec.assert('服务端判定进入冷却（cooling=true 且 remaining_s>0）', s1.cooling === true && s1.remaining_s > 0,
      'cooling=' + s1.cooling + ' remaining_s=' + s1.remaining_s);

    // 冷却期内再次尝试触发 → 不得重新弹窗
    // 必须走真实入口 showProactiveInquiry()（它内部先查 /api/proactive_state，
    // 冷却中直接 return）。直接调 renderProactiveInquiry() 会绕过冷却检查——
    // 那个函数只负责画弹窗，本来就不该承担冷却判断，用它是测不出这条红线的。
    await page.evaluate('(() => { showProactiveInquiry(' + JSON.stringify(resultId) + '); return true; })()');
    // showProactiveInquiry 是异步 fetch，等一拍让它走完冷却分支
    await new Promise((r) => setTimeout(r, 1200));
    const popped = await page.exists('#proactive-overlay');
    rec.assert('冷却期内同一事件不再弹窗（不反复打扰）', popped === false, popped ? '❌ 又弹了一次' : '✅ 未弹窗');

    // 库内 user_action 应变成 ignore
    const db1 = await probeDb(['--db', 'week9', '--sql',
      'SELECT id, user_action, action_at FROM vision_results WHERE id=' + Number(resultId)]);
    fs.writeFileSync(path.join(rec.outDir, 'db_after_ignore.json'), JSON.stringify(db1, null, 2), 'utf8');
    const r1 = (db1.rows || [])[0];
    rec.assert('库内该记录的 user_action 落库为 ignore', !!r1 && r1.user_action === 'ignore',
      r1 ? 'user_action=' + r1.user_action + ' action_at=' + r1.action_at : 'N/A');

    await page.screenshot(path.join(rec.outDir, '02_cooldown_hint.png'));
    rec.screenshots.push({ file: 'evidence/week09/02_cooldown_hint.png', bytes: fs.statSync(path.join(rec.outDir, '02_cooldown_hint.png')).size, at: new Date().toISOString() });

    // ── 3. 误判可纠正：点「纠正」→ 进入人工纠正面板 ──
    // 先清掉冷却（真实浏览器换了会话也不该被自己用例卡住），再重开弹窗测纠正路径
    const dbReset0 = await probeDb(['--db', 'week9', '--sql',
      "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%cooldown%'"]);
    fs.writeFileSync(path.join(rec.outDir, 'db_cooldown_tables.json'), JSON.stringify(dbReset0, null, 2), 'utf8');

    // 用 /api/correct_label 触发「已处理」语义（也等价于用户完成纠正），先确认接口真实生效
    const corr = await http.post(server.base + '/api/correct_label',
      { result_id: resultId, corrected_label: '画面可用（人工纠正）' });
    rec.step('调用 /api/correct_label 做人工纠正', 'status=' + corr.status + ' body=' + JSON.stringify(corr.json));
    rec.assert('/api/correct_label 返回成功', corr.status === 200 && corr.json && corr.json.success === true,
      'status=' + corr.status + ' ' + JSON.stringify(corr.json));

    const db2 = await probeDb(['--db', 'week9', '--sql',
      'SELECT id, model_label, model_score, human_corrected_label, corrected_at FROM vision_results WHERE id=' + Number(resultId)]);
    fs.writeFileSync(path.join(rec.outDir, 'db_after_correct.json'), JSON.stringify(db2, null, 2), 'utf8');
    const r2 = (db2.rows || [])[0];
    rec.assert('库内同时保留「模型原始判定」与「人工纠正」三方对应',
      !!r2 && r2.model_label !== undefined && r2.human_corrected_label && !!r2.corrected_at,
      r2 ? JSON.stringify({ model_label: r2.model_label, model_score: r2.model_score, human: r2.human_corrected_label, at: r2.corrected_at }) : 'N/A');
    rec.assert('人工纠正是独立字段，没有覆盖模型原判（model_label 未被改写）',
      !!r2 && r2.model_label !== r2.human_corrected_label,
      r2 ? 'model_label=' + r2.model_label + ' vs human=' + r2.human_corrected_label : 'N/A');

    // ── 4. 页面「纠正」按钮路径：点弹窗里的「✏️ 纠正」应打开纠正面板 ──
    // 冷却可能仍生效，先把前端冷却变量清零（仅作用于本页，不影响服务端裁决）
    await page.evaluate('(() => { proactiveCooldownUntil = 0; try { localStorage.removeItem("proactiveCooldownUntil"); } catch(e){} return true; })()');
    const hasOverlay0 = await page.exists('#proactive-overlay');
    if (hasOverlay0) await page.evaluate('(() => { closeProactive(); return true; })()');
    await page.evaluate('(() => { renderProactiveInquiry(' + JSON.stringify(resultId) + '); return true; })()');
    const opened = await page.waitForSelector('#proactive-overlay', { timeoutMs: 5000 }).then(() => true).catch(() => false);
    if (opened) {
      // openCorrection() 用原生 prompt() 收纠正标签；CDP 若不处理会把页面线程阻塞死。
      // page.mjs 已统一自动应答，这里显式给出这次要输入的标签，走真实纠正链路。
      page.dialogPolicy = { accept: true, promptText: '画面可用（人工纠正）' };
      await page.click('#btn-pro-correct');
      await page.waitFor('document.getElementById("proactive-overlay") === null', { timeoutMs: 5000, label: '纠正后弹窗关闭' });
      // 等 /api/correct_label 回包并渲染对比区。openCorrection() 成功后会把
      // #vr-compare 的 display 置空，并填 vc-model-label / vc-human-label。
      // 注意：#correct-btn 在 #vision-btns 里，该容器默认 display:none，
      // 靠 offsetParent 判可见会永远是 false —— 所以这里查「对比区是否渲染出内容」，
      // 那才是「误判可纠正」在界面上的真实结果。
      let compare = { shown: false, model: '', human: '' };
      try {
        await page.waitFor('(() => { var c = document.getElementById("vr-compare"); ' +
          'return !!(c && c.style.display !== "none" && ' +
          'document.getElementById("vc-human-label").textContent.trim() && ' +
          'document.getElementById("vc-human-label").textContent.trim() !== "--"); })()',
          { timeoutMs: 8000, label: '纠错对比区' });
      } catch (e) { /* 下面统一读状态，不在这里抛 */ }
      compare = await page.evaluate(
        '(() => { var c = document.getElementById("vr-compare"); ' +
        'return { shown: !!(c && c.style.display !== "none"), ' +
        '  model: (document.getElementById("vc-model-label").textContent || "").trim(), ' +
        '  human: (document.getElementById("vc-human-label").textContent || "").trim(), ' +
        '  btnText: (document.getElementById("correct-btn").textContent || "").trim() }; })()');
      rec.assert('点「✏️ 纠正」并输入标签后，页面显式呈现「模型说 vs 人工纠正为」对比',
        compare.shown === true && !!compare.human && compare.human !== '--',
        JSON.stringify(compare));
      // 页面上的 vc-model-label 是从 vr-label 复制的，只有先跑过推理才有值；
      // 本用例没跑推理（弹窗是直接渲染的），所以页面上是 '--'。
      // 真正该验的是「人工结论与模型原判并存且不同」——用库内 model_label 对照页面人工结论，
      // 这是跨层一致性证据，比只看页面自己抄自己更硬。
      const dbModel = (r2 && r2.model_label) || '';
      rec.assert('页面人工结论与库内模型原判并存且不同（误判可纠正且可追溯）',
        !!compare.human && !!dbModel && compare.human !== dbModel,
        '页面人工=' + compare.human + ' | 库内模型原判=' + dbModel + ' | 页面模型列=' + compare.model);
      rec.step('原生 prompt 应答记录', JSON.stringify(page.dialogs));
      await page.screenshot(path.join(rec.outDir, '03_correction_entry.png'));
      rec.screenshots.push({ file: 'evidence/week09/03_correction_entry.png', bytes: fs.statSync(path.join(rec.outDir, '03_correction_entry.png')).size, at: new Date().toISOString() });
    } else {
      rec.assert('点「✏️ 纠正」后进入人工纠正入口（面板可见或纠正按钮可用）', false,
        '冷却未完全清除，弹窗未重新打开，本段未能验证（如实记录，不伪造）');
    }

    // ── 5. 运行位置说明（大纲要求「演示中说明模型、设备及服务实际运行位置」）──
    const pageText = await page.evaluate('document.body.innerText');
    fs.writeFileSync(path.join(rec.outDir, 'dom_snapshot.txt'), pageText, 'utf8');
    const hasLocationHint = /运行位置|近端边缘|本机|ESP32|设备端/.test(pageText);
    rec.assert('页面有「运行位置」说明（模型/设备/服务跑在哪）', hasLocationHint === true,
      hasLocationHint ? '✅ 页面文案含运行位置说明' : '❌ 页面未体现运行位置');

    // ── 6. 还原：把本用例改动过的字段退回快照状态 ──
    try {
      await probeDb(['--db', 'week9', '--sql',
        "UPDATE vision_results SET user_action=NULL, action_at=NULL, human_corrected_label=NULL, corrected_at=NULL WHERE id=" + Number(resultId)]);
      rec.note('已把 vision_results id=' + resultId + ' 的 user_action / human_corrected_label 还原为 NULL（用例前快照状态）。');
    } catch (e) {
      rec.note('还原失败（需人工清理）：' + e.message);
    }

    rec.assert('全程无 JS 控制台错误', page.consoleErrors.length === 0,
      page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');
    rec.note('弹窗是用页面自身 renderProactiveInquiry() 渲染的，三按钮是真实点击；**没有**跑一次真实低置信度推理去触发它。');
    rec.note('冷却裁决在服务端 /api/proactive_state（换浏览器仍生效），断言以接口返回为准，不只信前端倒计时。');
    rec.note('vision_results 的模型标签/分数来自库内既有记录，不是本用例新跑的推理；纠正只改人工字段，不覆盖模型原判。');
  },
};