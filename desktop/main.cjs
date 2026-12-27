"use strict";

const { app, BrowserWindow, ipcMain, shell, dialog } = require("electron");
const path = require("node:path");
const fs = require("node:fs");
const { startBackend } = require("./portable-backend.cjs");
const { isAppUrl: trustedAppUrl, isExternalUrl, isBriefingPdfUrl, isDownloadUrl } = require("./window-policy.cjs");
const { openReportPdf } = require("./report-window.cjs");
const root = path.resolve(__dirname, "..");
const smokeTest = process.argv.includes("--smoke-test");
app.setName("STock");
const profile = smokeTest
  ? (process.env.STOCK_QA_PROFILE ? path.resolve(process.env.STOCK_QA_PROFILE)
    : fs.mkdtempSync(path.join(app.getPath("temp"), "STock-qa-")))
  : path.join(app.getPath("appData"), "STock");
fs.mkdirSync(profile, { recursive: true });
app.setPath("userData", profile);
app.setAppUserModelId("STock.Desktop");
const launchLog = path.join(profile, "desktop-launch.log");
let window, backend, appUrl;
let loaded = false, quitting = false;
const isAppUrl = value => trustedAppUrl(value, appUrl);

function windowState() {
  return { maximized: window.isMaximized(), focused: window.isFocused() };
}

function logLaunchFailure(stage, error) {
  const message = `${new Date().toISOString()} ${stage} ${appUrl} ${error?.code || ""} ${error?.message || error}`;
  console.error(message);
  try { fs.appendFileSync(launchLog, `${message}\n`, "utf8"); }
  catch (logError) { console.error(logError); }
}

async function createWindow() {
  window = new BrowserWindow({
    title: "STock", width: 1440, height: 940, minWidth: 800, minHeight: 560,
    frame: false, show: false, focusable: !smokeTest, skipTaskbar: smokeTest, backgroundColor: "#f6f7f9",
    icon: app.isPackaged ? path.join(__dirname, "logo.ico") : path.join(root, "src/quant_news_monitor/ui/logo.ico"),
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"), contextIsolation: true,
      nodeIntegration: false, sandbox: true, webSecurity: true,
      backgroundThrottling: false,
    },
  });
  window.setMenu(null);
  const contents = window.webContents;
  // The renderer can only request data from its own local workbench.
  await contents.session.setProxy({mode: "direct"});
  const origin = new URL(appUrl).origin;
  contents.session.webRequest.onBeforeRequest({urls: ["http://*/*", "https://*/*", "ws://*/*", "wss://*/*"]},
    (details, callback) => callback({cancel: new URL(details.url).origin !== origin}));
  const publishState = () => {
    if (!contents.isDestroyed()) contents.send("stock:window-state", windowState());
  };
  for (const event of ["maximize", "unmaximize", "focus", "blur"]) window.on(event, publishState);
  contents.on("did-finish-load", publishState);
  contents.on("will-attach-webview", event => event.preventDefault());
  contents.on("will-navigate", (event, url) => {
    if (isAppUrl(url)) return;
    event.preventDefault();
    if (isDownloadUrl(url, appUrl) || isBriefingPdfUrl(url, appUrl)) contents.downloadURL(url);
    else if (isExternalUrl(url)) shell.openExternal(url).catch(console.error);
  });
  contents.on('will-redirect', (event, url) => {
    if (!isAppUrl(url)) event.preventDefault();
  });
  contents.setWindowOpenHandler(({ url }) => {
    if (isAppUrl(contents.getURL()) && isBriefingPdfUrl(url, appUrl)) {
      openReportPdf({BrowserWindow, appUrl, url, parent: window, session: contents.session, hidden: smokeTest,
        openExternal: target => shell.openExternal(target).catch(console.error)}).catch(console.error);
      return {action: "deny"};
    }
    if (isAppUrl(contents.getURL()) && isDownloadUrl(url, appUrl)) contents.downloadURL(url);
    else if (isAppUrl(contents.getURL()) && isAppUrl(url)) contents.loadURL(url).catch(console.error);
    else if (isAppUrl(contents.getURL()) && isExternalUrl(url)) shell.openExternal(url).catch(console.error);
    return { action: "deny" };
  });
  contents.session.setPermissionRequestHandler((sender, permission, callback, details) => {
    callback(sender === contents && isAppUrl(details.requestingUrl)
      && ["notifications", "clipboard-sanitized-write"].includes(permission));
  });
  contents.session.webRequest.onHeadersReceived({ urls: [`${new URL(appUrl).origin}/*`] }, (details, callback) => {
    callback({ responseHeaders: { ...details.responseHeaders, "Content-Security-Policy": [
      "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'self'",
    ] } });
  });
  await window.loadURL(appUrl);
  loaded = true;
  if (!smokeTest && !window.isDestroyed()) { window.maximize(); window.show(); window.focus(); }
}

if (!smokeTest && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!loaded || !window || window.isDestroyed()) return;
    if (window.isMinimized()) window.restore();
    window.show(); window.focus();
  });
  ipcMain.handle("stock:window-action", (event, action) => {
    if (!window || window.isDestroyed() || event.sender !== window.webContents
      || event.senderFrame !== window.webContents.mainFrame || !isAppUrl(event.senderFrame.url)) {
      throw new Error("Untrusted window command");
    }
    if (action === "minimize") window.minimize();
    else if (action === "toggle-maximize") window.isMaximized() ? window.unmaximize() : window.maximize();
    else if (action === "close") setImmediate(() => window.close());
    else if (action !== "state") throw new Error("Unknown window command");
    return windowState();
  });
  app.on("before-quit", event => {
    if (!backend || quitting) return;
    event.preventDefault();
    quitting = true;
    backend.stop().finally(() => app.quit());
  });
  app.whenReady().then(async () => {
    backend = await startBackend(__dirname, profile, {source: app.isPackaged ? null : root, smokeTest});
    appUrl = backend.url;
    backend.done.then(code => {
      if (quitting) return;
      logLaunchFailure("本地服务已退出", new Error(String(code)));
      if (!smokeTest) dialog.showErrorBox("STock", "本地服务已停止，请重新打开 STock。\n" + launchLog);
      app.quit();
    });
    await createWindow();
  }).catch(error => {
    if (quitting) return;
    logLaunchFailure("本地启动失败", error);
    if (!smokeTest) dialog.showErrorBox("STock", "无法启动本地工作台。\n" + error.message + "\n" + launchLog);
    app.quit();
  });
  app.on("window-all-closed", () => app.quit());
}
