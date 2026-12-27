const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('src/quant_news_monitor/ui/portfolio_books.js', 'utf8');

function setup(sharedBookId = '') {
  const nodes = new Map(), sections = [], requests = [], directoryReads = [];
  function node(key) {
    if (!nodes.has(key)) nodes.set(key, {
      dataset: {}, classList: {toggle() {}}, parentElement: {},
      addEventListener() {}, setAttribute() {}, append() {}, prepend() {}, insertBefore() {},
      querySelector: node, remove() { this.removed = true; },
    });
    return nodes.get(key);
  }
  const state = {currentView: 'portfolio', dashboardGeneration: 1, dashboard: {
    portfolio: {id: 'a'}, portfolios: ['a', 'b'].map(id => ({id, name: id, summary: {}})),
  }};
  const portfolioContext = {id: 'a', detail: false, writes: 0, switching: false};
  const document = {
    documentElement: {dataset: {}}, body: node('body'), querySelector: node, getElementById: node,
    addEventListener(type, handler, options) {
      this[type] = (event, target) => {
        if (options?.capture) handler(event);
        target();
        if (!options?.capture) handler(event);
      };
    },
  };
  const window = {dispatchEvent() {}, Investment: {selectSection: id => sections.push(id)}};
  const context = {
    state, window, document, portfolioContext, sharedBookId, apiReadGeneration: 1,
    Event, pendingGetRequests: new Map(), uiIcon: node, el: (tag, cls) => node(cls || tag),
    portfolioBookKey: book => book.id, formatPortfolioMoney() {}, pnlPercent() {},
    portfolioDailyQuoteNotes: () => [], portfolioRecordedValuationNote() {},
    api: async path => { directoryReads.push(path); return state.dashboard; },
    refreshDashboard: () => new Promise((resolve, reject) => requests.push({resolve, reject})),
  };
  vm.runInNewContext(source, context);
  return {state, portfolioContext, sections, requests, directoryReads, document,
    books: window.PortfolioBooks, detail: node('portfolio-book-detail'), list: node('portfolio-book-list'),
    status: node('portfolio-book-status')};
}

test('same book opens before the response, keeping its active section after a failed refresh', async () => {
  const h = setup();
  const opening = h.books.open('a');
  assert.equal(h.requests.length, 1);
  assert.equal(h.detail.hidden, false);
  assert.equal(h.portfolioContext.switching, false);
  assert.deepEqual(h.sections, []);
  h.requests[0].reject(new Error('offline'));
  await opening;
  assert.equal(h.detail.hidden, false);
  assert.equal(h.status.textContent, 'offline');
});

test('sidebar returns to the directory without an extra request or late detail reopening', async () => {
  const h = setup();
  const opening = h.books.open('a');
  h.document.click({target: {closest: () => true}}, () => {
    assert.equal(h.portfolioContext.detail, false, 'setView must not resume analysis on the directory');
  });
  assert.equal(h.list.hidden, false);
  assert.equal(h.detail.hidden, true);
  h.requests[0].resolve(h.state.dashboard);
  await opening;
  assert.equal(h.detail.hidden, true);
  assert.deepEqual(h.directoryReads, []);
});

test('a late failure cannot displace a different book while it loads', async () => {
  const h = setup();
  const first = h.books.open('a');
  const second = h.books.open('b');
  assert.equal(h.detail.hidden, true);
  assert.deepEqual(h.sections, ['holdings']);
  h.requests[0].reject(new Error('offline'));
  await first;
  assert.equal(h.status.textContent, '正在读取组合…');
  h.requests[1].resolve({portfolio: {id: 'b'}});
  await second;
  assert.equal(h.detail.hidden, false);
  assert.equal(h.portfolioContext.id, 'b');
});

test('startup previews, obsolete generations and shared books cannot use the local fast path', async () => {
  for (const change of ['startup', 'generation', 'shared', 'wrong book']) {
    const h = setup(change === 'shared' ? 'a' : '');
    if (change === 'startup') h.state.dashboard._startup_cache = 123;
    if (change === 'generation') h.state.dashboardGeneration = 0;
    if (change === 'wrong book') h.state.dashboard.portfolio.id = 'b';
    const opening = h.books.open('a');
    assert.equal(h.detail.hidden, true, change);
    h.requests[0].resolve();
    await opening;
    assert.equal(h.list.hidden, false, change);
  }
});

test('removing a book from the directory hides its mounted detail', async () => {
  const h = setup();
  const opening = h.books.open('a');
  h.books.render({portfolios: [h.state.dashboard.portfolios[1]]});
  h.requests[0].resolve();
  await opening;
  assert.equal(h.detail.hidden, true);
  assert.equal(h.list.hidden, false);
});
