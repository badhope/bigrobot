'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const {
  MAX_PROFILES,
  normalizeServerUrl,
  consoleUrl,
  sameOrigin,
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
} = require('../lib.cjs');

async function withServer(handler, fn) {
  const srv = http.createServer(handler);
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  const port = srv.address().port;
  try {
    return await fn(`http://127.0.0.1:${port}`, port);
  } finally {
    srv.closeAllConnections?.();
    await new Promise((r) => srv.close(r));
  }
}

test('normalizeServerUrl accepts and normalizes http/https', () => {
  assert.equal(normalizeServerUrl('http://127.0.0.1:5300/'), 'http://127.0.0.1:5300');
  assert.equal(normalizeServerUrl('192.168.1.8:5300/console/'), 'http://192.168.1.8:5300/console');
  assert.equal(normalizeServerUrl('https://robot.example.com///'), 'https://robot.example.com');
  assert.equal(normalizeServerUrl('http://localhost:5300/?x=1#frag'), 'http://localhost:5300');
  assert.equal(normalizeServerUrl(''), '');
  assert.equal(normalizeServerUrl('javascript:alert(1)'), '');
  assert.equal(normalizeServerUrl('ftp://host/'), '');
  assert.equal(normalizeServerUrl('http://user:pass@host/'), '');
  assert.equal(normalizeServerUrl('not a url'), '');
  assert.equal(consoleUrl('http://127.0.0.1:5300'), 'http://127.0.0.1:5300/');
});

test('sameOrigin compares strict origins', () => {
  assert.equal(sameOrigin('http://a:5300/login', 'http://a:5300/'), true);
  assert.equal(sameOrigin('http://a:5300/', 'https://a:5300/'), false);
  assert.equal(sameOrigin('http://a:5301/', 'http://a:5300/'), false);
  assert.equal(sameOrigin('not-a-url', 'http://a/'), false);
  // file:/about:/data: 的 origin 都是不透明的 "null"，不能互判同源
  assert.equal(sameOrigin('file:///a/setup.html', 'file:///b/setup.html'), false);
  assert.equal(sameOrigin('about:blank', 'about:srcdoc'), false);
  assert.equal(sameOrigin('data:text/plain,a', 'data:text/plain,b'), false);
});

test('loadConfig returns safe defaults and saveConfig keeps profiles normalized', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'brcfg-'));
  const file = path.join(dir, 'config.json');
  assert.deepEqual(loadConfig(file), {
    serverUrl: '',
    profiles: [],
    closeToTray: false,
    healthMonitor: true,
    startMinimized: false,
    launchAtLogin: false,
    updatedAt: '',
  });

  let saved = saveServerProfile(file, '127.0.0.1:5300/', '本机');
  assert.equal(saved.serverUrl, 'http://127.0.0.1:5300');
  assert.deepEqual(saved.profiles, [{ name: '本机', url: 'http://127.0.0.1:5300' }]);

  saved = saveServerProfile(file, 'https://robot.example.com', '线上');
  assert.deepEqual(saved.profiles, [
    { name: '线上', url: 'https://robot.example.com' },
    { name: '本机', url: 'http://127.0.0.1:5300' },
  ]);

  // 同名 URL 重新保存时更新名称，并移到最前
  saved = saveServerProfile(file, 'http://127.0.0.1:5300', '本地调试');
  assert.equal(saved.profiles[0].name, '本地调试');
  assert.equal(saved.profiles[0].url, 'http://127.0.0.1:5300');
  assert.equal(saved.profiles.length, 2);

  // 不填名称时沿用已有名称
  saved = saveServerProfile(file, 'http://127.0.0.1:5300', '');
  assert.equal(saved.profiles[0].name, '本地调试');

  // 无名称的新地址按 host 生成默认名称
  saved = saveServerProfile(file, 'http://10.0.0.9:5300', '');
  assert.equal(saved.profiles[0].name, '10.0.0.9:5300');

  // 超过上限只保留当前 + 最近的 MAX_PROFILES-1 个
  for (let i = 0; i < 12; i++) saved = saveServerProfile(file, `http://10.0.0.${i}:5300`, `节点${i}`);
  assert.equal(saved.profiles.length, MAX_PROFILES);
  assert.equal(saved.profiles[0].url, 'http://10.0.0.11:5300');
  assert.equal(new Set(saved.profiles.map((p) => p.url)).size, MAX_PROFILES);

  saved = saveConfig(file, { closeToTray: true, healthMonitor: false, startMinimized: true, launchAtLogin: true });
  assert.equal(saved.closeToTray, true);
  assert.equal(saved.healthMonitor, false);
  assert.equal(saved.startMinimized, true);
  assert.equal(saved.launchAtLogin, true);
  assert.equal(loadConfig(file).launchAtLogin, true);

  fs.writeFileSync(file, '{bad json', 'utf8');
  assert.deepEqual(loadConfig(file).profiles, []);
  assert.equal(loadConfig(file).serverUrl, '');
  assert.equal(loadConfig(file).healthMonitor, true);
  fs.rmSync(dir, { recursive: true, force: true });
});

test('portableConfig/parseImportedConfig export safe config and reject empty files', () => {
  const raw = {
    serverUrl: 'https://robot.example.com/',
    profiles: [{ name: ' 线上 ', url: 'https://robot.example.com' }, { name: '', url: 'http://127.0.0.1:5300/' }],
    closeToTray: 1,
    healthMonitor: false,
    startMinimized: 1,
    launchAtLogin: true,
    cookies: 'secret',
    token: 'should-not-export',
  };
  const exported = portableConfig(raw);
  assert.deepEqual(Object.keys(exported).sort(), ['closeToTray', 'healthMonitor', 'launchAtLogin', 'profiles', 'serverUrl', 'startMinimized']);
  assert.equal(exported.serverUrl, 'https://robot.example.com');
  assert.equal(exported.profiles.length, 2);
  assert.equal(exported.profiles[0].name, '线上');
  assert.equal(exported.profiles[1].name, '127.0.0.1:5300');
  assert.equal(exported.closeToTray, true);
  assert.equal(exported.healthMonitor, false);
  assert.equal(exported.startMinimized, true);
  assert.equal(exported.launchAtLogin, true);
  const imported = parseImportedConfig(exported);
  assert.equal(imported.serverUrl, 'https://robot.example.com');
  assert.equal(imported.launchAtLogin, true);
  assert.equal(parseImportedConfig({}), null);
  assert.equal(parseImportedConfig({ serverUrl: 'ftp://bad' }), null);
  assert.equal(parseImportedConfig({ profiles: [{ name: 'x', url: '127.0.0.1:5300' }] }).serverUrl, 'http://127.0.0.1:5300');
});

test('nextHealthDelay backs off exponentially up to 5 minutes', () => {
  assert.equal(nextHealthDelay(0), 60000);
  assert.equal(nextHealthDelay(1), 120000);
  assert.equal(nextHealthDelay(2), 240000);
  assert.equal(nextHealthDelay(3), 300000);
  assert.equal(nextHealthDelay(99), 300000);
  assert.equal(nextHealthDelay(-1), 60000);
});

test('describeProbeError maps common network failures to actionable Chinese text', () => {
  assert.match(describeProbeError({ code: 'ECONNREFUSED' }), /连接被拒绝/);
  assert.match(describeProbeError({ code: 'ENOTFOUND' }), /域名解析失败/);
  assert.match(describeProbeError({ code: 'ETIMEDOUT' }), /连接超时/);
  assert.match(describeProbeError({ code: 'DEPTH_ZERO_SELF_SIGNED_CERT' }), /证书校验失败/);
  assert.match(describeProbeError({ code: 'CERT_HAS_EXPIRED' }), /证书校验失败/);
  assert.match(describeProbeError({ code: 'ECONNRESET' }), /重置/);
  // fetch/undici 把底层错误包在 TypeError.cause 里
  assert.match(describeProbeError(new TypeError('fetch failed', { cause: { code: 'ECONNREFUSED' } })), /连接被拒绝/);
  assert.match(describeProbeError(new TypeError('fetch failed', { cause: { code: 'CERT_HAS_EXPIRED' } })), /证书校验失败/);
  assert.match(describeProbeError({ name: 'AbortError' }), /超时/);
  assert.match(describeProbeError({ code: 'UND_ERR_CONNECT_TIMEOUT' }), /超时/);
});

test('probeServer recognizes BigRobot healthz response and reports latency', async () => {
  await withServer((req, res) => {
    if (req.url === '/healthz') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ code: 0, msg: 'ok' }));
    } else {
      res.writeHead(404);
      res.end('nope');
    }
  }, async (base) => {
    const ok = await probeServer(`${base}/`);
    assert.equal(ok.ok, true);
    assert.equal(ok.bigrobot, true);
    assert.equal(ok.status, 200);
    assert.equal(ok.url, base);
    assert.equal(typeof ok.latencyMs, 'number');
    assert.match(ok.message, /已连接 BigRobot/);
  });
});

test('probeServer distinguishes non-BigRobot 200 and 5xx responses', async () => {
  await withServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html' });
    res.end('<html>some other service</html>');
  }, async (base) => {
    const res = await probeServer(base);
    assert.equal(res.ok, true);
    assert.equal(res.bigrobot, false);
    assert.match(res.message, /未识别为 BigRobot/);
  });

  await withServer((req, res) => {
    res.writeHead(503, { 'Content-Type': 'text/plain' });
    res.end('upstream down');
  }, async (base) => {
    const res = await probeServer(base);
    assert.equal(res.ok, false);
    assert.equal(res.status, 503);
    assert.equal(res.bigrobot, false);
    assert.match(res.message, /HTTP 503/);
  });
});

test('probeServer handles invalid address and refused connection without throwing', async () => {
  const invalid = await probeServer('ftp://example.com');
  assert.equal(invalid.ok, false);
  assert.match(invalid.message, /地址格式不正确/);
  const refused = await probeServer('http://127.0.0.1:1', 1500);
  assert.equal(refused.ok, false);
  assert.match(refused.message, /连接/);
});

test('probeServer cuts oversized health responses instead of downloading them whole', async () => {
  let sent = 0;
  await withServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html' });
    const chunk = 'x'.repeat(8192);
    const timer = setInterval(() => {
      if (res.writableEnded || res.destroyed) {
        clearInterval(timer);
        return;
      }
      res.write(chunk);
      sent += chunk.length;
      if (sent >= 1024 * 1024) {
        clearInterval(timer);
        res.end();
      }
    }, 5);
    res.on('close', () => clearInterval(timer));
  }, async (base) => {
    const res = await probeServer(base, 3000);
    assert.equal(res.ok, true);
    assert.equal(res.status, 200);
    assert.equal(res.bigrobot, false);
    assert.match(res.message, /超过 4096 字节/);
  });
});

test('probeServer enforces an overall deadline against slow trickle responses', async () => {
  let timer = null;
  await withServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.write('{"code":0,');
    timer = setInterval(() => {
      if (res.writableEnded || res.destroyed) return;
      res.write(' ');
    }, 120);
    res.on('close', () => clearInterval(timer));
  }, async (base) => {
    const started = Date.now();
    const res = await probeServer(base, 1000);
    const elapsed = Date.now() - started;
    assert.equal(res.ok, false);
    assert.match(res.message, /超时/);
    assert.ok(elapsed >= 800 && elapsed < 3000, `should stop near 1s, took ${elapsed}ms`);
  });
  if (timer) clearInterval(timer);
});

test('launchAtLogin persists across profile saves and is stripped from secrets', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'brlogin-'));
  const file = path.join(dir, 'config.json');
  saveConfig(file, { launchAtLogin: true });
  const saved = saveServerProfile(file, 'https://robot.example.com', '线上');
  assert.equal(saved.launchAtLogin, true);
  const loaded = loadConfig(file);
  assert.equal(loaded.launchAtLogin, true);
  const exported = portableConfig({ ...loaded, token: 'no', cookie: 'no' });
  assert.equal('token' in exported, false);
  assert.equal('cookie' in exported, false);
  // 非法/缺失值回落 false，而不是保留脏数据
  fs.writeFileSync(file, JSON.stringify({ launchAtLogin: 'yes', serverUrl: 'https://robot.example.com' }), 'utf8');
  assert.equal(loadConfig(file).launchAtLogin, false);
  fs.rmSync(dir, { recursive: true, force: true });
});

test('normalizeWindowState clamps sizes and discards off-screen positions', () => {
  const areas = [{ x: 0, y: 0, width: 1920, height: 1080 }];
  const clamped = normalizeWindowState({ bounds: { x: 100, y: 80, width: 99999, height: 1 }, maximized: 1 }, areas);
  assert.deepEqual(clamped, { bounds: { width: 3840, height: 680, x: 100, y: 80 }, maximized: true });
  const offscreen = normalizeWindowState({ bounds: { x: 5000, y: -5000, width: 1200, height: 800 } }, areas);
  assert.equal(offscreen.bounds.x, undefined);
  assert.equal(offscreen.bounds.y, undefined);
  const dirty = normalizeWindowState({ bounds: { width: Infinity, height: NaN, x: 'bad', y: 20 } }, areas);
  assert.equal(dirty.bounds.width, 1360);
  assert.equal(dirty.bounds.height, 880);
  assert.equal(dirty.bounds.x, undefined);
  assert.deepEqual(normalizeWindowState(null, areas), { bounds: { width: 1360, height: 880 }, maximized: false });
});

test('isSetupPageUrl requires an exact setup.html file URL', () => {
  const expected = path.join('/app', 'setup.html');
  assert.equal(isSetupPageUrl('file:///app/setup.html', expected, 'linux'), true);
  assert.equal(isSetupPageUrl('file:///app/setup.html?offline=1', expected, 'linux'), true);
  assert.equal(isSetupPageUrl('file:///tmp/evil/app/setup.html', expected, 'linux'), false);
  assert.equal(isSetupPageUrl('https://example.com/setup.html', expected, 'linux'), false);
  assert.equal(isSetupPageUrl('file:///C:/App/Setup.HTML', '/C:/App/setup.html', 'win32'), true);
  assert.equal(isSetupPageUrl('file:///C:/App/Setup.HTML', '/C:/App/setup.html', 'linux'), false);
});
