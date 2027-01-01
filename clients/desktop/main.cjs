'use strict';

const {
  app,
  BrowserWindow,
  Menu,
  Tray,
  Notification,
  clipboard,
  ipcMain,
  shell,
  screen,
  session,
  dialog,
  nativeImage,
} = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const {
  normalizeServerUrl,
  consoleUrl,
  sameOrigin,
  loadConfig,
  saveConfig,
  saveServerProfile,
  portableConfig,
  parseImportedConfig,
  nextHealthDelay,
  probeServer,
  normalizeWindowState,
  isSetupPageUrl,
} = require('./lib.cjs');

const APP_NAME = 'BigRobot Console';
const APP_ID = 'top.badhope.bigrobot.console';
const APP_VERSION = app.getVersion();
const SETUP_PAGE = path.join(__dirname, 'setup.html');
const ICON_PNG = path.join(__dirname, 'assets', 'icon.png');
const ICON_ICO = path.join(__dirname, 'assets', 'icon.ico');
const HEALTH_FIRST_DELAY_MS = 6000;

let mainWindow = null;
let tray = null;
let currentServerUrl = '';
let settingsOpen = false;
let isQuitting = false;
let healthTimer = null;
let healthFailures = 0;
let healthBusy = false;
let healthFailNotified = false;
let crashReloads = [];
let lastDownload = null;
let connection = {
  state: 'idle',
  ok: false,
  latencyMs: 0,
  message: '',
  checkedAt: '',
  serverUrl: '',
};

function nowIso() {
  return new Date().toISOString();
}

function configFile() {
  return path.join(app.getPath('userData'), 'config.json');
}

/** 把「开机自动启动」同步到系统登录项（仅 Windows/macOS 支持，Linux 忽略）。 */
function applyLoginItem(cfg) {
  if (process.platform !== 'win32' && process.platform !== 'darwin') return;
  try {
    app.setLoginItemSettings({ openAtLogin: Boolean(cfg && cfg.launchAtLogin) });
  } catch {
    // 便携版/受限环境可能不支持登录项，不影响主流程
  }
}

function stateFile() {
  return path.join(app.getPath('userData'), 'window-state.json');
}

function readWindowState() {
  const fallback = { bounds: { width: 1360, height: 880 }, maximized: false };
  try {
    const raw = JSON.parse(fs.readFileSync(stateFile(), 'utf8'));
    const workAreas = screen.getAllDisplays().map((d) => d.workArea);
    return normalizeWindowState(raw, workAreas);
  } catch {
    return fallback;
  }
}

function saveWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  try {
    fs.mkdirSync(app.getPath('userData'), { recursive: true });
    const state = {
      bounds: mainWindow.getNormalBounds(),
      maximized: mainWindow.isMaximized(),
    };
    fs.writeFileSync(stateFile(), JSON.stringify(state), 'utf8');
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

function notify(title, body, onClick) {
  try {
    if (!Notification.isSupported()) return;
    const n = new Notification({ title, body, silent: false });
    if (typeof onClick === 'function') n.on('click', onClick);
    n.show();
  } catch {
    // 系统通知不可用时静默跳过
  }
}

function showWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  if (!mainWindow.isVisible()) mainWindow.show();
  mainWindow.focus();
}

function isSetupPage(urlString) {
  return isSetupPageUrl(urlString, SETUP_PAGE);
}

function senderUrl(event) {
  try {
    if (event && event.senderFrame && event.senderFrame.url) return event.senderFrame.url;
    if (event && event.sender && typeof event.sender.getURL === 'function') return event.sender.getURL();
  } catch {
    // 读取 sender 信息失败按非可信处理
  }
  return '';
}

function isMainSender(event) {
  return Boolean(
    mainWindow
    && !mainWindow.isDestroyed()
    && event
    && event.sender
    && event.sender === mainWindow.webContents
  );
}

function isSetupSender(event) {
  return isMainSender(event) && isSetupPage(senderUrl(event));
}

function isOfflineSetupOpen() {
  if (!mainWindow || mainWindow.isDestroyed()) return false;
  const url = mainWindow.webContents.getURL();
  if (!isSetupPage(url)) return false;
  try {
    return new URL(url).searchParams.get('offline') === '1';
  } catch {
    return false;
  }
}

function connectionLabel() {
  if (connection.state === 'online') {
    return `● 已连接${connection.latencyMs ? ' · ' + connection.latencyMs + ' ms' : ''}`;
  }
  if (connection.state === 'offline') return '○ 无法连接';
  if (connection.state === 'connecting') return '◌ 正在连接…';
  return '○ 未连接';
}

function updateTray() {
  if (!tray) return;
  const cfg = loadConfig(configFile());
  const statusLabel = connectionLabel();
  tray.setToolTip(`${APP_NAME} · ${statusLabel}`);
  const activeProfile = cfg.profiles.find((p) => p.url === currentServerUrl);
  const serverLabel = activeProfile
    ? `${activeProfile.name} · ${currentServerUrl}`
    : (currentServerUrl || '尚未配置服务器');
  const detail = [serverLabel, connection.message].filter(Boolean).join(' · ');
  const menu = Menu.buildFromTemplate([
    { label: statusLabel, enabled: false },
    { label: detail || '未连接', enabled: false, toolTip: detail },
    { type: 'separator' },
    { label: '打开控制台', click: showWindow },
    {
      label: '重新连接',
      enabled: Boolean(currentServerUrl),
      click: () => {
        showWindow();
        if (currentServerUrl) loadConsole(currentServerUrl);
      },
    },
    {
      label: '服务器设置…',
      click: () => {
        showWindow();
        showSetup();
      },
    },
    { type: 'separator' },
    {
      label: '后台监控服务器状态',
      type: 'checkbox',
      checked: cfg.healthMonitor,
      click: (item) => {
        saveConfig(configFile(), { healthMonitor: item.checked });
        if (item.checked) startHealthMonitor();
        else stopHealthMonitor();
        setTimeout(updateTray, 30);
      },
    },
    {
      label: '关闭窗口时最小化到托盘',
      type: 'checkbox',
      checked: cfg.closeToTray,
      click: (item) => {
        saveConfig(configFile(), { closeToTray: item.checked });
        setTimeout(updateTray, 30);
      },
    },
    {
      label: '启动时静默最小化到托盘',
      type: 'checkbox',
      checked: cfg.startMinimized,
      click: (item) => {
        saveConfig(configFile(), { startMinimized: item.checked });
        setTimeout(updateTray, 30);
      },
    },
    {
      label: '开机自动启动',
      type: 'checkbox',
      checked: cfg.launchAtLogin,
      click: (item) => {
        const next = saveConfig(configFile(), { launchAtLogin: item.checked });
        applyLoginItem(next);
        setTimeout(updateTray, 30);
      },
    },
    { type: 'separator' },
    {
      label: '退出',
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(menu);
}

function createTray() {
  try {
    const iconPath = process.platform === 'win32' ? ICON_ICO : ICON_PNG;
    const icon = nativeImage.createFromPath(iconPath);
    tray = new Tray(icon.isEmpty() ? ICON_PNG : icon);
    tray.on('double-click', showWindow);
    tray.on('click', () => {
      if (process.platform === 'darwin') showWindow();
    });
    updateTray();
  } catch {
    tray = null;
  }
}

function showSetup({ offline = false, reason = '' } = {}) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  settingsOpen = true;
  const query = {};
  if (offline) query.offline = '1';
  if (reason) query.reason = reason;
  mainWindow.webContents.loadFile(SETUP_PAGE, { query }).catch(() => {});
}

function setConnection(next) {
  connection = { ...connection, ...next, checkedAt: nowIso() };
  updateTray();
}

function markOnline(latencyMs, message) {
  const wasNotifiedOffline = healthFailNotified;
  healthFailNotified = false;
  setConnection({
    state: 'online',
    ok: true,
    latencyMs: Number(latencyMs) || connection.latencyMs || 0,
    message: message || '控制台已加载',
    serverUrl: currentServerUrl,
  });
  if (wasNotifiedOffline) {
    notify('BigRobot 连接已恢复', `${currentServerUrl} 已恢复连接`);
  }
}

function markOffline(message) {
  setConnection({
    state: 'offline',
    ok: false,
    message: message || '无法连接控制台',
    serverUrl: currentServerUrl,
  });
}

function applyProbeResult(res) {
  if (res.ok && res.bigrobot) markOnline(res.latencyMs, res.message);
  else markOffline(res.message || '服务不可用');
}

function stopHealthMonitor() {
  if (healthTimer) clearTimeout(healthTimer);
  healthTimer = null;
  healthFailures = 0;
}

function scheduleHealthCheck(delay) {
  if (healthTimer) clearTimeout(healthTimer);
  healthTimer = setTimeout(runHealthCheck, delay);
}

async function runHealthCheck() {
  if (healthBusy) return;
  healthTimer = null;
  const base = currentServerUrl;
  if (!base) return;
  const cfg = loadConfig(configFile());
  if (!cfg.healthMonitor) return;
  healthBusy = true;
  let res;
  try {
    res = await probeServer(base, 4000);
  } catch (err) {
    res = {
      ok: false,
      latencyMs: 0,
      message: err && err.message ? String(err.message) : '探测失败',
    };
  } finally {
    healthBusy = false;
  }
  if (base !== currentServerUrl) return;
  if (res.ok && res.bigrobot) {
    const wasOffline = connection.state === 'offline' || connection.state === 'idle';
    healthFailures = 0;
    markOnline(res.latencyMs, res.message);
    if (wasOffline && isOfflineSetupOpen()) {
      loadConsole(base);
      return;
    }
  } else {
    const wasOnline = connection.state === 'online';
    markOffline(res.message || '服务不可用');
    healthFailures += 1;
    if (wasOnline && !healthFailNotified) {
      healthFailNotified = true;
      notify('BigRobot 控制台连接中断', res.message || '服务暂时不可用', () => {
        showWindow();
      });
    }
  }
  if (currentServerUrl === base && loadConfig(configFile()).healthMonitor) {
    scheduleHealthCheck(nextHealthDelay(healthFailures));
  }
}

function startHealthMonitor() {
  stopHealthMonitor();
  if (!currentServerUrl) return;
  const cfg = loadConfig(configFile());
  if (!cfg.healthMonitor) return;
  scheduleHealthCheck(HEALTH_FIRST_DELAY_MS);
}

function loadConsole(base) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const normalized = normalizeServerUrl(base);
  const url = consoleUrl(normalized);
  if (!url) {
    showSetup();
    return;
  }
  settingsOpen = false;
  currentServerUrl = normalized;
  setConnection({ state: 'connecting', ok: false, latencyMs: 0, message: '正在连接…', serverUrl: normalized });
  mainWindow.webContents.loadURL(url).catch(() => {});
  startHealthMonitor();
}

function createWindow() {
  const saved = readWindowState();
  const startupCfg = loadConfig(configFile());
  const win = new BrowserWindow({
    width: saved.bounds.width,
    height: saved.bounds.height,
    x: saved.bounds.x,
    y: saved.bounds.y,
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

  win.once('ready-to-show', () => {
    if (saved.maximized) win.maximize();
    if (!startupCfg.startMinimized) win.show();
  });

  win.on('close', (event) => {
    saveWindowState();
    const cfg = loadConfig(configFile());
    if (!isQuitting && cfg.closeToTray) {
      event.preventDefault();
      win.hide();
    }
  });
  win.on('closed', () => {
    if (mainWindow === win) mainWindow = null;
  });

  win.on('unresponsive', async () => {
    if (win.isDestroyed()) return;
    const opts = {
      type: 'warning',
      title: APP_NAME,
      message: '控制台页面暂时没有响应',
      detail: '可以继续等待，或重新加载页面。',
      buttons: ['继续等待', '重新加载'],
      defaultId: 0,
      cancelId: 0,
    };
    const result = mainWindow && !mainWindow.isDestroyed()
      ? await dialog.showMessageBox(mainWindow, opts)
      : await dialog.showMessageBox(opts);
    if (result.response === 1 && !win.isDestroyed()) win.webContents.reloadIgnoringCache();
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

  win.webContents.on('did-finish-load', () => {
    const url = win.webContents.getURL();
    if (isSetupPage(url)) return;
    if (currentServerUrl && sameOrigin(url, consoleUrl(currentServerUrl))) {
      settingsOpen = false;
      crashReloads = [];
      if (connection.state !== 'online') markOnline(connection.latencyMs, '控制台已加载');
      else setConnection({ state: 'online', ok: true, message: '控制台已加载', serverUrl: currentServerUrl });
    }
  });

  win.webContents.on('did-navigate', (_event, url, httpResponseCode) => {
    if (isSetupPage(url)) return;
    if (!currentServerUrl || !sameOrigin(url, consoleUrl(currentServerUrl))) return;
    if (httpResponseCode >= 500) {
      const reason = `服务器返回 HTTP ${httpResponseCode}`;
      markOffline(reason);
      showSetup({ offline: true, reason });
    }
  });

  win.webContents.on('did-fail-load', (_event, errorCode, desc, validatedURL, isMainFrame) => {
    if (!isMainFrame || errorCode === -3 || !validatedURL) return;
    if (isSetupPage(validatedURL)) return;
    if (currentServerUrl && sameOrigin(validatedURL, consoleUrl(currentServerUrl))) {
      const reason = `${desc || '无法加载页面'}（${errorCode}）`;
      markOffline(reason);
      showSetup({ offline: true, reason });
    }
  });

  win.webContents.on('render-process-gone', (_event, details) => {
    if (!details || details.reason === 'clean-exit') return;
    const now = Date.now();
    crashReloads = crashReloads.filter((t) => now - t < 60000);
    crashReloads.push(now);
    if (crashReloads.length > 3) {
      notify('控制台页面连续崩溃', '请在托盘菜单重新连接或检查服务器');
      showSetup({ offline: true, reason: `渲染进程退出：${details.reason}` });
      return;
    }
    setTimeout(() => {
      if (win.isDestroyed()) return;
      if (currentServerUrl && !isSetupPage(win.webContents.getURL())) {
        win.webContents.reloadIgnoringCache();
      }
    }, 800);
  });

  win.webContents.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown') return;
    const key = String(input.key || '').toLowerCase();
    const ctrl = input.control || input.meta;
    if (key === 'f5' || (ctrl && key === 'r')) {
      event.preventDefault();
      if (input.shift) win.webContents.reloadIgnoringCache();
      else win.webContents.reload();
    } else if (ctrl && key === 'w') {
      event.preventDefault();
      if (loadConfig(configFile()).closeToTray) win.hide();
      else win.close();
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

  if (startupCfg.serverUrl) loadConsole(startupCfg.serverUrl);
  else showSetup();
}

function getMainWindow() {
  return mainWindow && !mainWindow.isDestroyed() ? mainWindow : null;
}

async function withWindowMessageBox(options) {
  const win = getMainWindow();
  return win ? dialog.showMessageBox(win, options) : dialog.showMessageBox(options);
}

function clearLocalData() {
  withWindowMessageBox({
    type: 'warning',
    title: APP_NAME,
    message: '清除本地会话与缓存？',
    detail: '会退出当前登录并清空本机保存的 Cookie、本地存储和页面缓存；服务器地址会保留。',
    buttons: ['取消', '清除本地会话与缓存'],
    defaultId: 0,
    cancelId: 0,
  }).then(async (result) => {
    if (result.response !== 1) return;
    try {
      await session.defaultSession.clearStorageData();
      await session.defaultSession.clearCache();
      notify('已清除本地会话与缓存', '请重新登录控制台');
      if (currentServerUrl) loadConsole(currentServerUrl);
      else showSetup();
    } catch (err) {
      notify('清除失败', err && err.message ? err.message : '未知错误');
    }
  }).catch(() => {});
}

async function exportConfigFile() {
  const opts = {
    title: '导出 BigRobot Console 配置',
    defaultPath: path.join(app.getPath('documents'), 'bigrobot-console-config.json'),
    filters: [{ name: 'JSON', extensions: ['json'] }],
  };
  const win = getMainWindow();
  const result = win ? await dialog.showSaveDialog(win, opts) : await dialog.showSaveDialog(opts);
  if (result.canceled || !result.filePath) return;
  try {
    const payload = portableConfig(loadConfig(configFile()));
    fs.writeFileSync(result.filePath, JSON.stringify(payload, null, 2), 'utf8');
    notify('配置已导出', result.filePath);
  } catch (err) {
    notify('导出配置失败', err && err.message ? err.message : '未知错误');
  }
}

async function importConfigFile() {
  const opts = {
    title: '导入 BigRobot Console 配置',
    properties: ['openFile'],
    filters: [{ name: 'JSON', extensions: ['json'] }],
  };
  const win = getMainWindow();
  const result = win ? await dialog.showOpenDialog(win, opts) : await dialog.showOpenDialog(opts);
  if (result.canceled || !result.filePaths || !result.filePaths.length) return;
  try {
    const raw = JSON.parse(fs.readFileSync(result.filePaths[0], 'utf8'));
    const imported = parseImportedConfig(raw);
    if (!imported) {
      notify('导入配置失败', '文件里没有有效的控制台地址');
      return;
    }
    saveConfig(configFile(), imported);
    if (imported.healthMonitor) startHealthMonitor();
    else stopHealthMonitor();
    loadConsole(imported.serverUrl);
    notify('配置已导入', `${imported.profiles.length} 个环境 · ${imported.serverUrl}`);
  } catch (err) {
    notify('导入配置失败', err && err.message ? err.message : '文件格式不正确');
  }
}

function buildMenu() {
  const template = [
    {
      label: 'BigRobot',
      submenu: [
        { label: '服务器设置…', accelerator: 'CmdOrCtrl+,', click: () => showSetup() },
        {
          label: '重新连接',
          accelerator: 'CmdOrCtrl+Shift+R',
          click: () => {
            const base = currentServerUrl || loadConfig(configFile()).serverUrl;
            if (base) loadConsole(base);
            else showSetup();
          },
        },
        { type: 'separator' },
        { label: '导出配置…', click: () => { exportConfigFile().catch(() => {}); } },
        { label: '导入配置…', click: () => { importConfigFile().catch(() => {}); } },
        { label: '清除本地会话与缓存…', click: clearLocalData },
        { type: 'separator' },
        {
          label: '关于 BigRobot Console',
          click: () => {
            withWindowMessageBox({
              type: 'info',
              title: '关于 BigRobot Console',
              message: 'BigRobot Console',
              detail: `版本 ${APP_VERSION}\nBigRobot 控制台桌面客户端\n当前连接：${currentServerUrl || '未连接'}\n连接状态：${connectionLabel()}${connection.message ? ' · ' + connection.message : ''}\n\n支持配置任意可访问的 BigRobot 控制台地址。`,
            }).catch(() => {});
          },
        },
        { type: 'separator' },
        { role: 'quit', label: '退出' },
      ],
    },
    {
      label: '连接',
      submenu: [
        { label: '服务器设置…', click: () => showSetup() },
        {
          label: '返回控制台',
          click: () => {
            if (currentServerUrl) loadConsole(currentServerUrl);
          },
        },
        { label: '重新连接', click: () => { if (currentServerUrl) loadConsole(currentServerUrl); } },
        { type: 'separator' },
        { label: '导出配置…', click: () => { exportConfigFile().catch(() => {}); } },
        { label: '导入配置…', click: () => { importConfigFile().catch(() => {}); } },
        { label: '清除本地会话与缓存…', click: clearLocalData },
      ],
    },
    {
      label: '导航',
      submenu: [
        {
          label: '后退',
          accelerator: 'Alt+Left',
          click: () => {
            const h = mainWindow && mainWindow.webContents.navigationHistory;
            if (h && h.canGoBack()) h.goBack();
          },
        },
        {
          label: '前进',
          accelerator: 'Alt+Right',
          click: () => {
            const h = mainWindow && mainWindow.webContents.navigationHistory;
            if (h && h.canGoForward()) h.goForward();
          },
        },
        { label: '刷新', accelerator: 'F5', click: () => mainWindow && mainWindow.webContents.reload() },
        { type: 'separator' },
        { label: '返回控制台', click: () => { if (currentServerUrl) loadConsole(currentServerUrl); } },
        { label: '打开服务器设置…', click: () => showSetup() },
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
        { label: '打开下载目录', click: () => shell.openPath(app.getPath('downloads')).catch(() => {}) },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function registerDownloadHandler() {
  session.defaultSession.on('will-download', (_event, item) => {
    const filename = item.getFilename();
    item.once('done', (_e, state) => {
      if (state === 'completed') {
        lastDownload = { filename, path: item.getSavePath(), at: nowIso() };
        notify('下载完成', filename, () => {
          if (lastDownload && lastDownload.path) shell.showItemInFolder(lastDownload.path);
        });
        updateTray();
      } else if (state === 'interrupted') {
        notify('下载失败', filename);
      }
    });
  });
}

function registerIpc() {
  ipcMain.handle('desktop:get-config', (event) => {
    if (!isSetupSender(event)) return { ok: false, error: 'forbidden' };
    const cfg = loadConfig(configFile());
    return {
      ...cfg,
      connected: Boolean(currentServerUrl),
      currentUrl: currentServerUrl,
      version: APP_VERSION,
      platform: process.platform,
      profileName: (cfg.profiles.find((p) => p.url === currentServerUrl) || {}).name || '',
      connection: { ...connection, serverUrl: connection.serverUrl || currentServerUrl },
      lastDownload,
    };
  });

  ipcMain.handle('desktop:test-server', async (event, url) => {
    if (!isSetupSender(event)) return { ok: false, status: 0, latencyMs: 0, bigrobot: false, message: '无权访问' };
    const res = await probeServer(url);
    const normalized = normalizeServerUrl(url);
    if (normalized && currentServerUrl && normalized === currentServerUrl) {
      applyProbeResult(res);
    }
    return res;
  });

  ipcMain.handle('desktop:save-server', async (event, url, name) => {
    if (!isSetupSender(event)) return { ok: false, message: '无权访问' };
    const normalized = normalizeServerUrl(url);
    if (!normalized) return { ok: false, message: '地址格式不正确，需要 http:// 或 https:// 开头的完整地址' };
    const cfg = saveServerProfile(configFile(), normalized, name);
    loadConsole(cfg.serverUrl);
    const active = cfg.profiles.find((p) => p.url === cfg.serverUrl);
    return { ok: true, url: cfg.serverUrl, profiles: cfg.profiles, profileName: active ? active.name : '' };
  });

  ipcMain.handle('desktop:open-settings', (event) => {
    if (!isSetupSender(event)) return { ok: false };
    showSetup();
    return { ok: true };
  });

  ipcMain.handle('desktop:open-external', (event, url) => {
    if (!isSetupSender(event)) return { ok: false };
    openExternal(url);
    return { ok: true };
  });

  ipcMain.handle('desktop:retry-console', (event) => {
    if (!isSetupSender(event)) return { ok: false };
    const base = currentServerUrl || loadConfig(configFile()).serverUrl;
    if (base) loadConsole(base);
    else showSetup();
    return { ok: Boolean(base) };
  });

  ipcMain.handle('desktop:copy-text', (event, text) => {
    if (!isSetupSender(event)) return { ok: false };
    clipboard.writeText(String(text || '').slice(0, 20000));
    return { ok: true };
  });

  ipcMain.handle('desktop:minimize', (event) => {
    if (!isSetupSender(event)) return;
    if (mainWindow) mainWindow.minimize();
  });
  ipcMain.handle('desktop:maximize', (event) => {
    if (!isSetupSender(event)) return;
    if (!mainWindow) return;
    if (mainWindow.isMaximized()) mainWindow.unmaximize();
    else mainWindow.maximize();
  });
  ipcMain.handle('desktop:close-window', (event) => {
    if (!isSetupSender(event)) return;
    if (mainWindow) mainWindow.close();
  });
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    showWindow();
  });

  app.whenReady().then(() => {
    app.setAppUserModelId(APP_ID);
    process.env.BIGROBOT_APP_VERSION = APP_VERSION;
    session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
    applyLoginItem(loadConfig(configFile()));
    registerIpc();
    buildMenu();
    createTray();
    registerDownloadHandler();
    createWindow();
    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });

  app.on('before-quit', () => {
    isQuitting = true;
    stopHealthMonitor();
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });
}