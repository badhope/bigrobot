'use strict';

const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const https = require('node:https');

const MAX_RECENT_SERVERS = 5;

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

function normalizeRecent(list) {
  const out = [];
  for (const item of Array.isArray(list) ? list : []) {
    const url = normalizeServerUrl(item);
    if (url && !out.includes(url)) out.push(url);
    if (out.length >= MAX_RECENT_SERVERS) break;
  }
  return out;
}

function addRecentServer(list, url) {
  const normalized = normalizeServerUrl(url);
  const merged = normalizeRecent([normalized, ...(Array.isArray(list) ? list : [])]);
  return merged;
}

/**
 * 读取配置；字段缺失或损坏时回退默认值。
 * 保留当前配置结构，不保留旧版本兼容分支。
 */
function loadConfig(file) {
  let raw = null;
  try {
    const parsed = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (parsed && typeof parsed === 'object') raw = parsed;
  } catch {
    raw = null;
  }
  const serverUrl = raw ? normalizeServerUrl(raw.serverUrl) : '';
  let recentServers = raw ? normalizeRecent(raw.recentServers) : [];
  if (serverUrl && !recentServers.includes(serverUrl)) {
    recentServers = addRecentServer(recentServers, serverUrl);
  }
  return {
    serverUrl,
    recentServers,
    closeToTray: Boolean(raw && raw.closeToTray),
    healthMonitor: !raw || raw.healthMonitor !== false,
    updatedAt: raw && typeof raw.updatedAt === 'string' ? raw.updatedAt : '',
  };
}

function saveConfig(file, patch) {
  const current = loadConfig(file);
  const next = { ...current, ...(patch && typeof patch === 'object' ? patch : {}) };
  next.serverUrl = normalizeServerUrl(next.serverUrl);
  next.recentServers = normalizeRecent(next.recentServers);
  if (next.serverUrl) next.recentServers = addRecentServer(next.recentServers, next.serverUrl);
  next.closeToTray = Boolean(next.closeToTray);
  next.healthMonitor = next.healthMonitor !== false;
  next.updatedAt = new Date().toISOString();
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(next, null, 2), 'utf8');
  fs.renameSync(tmp, file);
  return next;
}

function describeProbeError(err) {
  const code = err && err.code ? err.code : '';
  const message = err && err.message ? String(err.message) : '';
  if (code === 'ECONNREFUSED') return '连接被拒绝：服务未启动，或本地端口转发未开启';
  if (code === 'ENOTFOUND' || code === 'EAI_AGAIN') return '域名解析失败，请检查地址或 DNS';
  if (code === 'ETIMEDOUT' || code === 'ESOCKETTIMEDOUT' || message === 'timeout') return '连接超时，请检查网络或服务状态';
  if (code === 'ECONNRESET' || code === 'EPIPE') return '连接被服务器重置，请检查反向代理或服务日志';
  if (code === 'EHOSTUNREACH' || code === 'ENETUNREACH') return '网络不可达，请检查当前网络或服务器地址';
  if (
    code === 'DEPTH_ZERO_SELF_SIGNED_CERT' ||
    code === 'SELF_SIGNED_CERT_IN_CHAIN' ||
    code === 'UNABLE_TO_VERIFY_LEAF_SIGNATURE' ||
    code === 'CERT_HAS_EXPIRED' ||
    code === 'ERR_TLS_CERT_ALTNAME_INVALID' ||
    /certificate|self[- ]signed/i.test(message)
  ) {
    return 'HTTPS 证书校验失败，请使用受信任的证书或改用正确的域名';
  }
  return `连接失败${code ? '（' + code + '）' : ''}`;
}

/** 探测 /healthz；超时与网络异常都变成可读结果，不抛异常。 */
function probeServer(base, timeoutMs = 5000) {
  const timeout = Math.max(1000, Math.min(Number(timeoutMs) || 5000, 15000));
  return new Promise((resolve) => {
    const normalized = normalizeServerUrl(base);
    if (!normalized) {
      resolve({
        ok: false,
        status: 0,
        latencyMs: 0,
        bigrobot: false,
        message: '地址格式不正确，需要 http:// 或 https:// 开头的完整地址',
        url: '',
      });
      return;
    }
    let target;
    try {
      target = new URL(normalized + '/healthz');
    } catch {
      resolve({ ok: false, status: 0, latencyMs: 0, bigrobot: false, message: '地址无法解析', url: normalized });
      return;
    }
    const started = Date.now();
    const lib = target.protocol === 'https:' ? https : http;
    const req = lib.request(
      target,
      { method: 'GET', timeout, headers: { Accept: 'application/json,text/plain,*/*' } },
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
          const status = res.statusCode || 0;
          const ok = status >= 200 && status < 400;
          let message;
          if (ok && bigrobot) message = `已连接 BigRobot 服务（${latencyMs} ms）`;
          else if (ok) message = `地址可访问（HTTP ${status}），但未识别为 BigRobot 健康检查响应`;
          else message = `服务返回 HTTP ${status}`;
          resolve({ ok, status, latencyMs, bigrobot, message, url: normalized });
        });
      },
    );
    req.on('timeout', () => {
      req.destroy(new Error('timeout'));
    });
    req.on('error', (err) => {
      resolve({
        ok: false,
        status: 0,
        latencyMs: Date.now() - started,
        bigrobot: false,
        message: describeProbeError(err),
        url: normalized,
      });
    });
    req.end();
  });
}

module.exports = {
  MAX_RECENT_SERVERS,
  normalizeServerUrl,
  consoleUrl,
  sameOrigin,
  normalizeRecent,
  addRecentServer,
  loadConfig,
  saveConfig,
  describeProbeError,
  probeServer,
};