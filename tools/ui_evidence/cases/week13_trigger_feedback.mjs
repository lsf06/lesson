/**
 * 第13-15周 按键反馈（水位线禁冒充 + 查看者回应，C10 迁移自第3周）
 * 服务：week13_14_15_edge_inference / 端口 5014
 * 来源：week03_trigger_feedback.mjs（C10：第10-13周移植第3周的水位线与查看者回应）
 *
 * 为什么补这条
 * ------------
 * 2026-12-15 抓到一个真实产品缺陷：`/api/trigger_status` 无条件返回全表最新一条，
 * 而设备按下键后如果 POST /api/trigger 失败（HTTP 503），新 event_id **不会入库**。
 * 此时接口返回的是几小时前那条旧事件（REMOTE_ACKED），页面据此显示「远端已确认」——
 * 把旧证据当成了本次结果。这正是第3周当堂验证明令禁止的：
 *   「断开外网后，本地仍能确认按键已触发；**无远端接收证据时不得显示"对方已收到"**」
 *
 * 修复方式（两处，都在 week3_key_feedback/server 下）：
 *   1. app.py `/api/trigger_status` 加 since 水位线：首轮回 server_now 作会话起点，
 *      之后只回严格晚于水位线的事件；另回 is_history 标识旧事件。
 *   2. templates/index.html 把「检测新事件」和「持续展示当前状态」拆成两个变量，
 *      本会话没有收到过 ACK 证据时只显示「待机（无远端证据）」。
 *
 * 边界（不粉饰）
 * --------------
 * · 本用例**不按物理按键**（按键只能人按）。B/C 段用 HTTP POST /api/trigger 造事件，
 *   payload 与固件 main.c 的 trigger_http_task 完全一致，目的是验证**渲染逻辑**，
 *   不是冒充"一次真按键取证"。真按键证据见 evidence/week3/ 下的
 *   facts_*.json、串口日志与 WEEK03_*.md。
 * · 因此本用例能证：有/无远端证据时页面文案都正确。
 *   不能证：板子按键物理通路（那需要人）。
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week13_trigger_feedback',
  week: 'week13',
  title: '第13-15周 按键反馈（水位线禁冒充 + 查看者回应，C10 迁移自第3周）',
  evidenceSubdir: 'week13_trigger_ui',
  server: { dir: 'week13_14_15_edge_inference', port: 5014 },
  meta: {
    '被测能力': '大纲第3周当堂验证「无远端接收证据时不得显示"对方已收到"」',
    '被测入口': '页面 #trigger-text 轮询 /api/trigger_status?since=...',
    '按键': '本用例不按物理键（只能人按）。用 HTTP POST /api/trigger 造事件验证渲染逻辑',
    '真机证据': 'evidence/week3/facts_*.json + 串口 LOCAL_TRIGGERED / TRIGGER HTTP 503 日志',
    '未覆盖': '板子按键物理通路（需人操作）；跨重启的历史事件归属判定',
  },

  async run({ page, rec, server, repoRoot, probeDb }) {
    const q = async (sql) => {
      const r = await probeDb(['--db', 'week1314', '--sql', sql]);
      return r.rows || [];
    };
    const readText = () => page.evaluate(
      '(()=>{const e=document.querySelector("#trigger-text");return e?e.innerText.trim():"";})()');

    // ── A. 打开页面：不得拿历史事件冒充本次已收到 ──
    await page.goto(server.base + '/');
    await page.waitForSelector('#trigger-text', { timeoutMs: 30000 });
    await new Promise((r) => setTimeout(r, 2500));   // 至少两轮 500ms 轮询

    const textA = await readText();
    const lastA = await page.evaluate(
      '(()=>{const e=document.querySelector("#trigger-last");return e?e.innerText.trim():"";})()');
    const dbLatest = (await q(
      'SELECT event_id, status, created_at FROM trigger_events ORDER BY created_at DESC LIMIT 1'))[0] || {};

    rec.step('A 页面初始状态', JSON.stringify({ text: textA, last: lastA, db_latest: dbLatest }));
    rec.assert('A 页面打开时不显示「远端已确认」（历史事件不能冒充本次结果）',
      !/远端已确认|对方已收到|已送达/.test(textA), textA);
    rec.assert('A 页面显示「待机（无远端证据）」',
      /待机/.test(textA) && /无远端证据/.test(textA), textA);
    rec.assert('A 历史事件被降级为「上次」小字，且带时间戳（能与本次区分）',
      /上次/.test(lastA) && /\d{2}:\d{2}:\d{2}/.test(lastA), lastA);

    // ── B. 造一条新事件：页面必须能显示「远端已确认」──
    const eid = 'UITEST' + Date.now().toString().slice(-9);
    const payload = { device_id: 'group01_esp32s3eye', event_id: eid };
    const post = await fetch(server.base + '/api/trigger', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then((r) => r.json());

    await new Promise((r) => setTimeout(r, 2000));
    const textB = await readText();
    const lastB = await page.evaluate(
      '(()=>{const e=document.querySelector("#trigger-last");return e?e.innerText.trim():"";})()');
    rec.step('B 新事件到达', JSON.stringify({ eid, post, text: textB, last: lastB }));
    rec.assert('B 新事件入库成功（POST /api/trigger 回了 ack）',
      post.ack === true && post.event_id === eid, JSON.stringify(post));
    rec.assert('B 页面转为「远端已确认」（有证据时才宣称已收到）',
      /远端已确认/.test(textB), textB);
    rec.assert('B 标注改为「本次」并带时间戳',
      /本次/.test(lastB) && /\d{2}:\d{2}:\d{2}/.test(lastB), lastB);

    // ── C. 静止后不回退：已确认的事实不会因为没新事件而消失 ──
    await new Promise((r) => setTimeout(r, 3000));
    const textC = await readText();
    rec.step('C 静止 3s 后', textC);
    rec.assert('C 静止后仍保持该事件的确认态（不因暂时无新事件而回退成待机）',
      /远端已确认/.test(textC), textC);

    // ── D. 落库核对：页面显示的事件真的在库里 ──
    const row = (await q(
      `SELECT event_id, status, created_at FROM trigger_events WHERE event_id='${eid}'`))[0];
    rec.assert('D 页面显示的新事件确实在库中（不是前端凭空造的）',
      !!row && row.status === 'REMOTE_ACKED', JSON.stringify(row || {}));

    // ── E. 接口层：since 水位线语义正确 ──
    const noSince = await page.evaluate(`(async()=>{
      const r = await fetch('api/trigger_status'); return await r.json();
    })()`);
    rec.assert('E 首轮（不带 since）返回 server_now，供前端建立会话水位线',
      !!noSince.server_now, 'server_now=' + noSince.server_now);

    const futureSince = '2099-01-01 00:00:00';
    const noNew = await page.evaluate(`(async()=>{
      const r = await fetch('api/trigger_status?since=' + encodeURIComponent('${futureSince}'));
      return await r.json();
    })()`);
    rec.assert('E since 指向未来时 has_event=false（水位线生效，不会返回旧事件）',
      noNew.has_event === false && noNew.status === 'IDLE', JSON.stringify(noNew));

    // 2026-12-15 修：这里原来拿 A 段的"旧事件时间"当 since，但 B 段刚造的事件更晚，
    // 于是 since=旧事件时间 时返回新事件是**正确**的，是本用例断言写错了。
    // 要用 B 段那条事件自己的 created_at，才验得出"严格大于"语义。
    const selfSince = (row && row.created_at) || '';
    if (selfSince) {
      const selfRes = await page.evaluate(`(async()=>{
        const r = await fetch('api/trigger_status?since=' + encodeURIComponent('${selfSince}'));
        return await r.json();
      })()`);
      rec.assert('E since 等于该事件自身时间时不再返回它（严格大于，避免同一条反复触发）',
        selfRes.has_event === false, 'since=' + selfSince + ' has_event=' + selfRes.has_event);
    }

    await page.screenshot(path.join(rec.outDir, '01_trigger_feedback.png'));
    rec.screenshots.push({
      file: 'evidence/week13_trigger_ui/01_trigger_feedback.png',
      bytes: fs.statSync(path.join(rec.outDir, '01_trigger_feedback.png')).size,
      at: new Date().toISOString(),
    });

    // ── F. 查看者回应（2026-12-16 新增）──────────────────────────
    // 大纲第3周后2学时原文：「实现 触发—本地反馈—远端显示—回应/取消」。
    // 此前仓库只做到「远端显示」，查看者只能看不能回，属于四段链路缺一段。
    // 本段验证：查看者点按钮 → 接口落库 → 页面文案变 → 已取消不可复活。
    const readStatus = () => page.evaluate(
      '(()=>{const e=document.querySelector("#vw-note");return e?e.innerText.trim():"";})()');
    const readBtns = () => page.evaluate(`(()=>{
      const g=id=>{const b=document.querySelector(id);return b?{disabled:b.disabled}:null;};
      return {ack:g('#vw-ack'),ignore:g('#vw-ignore'),cancel:g('#vw-cancel')};
    })()`);

    const btnsB = await readBtns();
    rec.assert('F 有本次事件时查看者三个按钮都可用（我来处理/本次忽略/取消求助）',
      btnsB.ack && btnsB.ack.disabled === false
      && btnsB.ignore && btnsB.ignore.disabled === false
      && btnsB.cancel && btnsB.cancel.disabled === false,
      JSON.stringify(btnsB));

    // F1：点「我来处理」→ RESPONDED
    await page.click('#vw-ack');
    await new Promise((r) => setTimeout(r, 1200));
    const textF1 = await readText();
    const noteF1 = await readStatus();
    const rowF1 = (await q(
      `SELECT event_id, status, responded_at, viewer_action FROM trigger_events WHERE event_id='${eid}'`))[0] || {};
    rec.step('F1 查看者点「我来处理」', JSON.stringify({ text: textF1, note: noteF1, db: rowF1 }));
    rec.assert('F1 页面显示「对方已回应」（查看者的回应能回到佩戴者那一侧）',
      /对方已回应/.test(textF1), textF1);
    rec.assert('F1 库中状态变为 RESPONDED 且留了回应时间戳（不是只在页面上改字）',
      rowF1.status === 'RESPONDED' && !!rowF1.responded_at,
      JSON.stringify(rowF1));
    rec.assert('F1 回应动作被记录（viewer_acknowledged）',
      rowF1.viewer_action === 'viewer_acknowledged', String(rowF1.viewer_action));

    // F2：幂等 —— 重复点不改变状态、不刷新时间戳
    const beforeTs = rowF1.responded_at;
    await page.evaluate(`(async()=>{
      await fetch('api/respond',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({event_id:'${eid}',action:'ACK_BY_VIEWER'})});
    })()`);
    const rowF2 = (await q(
      `SELECT status, responded_at FROM trigger_events WHERE event_id='${eid}'`))[0] || {};
    rec.assert('F2 重复回应是幂等的（状态不变、时间戳不被刷新）',
      rowF2.status === 'RESPONDED' && rowF2.responded_at === beforeTs,
      JSON.stringify({ before: beforeTs, after: rowF2.responded_at }));

    // F3：整条「我要取消」链路 —— 新造一条事件，查看者取消，然后试图复活
    const eid2 = 'UITESTV' + Date.now().toString().slice(-8);
    await fetch(server.base + '/api/trigger', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_id: 'group01_esp32s3eye', event_id: eid2 }),
    }).then((r) => r.json());
    await new Promise((r) => setTimeout(r, 1500));

    const cancelRes = await page.evaluate(`(async()=>{
      const r = await fetch('api/respond',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({event_id:'${eid2}',action:'CANCEL_BY_VIEWER'})});
      return {code:r.status, body:await r.json()};
    })()`);
    rec.assert('F3 查看者能取消这次求助（status→CANCELLED）',
      cancelRes.body && cancelRes.body.ok === true && cancelRes.body.status === 'CANCELLED',
      JSON.stringify(cancelRes));

    const revive = await page.evaluate(`(async()=>{
      const r = await fetch('api/respond',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({event_id:'${eid2}',action:'ACK_BY_VIEWER'})});
      return {code:r.status, body:await r.json()};
    })()`);
    rec.assert('F3 已取消的事件不能被查看者复活（409 already_cancelled）',
      revive.code === 409 && revive.body && revive.body.error === 'already_cancelled',
      JSON.stringify(revive));

    // F4：非法动作与不存在的事件，接口要给可分辨的错误码
    const badAction = await page.evaluate(`(async()=>{
      const r = await fetch('api/respond',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({event_id:'${eid}',action:'NOT_A_REAL_ACTION'})});
      return {code:r.status, body:await r.json()};
    })()`);
    rec.assert('F4 非法动作返回 400 并列出允许值（便于前端/排错定位）',
      badAction.code === 400 && Array.isArray(badAction.body.allowed)
      && badAction.body.allowed.length === 3, JSON.stringify(badAction));

    const noEvent = await page.evaluate(`(async()=>{
      const r = await fetch('api/respond',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({event_id:'definitely_not_exist_zzz',action:'ACK_BY_VIEWER'})});
      return {code:r.status, body:await r.json()};
    })()`);
    rec.assert('F4 不存在的事件返回 404 event_not_found（与状态冲突 409 区分开）',
      noEvent.code === 404 && noEvent.body && noEvent.body.error === 'event_not_found',
      JSON.stringify(noEvent));

    // F5：查看者历史接口能查到刚才的回应记录
    const hist = await page.evaluate(`(async()=>{
      const r = await fetch('api/trigger_history?count=10'); return await r.json();
    })()`);
    const histHit = (hist.events || []).find((e) => e.event_id === eid);
    rec.assert('F5 查看者历史列表能查到该事件及其回应时间（可核对，不是只靠页面文案）',
      !!histHit && histHit.status === 'RESPONDED' && !!histHit.responded_at,
      JSON.stringify(histHit || {}));

    await page.screenshot(path.join(rec.outDir, '02_viewer_respond.png'));
    rec.screenshots.push({
      file: 'evidence/week13_trigger_ui/02_viewer_respond.png',
      bytes: fs.statSync(path.join(rec.outDir, '02_viewer_respond.png')).size,
      at: new Date().toISOString(),
    });

    fs.writeFileSync(path.join(rec.outDir, 'trigger_waveform.json'), JSON.stringify({
      at: new Date().toISOString(),
      A_no_evidence: { text: textA, last: lastA },
      B_new_event: { eid, post, text: textB, last: lastB },
      C_settled: textC,
      D_db_row: row,
      E_api: { no_since: noSince, future_since: noNew },
      F_viewer_respond: {
        buttons_available: btnsB,
        after_ack: { text: textF1, note: noteF1, db: rowF1 },
        idempotent: { before: beforeTs, after: rowF2.responded_at },
        cancel: cancelRes, revive_blocked: revive,
        bad_action: badAction, not_found: noEvent, history_hit: histHit,
      },
      note: '本用例用 HTTP POST 造事件验证渲染逻辑，不冒充真按键；真按键证据见 evidence/week3/。',
    }, null, 2), 'utf8');

    rec.note('本用例**不按物理按键**：按键只能人按。B/C 段用 HTTP POST /api/trigger 造事件，'
      + 'payload 与固件 main.c 的 trigger_http_task 一致，只验证渲染逻辑。');
    rec.note('真按键证据（板子按下 → 串口 LOCAL_TRIGGERED → POST 503 → 库中无记录 → 页面不冒充）'
      + '见 evidence/week3/facts_linkdown_*.json 与 WEEK03_*.md。');
    rec.note('这条用例是为 2026-12-15 修的真实缺陷立的回归：修复前 A 段必然 FAIL'
      + '（页面会拿旧事件的「远端已确认」冒充本次结果）。');
    rec.note('F 段是 2026-12-16 补的：大纲第3周要求四段链路「触发—本地反馈—远端显示—回应/取消」，'
      + '此前缺最后一段。F 段验证查看者能回应、能取消、已取消不可复活、重复点击幂等。');
  },
};