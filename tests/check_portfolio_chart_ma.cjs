// 持仓 K 线均线开关纯逻辑检查：不启动服务器、不依赖浏览器。
// 用法：node tests/check_portfolio_chart_ma.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const store = new Map();
const sandbox = {
  window: {
    localStorage: {
      getItem: (key) => (store.has(key) ? store.get(key) : null),
      setItem: (key, value) => store.set(key, String(value)),
      removeItem: (key) => store.delete(key),
    },
  },
  console,
};
vm.createContext(sandbox);
const source = fs.readFileSync(
  path.join(__dirname, '..', 'src', 'quant_news_monitor', 'ui', 'portfolio_chart.js'), 'utf8');
vm.runInContext(`${source}\n;globalThis.__maTest = {resolvePortfolioMaOverlayVisibility, readPortfolioMaOverlayVisibility, setPortfolioMaOverlayVisibility, visiblePortfolioOverlays, maOverlaysVisibleForMode, PORTFOLIO_MA_OVERLAY_DEFAULTS, PORTFOLIO_MA_OVERLAY_STORAGE_KEY};`, sandbox);
const api = sandbox.__maTest;
// vm-realm objects fail node's deepStrictEqual (different Object/Array prototypes),
// so compare JSON-normalised values.
const plain = (value) => JSON.parse(JSON.stringify(value));
const eq = (actual, expected) => assert.deepEqual(plain(actual), expected);

const overlays = [
  { key: 'ma5', label: 'MA5', values: [1, 2] },
  { key: 'ma20', label: 'MA20', values: [1, 2] },
  { key: 'ma60', label: 'MA60', values: [null, 2] },
  { key: 'vwap', label: 'VWAP', values: [1, 2] },
];

// 默认：沿用此前 MA5、MA20 始终显示的做法，三条均线默认全开。
eq(api.PORTFOLIO_MA_OVERLAY_DEFAULTS, { ma5: true, ma20: true, ma60: true });
eq(api.readPortfolioMaOverlayVisibility(), { ma5: true, ma20: true, ma60: true });
eq(api.visiblePortfolioOverlays(overlays, 'daily').map((item) => item.key), ['ma5', 'ma20', 'ma60', 'vwap']);
eq(api.visiblePortfolioOverlays(overlays, 'weekly').map((item) => item.key), ['ma5', 'ma20', 'ma60', 'vwap']);

// 每条可单独开关，状态写入 localStorage。
api.setPortfolioMaOverlayVisibility('ma5', false);
assert.equal(JSON.parse(store.get(api.PORTFOLIO_MA_OVERLAY_STORAGE_KEY)).ma5, false);
eq(api.readPortfolioMaOverlayVisibility(), { ma5: false, ma20: true, ma60: true });
eq(api.visiblePortfolioOverlays(overlays, 'daily').map((item) => item.key), ['ma20', 'ma60', 'vwap']);
api.setPortfolioMaOverlayVisibility('ma60', false);
eq(api.visiblePortfolioOverlays(overlays, 'weekly').map((item) => item.key), ['ma20', 'vwap']);
api.setPortfolioMaOverlayVisibility('ma5', true);
api.setPortfolioMaOverlayVisibility('ma60', true);
eq(api.visiblePortfolioOverlays(overlays, 'daily').map((item) => item.key), ['ma5', 'ma20', 'ma60', 'vwap']);

// 分时模式不显示均线开关、也不画均线，只保留 VWAP。
assert.equal(api.maOverlaysVisibleForMode('intraday'), false);
eq(api.visiblePortfolioOverlays(overlays, 'intraday').map((item) => item.key), ['vwap']);
assert.equal(api.maOverlaysVisibleForMode('daily'), true);
assert.equal(api.maOverlaysVisibleForMode('weekly'), true);

// 脏数据不破坏默认：坏 JSON、非对象、未知键、非布尔值都忽略。
store.set(api.PORTFOLIO_MA_OVERLAY_STORAGE_KEY, '{not json');
eq(api.readPortfolioMaOverlayVisibility(), { ma5: true, ma20: true, ma60: true });
store.set(api.PORTFOLIO_MA_OVERLAY_STORAGE_KEY, JSON.stringify({ ma5: false, ma10: false, ma20: 'yes' }));
eq(api.readPortfolioMaOverlayVisibility(), { ma5: false, ma20: true, ma60: true });
eq(api.resolvePortfolioMaOverlayVisibility(null), { ma5: true, ma20: true, ma60: true });
eq(api.resolvePortfolioMaOverlayVisibility('nope'), { ma5: true, ma20: true, ma60: true });

// 未知 key 的开关调用不写坏状态。
eq(api.setPortfolioMaOverlayVisibility('ma10', false), { ma5: false, ma20: true, ma60: true });

console.log('PASS portfolio chart MA overlay toggles: defaults all-on, per-line toggle, localStorage round-trip, intraday hides MAs, dirty storage falls back to defaults');
