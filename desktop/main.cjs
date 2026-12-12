"use strict";

const { app, BrowserWindow, ipcMain, shell, dialog, net } = require("electron");
const path = require("node:path");
const fs = require("node:fs");
const { setTimeout: delay } = require("node:timers/promises");
const { APP_URL, isAppUrl: trustedAppUrl, isExternalUrl, isBriefingPdfUrl, isDownloadUrl } = require("./window-policy.cjs");
const { openReportPdf } = require("./report-window.cjs");
const { checkForUpdate, downloadAndVerifyUpdate, launchVerifiedInstaller } = require(path.join(__dirname, "updater.cjs"));
const root = path.resolve(__dirname, "..");
const smokeTest = process.argv.includes("--smoke-test");
function readDesktopVersion() {
  try { return JSON.parse(fs.readFileSync(path.join(__dirname, "package.json"), "utf8")).version || "1.2.0"; }
  catch { return "1.2.0"; }
}
const desktopVersion = readDesktopVersion();
function resolveAppUrl() {
  const override = process.env.STOCK_SMOKE_APP_URL;
  if (!smokeTest || !override) return APP_URL;
  try {
    const parsed = new URL(override);
    if (parsed.protocol === "http:" && ["127.0.0.1", "localhost"].includes(parsed.hostname)) return parsed.href;
  } catch {}
  return APP_URL;
}
app.setName("STock");
// A separate cloud profile preserves the former localhost session and local drafts.
const profile = smokeTest
  ? path.resolve(process.env.STOCK_QA_PROFILE || path.join(root, '.qa-runtime/desktop-cloud'))
  : path.join(app.getPath('appData'), 'STock-Cloud');
fs.mkdirSync(profile, { recursive: true });
app.setPath("userData", profile);
app.setAppUserModelId("STock.Desktop");
const launchLog = path.join(profile, "desktop-launch.log");
let window;
const appUrl = resolveAppUrl();
const offlineUrl = require('node:url').pathToFileURL(path.join(__dirname, 'offline.html')).href;
let loaded = false;
const isAppUrl = value => trustedAppUrl(value, appUrl);
const isWindowPage = value => isAppUrl(value) || value === offlineUrl;

function windowState() {
  return { maximized: window.isMaximized(), focused: window.isFocused() };
}

function logLaunchFailure(stage, error) {
  const message = `${new Date().toISOString()} ${stage} ${appUrl} ${error?.code || ""} ${error?.message || error}`;
  console.error(message);
  try { fs.appendFileSync(launchLog, `${message}\n`, "utf8"); }
  catch (logError) { console.error(logError); }
}

async function loadCloudPage() {
  let timeout;
  try {
    await Promise.race([
      window.loadURL(appUrl),
      new Promise((_, reject) => {
        timeout = setTimeout(() => reject(new Error("云端页面加载超时")), 20000);
      }),
    ]);
  } finally {
    clearTimeout(timeout);
  }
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
  // Respect the user's system network/proxy settings for the HTTPS cloud service.
  const publishState = () => {
    if (!contents.isDestroyed()) contents.send("stock:window-state", windowState());
  };
  for (const event of ["maximize", "unmaximize", "focus", "blur"]) window.on(event, publishState);
  contents.on("did-finish-load", publishState);
  contents.on("will-attach-webview", event => event.preventDefault());
  contents.on("will-navigate", (event, url) => {
    if (isWindowPage(url)) return;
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
  try {
    await loadCloudPage();
  } catch (error) {
    if (window.isDestroyed()) return;
    logLaunchFailure("首次页面连接失败", error);
    contents.stop();
    await delay(350);
    if (window.isDestroyed()) return;
    try { await loadCloudPage(); }
    catch (retryError) {
      logLaunchFailure('云端连接失败', retryError);
      await window.loadURL(offlineUrl);
    }
  }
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
      || event.senderFrame !== window.webContents.mainFrame || !isWindowPage(event.senderFrame.url)) {
      throw new Error("Untrusted window command");
    }
    if (action === "minimize") window.minimize();
    else if (action === "toggle-maximize") window.isMaximized() ? window.unmaximize() : window.maximize();
    else if (action === "close") setImmediate(() => window.close());
    else if (action === 'reconnect') {
      loadCloudPage().catch(async error => {
        logLaunchFailure('重新连接失败', error);
        if (!window.isDestroyed()) await window.loadURL(offlineUrl);
      });
    }
    else if (action !== "state") throw new Error("Unknown window command");
    return windowState();
  });
  let lastCheckedRelease = null;
  let lastVerifiedUpdate = null;
  const updatesDir = path.join(profile, "updates");
  ipcMain.handle("stock:update-action", async (event, payload) => {
    if (!window || window.isDestroyed() || event.sender !== window.webContents
      || event.senderFrame !== window.webContents.mainFrame || !isWindowPage(event.senderFrame.url)) {
      throw new Error("Untrusted updater command");
    }
    const action = payload && payload.action;
    const serverOrigin = new URL(appUrl).origin;
    const updateFetch = net && typeof net.fetch === "function" ? net.fetch.bind(net) : fetch;
    if (action === "version") return { version: desktopVersion };
    if (action === "check") {
      const result = await checkForUpdate(serverOrigin, desktopVersion, { fetchImpl: updateFetch });
      const nextRelease = result.updateAvailable ? result.release : null;
      if (
        !nextRelease
        || !lastVerifiedUpdate
        || String(lastVerifiedUpdate.sha256 || "").toLowerCase() !== String(nextRelease.sha256 || "").toLowerCase()
      ) {
        lastVerifiedUpdate = null;
      }
      lastCheckedRelease = nextRelease;
      return result;
    }
    if (action === "download") {
      if (!lastCheckedRelease) {
        const refreshed = await checkForUpdate(serverOrigin, desktopVersion, { fetchImpl: updateFetch });
        if (!refreshed.updateAvailable || !refreshed.release) {
          throw new Error("当前已是最新版本，无需下载");
        }
        lastCheckedRelease = refreshed.release;
      }
      const result = await downloadAndVerifyUpdate(lastCheckedRelease, {
        serverOrigin,
        downloadDir: updatesDir,
        fetchImpl: updateFetch,
      });
      lastVerifiedUpdate = {
        installerPath: path.resolve(result.installerPath),
        sha256: result.sha256,
      };
      return result;
    }
    if (action === "install") {
      if (!lastVerifiedUpdate) {
        throw new Error("请先完成安装包下载与 SHA-256 校验");
      }
      if (payload && payload.installerPath && path.resolve(payload.installerPath) !== lastVerifiedUpdate.installerPath) {
        throw new Error("安装包路径与已校验结果不一致");
      }
      if (payload && payload.sha256 && String(payload.sha256).trim().toLowerCase() !== lastVerifiedUpdate.sha256) {
        throw new Error("安装包 SHA-256 与已校验结果不一致");
      }
      return await launchVerifiedInstaller(lastVerifiedUpdate.installerPath, lastVerifiedUpdate.sha256, {
        allowedDir: updatesDir,
      });
    }
    throw new Error("Unknown updater command");
  });
  app.whenReady().then(async () => {
    await createWindow();
    if (smokeTest && process.env.STOCK_SMOKE_REPORT_FILE && window && !window.isDestroyed()) {
      const report = await window.webContents.executeJavaScript(`(async () => {
        const hasWindow = Boolean(window.stockWindow);
        const desktop = window.stockDesktop;
        const check = desktop ? await desktop.checkUpdate() : null;
        return { url: location.href, hasWindow, version: desktop?.version || null, check };
      })()`);
      fs.writeFileSync(process.env.STOCK_SMOKE_REPORT_FILE, JSON.stringify(report, null, 2), "utf8");
      app.quit();
    }
  }).catch(error => {
    logLaunchFailure('云端窗口启动失败', error);
    if (!smokeTest) dialog.showErrorBox("STock", `无法打开 STock 云端工作台。\n${error.code || error.message}\n\n启动日志：${launchLog}`);
    app.quit();
  });
  app.on("window-all-closed", () => app.quit());
}
