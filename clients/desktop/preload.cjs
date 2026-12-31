'use strict';

const { contextBridge, ipcRenderer } = require('electron');

/** 版本号优先用主进程注入的环境变量，独立调试时回退到 package.json，避免多处手写漂移。 */
function resolveAppVersion() {
  if (process.env.BIGROBOT_APP_VERSION) return process.env.BIGROBOT_APP_VERSION;
  try {
    const pkg = require('./package.json');
    return pkg && typeof pkg.version === 'string' ? pkg.version : '';
  } catch {
    return '';
  }
}

contextBridge.exposeInMainWorld('bigrobotDesktop', {
  appVersion: resolveAppVersion(),
  getConfig: () => ipcRenderer.invoke('desktop:get-config'),
  testServer: (url) => ipcRenderer.invoke('desktop:test-server', url),
  saveServer: (url, name) => ipcRenderer.invoke('desktop:save-server', url, name),
  openSettings: () => ipcRenderer.invoke('desktop:open-settings'),
  openExternal: (url) => ipcRenderer.invoke('desktop:open-external', url),
  retryConsole: () => ipcRenderer.invoke('desktop:retry-console'),
  copyText: (text) => ipcRenderer.invoke('desktop:copy-text', text),
  minimize: () => ipcRenderer.invoke('desktop:minimize'),
  maximize: () => ipcRenderer.invoke('desktop:maximize'),
  closeWindow: () => ipcRenderer.invoke('desktop:close-window'),
});