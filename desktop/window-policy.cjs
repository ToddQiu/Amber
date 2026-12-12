"use strict";

const APP_URL = "https://stockfortodd.kdns.fr/";
const ACCOUNT_PAGES = new Set(['/account', '/account/login', '/account/activate', '/account/logout',
  '/account/password', '/account/shared', '/account/holdings', '/account/admin',
  '/account/invite', '/account/revoke', '/account/enable', '/account/grant',
  '/account/position', '/account/trade', '/account/group/create', '/account/group/remove',
  '/account/group/member', '/account/group/share', '/account/group/unshare']);

function isAppUrl(value, appUrl = APP_URL) {
  try {
    const url = new URL(value);
    return url.origin === new URL(appUrl).origin && !url.username && !url.password
      && (url.pathname === '/' || ACCOUNT_PAGES.has(url.pathname));
  } catch { return false; }
}

function isExternalUrl(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password
      && !["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  } catch { return false; }
}

function isBriefingPdfUrl(value, appUrl = APP_URL) {
  try {
    const url = new URL(value);
    return url.origin === new URL(appUrl).origin && !url.username && !url.password
      && url.pathname === '/api/briefings/pdf' && url.searchParams.getAll('id').length === 1
      && Boolean(url.searchParams.get('id'))
      && [...url.searchParams.keys()].every(key => key === 'id' || key === 'download');
  } catch { return false; }
}

function isDownloadUrl(value, appUrl = APP_URL) {
  try {
    const url = new URL(value);
    return url.origin === new URL(appUrl).origin && !url.username && !url.password
      && /^\/api\/[a-z/_-]+\/(?:export(?:\.xlsx)?|analysis\.pdf)$/.test(url.pathname);
  } catch { return false; }
}

function isDesktopInstallerUrl(value, appUrl = APP_URL) {
  try {
    const url = new URL(value);
    const origin = new URL(appUrl);
    const localHost = ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
    const schemeOk = url.protocol === "https:" || (localHost && url.protocol === "http:");
    return schemeOk && url.origin === origin.origin && !url.username && !url.password
      && /^\/downloads\/STock-Setup-[0-9A-Za-z._-]+\.exe$/.test(url.pathname);
  } catch { return false; }
}

module.exports = { APP_URL, isAppUrl, isExternalUrl, isBriefingPdfUrl, isDownloadUrl, isDesktopInstallerUrl };
