'use strict';

const { app, BrowserWindow, Menu, ipcMain, shell, screen, session, dialog } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { normalizeServerUrl, consoleUrl, sameOrigin, loadConfig, saveConfig, probeServer } = require('./lib.cjs');

const APP_NAME = 'BigRobot Console';
const APP_ID = 'top.badhope.bigrobot.console';
const APP_VERSION = app.getVersion();
const SETUP_PAGE = path.join(__dirname, 'setup.html');
const ICON_PNG = path.join(__dirname, 'assets', 'icon.png');
const ICON_ICO = path.join(__dirname, 'assets', 'icon.ico');

let mainWindow = null;
let currentServerUrl = '';
let settingsOpen = false;

function configFile() {
  return path.join(app.getPath('userData'), 'config.json');
}

function stateFile() {
  return path.join(app.getPath('userData'), 'window-state.json');
}

function readWindowState() {
  try {
    const raw = JSON.parse(fs.readFileSync(stateFile(), 'utf8'));
    const state = {
      width: Number(raw.width) || 1360,
      height: Number(raw.height) || 880,
      x: Number.isFinite(raw.x) ? raw.x : undefined,
      y: Number.isFinite(raw.y) ? raw.y : undefined,
    };
    state.width = Math.max(1024, Math.min(state.width, 3840));
    state.height = Math.max(680, Math.min(state.height, 2160));
    if (Number.isFinite(state.x) && Number.isFinite(state.y)) {
      const visible = screen.getAllDisplays().some((d) => {
        const a = d.workArea;
        return state.x < a.x + a.width - 80 && state.x + state.width > a.x + 80 && state.y < a.y + a.height - 80 && state.y + state.height > a.y + 80;
      });
      if (!visible) {
        state.x = undefined;
        state.y = undefined;
      }
    }
    return state;
  } catch {
    return {};
  }
}

function saveWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  try {
    fs.mkdirSync(app.getPath('userData'), { recursive: true });
    fs.writeFileSync(stateFile(), JSON.stringify(mainWindow.getBounds()), 'utf8');
  } catch {
    // 窗口状态写失败不影响使用
  }
}

function openExternal(url) {
  let u;
  try {
    u = new URL(url);
  } catch {
    return;
  }
  if (!['http:', 'https:', 'mailto:'].includes(u.protocol)) return;
  shell.openExternal(u.toString()).catch(() => {});
}

function showSetup({ offline = false } = {}) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  settingsOpen = true;
  const query = offline ? { offline: '1' } : {};
  mainWindow.webContents.loadFile(SETUP_PAGE, { query }).catch(() => {});
}

function loadConsole(base) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const url = consoleUrl(base);
  if (!url) {
    showSetup();
    return;
  }
  settingsOpen = false;
  currentServerUrl = normalizeServerUrl(base);
  mainWindow.webContents.loadURL(url).catch(() => {});
}

function isSetupPage(urlString) {
  try {
    const u = new URL(urlString);
    return u.protocol === 'file:' && decodeURIComponent(u.pathname).endsWith('/setup.html');
  } catch {
    return false;
  }
}

function createWindow() {
  const saved = readWindowState();
  const win = new BrowserWindow({
    width: saved.width,
    height: saved.height,
    x: saved.x,
    y: saved.y,
    minWidth: 1024,
    minHeight: 680,
    show: false,
    title: APP_NAME,
    backgroundColor: '#f2f0ea',
    icon: process.platform === 'win32' ? ICON_ICO : ICON_PNG,
    autoHideMenuBar: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      spellcheck: false,
      webSecurity: true,
    },
  });
  mainWindow = win;

  win.once('ready-to-show', () => win.show());
  win.on('close', saveWindowState);
  win.on('closed', () => {
    if (mainWindow === win) mainWindow = null;
  });

  // 去掉 Electron 标识，避免部分反代/风控页误判。
  const ua = win.webContents.getUserAgent().replace(/\sElectron\/\S+/, '').replace(/\sbigrobot-console-desktop\/\S+/, '');
  win.webContents.setUserAgent(ua);

  win.webContents.setWindowOpenHandler(({ url }) => {
    if (currentServerUrl && sameOrigin(url, consoleUrl(currentServerUrl))) {
      win.webContents.loadURL(url).catch(() => {});
    } else {
      openExternal(url);
    }
    return { action: 'deny' };
  });

  const guardNavigation = (event, url) => {
    if (isSetupPage(url)) return;
    if (currentServerUrl && sameOrigin(url, consoleUrl(currentServerUrl))) return;
    event.preventDefault();
    openExternal(url);
  };
  win.webContents.on('will-navigate', guardNavigation);
  win.webContents.on('will-redirect', guardNavigation);

  win.webContents.on('did-fail-load', (_event, errorCode, _desc, validatedURL, isMainFrame) => {
    if (!isMainFrame || errorCode === -3 || !validatedURL) return;
    if (isSetupPage(validatedURL)) return;
    if (currentServerUrl && sameOrigin(validatedURL, consoleUrl(currentServerUrl))) {
      showSetup({ offline: true });
    }
  });

  win.webContents.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown') return;
    const key = String(input.key || '').toLowerCase();
    const ctrl = input.control || input.meta;
    if (key === 'f5' || (ctrl && key === 'r')) {
      event.preventDefault();
      win.webContents.reload();
    } else if (ctrl && key === ',') {
      event.preventDefault();
      showSetup();
    } else if (input.alt && key === 'arrowleft') {
      event.preventDefault();
      if (win.webContents.navigationHistory.canGoBack()) win.webContents.navigationHistory.goBack();
    } else if (input.alt && key === 'arrowright') {
      event.preventDefault();
      if (win.webContents.navigationHistory.canGoForward()) win.webContents.navigationHistory.goForward();
    }
  });

  const cfg = loadConfig(configFile());
  if (cfg.serverUrl) loadConsole(cfg.serverUrl);
  else showSetup();
}

function buildMenu() {
  const template = [
    {
      label: 'BigRobot',
      submenu: [
        { label: '服务器设置…', accelerator: 'CmdOrCtrl+,', click: () => showSetup() },
        { type: 'separator' },
        { label: '关于 BigRobot Console', click: () => {
          dialog.showMessageBox(mainWindow, {
            type: 'info',
            title: '关于 BigRobot Console',
            message: 'BigRobot Console',
            detail: `版本 ${APP_VERSION}\nBigRobot 控制台桌面客户端\n当前连接：${currentServerUrl || '未连接'}\n\n支持配置任意可访问的 BigRobot 控制台地址。`,
          }).catch(() => {});
        } },
        { type: 'separator' },
        { role: 'quit', label: '退出' },
      ],
    },
    {
      label: '导航',
      submenu: [
        { label: '后退', accelerator: 'Alt+Left', click: () => {
          const h = mainWindow && mainWindow.webContents.navigationHistory;
          if (h && h.canGoBack()) h.goBack();
        } },
        { label: '前进', accelerator: 'Alt+Right', click: () => {
          const h = mainWindow && mainWindow.webContents.navigationHistory;
          if (h && h.canGoForward()) h.goForward();
        } },
        { label: '刷新', accelerator: 'F5', click: () => mainWindow && mainWindow.webContents.reload() },
        { type: 'separator' },
        { label: '返回控制台', click: () => { if (currentServerUrl) loadConsole(currentServerUrl); } },
        { label: '服务器设置…', click: () => showSetup() },
      ],
    },
    {
      label: '视图',
      submenu: [
        { role: 'resetZoom', label: '实际大小' },
        { role: 'zoomIn', label: '放大' },
        { role: 'zoomOut', label: '缩小' },
        { type: 'separator' },
        { role: 'togglefullscreen', label: '切换全屏' },
        { role: 'toggleDevTools', label: '开发者工具' },
      ],
    },
    {
      label: '帮助',
      submenu: [
        { label: '打开配置目录', click: () => shell.openPath(app.getPath('userData')).catch(() => {}) },
        { label: '打开日志目录', click: () => shell.openPath(app.getPath('logs')).catch(() => {}) },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function registerIpc() {
  ipcMain.handle('desktop:get-config', () => {
    const cfg = loadConfig(configFile());
    return { ...cfg, connected: Boolean(currentServerUrl), currentUrl: currentServerUrl, version: APP_VERSION };
  });
  ipcMain.handle('desktop:test-server', async (_event, url) => probeServer(url));
  ipcMain.handle('desktop:save-server', async (_event, url) => {
    const normalized = normalizeServerUrl(url);
    if (!normalized) return { ok: false, message: '地址格式不正确，需要 http:// 或 https:// 开头的完整地址' };
    saveConfig(configFile(), { serverUrl: normalized });
    loadConsole(normalized);
    return { ok: true, url: normalized };
  });
  ipcMain.handle('desktop:open-settings', () => { showSetup(); return { ok: true }; });
  ipcMain.handle('desktop:open-external', (_event, url) => { openExternal(url); return { ok: true }; });
  ipcMain.handle('desktop:retry-console', () => {
    const base = currentServerUrl || loadConfig(configFile()).serverUrl;
    if (base) loadConsole(base);
    return { ok: Boolean(base) };
  });
  ipcMain.handle('desktop:minimize', () => { if (mainWindow) mainWindow.minimize(); });
  ipcMain.handle('desktop:maximize', () => {
    if (!mainWindow) return;
    if (mainWindow.isMaximized()) mainWindow.unmaximize(); else mainWindow.maximize();
  });
  ipcMain.handle('desktop:close-window', () => { if (mainWindow) mainWindow.close(); });
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    app.setAppUserModelId(APP_ID);
    process.env.BIGROBOT_APP_VERSION = APP_VERSION;
    session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
    registerIpc();
    buildMenu();
    createWindow();
    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });
}
