'use strict';

const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const https = require('node:https');

/** 把用户输入规范成控制台根地址；只接受 http/https。 */
function normalizeServerUrl(input) {
  let raw = String(input || '').trim();
  if (!raw) return '';
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(raw)) raw = 'http://' + raw;
  let u;
  try {
    u = new URL(raw);
  } catch {
    return '';
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return '';
  if (u.username || u.password) return '';
  if (!u.hostname) return '';
  u.hash = '';
  u.search = '';
  let pathname = u.pathname.replace(/\/+$/, '');
  if (pathname === '/') pathname = '';
  return u.origin + pathname;
}

function consoleUrl(base) {
  const normalized = normalizeServerUrl(base);
  return normalized ? normalized + '/' : '';
}

function sameOrigin(a, b) {
  try {
    return new URL(a).origin === new URL(b).origin;
  } catch {
    return false;
  }
}

/** 读取配置文件；损坏或缺失时返回安全默认值。 */
function loadConfig(file) {
  try {
    const raw = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (raw && typeof raw === 'object') {
      return {
        serverUrl: typeof raw.serverUrl === 'string' ? normalizeServerUrl(raw.serverUrl) : '',
        updatedAt: typeof raw.updatedAt === 'string' ? raw.updatedAt : '',
      };
    }
  } catch {
    // 首次运行或配置文件损坏：回退默认值
  }
  return { serverUrl: '', updatedAt: '' };
}

function saveConfig(file, patch) {
  const current = loadConfig(file);
  const next = { ...current, ...patch };
  if ('serverUrl' in next) next.serverUrl = normalizeServerUrl(next.serverUrl);
  next.updatedAt = new Date().toISOString();
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(next, null, 2), 'utf8');
  fs.renameSync(tmp, file);
  return next;
}

/** 探测 /healthz；超时与网络异常都变成可读结果，不抛异常。 */
function probeServer(base, timeoutMs = 5000) {
  return new Promise((resolve) => {
    const normalized = normalizeServerUrl(base);
    if (!normalized) {
      resolve({ ok: false, status: 0, latencyMs: 0, bigrobot: false, message: '地址格式不正确，需要 http:// 或 https:// 开头的完整地址' });
      return;
    }
    let target;
    try {
      target = new URL(normalized + '/healthz');
    } catch {
      resolve({ ok: false, status: 0, latencyMs: 0, bigrobot: false, message: '地址无法解析' });
      return;
    }
    const started = Date.now();
    const lib = target.protocol === 'https:' ? https : http;
    const req = lib.request(
      target,
      { method: 'GET', timeout: timeoutMs, headers: { Accept: 'application/json,text/plain,*/*' } },
      (res) => {
        let body = '';
        res.setEncoding('utf8');
        res.on('data', (chunk) => {
          if (body.length < 4096) body += chunk;
        });
        res.on('end', () => {
          const latencyMs = Date.now() - started;
          let payload = null;
          try {
            payload = JSON.parse(body);
          } catch {
            // 非 JSON 也允许：可能是反向代理首页
          }
          const bigrobot = Boolean(payload && typeof payload === 'object' && payload.code === 0);
          const ok = (res.statusCode || 0) >= 200 && (res.statusCode || 0) < 400;
          let message;
          if (ok && bigrobot) message = `已连接 BigRobot 服务（${latencyMs} ms）`;
          else if (ok) message = `地址可访问（HTTP ${res.statusCode}），但未识别为 BigRobot 健康检查响应`;
          else message = `服务返回 HTTP ${res.statusCode}`;
          resolve({ ok, status: res.statusCode || 0, latencyMs, bigrobot, message });
        });
      },
    );
    req.on('timeout', () => {
      req.destroy(new Error('timeout'));
    });
    req.on('error', (err) => {
      const code = err && err.code ? err.code : '';
      const msg =
        code === 'ECONNREFUSED' ? '连接被拒绝：服务未启动，或本地端口转发未开启'
        : code === 'ENOTFOUND' ? '域名解析失败，请检查地址'
        : code === 'ETIMEDOUT' || err.message === 'timeout' ? '连接超时，请检查网络或服务状态'
        : err.message && err.message.includes('certificate') ? 'HTTPS 证书校验失败，请使用受信任的证书'
        : `连接失败${code ? '（' + code + '）' : ''}`;
      resolve({ ok: false, status: 0, latencyMs: Date.now() - started, bigrobot: false, message: msg });
    });
    req.end();
  });
}

module.exports = { normalizeServerUrl, consoleUrl, sameOrigin, loadConfig, saveConfig, probeServer };
