const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const uiRoot = path.resolve(__dirname, '../src/quant_news_monitor/ui');
const appSource = fs.readFileSync(path.join(uiRoot, 'app.js'), 'utf8');
const stylesCss = fs.readFileSync(path.join(uiRoot, 'styles.css'), 'utf8');
const workbenchCss = fs.readFileSync(path.join(uiRoot, 'workbench.css'), 'utf8');
const indexHtml = fs.readFileSync(path.join(uiRoot, 'index.html'), 'utf8');

function extractFunction(source, name) {
  const start = source.indexOf(`function ${name}(`);
  const asyncStart = source.indexOf(`async function ${name}(`);
  const pos = asyncStart !== -1 && (start === -1 || asyncStart < start) ? asyncStart : start;
  assert.notEqual(pos, -1, `missing function ${name}`);
  let paren = 0, i = source.indexOf('(', pos);
  for (; i < source.length; i++) {
    if (source[i] === '(') paren++;
    else if (source[i] === ')') {
      paren--;
      if (paren === 0) break;
    }
  }
  let depth = 0;
  i = source.indexOf('{', i);
  for (; i < source.length; i++) {
    if (source[i] === '{') depth++;
    else if (source[i] === '}') {
      depth--;
      if (depth === 0) return source.slice(pos, i + 1);
    }
  }
  throw new Error(`unclosed function ${name}`);
}

test('BUG-01 & BUG-06: refreshNews failure shows toast, updates status dot and mobile bar, applies backoff, and recovers', async () => {
  const nodes = new Map();
  const makeNode = id => {
    const attrs = {};
    return {
      id,
      className: '',
      textContent: '',
      title: '',
      hidden: true,
      setAttribute: (k, v) => { attrs[k] = String(v); },
      getAttribute: k => attrs[k] ?? null,
    };
  };
  for (const id of ['sidebar-status-dot', 'mobile-status-bar', 'auto-caption']) nodes.set(id, makeNode(id));

  const toasts = [];
  let apiCalls = 0;
  let apiImpl = async () => {
    apiCalls += 1;
    const err = new Error('新闻快照读取超时，请稍后重试');
    err.status = 503;
    err.retryAfterSeconds = 60;
    throw err;
  };

  const context = vm.createContext({
    Date,
    state: { newsPending: false, newsLanguage: 'all', currentView: 'overview', liveNews: null, newsSignature: null },
    headerStatus: { runtime: {}, portfolioErrors: [], error: null, newsError: null, cached: false, resuming: false },
    document: { getElementById: id => nodes.get(id) || null },
    api: (...args) => apiImpl(...args),
    showToast: (msg, type) => toasts.push({ msg, type }),
    formatDate: v => String(v),
    currentNews: () => [],
    latestVerifications: () => [],
    renderDashboardView: () => {},
  });

  vm.runInContext(
    [extractFunction(appSource, 'renderHeaderStatus'), extractFunction(appSource, 'refreshNews')].join('\n'),
    context,
  );

  // First silent failure -> shows toast once, flips status dot to warning, displays mobile status bar
  await context.refreshNews({ silent: true });
  assert.equal(apiCalls, 1);
  assert.equal(toasts.length, 1);
  assert.equal(toasts[0].type, 'error');
  assert.match(toasts[0].msg, /新闻快照读取超时/);
  assert.equal(nodes.get('sidebar-status-dot').className, 'status-dot warning');
  assert.match(nodes.get('sidebar-status-dot').title, /新闻同步失败/);
  assert.equal(nodes.get('mobile-status-bar').hidden, false);
  assert.match(nodes.get('mobile-status-bar').textContent, /新闻同步失败/);

  // Immediate silent retry respects backoff (retryAfterSeconds = 60) -> skips request
  await context.refreshNews({ silent: true });
  assert.equal(apiCalls, 1);

  // Explicit (non-silent) retry succeeds -> clears error, hides mobile bar, restores status dot
  apiImpl = async () => {
    apiCalls += 1;
    return {
      generated_at: '2026-12-29T07:00:00Z',
      news: [],
      runtime: { auto_enabled: true, scan_in_progress: false, poll_interval_seconds: 60, source_note: 'ok' },
    };
  };
  await context.refreshNews({ silent: false });
  assert.equal(apiCalls, 2);
  assert.equal(nodes.get('sidebar-status-dot').className, 'status-dot');
  assert.equal(nodes.get('mobile-status-bar').hidden, true);
});

test('BUG-05: bindDialogs patches HTMLDialogElement.prototype.showModal to restore focus on close', () => {
  const trigger = { isConnected: true, focused: false, focus() { this.focused = true; } };
  const closeListeners = [];
  class FakeDialog {
    addEventListener(name, fn) { if (name === 'close') closeListeners.push(fn); }
    contains() { return false; }
    showModal() { this.open = true; }
  }
  const body = { tagName: 'BODY' };
  const doc = {
    body,
    documentElement: {},
    activeElement: trigger,
    querySelectorAll: () => [],
  };
  const context = vm.createContext({ HTMLDialogElement: FakeDialog, document: doc });
  vm.runInContext(extractFunction(appSource, 'bindDialogs'), context);
  context.bindDialogs();

  const dialog = new FakeDialog();
  dialog.showModal();
  doc.activeElement = body; // Simulate browser dropping focus to BODY after ESC
  closeListeners.forEach(fn => fn());
  assert.equal(trigger.focused, true);
});

test('BUG-03, BUG-08, BUG-09, BUG-12, BUG-13, BUG-14, BUG-15, BUG-16, BUG-17 structural & CSS checks', () => {
  // BUG-03 & BUG-08 polling constants
  assert.match(appSource, /const ASSET_UI_POLL_MS = 10_000;/);
  assert.match(appSource, /const NEWS_UI_POLL_MS = 15_000;/);
  assert.match(appSource, /const KOREA_STOCK_UI_POLL_MS = 5_000;/);

  // BUG-09 --accent defined in :root
  assert.match(stylesCss, /--accent:\s*#285bb1;/);

  // BUG-06 mobile status bar present with live region
  assert.match(indexHtml, /id="mobile-status-bar"[^>]*role="status"[^>]*aria-live="polite"/);

  // BUG-12 alerts button has accessible name
  assert.match(indexHtml, /data-view-target="alerts"[^>]*aria-label="打开全部告警"/);

  // BUG-13 mobile bottom nav fits 7 items in 390px
  assert.match(stylesCss, /grid-auto-columns:\s*minmax\(52px,\s*1fr\)/);

  // BUG-14 compact single-row mobile topbar + clock hidden on mobile
  assert.match(stylesCss, /\.header-clock\s*\{\s*display:\s*none;\s*\}/);

  // BUG-15 index cards keep value & change together on one line
  assert.match(workbenchCss, /\.overview-index-values\s*\{[^}]*justify-content:\s*flex-start;[^}]*flex-wrap:\s*nowrap;/);

  // BUG-16 compass broken ring removed & 2-group palette applied
  assert.doesNotMatch(workbenchCss, /\.compass-dial::before/);
  assert.match(workbenchCss, /\.compass-north,\s*\.compass-east,\s*\.compass-south,\s*\.compass-west\s*\{\s*--point-surface:\s*var\(--info-soft\);\s*--point-ink:\s*var\(--info\);/);

  // BUG-17 empty state dashed card + icon
  assert.match(stylesCss, /\.empty-state-card\s*\{[^}]*border:\s*1px dashed var\(--line-strong\)/);
  assert.match(appSource, /empty-state-icon/);

  // A6, A8 semantic aliases & hosted sync (preserve original serif font stack)
  assert.match(stylesCss, /--up:\s*var\(--positive\);/);
  assert.match(stylesCss, /--down:\s*var\(--negative\);/);
  assert.match(stylesCss, /--font-ui:\s*"Times New Roman"/);
  const hostedAccountsCss = fs.readFileSync(path.join(uiRoot, 'hosted_accounts.css'), 'utf8');
  assert.match(hostedAccountsCss, /--font-ui:\s*"Times New Roman"/);
  assert.match(hostedAccountsCss, /--info:\s*#285bb1;/);

  // B6 touch target expansion on status dot
  assert.match(stylesCss, /#sidebar-status-dot::after\s*\{[^}]*inset:\s*-12px;/);

  // C1 & C2: all external scripts deferred, zero stylesheet links inside <body>
  const bodyHtml = indexHtml.slice(indexHtml.indexOf('<body'));
  assert.doesNotMatch(bodyHtml, /<link\s+rel="stylesheet"/);
  const scripts = [...bodyHtml.matchAll(/<script\s+src="[^"]+"([^>]*)><\/script>/g)];
  assert.ok(scripts.length >= 40);
  for (const [, attrs] of scripts) {
    assert.match(attrs, /\bdefer\b/);
  }
  // BUG-21: principal form has novalidate
  assert.match(indexHtml, /<form id="portfolio-principal-form"[^>]*\bnovalidate\b/);
});

test('BUG-19: formatDate pins Asia/Shanghai regardless of host timezone and supports explicit timezone', () => {
  const context = vm.createContext({ Date, Intl });
  vm.runInContext(extractFunction(appSource, 'formatDate'), context);
  const iso = '2026-12-29T11:09:00Z';
  assert.equal(context.formatDate(iso, true), '12/29 19:09');
  assert.equal(context.formatDate(iso, false), '2026/12/29 19:09');
  assert.equal(context.formatDate(iso, true, 'America/New_York'), '12/29 06:09');
  const chartTools = fs.readFileSync(path.join(uiRoot, 'chart_tools.js'), 'utf8');
  const portfolioResearch = fs.readFileSync(path.join(uiRoot, 'portfolio_research.js'), 'utf8');
  assert.match(chartTools, /toLocaleDateString\('en-CA',\s*\{\s*timeZone:\s*'Asia\/Shanghai'\s*\}\)/);
  assert.match(portfolioResearch, /toLocaleString\('zh-CN',\s*\{timeZone:'Asia\/Shanghai',hour12:false\}\)/);
});

test('BUG-20: StaleReadError is silently retried in settings_view, social and refreshNews without fake failure UI', async () => {
  const settingsSource = fs.readFileSync(path.join(uiRoot, 'settings_view.js'), 'utf8');
  const socialSource = fs.readFileSync(path.join(uiRoot, 'social.js'), 'utf8');
  const timers = [];
  const staleErr = Object.assign(new Error('数据已变更，等待下一次刷新'), { stale: true, name: 'StaleReadError' });

  // settings_view refreshFeatureHealth
  const healthStatus = { textContent: '检查于 12/29 19:43 · 正常' };
  const settingsCtx = vm.createContext({
    state: { currentView: 'settings' },
    document: { getElementById: id => (id === 'feature-health-status' ? healthStatus : null) },
    window: { setTimeout: (fn, ms) => timers.push({ fn, ms }) },
    api: async () => { throw staleErr; },
    renderFeatureHealth: () => {},
  });
  vm.runInContext(extractFunction(settingsSource, 'refreshFeatureHealth'), settingsCtx);
  await settingsCtx.refreshFeatureHealth();
  assert.equal(healthStatus.textContent, '检查于 12/29 19:43 · 正常');
  assert.equal(timers.length, 1);

  // social refreshSocial
  const socialNodes = {
    'social-health': { dataset: { status: 'ok' } },
    'social-status-title': { textContent: '正在读取采集状态' },
    'social-notice': { textContent: '' },
    'social-sync': { textContent: '' },
    'social-refresh-button': { disabled: false },
    'social-web-save': { disabled: false },
    'social-keyword-save': { disabled: false },
  };
  const socialToasts = [];
  const socialCtx = vm.createContext({
    URLSearchParams,
    state: { currentView: 'social' },
    socialState: { hours: 24, platform: 'all', pending: false, pendingKey: '', request: 0, readFailed: false, data: null },
    socialSampleState: { scope: 'all', query: '' },
    document: { getElementById: id => socialNodes[id] || null },
    window: { setTimeout: (fn, ms) => timers.push({ fn, ms }) },
    api: async () => { throw staleErr; },
    renderSocial: () => {},
    renderSocialConnectionStatus: () => {},
    showToast: (m, t) => socialToasts.push({ m, t }),
  });
  vm.runInContext(extractFunction(socialSource, 'refreshSocial'), socialCtx);
  const ok = await socialCtx.refreshSocial({ silent: false });
  assert.equal(ok, false);
  assert.equal(socialCtx.socialState.readFailed, false);
  assert.equal(socialNodes['social-health'].dataset.status, 'ok');
  assert.equal(socialNodes['social-status-title'].textContent, '正在读取采集状态');
  assert.equal(socialToasts.length, 0);
  assert.equal(timers.length, 2);
});
