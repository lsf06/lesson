/**
 * 第11周：三层上下文 —— 原始观测 / 派生状态 / 交互决策，证据来源与规则版本
 * 服务：week11_context_engine / 端口 5011
 *
 * 大纲当堂验证要求：
 *   ① 摄像头遮挡不被解释为「危险」
 *   ② 陈旧坐标不被包装成「当前位置」
 *   ③ 模型推断与观测明确区分
 *   ④ 冲突/缺失输入有可解释回复与追问
 *   ⑤ 保留证据来源、更新时间、规则版本
 *
 * 只读取证：不调用 /api/simulate_no_fix，不改库。库内 gps 是「无有效解」演示态，
 * 正好覆盖「无有效解 != 故障」「陈旧坐标不冒充当前位置」两条红线。
 *
 * 2026-12-09 说明（为什么断言按 {failed, no_fix} 判定，而不是写死 no_fix）：
 *   库内 gps.status 当前是 'failed'，不是 'no_fix'。已查明这是**历史残留**，不是缺陷：
 *   commit 872df4f（2026-10-29 15:32）之前的 /api/simulate_no_fix 写的就是 'failed'，
 *   之后才改成 'no_fix'——但只改了代码，库里那行旧值（obs=2026-10-10T09:14:26）没迁移。
 *   已在服务端副本（_local_scratch，已删）上实测：
 *     调 POST /api/simulate_no_fix → 库内变成 status='no_fix' 且 previous_value 保留旧坐标；
 *     把副本强行改回 status='failed' → /api/context 仍然把「当前位置」列入 uncertain_items、
 *     reason 写「无有效解，非故障」、position_trustworthy=false、全文无「危险」。
 *   即 app.py:1626 `elif gps.get('status') in ('failed','no_fix')` 对两种状态同等处理，红线成立。
 *   所以断言按大纲红线「不得解释为设备故障」判定，而不是绑定某个具体状态字符串——
 *   绑定字符串会让用例因为一行历史数据变红，那是假失败，不是真缺陷。
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week11_context_layers',
  week: 'week11',
  title: '第11周 三层上下文：原始/派生/决策 + 证据来源 + 规则版本',
  evidenceSubdir: 'week11',
  server: { dir: 'week11_context_engine', port: 5011 },
  meta: {
    '数据来源': '库内既有 source_states（gps 为「无有效解」演示态 + 回放坐标；camera 为历史批次）',
    '是否改库': '否（只读；未调用 /api/simulate_no_fix）',
    '三层口径': '原始观测=各源 latest_value + 自身观测时间；派生状态=由原始算出的 is_moving 等；交互决策=known_facts/uncertain_items/question',
    'gps 状态说明': '库内为 failed（2026-10-29 改代码前的历史残留，非当前代码产物）；断言按红线判定 {failed,no_fix} 同等处理',
  },

  async run({ page, rec, server, http, probeDb }) {
    // ── 0. 接口层：三层结构齐全 ──
    const api = await http.get(server.base + '/api/context');
    const d = api.json || {};
    fs.writeFileSync(path.join(rec.outDir, 'w11_context.json'), JSON.stringify(d, null, 2), 'utf8');
    rec.step('/api/context', 'status=' + api.status + ' keys=' + JSON.stringify(Object.keys(d)));
    rec.assert('/api/context 返回成功', api.status === 200 && d.success === true, 'status=' + api.status + ' success=' + d.success);
    rec.assert('返回三层结构：raw_observations / derived_states / interaction',
      !!d.raw_observations && !!d.derived_states && !!d.interaction,
      'raw=' + !!d.raw_observations + ' derived=' + !!d.derived_states + ' interaction=' + !!d.interaction);
    rec.assert('规则版本号存在（可追溯是哪版规则给的结论）', !!(d.interaction && d.interaction.rule_version),
      'rule_version=' + (d.interaction && d.interaction.rule_version));

    // ── 1. 第一层：原始观测带自身时间，不是 now ──
    const raw = d.raw_observations || {};
    const rawKeys = Object.keys(raw);
    rec.assert('原始观测至少 4 个源（sensor/network/camera/gps）', rawKeys.length >= 4, '源=' + JSON.stringify(rawKeys));
    const gpsRaw = raw.gps || {};
    // 红线口径：无有效解要么 no_fix，要么历史残留的 failed；两种都不得被当作「有定位」
    rec.assert('gps 原始观测处于「无有效解」态（no_fix 或历史残留 failed，均非 success）',
      gpsRaw.status === 'no_fix' || gpsRaw.status === 'failed',
      'status=' + gpsRaw.status + '（当前库内值，见下方落库核对）');
    rec.assert('每个源都带 observation_time（原始观测时间，不用接收时间冒充）',
      rawKeys.every((k) => raw[k].observation_time !== undefined),
      JSON.stringify(rawKeys.map((k) => [k, raw[k].observation_time])));
    rec.assert('每个源都带 age_seconds（数据年龄可计算）',
      rawKeys.every((k) => raw[k].age_seconds !== undefined),
      JSON.stringify(rawKeys.map((k) => [k, raw[k].age_seconds])));

    // ── 2. 第二层：派生状态写明「由原始算出」，且带加速度量级这类可核对的中间量 ──
    const dv = d.derived_states || {};
    rec.step('派生状态', JSON.stringify(dv).slice(0, 400));
    rec.assert('派生状态含 is_moving（由加速度幅值判定）', dv.is_moving !== undefined, 'is_moving=' + dv.is_moving);
    rec.assert('派生状态含 accel_magnitude（判定依据可核对，不是黑箱结论）',
      dv.accel_magnitude !== undefined, 'accel_magnitude=' + dv.accel_magnitude);
    rec.assert('派生状态区分 position_trustworthy（位置是否可信）',
      dv.position_trustworthy !== undefined, 'position_trustworthy=' + dv.position_trustworthy);

    // ── 3. 第三层：已知事实带来源，规则推断与观测区分开 ──
    const it = d.interaction || {};
    const facts = it.known_facts || [];
    const uncertain = it.uncertain_items || [];
    rec.step('已知事实', JSON.stringify(facts).slice(0, 400));
    rec.step('待确认项', JSON.stringify(uncertain).slice(0, 400));
    rec.assert('已知事实非空且每条都带 source（证据来源）',
      facts.length > 0 && facts.every((f) => !!f.source),
      JSON.stringify(facts.map((f) => [f.fact, f.source])));
    rec.assert('已知事实带 observed_at（更新时间）',
      facts.every((f) => !!f.observed_at),
      JSON.stringify(facts.map((f) => f.observed_at)));
    rec.assert('规则推断被标注为「规则推断」（模型/规则推断与观测明确区分）',
      facts.some((f) => /规则推断/.test(f.source)),
      JSON.stringify(facts.map((f) => f.source)));

    // ── 4. 红线：陈旧坐标不冒充当前位置；遮挡不解释为危险 ──
    const uncertainItems = uncertain.map((u) => u.item);
    rec.assert('GPS 无有效解 → 列入「待确认」而不是直接断言当前位置',
      uncertainItems.some((i) => /位置/.test(i)),
      JSON.stringify(uncertain));
    const gpsUncertain = uncertain.find((u) => /位置/.test(u.item)) || {};
    rec.assert('GPS 无有效解的原因写明「非故障」（不写成设备故障）',
      /非故障/.test(gpsUncertain.reason || ''),
      'reason=' + gpsUncertain.reason);

    const allText = JSON.stringify(d);
    rec.assert('没有把遮挡/画面不可用解释成「危险」',
      !/危险/.test(allText),
      /危险/.test(allText) ? '❌ 出现「危险」字样' : '✅ 全文无「危险」推断');
    rec.assert('没有把回放坐标包装成「当前位置」（位置进了待确认）',
      uncertainItems.some((i) => /位置/.test(i)) && !/当前位置\s*[:：]\s*31\./.test(allText),
      '位置在待确认项中；回放坐标未被当作当前定位');

    // ── 5. 追问句：有缺口时必须明确问出来 ──
    rec.assert('存在待确认项时生成追问句（不是默默给个结论）',
      !!it.question && /需要确认|需要我/.test(it.question),
      'question=' + it.question);

    // ── 6. 页面层：三层都渲染出来，来源标签可见 ──
    await page.goto(server.base + '/');
    await page.waitForSelector('#context-grid', { timeoutMs: 15000 });
    await page.click('.tab-btn[data-tab="context"]');
    await page.waitFor('document.querySelector("#tab-context").classList.contains("active")', { timeoutMs: 5000 });
    await page.waitFor('document.querySelectorAll("#context-grid .context-block").length >= 3',
      { timeoutMs: 10000, label: '三个上下文块' });

    const blocks = await page.evaluate([
      '(() => [...document.querySelectorAll("#context-grid .context-block")].map((b) => ({',
      '  title: ((b.querySelector("h3") || {}).innerText || "").trim(),',
      '  text: b.innerText.replace(/\\s+/g, " ").trim(),',
      '  sources: [...b.querySelectorAll(".context-fact-source")].map((s) => s.innerText.trim()),',
      '  inferred: b.querySelectorAll(".context-fact-source.inferred").length,',
      '})))()',
    ].join('\n'));
    fs.writeFileSync(path.join(rec.outDir, 'context_blocks.json'), JSON.stringify(blocks, null, 2), 'utf8');
    rec.step('页面三个块', JSON.stringify(blocks.map((b) => b.title)));

    rec.assert('页面渲染出三个块：原始观测 / 已知事实 / 待确认信息',
      blocks.length >= 3 &&
      blocks.some((b) => /原始观测/.test(b.title)) &&
      blocks.some((b) => /已知事实/.test(b.title)) &&
      blocks.some((b) => /待确认/.test(b.title)),
      JSON.stringify(blocks.map((b) => b.title)));

    const factBlock = blocks.find((b) => /已知事实/.test(b.title)) || {};
    rec.assert('页面上「证据来源」标签可见（每条事实后面有来源小标签）',
      (factBlock.sources || []).length > 0,
      JSON.stringify(factBlock.sources));
    rec.assert('页面上「规则推断」来源用了不同于观测的样式（.inferred）',
      factBlock.inferred > 0,
      'inferred 标签数=' + factBlock.inferred);

    const uncertainBlock = blocks.find((b) => /待确认/.test(b.title)) || {};
    rec.assert('页面待确认块显示 GPS 无有效解且标注非故障',
      /位置/.test(uncertainBlock.text || '') && /非故障/.test(uncertainBlock.text || ''),
      (uncertainBlock.text || '').slice(0, 200));

    // 追问句在页面上要能看到
    const pageText = await page.evaluate('document.body.innerText');
    fs.writeFileSync(path.join(rec.outDir, 'dom_snapshot.txt'), pageText, 'utf8');
    rec.assert('页面显示追问句（需要确认…）', /需要确认|需要我/.test(pageText),
      (pageText.match(/需要确认[^\n]{0,60}/) || [''])[0]);

    await page.screenshot(path.join(rec.outDir, '01_context_three_layers.png'));
    rec.screenshots.push({ file: 'evidence/week11/01_context_three_layers.png', bytes: fs.statSync(path.join(rec.outDir, '01_context_three_layers.png')).size, at: new Date().toISOString() });

    // ── 7. 落库核对：DOM 的说法与库里一致 ──
    const db = await probeDb(['--db', 'week11', '--sql',
      'SELECT source_name, status, latest_value, last_observation_time FROM source_states ORDER BY source_name']);
    fs.writeFileSync(path.join(rec.outDir, 'db_snapshot.json'), JSON.stringify(db, null, 2), 'utf8');
    const dbGps = (db.rows || []).find((r) => r.source_name === 'gps');
    rec.assert('库内 gps 行与接口状态一致，且不是 success（无有效解未被伪装成有定位）',
      !!dbGps && dbGps.status === gpsRaw.status && dbGps.status !== 'success',
      dbGps ? 'db=' + dbGps.status + ' api=' + gpsRaw.status + ' obs=' + dbGps.last_observation_time : 'N/A');
    rec.step('gps 落库明细', dbGps ? JSON.stringify({ status: dbGps.status, obs: dbGps.last_observation_time, value: String(dbGps.latest_value).slice(0, 60) }) : 'N/A');

    rec.assert('全程无 JS 控制台错误', page.consoleErrors.length === 0,
      page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');

    rec.note('本用例只读，未调用 /api/simulate_no_fix；gps 的「无有效解」态与回放坐标是库内既有演示数据。');
    rec.note('库内 gps.status=' + (gpsRaw.status || 'N/A') + '。若为 failed，是 2026-10-29 改代码前的历史残留（旧版 /api/simulate_no_fix 写 failed，新版写 no_fix，但未迁移旧行），不是当前代码缺陷；已在服务端副本实测当前代码写 no_fix。');
    rec.note('「位置」列入待确认、原因写「非故障」，是本周两条红线（陈旧坐标不冒充当前位置、无解不当故障）的证据。');
    rec.note('原始观测的 observation_time 来自各源自身的 last_observation_time，不是服务端 now——这是与第10周同一套时间口径。');
    rec.note('规则版本 rule_version 由服务端返回并落库，便于回答「这个结论是哪版规则给的」。');
  },
};