'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { fileURLToPath } = require('node:url');

const MAX_PROFILES = 8;
const BASE_HEALTH_INTERVAL_MS = 60000;
const MAX_HEALTH_INTERVAL_MS = 300000;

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
    const ua = new URL(a);
    const ub = new URL(b);
    // file:/about:/data: 等不透明源的 origin 都序列化为 "null"，不能互相判同源。
    if (ua.origin === 'null' || ub.origin === 'null') return false;
    return ua.origin === ub.origin;
  } catch {
    return false;
  }
}

function defaultProfileName(url) {
  try {
    const u = new URL(url);
    return (u.host || '控制台').slice(0, 40);
  } catch {
    return '控制台';
  }
}

/** 规范化环境档案列表：URL 去重、名称补全、最多 8 个，当前地址排第一。 */
function normalizeProfiles(list, currentUrl) {
  const current = normalizeServerUrl(currentUrl);
  const out = [];
  for (const item of Array.isArray(list) ? list : []) {
    if (!item || typeof item !== 'object') continue;
    const url = normalizeServerUrl(item.url);
    if (!url || out.some((p) => p.url === url)) continue;
    const name = typeof item.name === 'string' && item.name.trim()
      ? item.name.trim().slice(0, 40)
      : defaultProfileName(url);
    out.push({ name, url });
    if (out.length >= MAX_PROFILES) break;
  }
  if (current) {
    const existing = out.find((p) => p.url === current);
    const rest = out.filter((p) => p.url !== current);
    out.length = 0;
    out.push(existing || { name: defaultProfileName(current), url: current }, ...rest);
    if (out.length > MAX_PROFILES) out.length = MAX_PROFILES;
  }
  return out;
}

/** 读取配置；字段缺失或损坏时回退安全默认值。 */
function loadConfig(file) {
  let raw = null;
  try {
    const parsed = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (parsed && typeof parsed === 'object') raw = parsed;
  } catch {
    raw = null;
  }
  const serverUrl = raw ? normalizeServerUrl(raw.serverUrl) : '';
  return {
    serverUrl,
    profiles: raw ? normalizeProfiles(raw.profiles, serverUrl) : [],
    closeToTray: Boolean(raw && raw.closeToTray),
    healthMonitor: !raw || raw.healthMonitor !== false,
    startMinimized: Boolean(raw && raw.startMinimized),
    launchAtLogin: raw ? raw.launchAtLogin === true : false,
    updatedAt: raw && typeof raw.updatedAt === 'string' ? raw.updatedAt : '',
  };
}

function saveConfig(file, patch) {
  const current = loadConfig(file);
  const next = { ...current, ...(patch && typeof patch === 'object' ? patch : {}) };
  next.serverUrl = normalizeServerUrl(next.serverUrl);
  next.profiles = normalizeProfiles(next.profiles, next.serverUrl);
  next.closeToTray = Boolean(next.closeToTray);
  next.healthMonitor = next.healthMonitor !== false;
  next.startMinimized = Boolean(next.startMinimized);
  next.launchAtLogin = next.launchAtLogin === true;
  next.updatedAt = new Date().toISOString();
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(next, null, 2), 'utf8');
  fs.renameSync(tmp, file);
  return next;
}

/** 保存当前服务器并更新命名环境档案；同名 URL 覆盖名称。 */
function saveServerProfile(file, url, name) {
  const normalized = normalizeServerUrl(url);
  if (!normalized) return null;
  const cfg = loadConfig(file);
  const existing = cfg.profiles.find((p) => p.url === normalized);
  const preferred = typeof name === 'string' ? name.trim().slice(0, 40) : '';
  const finalName = preferred || (existing && existing.name) || defaultProfileName(normalized);
  const profiles = normalizeProfiles(
    [{ name: finalName, url: normalized }, ...cfg.profiles.filter((p) => p.url !== normalized)],
    normalized,
  );
  return saveConfig(file, { serverUrl: normalized, profiles });
}

/** 可导出的纯配置对象：不包含 Cookie、Token 或任何凭据。 */
function portableConfig(config) {
  const cfg = config && typeof config === 'object' ? config : {};
  const serverUrl = normalizeServerUrl(cfg.serverUrl);
  return {
    serverUrl,
    profiles: normalizeProfiles(cfg.profiles, serverUrl),
    closeToTray: Boolean(cfg.closeToTray),
    healthMonitor: cfg.healthMonitor !== false,
    startMinimized: Boolean(cfg.startMinimized),
    launchAtLogin: cfg.launchAtLogin === true,
  };
}

/** 校验导入的配置对象；至少需要一个有效地址，否则返回 null。 */
function parseImportedConfig(raw) {
  const base = portableConfig(raw);
  if (!base.serverUrl && base.profiles.length === 0) return null;
  if (!base.serverUrl) base.serverUrl = base.profiles[0].url;
  base.profiles = normalizeProfiles(base.profiles, base.serverUrl);
  return base;
}

/** 健康检查退避：连续失败 0 次 60s，1 次 2 分钟，2 次 4 分钟，3 次及以上封顶 5 分钟。 */
function nextHealthDelay(failureCount) {
  const n = Math.max(0, Math.min(Number(failureCount) || 0, 3));
  return Math.min(BASE_HEALTH_INTERVAL_MS * Math.pow(2, n), MAX_HEALTH_INTERVAL_MS);
}

function _probeErrorDetail(err) {
  let cur = err;
  for (let i = 0; cur && i < 4; i += 1) {
    if (cur.code || cur.name === 'AbortError' || cur.name === 'TimeoutError') return cur;
    cur = cur.cause;
  }
  return err;
}

function describeProbeError(err) {
  const detail = _probeErrorDetail(err);
  const code = detail && detail.code ? String(detail.code) : '';
  const name = detail && detail.name ? String(detail.name) : '';
  const message = detail && detail.message ? String(detail.message) : '';
  if (name === 'AbortError' || name === 'TimeoutError' || message === 'timeout') return '连接超时，请检查网络或服务状态';
  if (code === 'ECONNREFUSED') return '连接被拒绝：服务未启动，或本地端口转发未开启';
  if (code === 'ENOTFOUND' || code === 'EAI_AGAIN') return '域名解析失败，请检查地址或 DNS';
  if (code === 'ETIMEDOUT' || code === 'ESOCKETTIMEDOUT' || code === 'UND_ERR_CONNECT_TIMEOUT' || code === 'UND_ERR_HEADERS_TIMEOUT' || code === 'UND_ERR_BODY_TIMEOUT') return '连接超时，请检查网络或服务状态';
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

const MAX_PROBE_BODY_BYTES = 4096;

/** 探测 /healthz；基于 Node/Electron 内置 fetch（undici），超时、超长响应与网络异常都变成可读结果，不抛异常。 */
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
    const controller = new AbortController();
    let settled = false;
    let timer = null;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      controller.abort();
      resolve({ latencyMs: Date.now() - started, url: normalized, ...result });
    };
    const fail = (err) => finish({
      ok: false,
      status: 0,
      bigrobot: false,
      message: describeProbeError(err),
    });
    timer = setTimeout(() => controller.abort(), timeout);
    (async () => {
      try {
        const res = await fetch(target, {
          method: 'GET',
          redirect: 'manual',
          signal: controller.signal,
          headers: { Accept: 'application/json,text/plain,*/*' },
        });
        const status = res.status || 0;
        const ok = status >= 200 && status < 400;
        let body = '';
        let bodyBytes = 0;
        if (res.body) {
          const reader = res.body.getReader();
          const decoder = new TextDecoder();
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            if (!value) continue;
            bodyBytes += value.byteLength;
            if (bodyBytes > MAX_PROBE_BODY_BYTES) {
              try {
                await reader.cancel();
              } catch {
                // 连接已经结束，忽略
              }
              // 超长响应直接停止读取，别把整页 HTML/文件拖进健康检查。
              finish({
                ok,
                status,
                bigrobot: false,
                message: ok
                  ? `地址可访问（HTTP ${status}），但健康检查响应超过 ${MAX_PROBE_BODY_BYTES} 字节，未识别为 BigRobot`
                  : `服务返回 HTTP ${status}`,
              });
              return;
            }
            body += decoder.decode(value, { stream: true });
          }
          body += decoder.decode();
        }
        let payload = null;
        try {
          payload = JSON.parse(body);
        } catch {
          // 非 JSON 也允许：可能是反向代理首页
        }
        const bigrobot = Boolean(payload && typeof payload === 'object' && payload.code === 0);
        let message;
        if (ok && bigrobot) message = `已连接 BigRobot 服务（${Date.now() - started} ms）`;
        else if (ok) message = `地址可访问（HTTP ${status}），但未识别为 BigRobot 健康检查响应`;
        else message = `服务返回 HTTP ${status}`;
        finish({ ok, status, bigrobot, message });
      } catch (err) {
        fail(err);
      }
    })();
  });
}

/** 规范化窗口状态：只接受有限数值，尺寸取整并钳制；位置不与任何显示器工作区重叠时清空。 */
function normalizeWindowState(raw, workAreas) {
  const fallback = { bounds: { width: 1360, height: 880 }, maximized: false };
  if (!raw || typeof raw !== 'object') return fallback;
  const b = raw.bounds;
  if (!b || typeof b !== 'object') return fallback;
  const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : NaN);
  const size = (v, lo, hi, def) => {
    const n = num(v);
    return Number.isFinite(n) ? Math.round(Math.max(lo, Math.min(n, hi))) : def;
  };
  const pos = (v) => (Number.isFinite(num(v)) ? Math.round(num(v)) : undefined);
  const bounds = {
    width: size(b.width, 1024, 3840, 1360),
    height: size(b.height, 680, 2160, 880),
    x: pos(b.x),
    y: pos(b.y),
  };
  if (Number.isFinite(bounds.x) && Number.isFinite(bounds.y)) {
    const areas = Array.isArray(workAreas) ? workAreas : [];
    const visible = areas.some((a) => {
      if (!a || typeof a !== 'object') return false;
      const ax = Number(a.x);
      const ay = Number(a.y);
      const aw = Number(a.width);
      const ah = Number(a.height);
      if (![ax, ay, aw, ah].every(Number.isFinite)) return false;
      return (
        bounds.x < ax + aw - 80 &&
        bounds.x + bounds.width > ax + 80 &&
        bounds.y < ay + ah - 80 &&
        bounds.y + bounds.height > ay + 80
      );
    });
    if (!visible) {
      bounds.x = undefined;
      bounds.y = undefined;
    }
  }
  return { bounds, maximized: Boolean(raw.maximized) };
}

/** 是否为设置页：file: URL 解析后的绝对路径必须与设置页文件完全一致（Windows 忽略大小写）。 */
function isSetupPageUrl(urlString, setupPagePath, platform = process.platform) {
  try {
    const u = new URL(urlString);
    if (u.protocol !== 'file:') return false;
    const actual = path.resolve(fileURLToPath(u));
    const expected = path.resolve(setupPagePath);
    return platform === 'win32'
      ? actual.toLowerCase() === expected.toLowerCase()
      : actual === expected;
  } catch {
    return false;
  }
}

module.exports = {
  MAX_PROFILES,
  BASE_HEALTH_INTERVAL_MS,
  MAX_HEALTH_INTERVAL_MS,
  normalizeServerUrl,
  consoleUrl,
  sameOrigin,
  defaultProfileName,
  normalizeProfiles,
  loadConfig,
  saveConfig,
  saveServerProfile,
  portableConfig,
  parseImportedConfig,
  nextHealthDelay,
  describeProbeError,
  probeServer,
  normalizeWindowState,
  isSetupPageUrl,
};