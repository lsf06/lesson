/**
 * 第18周 §8.3：按需采样「空闲」数据年龄口径（浏览器级验证）
 * 服务：week13_14_15_edge_inference / 端口 5018
 *
 * 背景：固件 poll_service 在线且无待办请求时不读传感器（main.c:1125-1141），
 * 所以「数据年龄变大」是正常空闲，不是过期/失联。原页面会把在线空闲显示成
 * 「🟡 过期 [已过期]」「DEVICE 时间标红」甚至超时提示「没通电/没连上 Wi-Fi」。
 *
 * 本用例用 source_states 注入两种状态（finally 无条件还原）：
 *   A 在线空闲：network 源刚刷新（板子在轮询），sensor 10 分钟未观测
 *      → API device_online=true、sensor is_idle=true；页面「💤 空闲（设备在线）」
 *        「上次观测 10分钟前（设备在线，空闲未采样）」，不带 [已过期]；顶部 READY。
 *   B 设备掉线：network 源 5 分钟未刷新
 *      → API device_online=false、sensor is_idle=false、stale_reason=device_offline;
 *        页面回到「🟡 过期 [已过期]」，顶部 STALE。
 *
 * ⚠️ 跑之前必须让真板子离线（断开本机 WLAN 最省事）。
 *    2026-12-17 实测：板子在线时每 4 秒真实上报一次 network 源，
 *    会不停覆盖本用例注入的「掉线」状态，B 段必然 waitFor 超时 ERROR。
 *    这不是用例有 bug，也不是页面有 bug，而是「注入态 vs 真机在线」互斥。
 *    无板子环境下本用例才代表页面判定逻辑本身。
 */
import fs from 'node:fs';
import path from 'node:path';

const DB = 'week1314';
const TARGETS = ['network', 'sensor', 'camera', 'device_cache'];

function sqlEsc(s) {
  return String(s).replace(/'/g, "''");
}
function sqlVal(v) {
  return v === null || v === undefined ? 'NULL' : "'" + sqlEsc(v) + "'";
}
function isoOffset(sec) {
  const d = new Date(Date.now() + sec * 1000);
  const p = (n) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate())
    + 'T' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}

export const uiCase = {
  id: 'week13_idle_age',
  week: 'week1314',
  title: '第18周 §8.3 按需采样空闲口径：在线空闲 ≠ 过期/失联（API + 页面）',
  evidenceSubdir: 'week18',
  server: { dir: 'week13_14_15_edge_inference', port: 5018, env: { ENABLE_CLOUD_INFER: 'false' } },
  meta: {
    '被测能力': '第18周 §8.3 空闲时数据年龄语义（第13-15周主服务 /api/source_states + 页面卡片 + 顶部 DEVICE 年龄）',
    '数据来源': '合成 source_states 状态注入（验证渲染/判定链路），finally 还原；非真机新观测',
    '真机观察': '≥10 分钟在线空闲观察需板子在线，用 tools/observe_week13_idle_gap.py；本次未完成',
    '端口选择': '5018，避开 5000 与其他用例端口',
  },

  async run({ page, rec, server, http, probeDb }) {
    const backupRes = await probeDb(['--db', DB, '--sql',
      "SELECT * FROM source_states WHERE source_name IN ('network','sensor','camera','device_cache')"]);
    const backups = backupRes.rows || [];
    const backupNames = backups.map((r) => r.source_name);
    rec.step('备份 source_states 行', JSON.stringify(backupNames));

    const readCards = () => page.evaluate([
      '(() => [...document.querySelectorAll("#sources-grid .source-card")].map((c) => ({',
      '  name: ((c.querySelector(".source-card-name") || {}).innerText || "").trim(),',
      '  badge: ((c.querySelector(".source-card-badge") || {}).innerText || "").trim(),',
      '  age: ((c.querySelector(".sc-age") || {}).innerText || "").trim(),',
      '  ageClass: (c.querySelector(".sc-age") || {}).className || "",',
      '  cls: c.className,',
      '  text: c.innerText.replace(/\\s+/g, " ").trim(),',
      '})))()',
    ].join('\n'));
    const sensorCard = (cards) => cards.find((c) => /加速度传感器/.test(c.name)) || null;
    const apiStates = async () => {
      const r = await http.get(server.base + '/api/source_states');
      const body = r.json || {};
      const by = {};
      (body.sources || []).forEach((s) => { by[s.source_name] = s; });
      return { status: r.status, body, by };
    };
    const waitDom = async (expr, timeoutMs, label) => {
      await page.waitFor(expr, { timeoutMs, label });
    };

    try {
      // ══ A. 在线空闲 ══════════════════════════════════════════
      const nowIso = isoOffset(0);
      const oldIso = isoOffset(-600);
      const nowMinus300 = isoOffset(-300);
      await probeDb(['--db', DB, '--exec',
        "UPDATE source_states SET status='success', latest_value='{\"msg\":\"poll\"}', " +
        "last_observation_time='" + sqlEsc(nowIso) + "', last_receive_time='" + sqlEsc(nowIso) + "', " +
        "transmission_status='live' WHERE source_name='network'"]);
      await probeDb(['--db', DB, '--exec',
        "UPDATE source_states SET status='success', latest_value='{\"ax\":0.01,\"ay\":-0.02,\"az\":1.0}', " +
        "last_observation_time='" + sqlEsc(oldIso) + "', last_receive_time='" + sqlEsc(oldIso) + "', " +
        "transmission_status='live' WHERE source_name='sensor'"]);
      await probeDb(['--db', DB, '--exec',
        "UPDATE source_states SET status='success', latest_value='{\"count\":0,\"capacity\":20,\"drops\":0}', " +
        "last_observation_time='" + sqlEsc(nowIso) + "', last_receive_time='" + sqlEsc(nowIso) + "', " +
        "transmission_status='live' WHERE source_name='device_cache'"]);

      const apiA = await apiStates();
      rec.step('A /api/source_states（在线空闲）', JSON.stringify({
        device_online: apiA.body.device_online,
        sensor: { status: apiA.by.sensor && apiA.by.sensor.status, is_idle: apiA.by.sensor && apiA.by.sensor.is_idle, stale_reason: apiA.by.sensor && apiA.by.sensor.stale_reason },
      }));
      rec.assert('A API：network 新鲜 → device_online=true',
        apiA.status === 200 && apiA.body.device_online === true,
        'device_online=' + apiA.body.device_online + ' poll_age=' + apiA.body.device_poll_age_s);
      rec.assert('A API：sensor 旧观测 + 设备在线 → is_idle=true / stale_reason=idle_online / status=stale（兼容旧消费方）',
        apiA.by.sensor && apiA.by.sensor.is_idle === true
        && apiA.by.sensor.stale_reason === 'idle_online' && apiA.by.sensor.status === 'stale',
        JSON.stringify(apiA.by.sensor && { status: apiA.by.sensor.status, is_idle: apiA.by.sensor.is_idle, stale_reason: apiA.by.sensor.stale_reason }));
      rec.assert('A API：device_cache 新鲜 → is_idle=false / success（对照）',
        apiA.by.device_cache && apiA.by.device_cache.is_idle === false && apiA.by.device_cache.status === 'success',
        JSON.stringify(apiA.by.device_cache && { status: apiA.by.device_cache.status, is_idle: apiA.by.device_cache.is_idle }));

      await page.goto(server.base + '/');
      await page.waitForSelector('#sources-grid .source-card', { timeoutMs: 15000 });
      await page.click('.tab-btn[data-tab="sources"]');
      await waitDom('(() => { const c = document.querySelector("#sources-grid"); return !!c && c.innerText.indexOf("空闲（设备在线）") >= 0; })()',
        12000, 'sources 空闲卡片');
      let cardsA = [];
      for (let i = 0; i < 6; i++) {
        cardsA = await readCards();
        const s = sensorCard(cardsA);
        if (s && /空闲/.test(s.badge) && /上次观测/.test(s.age)) break;
        await new Promise((r) => setTimeout(r, 150));
      }
      const sA = sensorCard(cardsA);
      rec.step('A 页面传感器卡片', JSON.stringify(sA));
      rec.assert('A 页面传感器卡片显示「💤 空闲（设备在线）」且用 idle 样式',
        !!sA && /空闲（设备在线）/.test(sA.badge) && /source-card idle/.test(sA.cls),
        sA ? (sA.badge + ' | ' + sA.cls) : JSON.stringify(cardsA.map((c) => c.name)));
      rec.assert('A 年龄文案改为「上次观测 X 前（设备在线，空闲未采样）」，不出现 [已过期]',
        !!sA && /上次观测/.test(sA.age) && /(分钟前|秒前)/.test(sA.age) && !/已过期/.test(sA.age),
        sA ? sA.age : '');
      rec.assert('A 卡片说明「按需采样，空闲时不产生新观测（不是故障）」',
        !!sA && /按需采样/.test(sA.text) && /不是故障/.test(sA.text), sA ? sA.text.slice(0, 200) : '');
      rec.assert('A 对照：新鲜源仍显示「✅ 正常」，不被误标为空闲',
        cardsA.some((c) => /✅ 正常/.test(c.badge) && !/空闲/.test(c.badge)),
        JSON.stringify(cardsA.map((c) => [c.name, c.badge])));

      // 顶部状态：等待 READY（数值连续不变 15 次刷新 ~3s）
      await waitDom('(() => { const e = document.querySelector("#connection-state"); return !!e && /READY/.test(e.innerText); })()',
        8000, '顶部状态 READY');
      await waitDom('(() => { const e = document.querySelector("#dev-time"); return !!e && /空闲/.test(e.innerText); })()',
        8000, '顶部 DEVICE 年龄空闲态');
      const topA = await page.evaluate([
        '(() => ({',
        '  conn: ((document.querySelector("#connection-state") || {}).innerText || "").trim(),',
        '  devTime: ((document.querySelector("#dev-time") || {}).innerText || "").trim(),',
        '  devTitle: (document.querySelector("#dev-time") || {}).title || "",',
        '}))()',
      ].join('\n'));
      rec.step('A 顶部状态', JSON.stringify(topA));
      rec.assert('A 顶部连接态是 READY（在线待命）而非 STALE', /READY/.test(topA.conn) && !/STALE/.test(topA.conn), topA.conn);
      rec.assert('A 顶部 DEVICE 年龄带「· 空闲」且提示说明按需采样（不暗示失联）',
        /空闲/.test(topA.devTime) && /按需采样/.test(topA.devTitle) && !/没通电/.test(topA.devTitle),
        topA.devTime + ' | ' + topA.devTitle.slice(0, 140));

      const hintsA = await page.evaluate([
        '(() => {',
        '  const old = lastDeviceTimeStr; const keep = devicePollAlive;',
        '  lastDeviceTimeStr = "2026-12-16 11:00:00";',
        '  devicePollAlive = true; const online = devSilentHint();',
        '  devicePollAlive = false; const offline = devSilentHint();',
        '  devicePollAlive = keep; lastDeviceTimeStr = old;',
        '  return { online, offline };',
        '})()',
      ].join('\n'));
      rec.assert('A devSilentHint 在线空闲时解释「轮询正常/按需采样」，不再误报「没通电/没连上 Wi-Fi」',
        /轮询正常/.test(hintsA.online) && /按需采样/.test(hintsA.online) && !/没通电/.test(hintsA.online),
        hintsA.online);
      rec.assert('A devSilentHint 掉线时才给出失联原因（离线分支保留）',
        /没连到这个服务器|没通电/.test(hintsA.offline), hintsA.offline);

      const shot1 = await page.screenshot(path.join(rec.outDir, 'idle_age_01_online_idle.png'), { fullPage: true });
      rec.screenshots.push({ file: 'evidence/week18/idle_age_01_online_idle.png', bytes: shot1.bytes, at: new Date().toISOString() });

      // ══ B. 设备掉线：旧数据才是真过期 ═════════════════════════
      await probeDb(['--db', DB, '--exec',
        "UPDATE source_states SET last_observation_time='" + sqlEsc(nowMinus300) + "', " +
        "last_receive_time='" + sqlEsc(nowMinus300) + "' WHERE source_name='network'"]);
      await new Promise((r) => setTimeout(r, 1200));
      const apiB = await apiStates();
      rec.step('B /api/source_states（掉线）', JSON.stringify({
        device_online: apiB.body.device_online,
        sensor: { status: apiB.by.sensor && apiB.by.sensor.status, is_idle: apiB.by.sensor && apiB.by.sensor.is_idle, stale_reason: apiB.by.sensor && apiB.by.sensor.stale_reason },
      }));
      rec.assert('B API：network 5 分钟未刷新 → device_online=false',
        apiB.body.device_online === false, 'device_online=' + apiB.body.device_online);
      rec.assert('B API：sensor 不再标 idle，stale_reason=device_offline',
        apiB.by.sensor && apiB.by.sensor.is_idle === false && apiB.by.sensor.stale_reason === 'device_offline'
        && apiB.by.sensor.status === 'stale',
        JSON.stringify(apiB.by.sensor && { status: apiB.by.sensor.status, is_idle: apiB.by.sensor.is_idle, stale_reason: apiB.by.sensor.stale_reason }));

      await waitDom('(() => { const c = document.querySelector("#sources-grid"); return !!c && c.innerText.indexOf("空闲（设备在线）") < 0 && /🟡 过期/.test(c.innerText); })()',
        12000, '掉线后卡片回到 过期');
      let cardsB = [];
      for (let i = 0; i < 6; i++) {
        cardsB = await readCards();
        const s = sensorCard(cardsB);
        if (s && /过期/.test(s.badge) && /已过期/.test(s.age)) break;
        await new Promise((r) => setTimeout(r, 150));
      }
      const sB = sensorCard(cardsB);
      rec.step('B 页面传感器卡片', JSON.stringify(sB));
      rec.assert('B 掉线后传感器卡片显示「🟡 过期」+「[已过期]」（真陈旧才告警）',
        !!sB && /过期/.test(sB.badge) && /\[已过期\]/.test(sB.age) && !/上次观测/.test(sB.age),
        sB ? (sB.badge + ' | ' + sB.age) : JSON.stringify(cardsB.map((c) => c.name)));
      await waitDom('(() => { const e = document.querySelector("#connection-state"); return !!e && /STALE/.test(e.innerText); })()',
        8000, '顶部状态 STALE');
      const topB = await page.evaluate([
        '(() => ({',
        '  conn: ((document.querySelector("#connection-state") || {}).innerText || "").trim(),',
        '  devTime: ((document.querySelector("#dev-time") || {}).innerText || "").trim(),',
        '}))()',
      ].join('\n'));
      rec.assert('B 顶部连接态变为 STALE，DEVICE 年龄不再标「空闲」',
        /STALE/.test(topB.conn) && !/空闲/.test(topB.devTime), JSON.stringify(topB));

      const shot2 = await page.screenshot(path.join(rec.outDir, 'idle_age_02_offline_stale.png'), { fullPage: true });
      rec.screenshots.push({ file: 'evidence/week18/idle_age_02_offline_stale.png', bytes: shot2.bytes, at: new Date().toISOString() });

      fs.writeFileSync(path.join(rec.outDir, 'idle_age_states.json'), JSON.stringify({
        at: new Date().toISOString(),
        injected: { online_idle: { network: nowIso, sensor: oldIso, device_cache: nowIso }, offline: { network: nowMinus300 } },
        A_online_idle: { api: { device_online: apiA.body.device_online, sensor: apiA.by.sensor }, card: sA, top: topA, hints: hintsA },
        B_offline: { api: { device_online: apiB.body.device_online, sensor: apiB.by.sensor }, card: sB, top: topB },
        note: 'source_states 为合成状态注入（非真机新观测）；真机 ≥10 分钟观察见 tools/observe_week13_idle_gap.py。',
      }, null, 2), 'utf8');

      rec.assert('全过程无 JS 控制台错误', page.consoleErrors.length === 0,
        page.consoleErrors.length ? JSON.stringify(page.consoleErrors.slice(0, 5)) : '0 条');
      rec.note('本用例注入的是 source_states 状态，用于验证「在线空闲 vs 掉线过期」判定与渲染；'
        + '不是一次真机 ≥10 分钟观察（板子当前不在线）。真机观察在板子在线时运行 tools/observe_week13_idle_gap.py。');
      rec.note('status 字段仍保留 API 的 stale（不破坏第17周用例对投递行与 API 一致性的校验），'
        + '空闲语义由新增 is_idle/stale_reason 驱动页面显示。');
    } finally {
      // 还原源状态（先恢复备份行；备份里没有的行删除）
      for (const b of backups) {
        const cols = Object.keys(b).filter((k) => k !== 'id');
        const setClause = cols.map((c) => c + '=' + sqlVal(b[c])).join(', ');
        await probeDb(['--db', DB, '--exec',
          "UPDATE source_states SET " + setClause + " WHERE source_name='" + sqlEsc(b.source_name) + "'"]);
      }
      const extra = TARGETS.filter((n) => !backupNames.includes(n));
      for (const n of extra) {
        await probeDb(['--db', DB, '--exec', "DELETE FROM source_states WHERE source_name='" + sqlEsc(n) + "'"]);
      }
      rec.step('还原 source_states', '已恢复 ' + backups.length + ' 行' + (extra.length ? '，删除新增 ' + extra.join(',') : ''));
    }
  },
};
