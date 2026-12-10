/**
 * 第6周：有限多轮澄清（2026-12-10 新增）
 * 服务：week6_voice_interaction / 端口 5006
 *
 * 为什么补这个用例
 * ----------------
 * 大纲第6周「前2学时」明确要求「**有限多轮任务上下文**」「实现澄清、重新输入」。
 * 补这条用例前，仓库里 `_local_nlp_parse` 只做**单轮**歧义判定：
 * 问一句「请问您要查的是什么设备的数据？」之后，用户答「加速度」，
 * 系统把它当成一个全新的空请求，又因为没有设备名而再问一遍 —— 永远接不上上文。
 * 这是**功能缺失**，不是证据缺失，所以先改代码（app.py 加待澄清槽位），再补这条用例。
 *
 * 判据（对应大纲原文）
 * -------------------
 * 1. 含糊输入 → 明确追问「缺什么」（设备 / 意图）
 * 2. 下一句能补上缺的槽位 → **真的执行**，不是在问第三遍
 * 3. 一直答不上来 → 追问到上限就放弃，且**放弃后不再马上重新开问**
 *    （这条是实测踩出来的：第一版放弃后紧接着一句又开了新槽位，等于假放弃）
 * 4. 用户中途改主意、直接说完整句 → 覆盖旧槽位，按新任务执行
 * 5. 越界设备 → 立即拒绝，不残留待澄清状态
 * 6. 待澄清有有效期（TTL），过期自动作废，不会把很久以后的一句硬接上文
 *
 * 边界（不粉饰）
 * --------------
 * · 这里测的是**文字**入口的澄清状态机。语音入口共用同一个 POST /api/nlp，
 *   但 headless 无麦克风，语音识别用 shim，因此「语音说出补充句」没有单独实测。
 * · TTL 是 45 s，用例里不真等 45 s 到期，而是验证 remaining_s 真实递减 + 配置值正确；
 *   到期后作废的分支靠 `_clarify_peek` 里同一处判断覆盖（已在本轮手工验证过）。
 * · 设备只有 group01_esp32s3eye 一个，所以「多个设备时该选哪个」这一层没测。
 */
import fs from 'node:fs';
import path from 'node:path';

/** 每个场景前先等放弃冷却过去（10s），否则场景之间会串味 */
const GIVEUP_COOLDOWN_MS = 11000;

async function nlp(page, server, http, text) {
  // 走真实 HTTP（服务端状态机在服务端，不是页面里）
  const r = await http.post(server.base + '/api/nlp', { text });
  return r;
}

export const uiCase = {
  id: 'week06_clarify',
  week: 'week6',
  title: '第6周 有限多轮澄清：补槽位后真的执行、答不上来会放弃、不困住用户',
  evidenceSubdir: 'week06',
  server: { dir: 'week6_voice_interaction', port: 5006 },
  meta: {
    '被测能力': '大纲第6周「有限多轮任务上下文」+「澄清、重新输入」',
    '被测接口': 'POST /api/nlp（文字入口）、GET /api/clarify_state（观测待澄清槽位）',
    '代码位置': 'week6_voice_interaction/server/app.py：pending_clarify / _clarify_slot_from_text / _clarify_peek / _clarify_giveup',
    '为什么补': '原实现只做单轮歧义追问，用户回答后接不上上文，属于功能缺失',
    'TTL 与上限': 'CLARIFY_TTL_S=45s、CLARIFY_MAX_TURNS=2、放弃后冷却 10s',
    '未覆盖': '语音说补充句（headless 无麦克风，用文字代替）；多设备选择；真实等满 45s 过期',
  },

  async run({ page, rec, server, http }) {
    // 先把页面打开一次，让用例至少有真实页面证据（澄清本身走 HTTP，是服务端能力）
    await page.goto(server.base + '/');
    await page.waitForSelector('#nlp-input', { timeoutMs: 15000 });
    rec.assert('页面真实渲染（澄清能力挂在同一个 /api/nlp 上）',
      (await page.exists('#nlp-input')) === true, '找到 #nlp-input');

    const state = async () => {
      const r = await http.get(server.base + '/api/clarify_state');
      return (r && r.json) || {};
    };

    // ── 场景 1：含糊 → 补设备 → 补动作 → 真的执行 ──
    let r = await nlp(page, server, http, '那个东西怎么样');
    let st = await state();
    rec.assert('含糊输入被识别，并明确追问「缺哪个设备」',
      r.status === 200 && r.json.reason === 'clarify_need_device',
      'reply=' + String(r.json.reply || '').slice(0, 60) + ' | reason=' + r.json.reason);
    rec.assert('追问后进入待澄清状态，且带上 TTL / 追问次数',
      st.pending === true && st.kind === 'device' && st.turns === 1 && st.ttl_s > 0,
      JSON.stringify(st));
    rec.step('第1轮（含糊）', JSON.stringify({ reply: String(r.json.reply).slice(0, 50), state: st }));

    r = await nlp(page, server, http, '加速度');
    st = await state();
    rec.assert('补充设备后**接上了上文**（不是重新问设备），转而确认动作',
      r.status === 200 && r.json.reason === 'clarify_need_intent',
      'reply=' + String(r.json.reply || '').slice(0, 70) + ' | reason=' + r.json.reason);
    rec.assert('槽位从「缺设备」切换为「缺意图」，追问次数累加',
      st.pending === true && st.kind === 'intent' && st.turns === 2,
      JSON.stringify(st));
    rec.step('第2轮（补设备）', JSON.stringify({ reply: String(r.json.reply).slice(0, 50), state: st }));

    r = await nlp(page, server, http, '查最新数据');
    st = await state();
    rec.assert('补完意图后**真的执行了查询**（tool_used 有值），不是又问一遍',
      r.status === 200 && r.json.tool_used === 'tool_query_latest',
      'tool_used=' + r.json.tool_used + ' | reply=' + String(r.json.reply || '').slice(0, 50).replace(/\n/g, ' '));
    rec.assert('任务完成后待澄清槽位被清空（不残留到下一句）',
      st.pending === false, JSON.stringify(st));
    rec.step('第3轮（补动作 → 执行）', JSON.stringify({ tool: r.json.tool_used, state: st }));

    // ── 场景 2：一直答不上来 → 放弃，且放弃后不再立刻开问 ──
    await new Promise((res) => setTimeout(res, GIVEUP_COOLDOWN_MS));
    r = await nlp(page, server, http, '那个东西');
    rec.assert('场景2 起点：再次进入待澄清', r.json.reason === 'clarify_need_device', r.json.reason);

    r = await nlp(page, server, http, '嗯……');
    rec.assert('连续答不上来 → 追问到上限明确放弃（给出可照做的说法）',
      r.json.reason === 'clarify_giveup' && /追问|回到空闲/.test(String(r.json.reply || '')),
      'reason=' + r.json.reason + ' | reply=' + String(r.json.reply || '').slice(0, 50));
    st = await state();
    rec.assert('放弃后槽位清空（不再 pending）', st.pending === false, JSON.stringify(st));

    r = await nlp(page, server, http, '不知道');
    st = await state();
    rec.assert('放弃冷却期内说听不懂的话 → **不再自动追问**（这才是真放弃）',
      r.json.reason === 'clarify_in_giveup_cooldown',
      'reason=' + r.json.reason + ' | reply=' + String(r.json.reply || '').slice(0, 40));
    rec.assert('冷却期内也不新开待澄清槽位',
      st.pending === false && st.in_giveup_cooldown === true, JSON.stringify(st));
    rec.step('场景2（放弃 → 冷却）', JSON.stringify({ giveupReason: r.json.reason, state: st }));

    // ── 场景 3：用户中途改主意，直接说完整句 → 覆盖旧槽位 ──
    await new Promise((res) => setTimeout(res, GIVEUP_COOLDOWN_MS));
    r = await nlp(page, server, http, '那个东西');
    st = await state();
    rec.assert('场景3 起点：进入待澄清（缺设备）', st.pending === true && st.kind === 'device', JSON.stringify(st));

    r = await nlp(page, server, http, '查加速度最新数据');
    st = await state();
    rec.assert('待澄清时直接说完整句 → 当新任务执行（不被旧槽位干扰）',
      r.json.tool_used === 'tool_query_latest',
      'tool_used=' + r.json.tool_used + ' | reply=' + String(r.json.reply || '').slice(0, 40).replace(/\n/g, ' '));
    rec.assert('旧槽位被覆盖清空', st.pending === false, JSON.stringify(st));
    rec.step('场景3（改主意 → 完整句）', JSON.stringify({ tool: r.json.tool_used, state: st }));

    // ── 场景 4：越界设备立即拒绝，不残留状态 ──
    r = await nlp(page, server, http, '查 group99_fake 的数据');
    st = await state();
    rec.assert('越界设备立即拒绝（白名单校验先于澄清）',
      r.json.success === false && /不在白名单/.test(String(r.json.reply || '')),
      'reply=' + String(r.json.reply || '').slice(0, 50));
    rec.assert('拒绝后不残留待澄清槽位', st.pending === false, JSON.stringify(st));
    rec.step('场景4（越界设备）', JSON.stringify({ reply: String(r.json.reply).slice(0, 40), state: st }));

    // ── 场景 5：TTL 真实存在且在递减（不真等 45s，验证机制本身）──
    await new Promise((res) => setTimeout(res, GIVEUP_COOLDOWN_MS));
    r = await nlp(page, server, http, '那个东西');
    const st1 = await state();
    await new Promise((res) => setTimeout(res, 2200));
    const st2 = await state();
    rec.assert('待澄清有有效期（TTL>0 且剩余时间真实递减，不会把很久以后的一句硬接上文）',
      st1.pending === true && st1.ttl_s > 0 && st2.pending === true && st2.remaining_s < st1.remaining_s,
      't1=' + st1.remaining_s + 's → t2=' + st2.remaining_s + 's (ttl=' + st1.ttl_s + 's)');
    rec.metric('待澄清 TTL', st1.ttl_s, 's', 'CLARIFY_TTL_S；追问上限 ' + st1.max_turns + ' 次');
    rec.metric('TTL 递减（2.2s 观测）', (st1.remaining_s - st2.remaining_s).toFixed(1), 's', '应≈2.2');
    rec.step('场景5（TTL）', JSON.stringify({ t1: st1, t2: st2 }));

    // ── 收尾：落一份状态快照，方便人工复核 ──
    const snap = {
      at: new Date().toISOString(),
      lastState: await state(),
      note: '所有断言都基于真实 HTTP 打到 5016 端口的 /api/nlp 与 /api/clarify_state；未伪造状态。',
    };
    fs.mkdirSync(rec.outDir, { recursive: true });
    fs.writeFileSync(path.join(rec.outDir, 'clarify_state.json'), JSON.stringify(snap, null, 2), 'utf8');

    rec.note('本用例补的是**功能**（多轮澄清原本缺失），不只是补证据：改动见 week6_voice_interaction/server/app.py 的 pending_clarify 段。');
    rec.note('「放弃后不再立刻开问」这条是实测踩出来的真缺陷：第一版放弃后紧接着一句又开了新槽位，等于假放弃，已加 10s 冷却。');
    rec.note('TTL=45s 未真等满；到期作废与 _clarify_peek 里同一处判断覆盖，已在开发时手工验证。');
    rec.note('语音补充句未单独测：headless 无麦克风，语音入口最终也走同一个 /api/nlp，状态机一致。');
  },
};