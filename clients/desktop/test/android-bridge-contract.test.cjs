'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

test('Android blob bridge requires a one-time token from the injected script', () => {
  const androidSrc = path.resolve(__dirname, '../../android/src/top/badhope/bigrobot');
  const main = fs.readFileSync(path.join(androidSrc, 'MainActivity.java'), 'utf8');
  const shell = fs.readFileSync(path.join(androidSrc, 'ShellUtils.java'), 'utf8');

  // 一次性令牌：生成、保存、随注入脚本传递、桥接入口校验并消费。
  assert.match(shell, /public static String newBridgeToken\(\)/);
  assert.match(shell, /public static boolean bridgeTokenValid\(String expected, String provided\)/);
  assert.match(shell, /MessageDigest\.isEqual/);
  assert.match(main, /private volatile String pendingBridgeToken = "";/);
  assert.match(main, /final String token = ShellUtils\.newBridgeToken\(\);/);
  assert.match(main, /pendingBridgeToken = token;/);
  assert.match(main, /String js = "\(function\(\)\{var t=" \+ JSONObject\.quote\(token\)/);
  assert.match(main, /saveBase64\(t,n,b\.type\|\|m\|\|'application\/octet-stream',s\.substring\(i\+1\)\)/);
  assert.match(main, /reportDownloadError\(t,'empty blob'\)/);
  assert.match(main, /reportDownloadError\(t,'read failed'\)/);
  assert.match(main, /reportDownloadError\(t,String\(/);

  // 桥接方法必须带 token 参数，并在落盘/报错前校验且清空，旧的三参调用不能再出现。
  assert.match(main, /public void saveBase64\(final String token, final String name, final String mime, final String base64\)/);
  assert.match(main, /public void reportDownloadError\(final String token, final String message\)/);
  assert.match(main, /if \(!ShellUtils\.bridgeTokenValid\(pendingBridgeToken, token\)\) return;/);
  assert.doesNotMatch(main, /saveBase64\(n,/);
  assert.doesNotMatch(main, /reportDownloadError\('empty blob'\)/);

  // 令牌在页面开始加载、切换服务器、进入设置页、清除会话、销毁时清空，避免跨页复用。
  assert.match(main, /onPageStarted[\s\S]{0,220}pendingBridgeToken = "";/);
  assert.match(main, /pendingBridgeToken = "";\s*serverUrl = normalized;/);
  assert.match(main, /private void showSetup\(\) \{\s*pendingBridgeToken = "";/);
  assert.match(main, /protected void onDestroy\(\) \{\s*pendingBridgeToken = "";/);
  const clears = main.match(/pendingBridgeToken = "";/g) || [];
  assert.ok(clears.length >= 6, `expected token to be cleared on all lifecycle exits, got ${clears.length}`);
});
