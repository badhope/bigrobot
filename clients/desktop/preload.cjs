'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('bigrobotDesktop', {
  appVersion: process.env.BIGROBOT_APP_VERSION || '1.1.0',
  getConfig: () => ipcRenderer.invoke('desktop:get-config'),
  testServer: (url) => ipcRenderer.invoke('desktop:test-server', url),
  saveServer: (url) => ipcRenderer.invoke('desktop:save-server', url),
  openSettings: () => ipcRenderer.invoke('desktop:open-settings'),
  openExternal: (url) => ipcRenderer.invoke('desktop:open-external', url),
  retryConsole: () => ipcRenderer.invoke('desktop:retry-console'),
  copyText: (text) => ipcRenderer.invoke('desktop:copy-text', text),
  minimize: () => ipcRenderer.invoke('desktop:minimize'),
  maximize: () => ipcRenderer.invoke('desktop:maximize'),
  closeWindow: () => ipcRenderer.invoke('desktop:close-window'),
});