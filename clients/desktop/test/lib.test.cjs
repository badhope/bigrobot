'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { normalizeServerUrl, consoleUrl, sameOrigin, loadConfig, saveConfig, probeServer } = require('../lib.cjs');

test('normalizeServerUrl accepts and normalizes http/https', () => {
  assert.equal(normalizeServerUrl('http://127.0.0.1:5300/'), 'http://127.0.0.1:5300');
  assert.equal(normalizeServerUrl('192.168.1.8:5300/console/'), 'http://192.168.1.8:5300/console');
  assert.equal(normalizeServerUrl('https://robot.example.com///'), 'https://robot.example.com');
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
});

test('loadConfig/saveConfig roundtrip and corrupt fallback', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'brcfg-'));
  const file = path.join(dir, 'config.json');
  assert.deepEqual(loadConfig(file), { serverUrl: '', updatedAt: '' });
  const saved = saveConfig(file, { serverUrl: '127.0.0.1:5300/' });
  assert.equal(saved.serverUrl, 'http://127.0.0.1:5300');
  assert.equal(loadConfig(file).serverUrl, 'http://127.0.0.1:5300');
  fs.writeFileSync(file, '{bad json', 'utf8');
  assert.deepEqual(loadConfig(file), { serverUrl: '', updatedAt: '' });
  fs.rmSync(dir, { recursive: true, force: true });
});

test('probeServer recognizes BigRobot healthz and handles failure', async () => {
  const srv = http.createServer((req, res) => {
    if (req.url === '/healthz') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ code: 0, msg: 'ok' }));
    } else {
      res.writeHead(404); res.end('nope');
    }
  });
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  const port = srv.address().port;
  const ok = await probeServer(`http://127.0.0.1:${port}`);
  assert.equal(ok.ok, true);
  assert.equal(ok.bigrobot, true);
  assert.match(ok.message, /已连接 BigRobot/);
  const bad = await probeServer('http://127.0.0.1:1');
  assert.equal(bad.ok, false);
  assert.match(bad.message, /连接/);
  await new Promise((r) => srv.close(r));
});
