/**
 * summarize.mjs - 汇总 evidence/<week>/assertions.json 到 evidence/ui_evidence/summary.md + summary.json
 *
 * 当用例分批跑（每次 run.mjs 只写自己那批的汇总）时，用本脚本生成总表。
 *   node tools/ui_evidence/summarize.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const EVIDENCE = path.join(REPO, 'evidence');

const dirs = fs.readdirSync(EVIDENCE, { withFileTypes: true })
  .filter((d) => d.isDirectory() && d.name !== 'ui_evidence')
  .map((d) => d.name);

const rows = [];
for (const d of dirs) {
  const f = path.join(EVIDENCE, d, 'assertions.json');
  if (!fs.existsSync(f)) continue;
  try {
    const raw = fs.readFileSync(f, 'utf8');
    const j = JSON.parse(raw.charCodeAt(0) === 0xfeff ? raw.slice(1) : raw);
    rows.push({ dir: d, ...j });
  } catch (e) {
    rows.push({ dir: d, case: d, status: 'UNREADABLE', error: String(e), assertions: [] });
  }
}
rows.sort((a, b) => String(a.case).localeCompare(String(b.case)));

const totals = {
  cases: rows.length,
  pass: rows.filter((r) => r.status === 'PASS').length,
  fail: rows.filter((r) => r.status === 'FAIL').length,
  error: rows.filter((r) => r.status === 'ERROR').length,
};

const out = {
  at: new Date().toISOString(),
  totals,
  cases: rows.map((r) => ({
    case: r.case, title: r.title, status: r.status, dir: 'evidence/' + r.dir,
    assertions: (r.assertions || []).length,
    failed: (r.assertions || []).filter((a) => !a.ok).length,
    durationMs: r.durationMs,
    screenshots: (r.screenshots || []).map((s) => s.file),
    metrics: r.metrics || [],
  })),
};

fs.mkdirSync(path.join(EVIDENCE, 'ui_evidence'), { recursive: true });
fs.writeFileSync(path.join(EVIDENCE, 'ui_evidence', 'summary.json'), JSON.stringify(out, null, 2), 'utf8');

const md = [];
md.push('# 浏览器渲染证据汇总（headless Chrome + CDP）');
md.push('');
md.push('- 汇总时间：' + out.at);
md.push('- 用例：' + totals.cases + '，PASS ' + totals.pass + '，FAIL ' + totals.fail + '，ERROR ' + totals.error);
md.push('');
md.push('| 用例 | 结论 | 断言(通过/总) | 耗时 | 证据目录 | 截图数 |');
md.push('| :-- | :-- | :-- | :-- | :-- | :-- |');
for (const c of rows) {
  const a = (c.assertions || []).length;
  const f = (c.assertions || []).filter((x) => !x.ok).length;
  md.push('| ' + c.case + ' | ' + (c.status === 'PASS' ? 'PASS' : '**' + c.status + '**') + ' | ' +
    (a - f) + '/' + a + ' | ' + (c.durationMs ? (c.durationMs / 1000).toFixed(1) + ' s' : '-') + ' | ' +
    'evidence/' + c.dir + '/ | ' + ((c.screenshots || []).length) + ' |');
}
md.push('');
const failed = rows.flatMap((c) => (c.assertions || []).filter((a) => !a.ok).map((a) => ({ c: c.case, a })));
if (failed.length) {
  md.push('## 失败断言');
  md.push('');
  for (const f of failed) md.push('- **' + f.c.case + '** — ' + f.a.name + '：' + String(f.a.detail || '(无详情)').slice(0, 400));
  md.push('');
}
md.push('> 数据来源：所有截图与 DOM 断言都来自真实 Chrome 渲染。页面里的数值来自各周 SQLite 库内既有历史/演示数据，');
md.push('> 或由测试接口 / CDP 注入的故障态（逐条在各自 report.md 标注），不是本工具运行期间从真机采集的。');
md.push('');
fs.writeFileSync(path.join(EVIDENCE, 'ui_evidence', 'summary.md'), md.join('\n'), 'utf8');

console.log('cases=' + totals.cases + ' PASS=' + totals.pass + ' FAIL=' + totals.fail + ' ERROR=' + totals.error);
for (const r of rows) console.log('  ' + String(r.status).padEnd(5) + ' ' + r.case + '  (' + ((r.assertions || []).filter((a) => !a.ok).length) + '/' + (r.assertions || []).length + ' 失败)');
