#!/usr/bin/env node
/**
 * 打包 BigRobot Console Windows 便携版（x64）：
 * - 优先使用本机 ~/.cache/electron/electron-v42.11.18-win32-x64.zip，无需联网
 * - 生成 release/win-unpacked/BigRobot Console-win32-x64/BigRobotConsole.exe + resources/app.asar
 * - 同时生成便携 zip 与 SHA256
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const releaseDir = path.resolve(root, '..', 'release');
const winOut = path.join(releaseDir, 'win-unpacked');
const zipName = `BigRobotConsole-${pkg.version}-win-x64-portable.zip`;
const zipPath = path.join(releaseDir, zipName);

const packagerCandidates = [
  process.env.ELECTRON_PACKAGER_ENTRY,
  path.join(root, 'node_modules', '@electron', 'packager', 'dist', 'index.js'),
].filter(Boolean);
const packagerEntry = packagerCandidates.find((p) => fs.existsSync(p));
if (!packagerEntry) {
  console.error('找不到 @electron/packager，请在 desktop 下 npm install 或设置可用路径');
  process.exit(1);
}
const { packager } = await import(pathToFileURL(packagerEntry).href);
const electronZipDir = process.env.ELECTRON_ZIP_DIR || path.join(os.homedir(), '.cache', 'electron');
const electronVersion = process.env.ELECTRON_VERSION || '42.11.18';
if (!fs.existsSync(path.join(electronZipDir, `electron-v${electronVersion}-win32-x64.zip`))) {
  console.error(`找不到离线 Electron 包：${electronZipDir}/electron-v${electronVersion}-win32-x64.zip`);
  process.exit(1);
}

fs.rmSync(winOut, { recursive: true, force: true });
fs.mkdirSync(winOut, { recursive: true });
fs.rmSync(zipPath, { force: true });

const [appPath] = await packager({
  dir: root,
  name: 'BigRobot Console',
  executableName: 'BigRobotConsole',
  platform: 'win32',
  arch: 'x64',
  out: winOut,
  overwrite: true,
  asar: true,
  prune: true,
  electronVersion,
  electronZipDir,
  appVersion: pkg.version,
  buildVersion: pkg.version,
  appCopyright: 'Copyright © 2026 badhope',
  win32metadata: {
    CompanyName: 'badhope',
    FileDescription: 'BigRobot Console — 群聊机器人控制台桌面客户端',
    ProductName: 'BigRobot Console',
    InternalName: 'BigRobotConsole',
    OriginalFilename: 'BigRobotConsole.exe',
  },
  ignore: [/node_modules/, /release/, /scripts/, /test/, /^\.gitignore$/, /package-lock\.json$/],
});

console.log('packaged:', appPath);
const folderName = path.basename(appPath);
execFileSync('zip', ['-q', '-r', '-9', zipPath, folderName], { cwd: winOut, stdio: 'inherit' });
const sha = crypto.createHash('sha256').update(fs.readFileSync(zipPath)).digest('hex');
fs.writeFileSync(path.join(releaseDir, 'SHA256SUMS.txt'), `${sha}  ${zipName}\n`, 'utf8');
const exePath = path.join(appPath, 'BigRobotConsole.exe');
if (!fs.existsSync(exePath)) throw new Error('BigRobotConsole.exe 未生成');
console.log('zip:', zipPath);
console.log('sha256:', sha);
