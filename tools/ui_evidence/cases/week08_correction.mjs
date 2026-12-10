/**
 * 第8周：人工纠正入口的**浏览器级**验证（2026-12-10 新增）
 * 服务：week8_vision_feedback / 端口 5008
 *
 * 为什么补这条
 * ------------
 * GAP 里写着「第8周 人工纠正 UI 未做浏览器级验证」。原实现用原生 `prompt()` 收标签，
 * 而早期取证工具没订阅 `Page.javascriptDialogOpening`，一调 prompt 页面就卡死
 * （第9周曾因此整个用例被 SIGTERM）。工具 2026-12-09 已修，所以现在可以真点。
 *
 * 这条用例要证的是大纲第8周「实现结构化结果解析、低分/未知反馈、重新采集和**人工纠正**；
 * 保留输入、结果和反馈三者对应」——重点是**三者对应**：
 *   输入（哪张图） / 结果（模型标签+分数） / 反馈（人工纠正标签+时间）
 * 三者都要能在库里对上，且**模型原判不能被覆盖**（否则就没法追溯误判）。
 *
 * 边界（不粉饰）
 * --------------
 * · 推理用的是**真实云端 VLM**（qwen3.8-max），走 `latest.jpg` 这张真实抓拍图；
 *   但这不是"我现场拍的新图"，是仓库里已有的真实抓拍（2026-11-30 由板子拍的）。
 * · 标签内容由用例给定（"画面模糊"），代表"人纠正成什么"，不代表模型一定错。
 * · 不校验模型判断对错——判对错需要人工标注基准，本仓库没有。
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week08_correction',
  week: 'week8',
  title: '第8周 人工纠正入口（浏览器真实点击 + 原生 prompt 应答 + 库内三方对应）',
  evidenceSubdir: 'week08',
  server: { dir: 'week8_vision_feedback', port: 5008 },
  meta: {
    '被测能力': '大纲第8周「人工纠正」+「保留输入、结果和反馈三者对应」',
    '被测入口': '页面 #infer-btn 真实点击 → 云端 VLM 推理 → #correct-btn 真实点击 → 原生 prompt 应答',
    '图片': 'server/static/captured/latest.jpg（2026-11-30 板子真实抓拍，不是伪造图）',
    '模型': 'qwen3.8-max（真实云端调用，非 mock；mock 时页面会显示橙色 MOCK 横幅，用例会断言横幅不出现）',
    '纠正标签': '用例指定「画面模糊」，仅代表人的更正，不代表模型判错',
    '拍照前置': '未接板子：拍照响应由 CDP Fetch 注入（source=precaptured）仅为渲染出推理按钮；注入图 = 推理真实读取的 latest.jpg，不宣称本次是实时拍摄',
    '未覆盖': '模型判断本身的对错（需人工标注基准，本仓库没有）；纠正后重新推理的对照',
  },

  async run({ page, rec, server, repoRoot, probeDb }) {
    // 只读查库：走 tools/ui_evidence/probe_db.py（子进程里只跑 SELECT，不碰写事务，
    // 避免和正在跑的 Flask 服务抢 SQLite 写锁——2026-12-10 本地踩过 database is locked）
    const q = async (sql) => {
      const r = await probeDb(['--db', 'week8', '--sql', sql]);
      return r.rows || [];
    };

    // ── 0. 打开页面，切到「图像采集」标签 ──
    await page.goto(server.base + '/');
    await page.waitForSelector('.tab-btn[data-tab="camera"]', { timeoutMs: 15000 });
    await page.click('.tab-btn[data-tab="camera"]');

    // 推理按钮在拍照成功前是隐藏的（vision-btns display:none）。本机没接板子，
    // 真实点拍照会走 30s x 3 次轮询后失败，按钮永远不出现（第7周用例 A 段已单独证过这条失败路径）。
    // 这里沿用第7周 B 段的做法：用 CDP Fetch 注入**拍照成功**的响应，只为把推理按钮渲染出来。
    // 注入的 image 指向的正是 /api/infer_image 真实读取的 latest.jpg —— 所以"输入"仍是同一张真实抓拍，
    // 不是另外造一张图。本用例不宣称这次拍照是实时拍摄，下面的断言会要求页面自报「预存图片（回放）」。
    let captureInjected = false;
    const offCapture = await page.enableInterception(['*/api/capture_image*'], async () => {
      captureInjected = true;
      return { code: 200, json: { success: true, image: 'static/captured/latest.jpg', source: 'precaptured' } };
    });
    await page.click('#capture-btn');
    await page.waitFor('(() => { const b = document.getElementById("vision-btns"); return b && b.style.display !== "none"; })()',
      { timeoutMs: 20000, intervalMs: 200, label: '推理按钮出现' });
    await offCapture();
    await page.waitForSelector('#infer-btn', { timeoutMs: 8000 });

    const captured = await page.evaluate(`(() => ({
      badge: (document.getElementById('cam-badge') || {}).textContent || '',
      status: (document.getElementById('cam-status') || {}).textContent || '',
      hasImg: !!document.querySelector('#image-area img'),
    }))()`);
    rec.step('拍照前置（[注入] 成功响应）', JSON.stringify(captured) + ' injected=' + captureInjected);
    rec.assert('[注入] 拍照成功分支把推理按钮放出来了（否则无法进入纠正流程）',
      captureInjected === true && (await page.exists('#infer-btn')) && (await page.exists('#correct-btn')),
      'injected=' + captureInjected);
    rec.assert('页面把注入的回放图明确标为「预存图片（回放）」而不是实时拍摄（不拿回放冒充实时）',
      /预存/.test(captured.badge) && /摄像头不可用/.test(captured.status),
      JSON.stringify(captured));

    // ── 1. 真实点击「推理」（真实云端 VLM，可能要几十秒）──
    const beforeRows = (await q('SELECT COUNT(*) AS c FROM vision_results'))[0].c;
    await page.click('#infer-btn');
    await page.waitFor('(() => { const b = document.getElementById("infer-btn"); return b && !b.disabled && /重新推理|推理$/.test(b.textContent); })()',
      { timeoutMs: 180000, intervalMs: 250, label: '真实 VLM 推理完成' });

    const shown = await page.evaluate(`(() => ({
      visible: (document.getElementById('vision-result') || {}).style ? document.getElementById('vision-result').style.display !== 'none' : false,
      label: (document.getElementById('vr-label') || {}).textContent || '',
      score: (document.getElementById('vr-score') || {}).textContent || '',
      version: (document.getElementById('vr-version') || {}).textContent || '',
      status: (document.getElementById('vr-status') || {}).textContent || '',
      mockBanner: (document.getElementById('mock-banner') || {}).style ? document.getElementById('mock-banner').style.display : 'n/a',
      compareShown: (document.getElementById('vr-compare') || {}).style ? document.getElementById('vr-compare').style.display !== 'none' : false,
    }))()`);

    rec.assert('推理结果区渲染出来了（标签/分数/版本/状态都有值）',
      shown.visible && shown.label !== '--' && /\d/.test(shown.score) && shown.version !== '--',
      JSON.stringify(shown));
    rec.assert('走的是**真实模型**而不是 mock（MOCK 横幅必须不出现）',
      shown.mockBanner === 'none' && shown.version !== 'MOCK-V1',
      'banner=' + shown.mockBanner + ' | version=' + shown.version);
    rec.assert('纠正前不显示「模型 vs 人工」对比区（还没有人工结论）',
      shown.compareShown === false, 'compareShown=' + shown.compareShown);

    // 库内新增一条真实推理记录
    const afterRows = (await q('SELECT COUNT(*) AS c FROM vision_results'))[0].c;
    rec.assert('库内新增一条真实推理记录（推理确实落库，不是只改页面）',
      afterRows === beforeRows + 1, beforeRows + ' -> ' + afterRows);

    const row = (await q(`SELECT id, image_path, model_label, model_score, model_version, status,
                          human_corrected_label, corrected_at, created_at
                   FROM vision_results ORDER BY id DESC LIMIT 1`))[0];
    rec.assert('库内记录含模型原判（标签+分数+版本+状态）',
      !!row.model_label && row.model_score !== null && !!row.model_version,
      JSON.stringify({ label: row.model_label, score: row.model_score, ver: row.model_version, status: row.status }));
    rec.assert('推理用的图片路径真实存在（输入可追溯）',
      !!row.image_path && fs.existsSync(row.image_path),
      row.image_path);
    rec.step('推理（真实云端 VLM）', JSON.stringify({
      label: shown.label, score: shown.score, version: shown.version, status: shown.status,
      result_id: row.id,
    }));

    // ── 2. 真实点击「人工纠正」→ 原生 prompt 自动应答 ──
    // page.mjs 已订阅 Page.javascriptDialogOpening，dialogPolicy.promptText 决定 prompt 返回值
    const HUMAN_LABEL = '画面模糊';
    page.dialogPolicy = { accept: true, promptText: HUMAN_LABEL };
    // 纠正成功后前端会**故意禁用**按钮并改成「✏️ 已纠正 ✓」防重复提交，
    // 所以等待条件是「disabled === true 且文案含已纠正」，不是 !disabled（2026-12-10 踩过）
    await page.click('#correct-btn');
    await page.waitFor('(() => { const b = document.getElementById("correct-btn"); return b && b.disabled && /已纠正/.test(b.textContent); })()',
      { timeoutMs: 20000, intervalMs: 150, label: '纠正保存完成' });

    rec.assert('纠正用了原生 prompt，且被工具正确应答（页面没被弹窗阻塞）',
      Array.isArray(page.dialogs) && page.dialogs.length >= 1 && page.dialogs.some((d) => d.type === 'prompt'),
      JSON.stringify((page.dialogs || []).map((d) => ({ type: d.type, accepted: d.accepted, text: d.promptText }))));
    const dlg = (page.dialogs || []).filter((d) => d.type === 'prompt').slice(-1)[0] || {};
    rec.assert('应答内容就是纠正标签（不是空串被当成取消）',
      dlg.promptText === HUMAN_LABEL, 'promptText=' + JSON.stringify(dlg.promptText));

    // ── 3. 三者对应：输入 / 结果 / 反馈 ──
    const after = (await q(`SELECT id, image_path, model_label, model_score, model_version, status,
                            human_corrected_label, corrected_at, created_at
                     FROM vision_results WHERE id=` + Number(row.id)))[0];
    rec.assert('反馈落库：human_corrected_label 与输入一致',
      after.human_corrected_label === HUMAN_LABEL,
      'db=' + JSON.stringify(after.human_corrected_label));
    rec.assert('反馈带时间戳 corrected_at（可追溯何时改的）',
      !!after.corrected_at, 'corrected_at=' + after.corrected_at);
    rec.assert('**模型原判未被覆盖**（model_label/model_score 与纠正前一致，误判才能被追溯）',
      after.model_label === row.model_label && after.model_score === row.model_score,
      'before=' + row.model_label + '/' + row.model_score + ' after=' + after.model_label + '/' + after.model_score);
    rec.assert('输入（图片路径）在同一条记录里没变——三方仍对应同一张图',
      after.image_path === row.image_path && after.created_at === row.created_at,
      after.image_path);

    // ── 4. 页面上的对比区：模型说 vs 人工纠正为 ──
    const cmp = await page.evaluate(`(() => ({
      shown: (document.getElementById('vr-compare') || {}).style ? document.getElementById('vr-compare').style.display !== 'none' : false,
      model: (document.getElementById('vc-model-label') || {}).textContent || '',
      score: (document.getElementById('vc-model-score') || {}).textContent || '',
      human: (document.getElementById('vc-human-label') || {}).textContent || '',
      btnText: (document.getElementById('correct-btn') || {}).textContent || '',
    }))()`);
    rec.assert('页面把「模型说」和「人工纠正为」并列展示（用户能看出这是纠正过的）',
      cmp.shown === true && !!cmp.model && cmp.human === HUMAN_LABEL,
      JSON.stringify(cmp));
    rec.assert('页面上的人工结论与库内模型原判不同（确实是纠正，不是原样复制）',
      !!cmp.model && cmp.human !== cmp.model,
      'model=' + cmp.model + ' human=' + cmp.human);
    rec.assert('纠正后按钮置为「已纠正 ✓」且禁用（防重复提交）',
      /已纠正/.test(cmp.btnText) && (await page.evaluate('document.getElementById("correct-btn").disabled')) === true,
      'btn=' + cmp.btnText);

    // ── 5. /api/vision_history 能读回纠正（不只是页面临时状态）──
    const hist = await page.evaluate(`(async () => {
      const r = await fetch('api/vision_history?limit=5');
      const d = await r.json();
      return d;
    })()`);
    const hit = (hist.history || []).find((h) => h.id === row.id) || {};
    rec.assert('/api/vision_history 能读回这条纠正（纠正不是只停留在前端）',
      hit.human_corrected_label === HUMAN_LABEL && hit.model_label === row.model_label,
      JSON.stringify({ id: hit.id, model: hit.model_label, human: hit.human_corrected_label }));

    await page.screenshot(path.join(rec.outDir, '05_correction_compare.png'));
    rec.screenshots.push({
      file: 'evidence/week08/05_correction_compare.png',
      bytes: fs.statSync(path.join(rec.outDir, '05_correction_compare.png')).size,
      at: new Date().toISOString(),
    });

    fs.writeFileSync(path.join(rec.outDir, 'correction_triple.json'), JSON.stringify({
      at: new Date().toISOString(),
      result_id: row.id,
      input: { image_path: row.image_path, exists: fs.existsSync(row.image_path), created_at: row.created_at },
      model_result: { label: row.model_label, score: row.model_score, version: row.model_version, status: row.status },
      human_feedback: { label: after.human_corrected_label, corrected_at: after.corrected_at },
      dialog: { type: dlg.type, accepted: dlg.accepted, promptText: dlg.promptText },
      page_compare: cmp,
      note: '三者（输入/模型结果/人工反馈）同属 vision_results 同一条记录；模型原判字段未被覆盖，所以误判可追溯。',
    }, null, 2), 'utf8');

    rec.note('推理是**真实云端 VLM**（qwen3.8-max）+ 仓库内真实抓拍图 latest.jpg，不是 mock、不是伪造图。');
    rec.note('纠正标签「画面模糊」由用例指定，只代表人的更正；用例不判断模型对错（那需要人工标注基准）。');
    rec.note('原生 prompt 能跑通，依赖 page.mjs 2026-12-09 修的 Page.javascriptDialogOpening 自动应答；否则页面会卡死。');
    rec.note('模型原判字段保持不变是本用例的关键断言：如果纠正覆盖了 model_label，误判就再也无法追溯。');
  },
};