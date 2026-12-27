'use strict';
const http = require('node:http');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { _electron: electron } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const server = http.createServer((req, res) => {
    if (req.url === '/healthz') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ code: 0, msg: 'ok' }));
      return;
    }
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end('<!doctype html><html><body style="background:#14171b;color:#f6f3ec;font-family:sans-serif;padding:40px"><h1>MOCK BIGROBOT CONSOLE</h1><p>login &amp; control panel loaded</p></body></html>');
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;
  const url = `http://127.0.0.1:${port}`;
  const configHome = fs.mkdtempSync(path.join(os.tmpdir(), 'br-electron-'));
  const appPath = process.argv[2];
  if (!appPath) throw new Error('missing app executable path');
  const app = await electron.launch({
    executablePath: appPath,
    args: ['--no-sandbox', '--disable-gpu'],
    env: { ...process.env, XDG_CONFIG_HOME: configHome, ELECTRON_DISABLE_SECURITY_WARNINGS: 'true' },
    timeout: 30000,
  });
  try {
    const page = await app.firstWindow({ timeout: 20000 });
    await page.waitForLoadState('domcontentloaded');
    console.log('first url:', page.url());
    console.log('title:', await page.title());
    await page.waitForSelector('#url');
    await page.fill('#url', url);
    await page.click('#test');
    await page.waitForFunction(() => document.getElementById('status').textContent.includes('已连接 BigRobot'), null, { timeout: 8000 });
    console.log('test status:', await page.textContent('#status'));
    await page.screenshot({ path: path.resolve(__dirname, '..', '..', 'release', 'desktop-setup.png') });
    await page.click('#save');
    await page.waitForFunction(() => document.body.textContent.includes('MOCK BIGROBOT CONSOLE'), null, { timeout: 12000 });
    console.log('console loaded:', page.url());
    const cfgFile = path.join(configHome, 'BigRobot Console', 'config.json');
    const cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
    console.log('config saved:', cfg.serverUrl === url);
    if (cfg.serverUrl !== url) throw new Error('config mismatch');
  } finally {
    await app.close().catch(() => {});
    server.close();
    fs.rmSync(configHome, { recursive: true, force: true });
  }
})().catch((e) => { console.error(e); process.exit(1); });
