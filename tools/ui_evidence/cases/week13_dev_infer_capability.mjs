/**
 * 第13周 目标端推理能力表：验证页面「目标端视觉推理（ESP-DL）」一行按
 * source_states.device_vision 的真实值渲染
 *
 * 服务：week13_14_15_edge_inference / 端口 5015
 *
 * 目的：week13_dashboard.mjs 的快照（09:19）早于 ESP-DL 代码落地（12:59-14:31），
 *       无法证明能力表新增行；本用例补这份证据。
 *
 * 两个状态都验，因为「未尝试」和「可用」必须能区分：
 *   阶段 1（未尝试）：清空 device_vision → 期望 status=not_attempted + 页面显示「未尝试」
 *   阶段 2（可用）  ：注入一条 cat 记录 → 期望 status=available + 页面显示「可用」+ node 含 cat
 * 结束时无条件还原原值。
 */
import fs from 'node:fs';
import path from 'node:path';

const ROW_KEY = '目标端视觉推理';
const DB = 'week1314';

// 注入用的假记录：label 故意用 cat 便于在页面文本里做断言
const INJECT = JSON.stringify({
  label: 'cat',
  score: 0.7341,
  infer_ms: 3310,
  model: 'catdog_mobilenet_v2',
  framework: 'ESP-DL (esp32-s3, on-device)',
  label_scope: 'cat/dog —— 非本课程场景标签，仅作"目标端真实推理已接入"的证据',
});

function sqlEsc(s) {
  return String(s).replace(/'/g, "''");
}

async function apiCap(server, http) {
  const r = await http.get(server.base + '/api/capabilities');
  const list = (r.json && (r.json.capabilities || r.json)) || [];
  const row = Array.isArray(list) ? list.find((c) => String(c.name || '').indexOf(ROW_KEY) >= 0) : null;
  return { status: r.status, row, raw: r.json };
}

async function pageRow(page, server) {
  await page.goto(server.base + '/');
  await page.waitFor('(() => document.body && document.body.innerText.length > 300)()', { timeoutMs: 12000, label: '页面主体文本就绪' });
  // 能力表是异步 fetch 渲染的：必须等占位符「加载中」消失，否则读到空表
  await page.waitFor(
    '(() => { const el = document.querySelector("#cap-tbody"); ' +
    'return !!el && el.innerText.indexOf("加载中") < 0 && el.querySelectorAll("tr").length > 0; })()',
    { timeoutMs: 15000, label: '能力表异步渲染完成' });
  const body = await page.evaluate('document.body.innerText');
  const lines = String(body || '').split('\n').map((s) => s.trim()).filter(Boolean);
  const i = lines.findIndex((s) => s.indexOf(ROW_KEY) >= 0);
  return { line: i >= 0 ? lines[i] : '', body, lines };
}

export const uiCase = {
  id: 'week13_dev_infer_capability',
  week: 'week1314',
  title: '第13周能力表「目标端视觉推理（ESP-DL）」双状态（未尝试 / 可用）真实渲染',
  evidenceSubdir: 'week13',
  server: { dir: 'week13_14_15_edge_inference', port: 5015, env: { ENABLE_CLOUD_INFER: 'false' } },
  meta: {
    '被测能力': '/api/capabilities 的「目标端视觉推理（ESP-DL）」条目 + 页面能力表渲染',
    '判定逻辑': 'app.py 读 source_states.device_vision；有 success 记录→available，无→not_attempted',
    '注意': '本用例验证「状态判定与渲染链路」两个分支，不重新跑板端推理（真机记录见 device_infer_20261130.txt）',
    '状态还原': '阶段 2 注入的记录在 finally 中删除/还原，不影响仓库库文件',
  },

  async run({ page, rec, server, http, probeDb }) {
    // 先备份原行，结束时无条件还原
    const backup = await probeDb(['--db', DB, '--sql',
      "SELECT * FROM source_states WHERE source_name IN ('device_vision','device_inference')"]);
    const bakVision = (backup.rows || []).find((r) => r.source_name === 'device_vision') || null;
    rec.step('备份 source_states 原值', JSON.stringify(bakVision));

    try {
      // ══ 阶段 1：未尝试 ══════════════════════════════════════════
      rec.step('阶段 1', '清空 device_vision，模拟「从未跑过板端视觉推理」');
      await probeDb(['--db', DB, '--exec',
        "UPDATE source_states SET latest_value=NULL, status='not_attempted', last_observation_time=NULL, previous_value=NULL WHERE source_name='device_vision'"]);

      const c1 = await apiCap(server, http);
      rec.assert('阶段1 /api/capabilities 返回 200', c1.status === 200, 'status=' + c1.status);
      rec.assert('阶段1 存在「目标端视觉推理（ESP-DL）」条目', !!c1.row, c1.row ? 'name=' + c1.row.name : '无该条目');
      rec.assert('阶段1 无记录时 status=not_attempted（不能报 available）',
        !!c1.row && c1.row.status === 'not_attempted', 'status=' + (c1.row && c1.row.status));
      rec.assert('阶段1 备注不含 "None"（不能把空值渲染成 None）',
        !!c1.row && !/None/.test(String(c1.row.note || '')), 'note=' + String((c1.row || {}).note || '').slice(0, 140));

      const p1 = await pageRow(page, server);
      rec.step('阶段1 页面该行', p1.line || '未找到');
      rec.assert('阶段1 页面渲染出该行', !!p1.line, p1.line ? p1.line.slice(0, 160) : 'page body 无该行');
      rec.assert('阶段1 页面状态显示「未尝试」（不能显示「回退」）',
        /未尝试/.test(p1.line) && !/回退/.test(p1.line), p1.line.slice(0, 160));

      // ══ 阶段 2：可用 ════════════════════════════════════════════
      rec.step('阶段 2', '注入一条 label=cat 的 ESP-DL 记录');
      await probeDb(['--db', DB, '--exec',
        "UPDATE source_states SET latest_value='" + sqlEsc(INJECT) + "', status='success', " +
        "last_observation_time='2026-11-30T13:06:48', last_receive_time='2026-11-30T13:06:49' " +
        "WHERE source_name='device_vision'"]);

      const c2 = await apiCap(server, http);
      rec.assert('阶段2 有记录时 status=available', !!c2.row && c2.row.status === 'available', 'status=' + (c2.row && c2.row.status));
      rec.assert('阶段2 该条目 location=device（设备端，不是近端边缘）', !!c2.row && c2.row.location === 'device', 'location=' + (c2.row && c2.row.location));
      rec.assert('阶段2 备注里"最近一次"是 cat 而非 moving',
        !!c2.row && /cat/.test(String(c2.row.note || '')) && !/moving/.test(String(c2.row.note || '')), 'note=' + String((c2.row || {}).note || '').slice(0, 200));
      rec.assert('阶段2 备注明示标签集 cat/dog 限制', !!c2.row && /cat\s*\/?\s*dog/i.test(String(c2.row.note || '')), 'ok');

      const p2 = await pageRow(page, server);
      rec.step('阶段2 页面该行', p2.line || '未找到');
      rec.assert('阶段2 页面状态显示「可用」', /可用/.test(p2.line), p2.line.slice(0, 160));
      rec.assert('阶段2 页面标注运行位置为设备端', /设备端/.test(p2.line), p2.line.slice(0, 160));
      rec.assert('阶段2 页面备注写明 cat/dog 标签限制', /cat\s*\/?\s*dog/i.test(p2.line), p2.line.slice(0, 240));

      // 全表 dump，便于人工复核
      const capStart = p2.lines.findIndex((s) => s.indexOf('本地/联网能力表') >= 0);
      const capBlock = capStart >= 0 ? p2.lines.slice(capStart, capStart + 14).join('\n') : '';
      fs.writeFileSync(path.join(rec.outDir, 'capabilities_table.txt'),
        'URL: ' + server.base + '/api/capabilities\n\n' +
        '【阶段1 未尝试 · API 条目】\n' + JSON.stringify(c1.row, null, 2) + '\n\n' +
        '【阶段1 未尝试 · 页面该行】\n' + p1.line + '\n\n' +
        '【阶段2 可用 · API 条目】\n' + JSON.stringify(c2.row, null, 2) + '\n\n' +
        '【阶段2 可用 · 页面该行】\n' + p2.line + '\n\n' +
        '【阶段2 页面能力表全文】\n' + capBlock + '\n\n' +
        '【注入的记录（仅用于验证渲染链路，不是真机新数据）】\n' + INJECT + '\n', 'utf8');

      const shot = await page.screenshot(path.join(rec.outDir, 'w13_dev_infer_capability.png'), { fullPage: true });
      rec.screenshots.push({ file: 'evidence/week13/w13_dev_infer_capability.png', bytes: shot.bytes, at: new Date().toISOString() });

      const jsErrors = page.consoleErrors.slice();
      rec.assert('无 JS 控制台错误', jsErrors.length === 0, jsErrors.length ? JSON.stringify(jsErrors) : '0 条');

      rec.note('阶段 2 注入的 label=cat 记录只用于验证「有记录→可用」这条渲染分支，' +
        '不是新的真机数据。板端 8 次真实推理的服务端记录见 evidence/week13/device_infer_20261130.txt。');
      rec.note('阶段 1 的「未尝试」验证是 2026-11-30 修复后的行为：' +
        '修复前前端把 not_attempted 一律显示成「回退」，会把"从没跑过"看成"跑过但降级了"。');
    } finally {
      // 无条件还原
      if (bakVision) {
        const cols = Object.keys(bakVision).filter((k) => k !== 'id');
        const sets = cols.map((c) => c + "='" + sqlEsc(bakVision[c] === null ? '' : bakVision[c]).replace(/''/g, '') + "'");
        // 用参数化更稳，但 probe_db 只接受 SQL 字符串，故对 NULL 单独处理
        const setClause = cols.map((c) => (bakVision[c] === null ? c + '=NULL' : c + "='" + sqlEsc(bakVision[c]) + "'")).join(', ');
        await probeDb(['--db', DB, '--exec',
          "UPDATE source_states SET " + setClause + " WHERE source_name='device_vision'"]);
        rec.step('还原 device_vision', '已按测试前快照还原');
      } else {
        await probeDb(['--db', DB, '--exec', "DELETE FROM source_states WHERE source_name='device_vision'"]);
        rec.step('还原 device_vision', '测试前无该行，已删除');
      }
    }
  },
};