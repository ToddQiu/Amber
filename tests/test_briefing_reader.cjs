const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function setup({ api = async () => ({}), reportApi } = {}) {
  class Node {
    constructor(tag = 'div', className = '', textContent = '') {
      Object.assign(this, {
        tag,
        className,
        _textContent: String(textContent),
        children: [],
        dataset: {},
        events: {},
        value: '',
        checked: false,
        disabled: false,
        hidden: false,
        open: false,
      });
      this.classList = {
        contains: name => this.className.split(/\s+/).includes(name),
        add: (...names) => {
          this.className = [...new Set([...this.className.split(/\s+/).filter(Boolean), ...names])].join(' ');
        },
        remove: (...names) => {
          this.className = this.className.split(/\s+/).filter(n => !names.includes(n)).join(' ');
        },
        toggle: (name, force) => {
          const on = force ?? !this.classList.contains(name);
          on ? this.classList.add(name) : this.classList.remove(name);
          return on;
        },
      };
    }
    get textContent() { return this._textContent || ''; }
    set textContent(value) { this._textContent = String(value); this.children = []; }
    append(...children) { this.children.push(...children.map(asNode)); }
    prepend(...children) { this.children.unshift(...children.map(asNode)); }
    replaceChildren(...children) { this.children = children.map(asNode); }
    setAttribute(name, value) { this[name] = String(value); }
    getAttribute(name) { return this[name] ?? null; }
    removeAttribute(name) { delete this[name]; }
    addEventListener(name, fn) { (this.events[name] ||= []).push(fn); }
    fire(name, event = {}) { (this.events[name] || []).forEach(fn => fn(event)); }
    focus() { this.focused = true; }
    showModal() { this.open = true; }
    close() { this.open = false; this.fire('close'); }
  }

  const asNode = value => (typeof value === 'string' ? new Node('#text', '', value) : value);
  const all = n => [n, ...n.children.flatMap(all)];
  const body = new Node('body');
  const nodes = new Map();
  const get = id => {
    const found = all(body).find(n => n.id === id);
    if (found) return found;
    if (!nodes.has(id)) {
      const n = new Node();
      n.id = id;
      nodes.set(id, n);
    }
    return nodes.get(id);
  };
  const winEvents = {};
  const calls = [];
  get('briefing-settings-form').elements = {
    enabled: { checked: true },
    auto_export_pdf: { checked: true },
    morning_time: { value: '08:30' },
    close_time: { value: '18:00' },
  };
  get('briefing-settings-form').reportValidity = () => true;
  get('briefing-settings-form').querySelector = () => get('briefing-settings-submit');

  const context = vm.createContext({
    URL,
    URLSearchParams,
    Date,
    Intl,
    console,
    el: (...args) => new Node(...args),
    verificationBody: row => new Node('div', 'verification-body', row.conclusion || ''),
    api: async (path, options) => {
      calls.push({ path, options });
      if (path.startsWith('/api/briefings/report?')) {
        const id = new URL('http://local' + path).searchParams.get('id');
        return reportApi ? reportApi(id) : { id, status: 'ready', pdf: { status: 'not_exported' }, report: sampleReport };
      }
      return api(path, options);
    },
    showToast() {},
    document: {
      getElementById: get,
      querySelectorAll: () => [],
      createTextNode: value => asNode(String(value)),
      body,
      visibilityState: 'visible',
    },
    window: {
      setInterval() {},
      setTimeout(fn) { return { fn }; },
      clearTimeout() {},
      addEventListener(name, fn) { (winEvents[name] ||= []).push(fn); },
    },
    state: { currentView: 'briefings' },
  });

  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/briefing_reader.js', 'utf8'), context);
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/briefing.js', 'utf8'), context);
  return {
    get,
    body,
    all,
    calls,
    context,
    winEvents,
    text: node => all(node).map(n => n.textContent).join(' '),
  };
}

const sampleReport = {
  title: '全球市场综合早报',
  market: 'GLOBAL',
  kind: 'morning',
  session_date: '2026-11-19',
  generated_at: '2026-11-19T00:30:00Z',
  window: { start: '2026-11-18T00:30:00Z', end: '2026-11-19T00:30:00Z', timezone: 'Asia/Shanghai' },
  summary: '科技与利率分化摘要',
  coverage: { news_total: 200, quote_available: 60, quote_total: 64 },
  data_gaps: [{ item: '港股资金流', reason: '来源暂未开放' }],
  front_page: {
    events: [
      { title: '英伟达财报超预期', summary: 'AI 资本开支维持强劲', source: 'Reuters', published_at: '2026-11-19T00:10:00Z', url: 'https://example.test/nvda', ref: 'N1' },
      { title: '<img src=x onerror=alert(1)>', summary: '恶意链接测试', source: 'Test', url: 'javascript:alert(1)' },
    ],
    markets: [
      { market: 'US', name: '纳斯达克综合', price: 24429.88, change_pct: 0.42, session_date: '2026-11-18', source: 'Yahoo', ref: 'Q1' },
      { market: 'US', name: '道琼斯工业', price: 50198.17, change_pct: -1.11, session_date: '2026-11-18', source: 'Yahoo' },
    ],
    portfolios: [
      { name: '主组合', currency: 'CNY', daily_pnl: 2786.2, change_pct: 0.45, covered: 6, total: 6, quote_time: '2026-11-18T08:14:00Z', status: 'ready' },
    ],
    market_analysis: [{ text: '科技强于传统蓝筹', refs: ['Q1'] }],
  },
  narrative: {
    mode: 'model',
    status: 'ready',
    headline: '英伟达财报稳住算力预期，利率预期压制黄金',
    overview: '隔夜纳指收红而道指回调。',
    reasoning: [
      {
        hypothesis: 'AI 资本开支主线延续',
        phenomenon: '纳指跑赢道指 1.5 个百分点',
        mechanism: '云厂商订单可见度延续',
        alternative: '可能只是空头回补',
        validation: '观察亚洲半导体开盘承接',
        supporting_refs: ['N1'],
        contrary_refs: [],
      },
    ],
    market_views: [
      { market: 'US', summary: '交易科技财报', drivers: '业绩支撑', watch: '盘前半导体' },
      { market: 'CN', summary: '结构轮动', drivers: '外盘映射', watch: '两市成交额' },
    ],
    portfolio: [{ target: 'US:AIPO', implication: '受益算力基建', watch: '量能变化', refs: ['N1'] }],
    watchpoints: [{ condition: '亚洲半导体是否放量', confirms: '高开高走', weakens: '高开低走' }],
    evidence: [
      { id: 'N1', kind: 'news', label: '英伟达业绩报道', as_of: '2026-11-19T00:10:00Z', url: 'https://example.test/nvda' },
      { id: 'Q1', kind: 'quote', label: '纳指收盘', as_of: '2026-11-18T21:00:00Z', url: 'https://example.test/ixic' },
    ],
  },
  market_detail: {
    sectors: [
      { market: 'US', name: '半导体', rank: 1, change_pct: 1.48, source: 'Yahoo' },
      { market: 'CN', name: '银行', rank: 5, change_pct: 0.42, source: '东财' },
    ],
    leaders: [{ market: 'US', name: 'NVIDIA', symbol: 'NVDA', sector: '半导体', change_pct: 2.15 }],
  },
  reverse_verifications: [
    { market: 'CN', symbol: '300996.SZ', name: '普联软件', change_pct: 20, status: 'supporting', support_count: 1, contrary_count: 0, followup_count: 0, reference_price: 21.5, price: 25.8, detected_at: '2026-11-19T00:15:00Z', conclusion: '同向合同公告', evidence: [{ kind: 'supporting', title: '中标合同' }] },
    { market: 'US', symbol: 'SKYA', name: 'SkyAI', change_pct: 90.32, status: 'insufficient', support_count: 0, contrary_count: 0, followup_count: 0, reference_price: 2.17, price: 4.13, detected_at: '2026-11-19T00:15:00Z', conclusion: '现有信息不足以解释本次行情。', evidence: [] },
  ],
  focus: [
    { market: 'US', symbol: 'AIPO', name: 'AI Power ETF', role: 'holding', signal: 'bullish', reason: '算力基建利好', news_count: 3 },
    { market: 'US', symbol: 'MS', name: 'Morgan Stanley', role: 'holding', signal: 'unknown', reason: '无方向新闻', news_count: 0 },
    { market: 'HK', symbol: '0700.HK', name: '腾讯控股', role: 'whitelist', signal: 'bearish', reason: '利率扰动', news_count: 2 },
  ],
  earnings: [
    { market: 'US', symbol: 'PANW', name: 'Palo Alto', earnings_date: '2026-11-18', session: 'after_close', held: false, watched: false, date_status: 'estimated' },
  ],
  news: [
    { market: 'US', symbol: 'NVDA', related: true, signal: 'bullish', title: '英伟达指引强劲', source: 'Reuters', url: 'https://example.test/nvda', published_at: '2026-11-19T00:10:00Z', analysis: '数据中心高增长' },
    { market: 'CN', symbol: '600000.SS', related: false, signal: 'neutral', title: '普通宏观快讯', source: '财联社', url: 'https://example.test/cn', published_at: '2026-11-18T12:00:00Z', analysis: '中性观察' },
  ],
  quotes: [
    { market: 'US', symbol: '^IXIC', name: '纳斯达克', role: 'index', session_date: '2026-11-18', close: 24429.88, change_pct: 0.42, status: 'ready', source: 'Yahoo' },
  ],
  events: [{ market: 'US', symbol: 'SKYA', name: 'SkyAI', change_pct: 90.32, reason_summary: '无公开线索', detected_at: '2026-11-19T00:15:00Z' }],
  sources: [{ name: 'Yahoo', status: 'ready', note: '正常' }],
  limitations: ['跨市场按各自交易日匹配'],
};

test('modular reader mounts 5 tabs with overview active, switches tabs cleanly, and opens 2nd-level drawer', () => {
  const h = setup();
  h.context.window.Briefings.renderReport(
    { id: 'r1', status: 'partial', pdf: { status: 'ready' }, report: sampleReport },
    { reader: true },
  );

  const readerBody = h.get('reader-body');
  const allNodes = h.all(readerBody);
  const panels = allNodes.filter(n => n.dataset.brPanel);
  assert.deepEqual(panels.map(p => p.dataset.brPanel), ['overview', 'narrative', 'market', 'holdings', 'appendix']);
  assert.equal(panels[0].hidden, false);
  for (const p of panels.slice(1)) assert.equal(p.hidden, true);

  // Header controls: partial data-gap button + ready PDF link
  const gapToggle = h.get('reader-gap-toggle');
  const gapPanel = h.get('reader-data-gaps');
  assert.equal(gapToggle.hidden, false);
  assert.match(gapToggle.textContent, /部分数据缺失 \(1\)/);
  assert.equal(h.get('reader-pdf-view').hidden, false);
  assert.equal(h.get('reader-pdf-view').href, '/api/briefings/pdf?id=r1');
  assert.equal(h.get('reader-pdf-export').hidden, true);

  // Switch to narrative tab and click reasoning card -> opens 2nd-level slide-over drawer
  const narTab = allNodes.find(n => n.id === 'br-tab-narrative');
  narTab.fire('click');
  assert.equal(panels[0].hidden, true);
  assert.equal(panels[1].hidden, false);
  assert.equal(narTab.getAttribute('aria-selected'), 'true');

  const reasonCard = h.all(panels[1]).find(n => n.classList.contains('br-click-card'));
  assert.ok(reasonCard, 'reasoning card should be clickable');
  reasonCard.fire('click');
  const drawer = h.get('reader-drawer');
  assert.equal(drawer.hidden, false);
  assert.match(h.text(drawer), /AI 资本开支主线延续/);
  assert.match(h.text(drawer), /可能只是空头回补/);

  // Escape closes drawer
  (h.winEvents.keydown || []).forEach(fn => fn({ key: 'Escape' }));
  assert.equal(drawer.hidden, true);

  // XSS check: no <img> tags or javascript: hrefs anywhere in reader or drawer
  assert.equal(h.all(readerBody).some(n => n.tag === 'img' || n.href?.startsWith('javascript:')), false);
  assert.match(h.text(panels[0]), /<img src=x onerror=alert\(1\)>/);
});

test('market, holdings, and appendix tabs apply smart defaults and exclude insufficient reverse checks', () => {
  const h = setup();
  h.context.window.Briefings.renderReport(
    { id: 'r1', status: 'ready', pdf: { status: 'not_exported' }, report: sampleReport },
    { reader: true },
  );

  const panels = Object.fromEntries(h.all(h.get('reader-body')).filter(n => n.dataset.brPanel).map(p => [p.dataset.brPanel, p]));

  // Market tab shows explainable reverse check (普联软件) and hides insufficient (SKYA)
  const marketText = h.text(panels.market);
  assert.match(marketText, /普联软件.*同向合同公告/);
  assert.doesNotMatch(marketText, /SKYA|现有信息不足以解释本次行情/);

  // Holdings tab defaults to holding-only (hides whitelist 腾讯控股 initially), keeps earnings visible even when held==0
  const holdingsTextDefault = h.text(panels.holdings);
  assert.match(holdingsTextDefault, /AI Power ETF/);
  assert.doesNotMatch(holdingsTextDefault, /腾讯控股/);
  assert.match(holdingsTextDefault, /Palo Alto/);

  // Switching scope to 全部关注 reveals whitelist 腾讯控股
  const allScopeBtn = h.all(panels.holdings).find(n => n.tag === 'button' && n.textContent === '全部关注');
  allScopeBtn.fire('click');
  assert.match(h.text(panels.holdings), /腾讯控股/);

  // Appendix tab defaults to related news only (shows 英伟达, hides unrelated 普通宏观快讯)
  assert.match(h.text(panels.appendix), /英伟达指引强劲/);
  assert.doesNotMatch(h.text(panels.appendix), /普通宏观快讯/);
  const relatedCheckbox = h.all(panels.appendix).find(n => n.tag === 'input' && n.type === 'checkbox');
  relatedCheckbox.checked = false;
  relatedCheckbox.fire('change');
  assert.match(h.text(panels.appendix), /普通宏观快讯/);

  // Raw tables (quotes, events) start collapsed
  const accordions = h.all(panels.appendix).filter(n => n.tag === 'details');
  assert.ok(accordions.length >= 2);
  for (const det of accordions) assert.equal(det.open, false);
});

test('reader-run triggers latest briefing generation and auto-switches when completed', async () => {
  let reports = [
    { id: 'old-close', market: 'GLOBAL', kind: 'close', session_date: '2026-12-28', status: 'partial', revision: 1, created_at: '2026-12-28T10:00:00Z' },
  ];
  const h = setup({
    api: async (path, options) => {
      if (path === '/api/briefings') {
        return { settings: { enabled: true }, markets: [], schedule: {}, reports };
      }
      if (path === '/api/briefings/run') {
        reports = [
          { id: 'new-close', market: 'GLOBAL', kind: 'close', session_date: '2026-12-29', status: 'running', revision: 1, created_at: '2026-12-29T08:05:00Z' },
          ...reports,
        ];
        return { accepted: true, report_id: 'new-close' };
      }
      return {};
    },
    reportApi: id => ({
      id,
      status: 'ready',
      pdf: { status: 'not_exported' },
      report: { ...sampleReport, kind: 'close', session_date: id === 'new-close' ? '2026-12-29' : '2026-12-28', title: id === 'new-close' ? '2026-12-29 最新晚报' : '2026-12-28 历史晚报' },
    }),
  });
  h.context.window.Briefings.init();
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));

  // Initially shows old archive with hint to click 生成最新
  assert.equal(h.get('reader-history').value, 'old-close');
  assert.match(h.get('reader-status').textContent, /2026-12-28 历史归档/);
  assert.equal(h.get('reader-run').textContent, '生成最新');

  // Click 生成最新 -> posts /api/briefings/run with GLOBAL + close
  h.get('reader-run').fire('click');
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));
  const runCall = h.calls.find(c => c.path === '/api/briefings/run');
  assert.ok(runCall);
  assert.deepEqual({ ...runCall.options.body }, { market: 'GLOBAL', kind: 'close', refresh: true });
  assert.equal(h.get('reader-run').disabled, true);
  assert.equal(h.get('reader-run').textContent, '生成中…');

  // Once backend marks new-close ready, refresh auto-switches reader to new-close
  reports = [
    { id: 'new-close', market: 'GLOBAL', kind: 'close', session_date: '2026-12-29', status: 'ready', revision: 1, created_at: '2026-12-29T08:05:00Z', completed_at: '2026-12-29T08:06:00Z' },
    reports[1],
  ];
  await h.context.window.Briefings.refresh({ force: true });
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));
  assert.equal(h.get('reader-history').value, 'new-close');
  assert.equal(h.get('reader-run').disabled, false);
  assert.equal(h.get('reader-run').textContent, '生成最新');
});
