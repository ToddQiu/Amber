const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const uiRoot = path.resolve(__dirname, '../src/quant_news_monitor/ui');
const html = fs.readFileSync(path.join(uiRoot, 'index.html'), 'utf8');
const appSource = fs.readFileSync(path.join(uiRoot, 'app.js'), 'utf8');
const workspaceSource = fs.readFileSync(path.join(uiRoot, 'portfolio_workspace.js'), 'utf8');

function extractFunction(source, name) {
  const start = source.indexOf(`function ${name}(`);
  assert.notEqual(start, -1, `missing function ${name}`);
  let paren = 0, i = source.indexOf('(', start);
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
      if (depth === 0) return source.slice(start, i + 1);
    }
  }
  throw new Error(`unclosed function ${name}`);
}

function makeNode(tag = 'div', className = '', textContent = '') {
  const classes = new Set(String(className || '').split(/\s+/).filter(Boolean));
  const node = {
    tag,
    id: '',
    textContent,
    title: '',
    hidden: false,
    parentElement: null,
    children: [],
    classList: {
      add: (...xs) => xs.forEach(x => classes.add(x)),
      remove: (...xs) => xs.forEach(x => classes.delete(x)),
      contains: x => classes.has(x),
    },
    get className() { return [...classes].join(' '); },
    set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach(x => classes.add(x)); },
    append(...items) {
      for (const item of items) {
        if (item && typeof item === 'object') item.parentElement = node;
        node.children.push(item);
      }
    },
    querySelector(selector) {
      const cls = selector.startsWith('.') ? selector.slice(1) : null;
      const walk = list => {
        for (const child of list) {
          if (!child || typeof child !== 'object') continue;
          if (cls ? child.classList.contains(cls) : child.tag === selector) return child;
          const nested = walk(child.children || []);
          if (nested) return nested;
        }
        return null;
      };
      return walk(node.children);
    },
  };
  return node;
}

function setup() {
  const tile = makeNode('div'); tile.id = 'portfolio-extended-tile';
  const val = makeNode('strong'); val.id = 'portfolio-extended-pnl';
  const pct = makeNode('small'); pct.id = 'portfolio-extended-pnl-pct';
  const meta = makeNode('small'); meta.id = 'portfolio-extended-meta';
  val.parentElement = pct.parentElement = meta.parentElement = tile;
  const nodes = new Map([
    ['portfolio-extended-tile', tile],
    ['portfolio-extended-pnl', val],
    ['portfolio-extended-pnl-pct', pct],
    ['portfolio-extended-meta', meta],
  ]);
  const labelsMatch = appSource.match(/const EXTENDED_SESSION_LABELS = \{[^}]+\};/);
  assert.ok(labelsMatch, 'missing EXTENDED_SESSION_LABELS');
  const code = [
    labelsMatch[0],
    extractFunction(appSource, 'signedPercent'),
    extractFunction(appSource, 'formatPortfolioMoney'),
    extractFunction(appSource, 'pnlPercent'),
    extractFunction(appSource, 'portfolioStat'),
    extractFunction(appSource, 'setPortfolioMetric'),
    extractFunction(appSource, 'portfolioExtendedPositionStat'),
    extractFunction(appSource, 'renderPortfolioExtendedPnl'),
    extractFunction(appSource, 'sortedPortfolioPositions'),
  ].join('\n');
  const state = { portfolioSortKey: 'default', portfolioSortDirection: 'desc' };
  const context = vm.createContext({
    state,
    el: (tag, className = '', text = '') => makeNode(tag, className, text),
    document: { getElementById: id => nodes.get(id) || null },
    formatDate: value => value.slice(5, 16).replace('T', ' '),
  });
  vm.runInContext(code, context);
  return {
    state,
    render: context.renderPortfolioExtendedPnl,
    renderStat: context.portfolioExtendedPositionStat,
    sortPositions: context.sortedPortfolioPositions,
    tile,
    val,
    pct,
    meta,
  };
}

test('pre-market P&L tile, sort options, and row slot precede daily P&L', () => {
  const extIdx = html.indexOf('id="portfolio-extended-tile"');
  const dailyIdx = html.indexOf('id="portfolio-daily-pnl"');
  assert.ok(extIdx > 0 && dailyIdx > extIdx, 'portfolio-extended-tile must precede portfolio-daily-pnl');
  const between = html.slice(extIdx, dailyIdx);
  assert.ok(!between.includes('portfolio-total-pnl'), 'no other metric tile between pre-market and daily P&L');
  assert.match(between, /盘前盈亏估算[\s\S]*当日盈亏估算/);

  const sortSelect = html.match(/<select id="portfolio-sort-key"[\s\S]*?<\/select>/)?.[0] || '';
  const extPnlOpt = sortSelect.indexOf('value="extended_pnl"');
  const extPctOpt = sortSelect.indexOf('value="extended_pct"');
  const dailyOpt = sortSelect.indexOf('value="daily_pnl"');
  assert.ok(extPnlOpt > 0 && extPctOpt > extPnlOpt && dailyOpt > extPctOpt, 'extended sort options must precede daily_pnl');

  assert.match(
    workspaceSource,
    /\['quantity',\s*'cost',\s*'value',\s*'extended',\s*'daily',\s*'pnl',\s*'weight'\]/,
    'portfolio_workspace must mount extended stat directly before daily stat',
  );
  assert.doesNotMatch(
    appSource,
    /盘外 \$\{signedPercent\(extPct\)\}/,
    'redundant left-column extended subline should be removed once dedicated column exists',
  );
});

test('renderPortfolioExtendedPnl renders signed extended P&L, coverage, and non-active states cleanly', () => {
  const { render, tile, val, pct, meta } = setup();

  // Active overnight positive gain
  render({
    extended_pnl_active: true,
    extended_pnl_session: 'overnight',
    extended_pnl_us_count: 8,
    extended_pnl_count: 8,
    extended_pnl_traded_count: 8,
    extended_pnl_complete: true,
    extended_pnl_base: 1234.56,
    extended_pnl_pct: 1.07,
    extended_pnl_sessions: ['overnight', 'post'],
    extended_pnl_quote_time: '2026-12-29T05:59:35+00:00',
  }, 'CNY');
  assert.equal(val.textContent, '+¥1,234.56');
  assert.equal(tile.classList.contains('positive'), true);
  assert.equal(tile.classList.contains('negative'), false);
  assert.match(pct.textContent, /\+1\.07%/);
  assert.equal(meta.hidden, false);
  assert.equal(meta.textContent, '夜盘 · 8/8');
  assert.match(val.title, /含夜盘\/盘后成交/);

  render({ extended_pnl_session: 'pre', extended_pnl_us_count: 8, extended_pnl_count: 8,
    extended_pnl_complete: true, extended_pnl_base: 348.04, extended_pnl_pct: 0.31 }, 'CNY');
  assert.equal(meta.hidden, true);
  assert.match(val.title, /可计 8\/8/);

  // Active pre-market negative loss with partial coverage
  render({
    extended_pnl_active: true,
    extended_pnl_session: 'pre',
    extended_pnl_us_count: 8,
    extended_pnl_count: 7,
    extended_pnl_traded_count: 6,
    extended_pnl_complete: false,
    extended_pnl_base: -456.78,
    extended_pnl_pct: -0.4,
    extended_pnl_sessions: ['pre'],
  }, 'CNY');
  assert.equal(val.textContent, '-¥456.78');
  assert.equal(tile.classList.contains('negative'), true);
  assert.equal(meta.hidden, false);
  assert.equal(meta.textContent, '盘前 · 7/8 部分');

  // During regular US market hours -> neutral "--" + 美股常规盘中
  render({
    extended_pnl_active: false,
    extended_pnl_session: 'regular',
    extended_pnl_us_count: 8,
    extended_pnl_count: 0,
    extended_pnl_traded_count: 0,
    extended_pnl_base: null,
    extended_pnl_pct: null,
  }, 'CNY');
  assert.equal(val.textContent, '--');
  assert.equal(tile.classList.contains('positive'), false);
  assert.equal(tile.classList.contains('negative'), false);
  assert.equal(pct.textContent, '美股常规盘中');
  assert.equal(meta.hidden, true);

  // Non-US portfolio -> neutral "--" + 无美股持仓
  render({
    extended_pnl_active: false,
    extended_pnl_session: 'overnight',
    extended_pnl_us_count: 0,
    extended_pnl_count: 0,
    extended_pnl_traded_count: 0,
    extended_pnl_base: null,
    extended_pnl_pct: null,
  }, 'CNY');
  assert.equal(val.textContent, '--');
  assert.equal(pct.textContent, '无美股持仓');
  assert.equal(meta.hidden, true);

  // Stale backend / cached summary missing extended_pnl fields while US positions exist -> never falsely say 无美股持仓
  render({}, 'CNY', [{ market: 'US', symbol: 'MS' }]);
  assert.equal(val.textContent, '--');
  assert.equal(pct.textContent, '需重启加载');
  assert.equal(meta.hidden, true);
});

test('portfolioExtendedPositionStat renders traded, untraded, regular, non-US, and missing states', () => {
  const { renderStat } = setup();
  const activeSummary = { extended_pnl_us_count: 4, extended_pnl_session: 'overnight', extended_pnl_active: true };

  // Traded positive overnight
  const pos = renderStat({
    market: 'US', symbol: 'ARKK', quote_session: 'overnight',
    extended_pnl_traded: true, extended_pnl_base: 328.7, extended_pnl_pct: 2.16,
  }, activeSummary, 'CNY');
  assert.equal(pos.classList.contains('portfolio-extended-pnl'), true);
  assert.equal(pos.querySelector('strong').textContent, '+¥328.70');
  assert.equal(pos.querySelector('strong').classList.contains('positive'), true);
  assert.equal(pos.querySelector('small').textContent, '（+2.16%）');
  assert.equal(pos.querySelector('.portfolio-extended-session').textContent, '夜盘');

  // Traded negative pre-market
  const neg = renderStat({
    market: 'US', symbol: 'MS', quote_session: 'pre',
    extended_pnl_traded: true, extended_pnl_base: -185.63, extended_pnl_pct: -0.64,
  }, { extended_pnl_us_count: 4, extended_pnl_session: 'pre', extended_pnl_active: true }, 'CNY');
  assert.equal(neg.querySelector('strong').textContent, '-¥185.63');
  assert.equal(neg.querySelector('strong').classList.contains('negative'), true);
  assert.equal(neg.querySelector('small').textContent, '（-0.64%）');
  assert.equal(neg.querySelector('.portfolio-extended-session'), null);
  assert.match(neg.title, /盘前/);

  // Untraded US holding -> neutral ¥0.00 （0.00%） + 无盘外成交 chip
  const flat = renderStat({
    market: 'US', symbol: 'SGOV', quote_session: 'regular',
    extended_pnl_traded: false, extended_pnl_base: 0, extended_pnl_pct: 0,
    extended_pnl_note: '尚无盘外成交，按收盘基准计 0',
  }, activeSummary, 'CNY');
  assert.equal(flat.querySelector('strong').textContent, '¥0.00');
  assert.equal(flat.querySelector('strong').classList.contains('positive'), false);
  assert.equal(flat.querySelector('strong').classList.contains('negative'), false);
  assert.equal(flat.querySelector('small').textContent, '（0.00%）');
  assert.equal(flat.querySelector('.portfolio-extended-session').textContent, '无盘外成交');

  // US regular hours -> -- / 常规盘中, no chip
  const reg = renderStat({
    market: 'US', symbol: 'MS', market_session: 'regular',
    extended_pnl_traded: false, extended_pnl_base: null, extended_pnl_pct: null,
  }, { extended_pnl_us_count: 4, extended_pnl_session: 'regular', extended_pnl_active: false }, 'CNY');
  assert.equal(reg.querySelector('strong').textContent, '--');
  assert.equal(reg.querySelector('small').textContent, '常规盘中');
  assert.equal(reg.querySelector('.portfolio-extended-session'), null);

  // Non-US holding -> -- / empty secondary, no chip
  const nonUs = renderStat({ market: 'HK', symbol: '00700' }, activeSummary, 'CNY');
  assert.equal(nonUs.querySelector('strong').textContent, '--');
  assert.equal(nonUs.querySelector('small').textContent, '');
  assert.equal(nonUs.querySelector('.portfolio-extended-session'), null);

  // Missing extended quote -> -- / 待更新
  const missing = renderStat({
    market: 'US', symbol: 'NVDA', extended_pnl_base: null, extended_pnl_note: '行情源异常，盘前盈亏待更新',
  }, activeSummary, 'CNY');
  assert.equal(missing.querySelector('strong').textContent, '--');
  assert.equal(missing.querySelector('small').textContent, '待更新');

  // Stale backend -> -- / 需重启加载
  const stale = renderStat({ market: 'US', symbol: 'MS' }, {}, 'CNY');
  assert.equal(stale.querySelector('strong').textContent, '--');
  assert.equal(stale.querySelector('small').textContent, '需重启加载');
});

test('sortedPortfolioPositions sorts by extended_pnl and extended_pct while keeping missing rows last', () => {
  const { state, sortPositions } = setup();
  const rows = [
    { symbol: 'MS', name: 'Morgan Stanley', extended_pnl_base: -185.63, extended_pnl_pct: -0.64 },
    { symbol: '00700', name: '腾讯控股', extended_pnl_base: null, extended_pnl_pct: null },
    { symbol: 'SGOV', name: 'SGOV', extended_pnl_base: 0, extended_pnl_pct: 0 },
    { symbol: 'ARKK', name: 'ARKK', extended_pnl_base: 328.7, extended_pnl_pct: 2.16 },
    { symbol: 'AIPO', name: 'AIPO', extended_pnl_base: -15.88, extended_pnl_pct: -0.08 },
  ];

  const symbols = () => Array.from(sortPositions(rows), r => r.symbol);

  state.portfolioSortKey = 'extended_pnl';
  state.portfolioSortDirection = 'desc';
  assert.deepEqual(symbols(), ['ARKK', 'SGOV', 'AIPO', 'MS', '00700']);

  state.portfolioSortDirection = 'asc';
  assert.deepEqual(symbols(), ['MS', 'AIPO', 'SGOV', 'ARKK', '00700']);

  state.portfolioSortKey = 'extended_pct';
  state.portfolioSortDirection = 'desc';
  assert.deepEqual(symbols(), ['ARKK', 'SGOV', 'AIPO', 'MS', '00700']);

  state.portfolioSortDirection = 'asc';
  assert.deepEqual(symbols(), ['MS', 'AIPO', 'SGOV', 'ARKK', '00700']);
});
