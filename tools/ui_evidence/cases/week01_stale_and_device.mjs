/**
 * 第1周：停采判定 + 设备归属（2026-12-16 新增）
 * 服务：week1_periodic_upload / 端口 5001
 *
 * 为什么加这条用例
 * ----------------
 * 2026-12-16 复核第1周当堂验证原文时，发现两处"语义接近但判据不对"：
 *
 * 1. 「停采后保留旧时间、提示未更新」
 *    改前判据：ax/ay/az 三个值连续 15 次完全相同 → 判定 STALE。
 *    为什么错：板子搁桌上不动，读数本来就几乎不变（固件还会取整抹噪声），
 *    于是「板子在线、页面报 STALE」在静态场景下必现误报。
 *    "停采"的语义是「没有新数据到达」，正确判据是 server_time 不再推进。
 *
 * 2. 「核对数据来自本组设备」
 *    改前：device_id 照单全收，谁 POST 一个 group01_esp32s3eye 都能写进库，
 *    页面上"数据来自本组设备"这句话没有任何依据。
 *
 * 本用例验证的就是这两处的**修复后行为**，防止以后改回去。
 *
 * 边界（不粉饰）
 * --------------
 * · 本用例不连真板子。上传用 HTTP POST /api/upload，payload 与固件 main.c 的
 *   upload_task 一致，验证的是服务端判定与页面渲染。
 * · 「停采」这一段是通过**停止发帖**来造出来的：先连续 POST 让 server_time 推进，
 *   然后停手，等超过 STALE_AFTER_MS，看页面是否报「未更新」且保留旧时间。
 *   这能证明判据是看时间推进，不能证明"拔掉板子电源"那种物理停采
 *   （那需要人到板子旁边，见 evidence 里第18周同类说明）。
 */
import fs from 'node:fs';
import path from 'node:path';

export const uiCase = {
  id: 'week01_stale_and_device',
  week: 'week1',
  title: '第1周 停采提示「未更新」+ 保留旧时间 + 本组设备归属判定',
  evidenceSubdir: 'week01',
  server: { dir: 'week1_periodic_upload', port: 5001 },
  meta: {
    '被测能力': '大纲第1周当堂验证「停采后保留旧时间、提示未更新」「核对数据来自本组设备」',
    '被测入口': '页面 #connection-state / #dev-verify 轮询 /api/latest',
    '停采怎么造': '先连续 POST /api/upload 推进 server_time，再停手等 >15s（不是拔电源）',
    '设备归属怎么造': '分别以本组标识 group01_esp32s3eye 和别组标识 POST，看 verified 与页面文案',
    '未覆盖': '真板子物理停采（需人到板子旁）；固件侧的 device_id 取值正确性',
  },

  async run({ page, rec, server, probeDb }) {
    const q = async (sql) => {
      const r = await probeDb(['--db', 'week1', '--sql', sql]);
      return r.rows || [];
    };
    const upload = (deviceId, ax, ay, az) => fetch(server.base + '/api/upload', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        device_id: deviceId, ax, ay, az,
        device_time: new Date().toISOString().slice(0, 19).replace('T', ' '),
      }),
    }).then((r) => r.json());

    const readConn = () => page.evaluate(
      '(()=>{const e=document.querySelector("#connection-state");return e?e.innerText.trim():"";})()');
    const readVerify = () => page.evaluate(
      '(()=>{const e=document.querySelector("#dev-verify");return e?e.innerText.trim():"";})()');
    const readSrvTime = () => page.evaluate(
      '(()=>{const e=document.querySelector("#srv-time");return e?e.innerText.trim():"";})()');

    // ── A. 本组设备持续上报：应显示 ONLINE + 「本组设备」──
    await page.goto(server.base + '/');
    await page.waitForSelector('#connection-state', { timeoutMs: 30000 });

    // 连发几次，让 server_time 推进（页面 200ms 轮询，给足时间观察到变化）
    for (let i = 0; i < 4; i++) {
      await upload('group01_esp32s3eye', 0.01 + i * 0.01, -0.02, 9.79);
      await new Promise((r) => setTimeout(r, 400));
    }
    await new Promise((r) => setTimeout(r, 1200));

    const connA = await readConn();
    const verifyA = await readVerify();
    const srvA = await readSrvTime();
    rec.step('A 本组设备持续上报', JSON.stringify({ conn: connA, verify: verifyA, srvTime: srvA }));
    rec.assert('A 有数据时显示在线态（不是未更新）',
      /ONLINE|在线/.test(connA) && !/未更新/.test(connA), connA);
    rec.assert('A 页面标明「本组设备」（这是"核对数据来自本组设备"的界面依据）',
      /本组设备/.test(verifyA) && !/非本组/.test(verifyA), verifyA);
    rec.assert('A 显示了服务端时间（保留旧时间的前提是页面本来就在显示时间）',
      /\d{2}:\d{2}:\d{2}/.test(srvA), srvA);

    // ── B. 别的组上报：必须标成「非本组来源」──
    // 这里刻意用完全相同的数值，证明判定靠 device_id 而不是靠数值特征
    await upload('group02_esp32s3eye', 0.01, -0.02, 9.79);
    await new Promise((r) => setTimeout(r, 1200));
    const verifyB = await readVerify();
    const dbB = (await q(
      'SELECT device_id, verified, ax, ay, az FROM accelerometer ORDER BY id DESC LIMIT 1'))[0] || {};
    rec.step('B 别组设备上报', JSON.stringify({ verify: verifyB, db: dbB }));
    rec.assert('B 别的组上报后页面显示「非本组来源」',
      /非本组/.test(verifyB), verifyB);
    rec.assert('B 库中该行 verified=0（判定落在数据里，不是只在页面上写一句）',
      String(dbB.verified) === '0' || dbB.verified === 0, JSON.stringify(dbB));

    // ── C. 停采：停手等 >15s，页面必须提示「未更新」且保留旧时间 ──
    const beforeStop = await readSrvTime();
    await new Promise((r) => setTimeout(r, 17000));   // > STALE_AFTER_MS(15s)
    const connC = await readConn();
    const srvC = await readSrvTime();
    rec.step('C 停采 17s 后', JSON.stringify({ conn: connC, srvTime_before: beforeStop, srvTime_after: srvC }));
    rec.assert('C 停采后明确提示「未更新」（大纲原文用词，不是只说 STALE）',
      /未更新/.test(connC), connC);
    rec.assert('C 提示里带上"多久没新数据"，说明依据是时间而非数值不变',
      /\d+\s*s/.test(connC), connC);
    rec.assert('C 仍显示旧时间戳（保留旧时间，不清空成 --:--:--）',
      /\d{2}:\d{2}:\d{2}/.test(srvC) && srvC === beforeStop, beforeStop + ' -> ' + srvC);

    // ── D. 关键对照：数值完全不变，但仍在发帖 → 不得报「未更新」──
    // 这一段是本次修复的核心：改前只要三个值不变就报 STALE，D 段必然 FAIL。
    // 改后判据看 server_time，所以"值一样但时间在推进"必须显示在线。
    const fixedAx = 0.5, fixedAy = 0.5, fixedAz = 9.8;
    for (let i = 0; i < 4; i++) {
      await upload('group01_esp32s3eye', fixedAx, fixedAy, fixedAz);
      await new Promise((r) => setTimeout(r, 400));
    }
    await new Promise((r) => setTimeout(r, 800));
    const connD = await readConn();
    rec.step('D 数值恒定为 (0.5,0.5,9.8) 但持续发帖', connD);
    rec.assert('D 数值完全不变但时间在推进 → 不得判成停采（这是原缺陷的核心场景）',
      !/未更新/.test(connD), connD);

    // ── E. 恢复后回到在线态，且归属重新判定为本组 ──
    const verifyE = await readVerify();
    rec.assert('E 本组恢复上报后，「本组设备」标记重新出现',
      /本组设备/.test(verifyE) && !/非本组/.test(verifyE), verifyE);

    await page.screenshot(path.join(rec.outDir, '01_stale_and_verify.png'));
    rec.screenshots.push({
      file: 'evidence/week01/01_stale_and_verify.png',
      bytes: fs.statSync(path.join(rec.outDir, '01_stale_and_verify.png')).size,
      at: new Date().toISOString(),
    });

    fs.writeFileSync(path.join(rec.outDir, 'stale_device_probe.json'), JSON.stringify({
      at: new Date().toISOString(),
      A_online_verified: { conn: connA, verify: verifyA, srvTime: srvA },
      B_foreign_device: { verify: verifyB, db: dbB },
      C_after_silence: { conn: connC, srv_before: beforeStop, srv_after: srvC },
      D_same_values_still_posting: connD,
      E_recovered_verify: verifyE,
      note: '停采是"停手不发帖"造出来的，不是拔电源；真机物理停采需人到板子旁。',
    }, null, 2), 'utf8');

    rec.note('停采场景用「停止 POST」造成，等价于"没有新数据到达"这一个条件，'
      + '但不能替代"拔掉板子电源"那种物理停采——后者需人到板子旁，本用例不冒充。');
    rec.note('D 段是本用例的关键对照：改前判据是"数值不变"，D 段必然 FAIL；'
      + '改后判据是"server_time 不推进"，D 段通过。这条防的就是改回去。');
    rec.note('设备归属判定只看 device_id，不拒绝非本组数据入库（打 verified=0 并告警），'
      + '这样共享设备/换板子时链路不断，同时"是否本组"有据可查。');
  },
};