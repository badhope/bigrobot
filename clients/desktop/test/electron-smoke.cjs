'use strict';
const http = require('node:http');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { _electron: electron } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const pkg = require('../package.json');

const MOCK_PAGE = '<!doctype html><html><body style="background:#14171b;color:#f6f3ec;font-family:sans-serif;padding:40px"><h1>MOCK BIGROBOT CONSOLE</h1><p>login &amp; control panel loaded</p></body></html>';

(async () => {
  const server = http.createServer((req, res) => {
    if (req.url === '/healthz') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ code: 0, msg: 'ok' }));
      return;
    }
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end(MOCK_PAGE);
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
    console.log('version:', await page.textContent('#ver'));
    if (!(await page.textContent('#ver')).includes(pkg.version)) throw new Error('version mismatch');
    await page.waitForFunction(() => document.body.dataset.ready === '1', null, { timeout: 5000 });
    await page.fill('#name', '测试环境');

    await page.fill('#url', url);
    await page.click('#test');
    await page.waitForFunction(() => document.getElementById('status').textContent.includes('已连接 BigRobot'), null, { timeout: 8000 });
    console.log('test status:', await page.textContent('#status'));
    await page.waitForSelector('#diag.show');
    console.log('diag health:', await page.textContent('#diagHealth'), 'identity:', await page.textContent('#diagIdentity'));
    if ((await page.textContent('#diagHealth')).trim() !== '可用') throw new Error('diag health mismatch');
    await page.screenshot({ path: path.resolve(__dirname, '..', '..', 'release', 'desktop-setup.png') });

    await page.click('#save');
    await page.waitForFunction(() => document.body.textContent.includes('MOCK BIGROBOT CONSOLE'), null, { timeout: 12000 });
    console.log('console loaded:', page.url());

    const cfgFile = path.join(configHome, 'BigRobot Console', 'config.json');
    let cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
    console.log('config saved:', cfg.serverUrl === url, 'profiles:', cfg.profiles.length, cfg.profiles[0] && cfg.profiles[0].name);
    if (cfg.serverUrl !== url || cfg.profiles[0].url !== url || cfg.profiles[0].name !== '测试环境') throw new Error('config mismatch');

    const menuLabels = await app.evaluate(({ Menu }) => (Menu.getApplicationMenu()?.items || []).map((i) => i.label));
    console.log('menu labels:', menuLabels.join(','));
    if (!menuLabels.includes('连接') || !menuLabels.includes('视图')) throw new Error('menu missing');
    const bigrobotMenu = await app.evaluate(({ Menu }) => {
      const top = (Menu.getApplicationMenu()?.items || []).find((i) => i.label === 'BigRobot');
      return (top?.submenu?.items || []).map((i) => i.label).filter(Boolean);
    });
    console.log('BigRobot menu:', bigrobotMenu.join(','));
    if (!bigrobotMenu.includes('导出配置…') || !bigrobotMenu.includes('导入配置…')) throw new Error('export/import menu missing');

    // 断开 mock 服务并刷新，应该进入离线设置页并自动探测失败
    server.closeAllConnections?.();
    await new Promise((r) => server.close(r));
    await app.evaluate(({ BrowserWindow }) => {
      const w = BrowserWindow.getAllWindows()[0];
      if (w) w.webContents.reload();
    });
    await page.waitForFunction(() => decodeURIComponent(location.href).includes('setup.html') && decodeURIComponent(location.href).includes('offline=1'), null, { timeout: 12000 });
    await page.waitForSelector('#banner.show');
    await page.waitForFunction(() => document.getElementById('status').className.includes('bad'), null, { timeout: 8000 });
    console.log('offline banner:', (await page.textContent('#banner')).slice(0, 80).replace(/\n/g, ' '));
    console.log('offline auto test:', await page.textContent('#status'));
    console.log('offline save label:', await page.textContent('#save'));
    if (!(await page.textContent('#save')).includes('重新连接')) throw new Error('offline save label mismatch');

    // 恢复 mock 服务后点击「重新连接并进入」，应重新加载控制台
    await new Promise((r) => server.listen(port, '127.0.0.1', r));
    await page.click('#save');
    await page.waitForFunction(() => document.body.textContent.includes('MOCK BIGROBOT CONSOLE'), null, { timeout: 12000 });
    console.log('reconnected console:', page.url());
    cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
    if (cfg.serverUrl !== url) throw new Error('config lost after reconnect');
  } finally {
    await app.close().catch(() => {});
    const stateFile = path.join(configHome, 'BigRobot Console', 'window-state.json');
    if (fs.existsSync(stateFile)) {
      const st = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
      console.log('window-state saved:', Boolean(st.bounds && st.bounds.width >= 1024), 'maximized:', st.maximized);
    } else {
      console.log('window-state saved: false');
    }
    server.close();
    fs.rmSync(configHome, { recursive: true, force: true });
  }
})().catch((e) => { console.error(e); process.exit(1); });
