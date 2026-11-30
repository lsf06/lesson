/**
 * http.mjs - 用 node:http 发请求（刻意不用全局 fetch）
 *
 * 原因：本机 Node 24 的 undici 在「AbortSignal.timeout + 短连接」场景下会触发
 *   AssertionError [ERR_ASSERTION]: assert(!this.paused)  (node:internal/deps/undici)
 * 直接崩掉取证进程。这里用 node:http + agent:false + 手工超时，避开该问题。
 */
import http from 'node:http';
import https from 'node:https';

export function request(url, { method = 'GET', body = null, timeoutMs = 120000, headers = {} } = {}) {
  return new Promise((resolve, reject) => {
    const t0 = Date.now();
    const u = new URL(url);
    const isHttps = u.protocol === 'https:';
    const payload = body === null ? null : (typeof body === 'string' ? body : JSON.stringify(body));
    const h = { ...headers };
    if (payload !== null) {
      h['Content-Type'] = h['Content-Type'] || 'application/json';
      h['Content-Length'] = Buffer.byteLength(payload);
    }
    const req = (isHttps ? https : http).request({
      protocol: u.protocol,
      hostname: u.hostname,
      port: u.port || (isHttps ? 443 : 80),
      path: u.pathname + u.search,
      method,
      headers: h,
      agent: false,
    }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8');
        let json = null;
        try { json = JSON.parse(text); } catch (e) { /* not json */ }
        resolve({ status: res.statusCode, headers: res.headers, text, json, ms: Date.now() - t0 });
      });
      res.on('error', reject);
    });
    req.setTimeout(timeoutMs, () => { req.destroy(new Error('HTTP timeout ' + timeoutMs + 'ms: ' + url)); });
    req.on('error', reject);
    if (payload !== null) req.write(payload);
    req.end();
  });
}

export const get = (url, opts) => request(url, { ...(opts || {}), method: 'GET' });
export const post = (url, body, opts) => request(url, { ...(opts || {}), method: 'POST', body });
