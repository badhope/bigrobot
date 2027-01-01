// 第 19 轮静态契约：所有 IPC 通道只允许主窗口的本地 setup 页面调用，远程控制台页面不可借预加载桥操作本机。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const mainSrc = fs.readFileSync(path.join(__dirname, '..', 'main.cjs'), 'utf8');

test('every desktop IPC handler enforces setup-page sender validation', () => {
  const channels = [...mainSrc.matchAll(/ipcMain\.handle\(\s*['"]([^'"]+)['"]/g)].map((m) => m[1]);
  assert.ok(channels.length >= 10, `expected >=10 channels, got ${channels.length}`);
  assert.deepEqual(new Set(channels), new Set([
    'desktop:get-config', 'desktop:test-server', 'desktop:save-server', 'desktop:open-settings',
    'desktop:open-external', 'desktop:retry-console', 'desktop:copy-text',
    'desktop:minimize', 'desktop:maximize', 'desktop:close-window',
  ]));
  for (const channel of channels) {
    const start = mainSrc.indexOf(`ipcMain.handle('${channel}'`);
    assert.ok(start >= 0, `missing handler ${channel}`);
    const next = mainSrc.indexOf('ipcMain.handle(', start + 1);
    const block = mainSrc.slice(start, next === -1 ? undefined : next);
    assert.match(block, /isSetupSender\(event\)/, `${channel} must check isSetupSender(event)`);
  }
  assert.match(mainSrc, /function isMainSender\(event\)/);
  assert.match(mainSrc, /event\.sender\s*===\s*mainWindow\.webContents/);
  assert.match(mainSrc, /function isSetupSender\(event\)\s*\{\s*return isMainSender\(event\)\s*&&\s*isSetupPage\(senderUrl\(event\)\);/);
});

test('runHealthCheck always resets healthBusy and converts probe exceptions', () => {
  const start = mainSrc.indexOf('async function runHealthCheck');
  const end = mainSrc.indexOf('let healthTimer', start);
  const block = mainSrc.slice(start, end === -1 ? undefined : end);
  assert.match(block, /try\s*\{\s*res = await probeServer\(base, 4000\);/);
  assert.match(block, /finally\s*\{\s*healthBusy = false;\s*\}/);
  assert.match(block, /res = \{\s*ok: false,/);
});
