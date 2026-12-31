'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

test('release versions stay aligned across desktop, Android, build scripts and docs', () => {
  const desktopRoot = path.resolve(__dirname, '..');
  const repoRoot = path.resolve(desktopRoot, '../..');
  const androidRoot = path.join(repoRoot, 'clients/android');
  const pkg = JSON.parse(fs.readFileSync(path.join(desktopRoot, 'package.json'), 'utf8'));
  const version = pkg.version;
  assert.match(version, /^\d+\.\d+\.\d+$/);
  const [major, minor, patch] = version.split('.').map(Number);
  const expectedCode = String(major * 100 + minor * 10 + patch);

  const manifest = fs.readFileSync(path.join(androidRoot, 'AndroidManifest.xml'), 'utf8');
  assert.equal(manifest.match(/android:versionName="([^"]+)"/)[1], version);
  assert.equal(manifest.match(/android:versionCode="(\d+)"/)[1], expectedCode);

  const buildScript = fs.readFileSync(path.join(androidRoot, 'build_apk.sh'), 'utf8');
  assert.match(buildScript, new RegExp(`VERSION_NAME="${version.replace(/\./g, '\\.')}"`));
  assert.match(buildScript, new RegExp(`VERSION_CODE="${expectedCode}"`));

  const preload = fs.readFileSync(path.join(desktopRoot, 'preload.cjs'), 'utf8');
  assert.doesNotMatch(preload, /\|\|\s*['"]\d+\.\d+\.\d+['"]/);
  assert.match(preload, /require\('\.\/package\.json'\)/);

  const setup = fs.readFileSync(path.join(desktopRoot, 'setup.html'), 'utf8');
  assert.doesNotMatch(setup, /['"]\d+\.\d+\.\d+['"]/);

  const smoke = fs.readFileSync(path.join(desktopRoot, 'test/electron-smoke.cjs'), 'utf8');
  assert.match(smoke, /pkg\.version/);
  assert.doesNotMatch(smoke, /includes\('\d+\.\d+\.\d+'\)/);

  const mainActivity = fs.readFileSync(
    path.join(androidRoot, 'src/top/badhope/bigrobot/MainActivity.java'),
    'utf8',
  );
  assert.doesNotMatch(mainActivity, /static final String VERSION\s*=\s*"\d/);
  assert.match(mainActivity, /getPackageInfo\(getPackageName\(\), 0\)/);
  assert.match(mainActivity, /versionName/);

  const readmeZh = fs.readFileSync(path.join(repoRoot, 'README.md'), 'utf8');
  const readmeEn = fs.readFileSync(path.join(repoRoot, 'README.en.md'), 'utf8');
  const clientsReadme = fs.readFileSync(path.join(repoRoot, 'clients/README.md'), 'utf8');
  assert.ok(readmeZh.includes(`v${version}`), 'README.md should mention current client version');
  assert.ok(readmeEn.includes(`v${version}`), 'README.en.md should mention current client version');
  assert.ok(clientsReadme.includes(`**${version}**`), 'clients/README.md should mention current version');
  assert.ok(clientsReadme.includes(`${version} (${expectedCode})`), 'clients/README.md should mention Android version code');
});
