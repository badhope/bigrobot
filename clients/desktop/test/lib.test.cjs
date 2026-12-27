'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const {
  MAX_RECENT_SERVERS,
  normalizeServerUrl,
  consoleUrl,
  sameOrigin,
  loadConfig,
  saveConfig,
  describeProbeError,
  probeServer,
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
});

test('loadConfig returns safe defaults and saveConfig keeps recents unique and bounded', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'brcfg-'));
  const file = path.join(dir, 'config.json');
  assert.deepEqual(loadConfig(file), {
    serverUrl: '',
    recentServers: [],
    closeToTray: false,
    healthMonitor: true,
    updatedAt: '',
  });

  let saved = saveConfig(file, { serverUrl: '127.0.0.1:5300/' });
  assert.equal(saved.serverUrl, 'http://127.0.0.1:5300');
  assert.deepEqual(saved.recentServers, ['http://127.0.0.1:5300']);
  assert.equal(saved.healthMonitor, true);
  assert.equal(saved.closeToTray, false);

  saved = saveConfig(file, { serverUrl: 'https://robot.example.com' });
  assert.deepEqual(saved.recentServers, ['https://robot.example.com', 'http://127.0.0.1:5300']);

  saved = saveConfig(file, { closeToTray: true, healthMonitor: false, serverUrl: 'http://127.0.0.1:5300' });
  assert.equal(saved.closeToTray, true);
  assert.equal(saved.healthMonitor, false);
  assert.equal(saved.serverUrl, 'http://127.0.0.1:5300');
  assert.deepEqual(saved.recentServers, ['http://127.0.0.1:5300', 'https://robot.example.com']);

  for (let i = 0; i < 8; i++) saved = saveConfig(file, { serverUrl: `http://10.0.0.${i}:5300` });
  assert.equal(saved.recentServers.length, MAX_RECENT_SERVERS);
  assert.equal(saved.recentServers[0], 'http://10.0.0.7:5300');
  assert.equal(new Set(saved.recentServers).size, MAX_RECENT_SERVERS);

  fs.writeFileSync(file, '{bad json', 'utf8');
  assert.deepEqual(loadConfig(file).recentServers, []);
  assert.equal(loadConfig(file).serverUrl, '');
  assert.equal(loadConfig(file).healthMonitor, true);
  fs.rmSync(dir, { recursive: true, force: true });
});

test('describeProbeError maps common network failures to actionable Chinese text', () => {
  assert.match(describeProbeError({ code: 'ECONNREFUSED' }), /连接被拒绝/);
  assert.match(describeProbeError({ code: 'ENOTFOUND' }), /域名解析失败/);
  assert.match(describeProbeError({ code: 'ETIMEDOUT' }), /连接超时/);
  assert.match(describeProbeError({ code: 'DEPTH_ZERO_SELF_SIGNED_CERT' }), /证书校验失败/);
  assert.match(describeProbeError({ code: 'CERT_HAS_EXPIRED' }), /证书校验失败/);
  assert.match(describeProbeError({ code: 'ECONNRESET' }), /重置/);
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
