"use strict";

const { contextBridge, ipcRenderer } = require("electron");
contextBridge.exposeInMainWorld("stockWindow", Object.freeze({
  minimize: () => ipcRenderer.invoke("stock:window-action", "minimize"),
  toggleMaximize: () => ipcRenderer.invoke("stock:window-action", "toggle-maximize"),
  close: () => ipcRenderer.invoke("stock:window-action", "close"),
  getState: () => ipcRenderer.invoke("stock:window-action", "state"),
  reconnect: () => ipcRenderer.invoke('stock:window-action', 'reconnect'),
  onStateChanged: callback => {
    if (typeof callback !== "function") throw new TypeError("Expected callback");
    const listener = (_event, value) => callback({ maximized: Boolean(value.maximized), focused: Boolean(value.focused) });
    ipcRenderer.on("stock:window-state", listener);
    return () => ipcRenderer.removeListener("stock:window-state", listener);
  },
}));

contextBridge.exposeInMainWorld("stockDesktop", Object.freeze({
  version: "1.2.0",
  getVersion: () => ipcRenderer.invoke("stock:update-action", { action: "version" }),
  checkUpdate: () => ipcRenderer.invoke("stock:update-action", { action: "check" }),
  downloadUpdate: release => ipcRenderer.invoke("stock:update-action", { action: "download", release }),
  installUpdate: (installerPath, sha256) => ipcRenderer.invoke("stock:update-action", { action: "install", installerPath, sha256 }),
}));

// Login, account administration and the offline screen also need window controls.
if (typeof window !== 'undefined') window.addEventListener('DOMContentLoaded', () => {
  if (document.getElementById('window-controls')) return;
  const style = document.createElement('style');
  style.textContent = '.stock-account-caption{height:36px;position:fixed;inset:0 0 auto;z-index:10000;display:flex;justify-content:flex-end;-webkit-app-region:drag;background:#f6f7f9}.stock-account-caption button{border:0;background:transparent;width:46px;height:36px;font:20px sans-serif;color:#24282f;-webkit-app-region:no-drag;cursor:pointer}.stock-account-caption button:hover{background:#e4e8ed}.stock-account-caption button:last-child:hover{background:#c42b1c;color:white}body{padding-top:36px;box-sizing:border-box}';
  document.head.append(style);
  const bar = document.createElement('div');
  bar.className = 'stock-account-caption';
  bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', '窗口控制');
  for (const [action, label, glyph] of [['minimize','最小化窗口','−'],['toggle-maximize','最大化窗口','□'],['close','关闭窗口','×']]) {
    const button = document.createElement('button'); button.type = 'button';
    button.title = label; button.setAttribute('aria-label', label); button.textContent = glyph;
    button.addEventListener('click', () => ipcRenderer.invoke('stock:window-action', action).catch(console.error));
    bar.append(button);
  }
  document.body.prepend(bar);
  document.getElementById('cloud-reconnect')?.addEventListener('click', () => {
    document.getElementById('cloud-reconnect').disabled = true;
    ipcRenderer.invoke('stock:window-action', 'reconnect').catch(console.error);
  });
});
