"use strict";

function isLocalUrl(url, appUrl) {
  return url.protocol === "http:" && url.hostname === "127.0.0.1" && !!url.port
    && !url.username && !url.password && url.origin === new URL(appUrl).origin;
}

function isAppUrl(value, appUrl) {
  try {
    const url = new URL(value);
    return isLocalUrl(url, appUrl) && url.pathname === "/";
  } catch { return false; }
}

function isExternalUrl(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password
      && !["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  } catch { return false; }
}

function isBriefingPdfUrl(value, appUrl) {
  try {
    const url = new URL(value);
    return isLocalUrl(url, appUrl)
      && url.pathname === '/api/briefings/pdf' && url.searchParams.getAll('id').length === 1
      && Boolean(url.searchParams.get('id'))
      && [...url.searchParams.keys()].every(key => key === 'id' || key === 'download');
  } catch { return false; }
}

function isDownloadUrl(value, appUrl) {
  try {
    const url = new URL(value);
    return isLocalUrl(url, appUrl)
      && /^\/api\/[a-z/_-]+\/(?:export(?:\.xlsx)?|analysis\.pdf)$/.test(url.pathname);
  } catch { return false; }
}

function isDesktopInstallerUrl(value, appUrl) {
  try {
    const url = new URL(value);
    const origin = new URL(appUrl);
    const localHost = ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
    const schemeOk = url.protocol === "https:" || (localHost && url.protocol === "http:");
    return schemeOk && url.origin === origin.origin && !url.username && !url.password
      && /^\/downloads\/Amber-Setup-[0-9A-Za-z._-]+\.exe$/.test(url.pathname);
  } catch { return false; }
}

module.exports = { isAppUrl, isExternalUrl, isBriefingPdfUrl, isDownloadUrl, isDesktopInstallerUrl };
