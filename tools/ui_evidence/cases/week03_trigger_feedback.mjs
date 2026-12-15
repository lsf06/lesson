/**
 * 第3周：按键反馈的**浏览器级**验证（2026-12-15 新增）
 * 服务：week3_key_feedback / 端口 5003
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
  id: 'week03_trigger_feedback',
  week: 'week3',
  title: '第3周 按键反馈（无远端证据不得宣称已收到 + 有证据才显示已确认）',
  evidenceSubdir: 'week03_ui',
  server: { dir: 'week3_key_feedback', port: 5003 },
  meta: {
    '被测能力': '大纲第3周当堂验证「无远端接收证据时不得显示"对方已收到"」',
    '被测入口': '页面 #trigger-text 轮询 /api/trigger_status?since=...',
    '按键': '本用例不按物理键（只能人按）。用 HTTP POST /api/trigger 造事件验证渲染逻辑',
    '真机证据': 'evidence/week3/facts_*.json + 串口 LOCAL_TRIGGERED / TRIGGER HTTP 503 日志',
    '未覆盖': '板子按键物理通路（需人操作）；跨重启的历史事件归属判定',
  },

  async run({ page, rec, server, repoRoot, probeDb }) {
    const q = async (sql) => {
      const r = await probeDb(['--db', 'week3', '--sql', sql]);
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
      file: 'evidence/week03_ui/01_trigger_feedback.png',
      bytes: fs.statSync(path.join(rec.outDir, '01_trigger_feedback.png')).size,
      at: new Date().toISOString(),
    });

    fs.writeFileSync(path.join(rec.outDir, 'trigger_waveform.json'), JSON.stringify({
      at: new Date().toISOString(),
      A_no_evidence: { text: textA, last: lastA },
      B_new_event: { eid, post, text: textB, last: lastB },
      C_settled: textC,
      D_db_row: row,
      E_api: { no_since: noSince, future_since: noNew },
      note: '本用例用 HTTP POST 造事件验证渲染逻辑，不冒充真按键；真按键证据见 evidence/week3/。',
    }, null, 2), 'utf8');

    rec.note('本用例**不按物理按键**：按键只能人按。B/C 段用 HTTP POST /api/trigger 造事件，'
      + 'payload 与固件 main.c 的 trigger_http_task 一致，只验证渲染逻辑。');
    rec.note('真按键证据（板子按下 → 串口 LOCAL_TRIGGERED → POST 503 → 库中无记录 → 页面不冒充）'
      + '见 evidence/week3/facts_linkdown_*.json 与 WEEK03_*.md。');
    rec.note('这条用例是为 2026-12-15 修的真实缺陷立的回归：修复前 A 段必然 FAIL'
      + '（页面会拿旧事件的「远端已确认」冒充本次结果）。');
  },
};