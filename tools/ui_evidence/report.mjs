/**
 * report.mjs - 断言记录器：同时产出 assertions.json 与 report.md
 */
import fs from 'node:fs';
import path from 'node:path';

export class Recorder {
  constructor({ id, title, outDir, meta = {} }) {
    this.id = id;
    this.title = title;
    this.outDir = outDir;
    this.meta = meta;
    this.steps = [];
    this.assertions = [];
    this.notes = [];
    this.screenshots = [];
    this.metrics = [];
    this.startedAt = Date.now();
    this.error = null;
    fs.mkdirSync(outDir, { recursive: true });
  }

  step(name, detail) {
    const rec = { name, detail: detail === undefined ? null : detail, at: new Date().toISOString(), tRelMs: Date.now() - this.startedAt };
    this.steps.push(rec);
    return rec;
  }

  assert(name, ok, detail) {
    const rec = { name, ok: !!ok, detail: detail === undefined ? null : detail, at: new Date().toISOString() };
    this.assertions.push(rec);
    return rec.ok;
  }

  note(text) { this.notes.push(text); }

  metric(name, value, unit, extra) {
    this.metrics.push({ name, value, unit: unit || '', extra: extra === undefined ? null : extra });
  }

  async shot(page, filename, opts) {
    const file = path.join(this.outDir, filename);
    const r = await page.screenshot(file, opts);
    const rel = path.relative(path.dirname(path.dirname(this.outDir)), file).split(path.sep).join('/');
    this.screenshots.push({ file: rel, bytes: r.bytes, at: new Date().toISOString() });
    return rel;
  }

  get failures() { return this.assertions.filter((a) => !a.ok); }
  get pass() { return this.assertions.length > 0 && this.failures.length === 0 && !this.error; }
  get status() { return this.error ? 'ERROR' : this.pass ? 'PASS' : 'FAIL'; }

  async save() {
    const payload = {
      case: this.id, title: this.title, status: this.status,
      startedAt: new Date(this.startedAt).toISOString(),
      durationMs: Date.now() - this.startedAt,
      meta: this.meta, steps: this.steps, assertions: this.assertions,
      metrics: this.metrics, screenshots: this.screenshots, notes: this.notes,
      error: this.error,
    };
    fs.writeFileSync(path.join(this.outDir, 'assertions.json'), JSON.stringify(payload, null, 2), 'utf8');
    fs.writeFileSync(path.join(this.outDir, 'report.md'), this.toMarkdown(), 'utf8');
    return payload;
  }

  toMarkdown() {
    const p = [];
    p.push('# 用例证据：' + this.title);
    p.push('');
    p.push('- 用例 ID：`' + this.id + '`');
    p.push('- 结论：**' + this.status + '**（断言 ' + this.assertions.length + ' 条，失败 ' + this.failures.length + ' 条）');
    p.push('- 运行开始：' + new Date(this.startedAt).toISOString() + '（耗时 ' + ((Date.now() - this.startedAt) / 1000).toFixed(1) + ' s）');
    for (const [k, v] of Object.entries(this.meta)) p.push('- ' + k + '：' + v);
    p.push('');

    p.push('## 断言结果');
    p.push('');
    p.push('| # | 断言 | 结果 | 证据 / 详情 |');
    p.push('| :-- | :-- | :-- | :-- |');
    this.assertions.forEach((a, i) => {
      const detail = (a.detail === null ? '' : String(a.detail)).replace(/\|/g, '\\|').replace(/\n/g, ' ');
      p.push('| ' + (i + 1) + ' | ' + a.name.replace(/\|/g, '\\|') + ' | ' + (a.ok ? 'PASS' : '**FAIL**') + ' | ' + detail + ' |');
    });
    p.push('');

    if (this.metrics.length) {
      p.push('## 指标 / 时延');
      p.push('');
      p.push('| 指标 | 值 | 备注 |');
      p.push('| :-- | :-- | :-- |');
      for (const m of this.metrics) p.push('| ' + m.name + ' | ' + m.value + ' ' + m.unit + ' | ' + (m.extra === null ? '' : String(m.extra).replace(/\|/g, '\\|')) + ' |');
      p.push('');
    }

    if (this.screenshots.length) {
      p.push('## 截图');
      p.push('');
      for (const s of this.screenshots) p.push('- `' + s.file + '`（' + s.bytes + ' B）');
      p.push('');
    }

    if (this.steps.length) {
      p.push('## 步骤时间线');
      p.push('');
      p.push('| 相对耗时 | 时间 | 步骤 | 详情 |');
      p.push('| :-- | :-- | :-- | :-- |');
      for (const s of this.steps) {
        p.push('| +' + s.tRelMs + ' ms | ' + s.at + ' | ' + s.name.replace(/\|/g, '\\|') + ' | ' + (s.detail === null ? '' : String(s.detail).replace(/\|/g, '\\|').replace(/\n/g, ' ')) + ' |');
      }
      p.push('');
    }

    if (this.notes.length) {
      p.push('## 说明 / 数据来源标注');
      p.push('');
      for (const n of this.notes) p.push('- ' + n);
      p.push('');
    }

    if (this.failures.length) {
      p.push('## 失败详情');
      p.push('');
      for (const f of this.failures) p.push('- **' + f.name + '**：' + (f.detail === null ? '(无详情)' : f.detail));
      p.push('');
    }

    if (this.error) { p.push('## 用例异常'); p.push(''); p.push('```'); p.push(this.error); p.push('```'); p.push(''); }
    return p.join('\n');
  }
}

export function fmtMs(ms) { return (Math.round(ms * 10) / 10).toFixed(1) + ' ms'; }

export function stats(values) {
  if (!values.length) return { n: 0 };
  const s = [...values].sort((a, b) => a - b);
  const sum = s.reduce((a, b) => a + b, 0);
  const med = s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
  return {
    n: s.length,
    min: Math.round(s[0] * 10) / 10,
    max: Math.round(s[s.length - 1] * 10) / 10,
    median: Math.round(med * 10) / 10,
    mean: Math.round((sum / s.length) * 10) / 10,
    samples: s.map((v) => Math.round(v * 10) / 10),
  };
}
