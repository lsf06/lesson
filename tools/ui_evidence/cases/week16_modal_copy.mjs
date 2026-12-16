/**
 * 第16周改动验证：主动询问弹窗文案改版后是否正常渲染
 *
 * 背景：第16周两轮之间只改一处，本次选「弹窗文案」（理由见 evidence/week16/ROUND2_CHANGE_20261215.md）。
 * 这个用例只做一件事：证明改完的文案在真实 Chrome 里能正常显示、不溢出、
 * 且文案描述的行为与后端实际行为一致。
 *
 * ⚠️ 口径：
 *   - 弹窗由页面函数 showProactiveInquiry() 直接调起，**不是**真实低置信度推理触发；
 *   - 未改任何后端逻辑、未改冷却时长（冷却仍是前端 localStorage 60s，见 index.html）；
 *   - 本用例写库（preference / record_user_action），只跑在临时库 5016 上。
 */

export const uiCase = {
  id: 'week16_modal_copy',
  week: 'week16',
  title: '第16周 改动验证：弹窗文案改版后渲染正常、与后端行为一致',
  evidenceSubdir: 'week16',
  server: { dir: 'week13_14_15_edge_inference', port: 5016 },
  meta: {
    '改动内容': '_showProactiveModal() 的标题/正文/按钮文案；未改逻辑、未改冷却时长',
    '弹窗来源': '调用页面 showProactiveInquiry(resultId) 渲染，非真实低置信度推理触发',
    '会改库': '会写 user_preferences 与 vision_results.user_action（仅临时库）',
  },

  async run({ page, rec, server, http }) {
    // ── 0. 确认页面上有弹窗函数 ──
    // 每次跑用唯一 result_id：上一轮写下的 event_ignore_* 是**永久**偏好，
    // 复用同一个 id 会被 check_preference 拦住、弹窗根本不出现（这正是去重生效的证明）。
    const RID = 900000 + (Date.now() % 90000);
    rec.step('本次使用的 result_id（每次唯一）', String(RID));

    await page.goto(server.base + '/');
    await new Promise(r => setTimeout(r, 1200));

    const hasFn = await page.evaluate('typeof showProactiveInquiry === "function"');
    rec.assert('页面存在 showProactiveInquiry()', hasFn === true, { hasFn });
    if (!hasFn) return;

    // ── 1. 触发弹窗 ──
    await page.evaluate('showProactiveInquiry(' + RID + ')');
    await new Promise(r => setTimeout(r, 900));

    const info = await page.evaluate(`(function(){
      var ov = document.getElementById('proactive-overlay');
      if (!ov) return { exists: false };
      var m = ov.querySelector('.proactive-modal');
      if (!m) return { exists: false, reason: 'no .proactive-modal' };
      var r = m.getBoundingClientRect();
      return {
        exists: true,
        title: (m.querySelector('h3') && m.querySelector('h3').innerText || '').trim(),
        paragraphs: Array.prototype.map.call(m.querySelectorAll('p'), function(p){ return (p.innerText||'').trim(); }),
        buttons: Array.prototype.map.call(ov.querySelectorAll('button'), function(b){ return { id: b.id, text: (b.innerText||'').trim() }; }),
        rect: { w: Math.round(r.width), h: Math.round(r.height), top: Math.round(r.top), left: Math.round(r.left) },
        viewport: { w: window.innerWidth, h: window.innerHeight },
        innerOverflow: m.scrollHeight > m.clientHeight + 1
      };
    })()`);

    rec.assert('弹窗正常渲染', info.exists, { exists: info.exists, title: info.title });
    if (!info.exists) return;

    // ── 2. 文案检查 ──
    rec.assert('标题改为「这张画面看不清」', /这张画面看不清/.test(info.title || ''), { title: info.title });

    const ids = (info.buttons || []).map(b => b.id);
    rec.assert('4 个按钮 id 未变（未破坏既有选择器）',
      ['btn-pro-retake', 'btn-pro-snooze30', 'btn-pro-snooze300', 'btn-pro-ignore'].every(x => ids.includes(x)),
      { ids });

    const texts = (info.buttons || []).map(b => b.text);
    rec.assert('「重拍」改为「重新拍一张」', texts.some(t => /重新拍一张/.test(t)), { texts });
    rec.assert('「忽略」改为「这张以后不用问了」', texts.some(t => /这张以后不用问了/.test(t)), { texts });
    rec.assert('两个「稍后」写明时长', texts.some(t => /30秒/.test(t)) && texts.some(t => /5分钟/.test(t)), { texts });

    const body = (info.paragraphs || []).join(' ');
    rec.assert('说明了「这张以后不用问了」是永久、 「稍后」有时限',
      /这张画面不再问你/.test(body) && /会再问一次/.test(body), { body });
    // 正文与按钮必须同一个说法，不能一处「这次先跳过」一处「这张以后不用问了」
    rec.assert('正文按钮用词一致（无「这次先跳过」残留）',
      !/这次先跳过/.test(body), { body });

    // ── 3. 布局检查（文案变长最容易出问题的地方）──
    const inViewport = info.rect.h > 0 && info.rect.top >= 0 &&
      info.rect.top + info.rect.h <= info.viewport.h + 1 &&
      info.rect.left >= 0 && info.rect.left + info.rect.w <= info.viewport.w + 1;
    rec.assert('弹窗未超出视口', inViewport, { rect: info.rect, viewport: info.viewport });
    rec.assert('弹窗内部无滚动条（文案未撑破容器）', info.innerOverflow === false, { innerOverflow: info.innerOverflow });

    // 按钮排版：4 个按钮应排成整齐的 2×2（两行、每行两个），不能出现"一个独占一行 + 三个歪斜换行"
    const layout = await page.evaluate(`(function(){
      var ov = document.getElementById('proactive-overlay');
      var bs = Array.prototype.slice.call(ov.querySelectorAll('.proactive-btns button'));
      var tops = bs.map(function(b){ return Math.round(b.getBoundingClientRect().top); });
      var widths = bs.map(function(b){ return Math.round(b.getBoundingClientRect().width); });
      var uniqTops = tops.filter(function(v,i){ return tops.indexOf(v) === i; });
      return { count: bs.length, tops: tops, rows: uniqTops.length, widths: widths,
               sameWidth: widths.every(function(w){ return Math.abs(w - widths[0]) <= 2; }) };
    })()`);
    rec.assert('4 个按钮排成整齐两行（2×2）', layout.count === 4 && layout.rows === 2, layout);
    rec.assert('同列按钮等宽（未出现长短不齐）', layout.sameWidth === true, layout);

    // ── 4. 文案与后端行为一致 ──
    // 先截图：等一下点「忽略」会关掉弹窗，之后拍不到文案
    const rel = await rec.shot(page, '01_modal_new_copy.png');
    rec.assert('已截图留证（弹窗仍打开时）', !!rel, { file: rel });

    const sn = await http.post(server.base + '/api/preference', {
      key: 'event_snooze_' + RID, value: 'snooze', duration: 30,
    });
    const snChk = await http.get(server.base + '/api/check_preference?key=event_snooze_' + RID);
    rec.assert('「稍后」写入后当下有效（有期限）',
      sn.json?.success === true && snChk.json?.preference_exists === true,
      { write: sn.json, check: snChk.json });

    // 2026-12-16 改：原断言直接 POST /api/record_user_action 再查 event_ignore_<result_id>。
    // 第12周修 D1 后，record_user_action 只写 vision_results 不再写偏好，
    // 偏好统一由前端点按钮时 POST /api/preference 写 event_ignore_<event_key>。
    // 所以这里改为**点真实按钮**，验证用户操作后的实际落库结果（不再绕过 UI 直调内部接口）。
    // event_key 默认取 resultId（showProactiveInquiry 内 `eventKey || resultId`）。
    await page.evaluate(`document.getElementById('btn-pro-ignore').click()`);
    await new Promise(r => setTimeout(r, 800));

    const igChk = await http.get(server.base + '/api/check_preference?key=event_ignore_' + RID);
    const ovGone = await page.evaluate('!document.getElementById("proactive-overlay")');
    rec.assert('点「这张以后不用问了」后写入永久偏好且弹窗关闭',
      igChk.json?.preference_exists === true && ovGone === true,
      { check: igChk.json, overlayClosed: ovGone });

    // 证据：库内 expires_at（永久应为 null，限时应为时间串）
    const rows = await http.get(server.base + '/api/preferences');
    const prefs = (rows.json?.preferences || rows.json || []);
    rec.step('/api/preferences（含 expires_at）', JSON.stringify(prefs).slice(0, 800));

    // ── 5. 清理本次写入的偏好，不污染库 ──
    const reset = await http.post(server.base + '/api/preferences/reset', {});
    rec.assert('已清理本次写入的偏好（不污染主库历史）', reset.json?.success === true, { reset: reset.json });

    rec.note('本次只改前端弹窗文案；未改后端逻辑、未改冷却时长（仍是前端 localStorage 60s）');
  },
};