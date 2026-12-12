const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {fixture, loadPage} = require('./mini_harness.cjs');

test('desktop social and legacy Trump routes stay inside the event center', () => {
  const html = fs.readFileSync('src/quant_news_monitor/ui/index.html', 'utf8');
  const market = html.split('id="market-nav"')[1].split('</div>')[0];
  assert.match(market, /data-view-target="signals"/);
  assert.doesNotMatch(market, /data-view-target="social"/);
  const tabs = html.split('id="event-center-tabs"')[1].split('</nav>')[0];
  for (const view of ['signals', 'feed', 'movements', 'alerts', 'social']) assert.match(tabs, new RegExp(`data-view-target="${view}"`));
  const element = (dataset = {}) => ({dataset, attributes: {}, classes: new Set(),
    classList: {toggle(key, active) { active ? this.owner.classes.add(key) : this.owner.classes.delete(key); }},
    setAttribute(key, value) { this.attributes[key] = value; }, removeAttribute(key) { delete this.attributes[key]; }});
  const node = dataset => { const n = element(dataset); n.classList.owner = n; return n; };
  const views = ['overview', 'signals', 'feed', 'movements', 'alerts', 'social'].map(view => node({view}));
  const links = ['signals', 'assets', 'overview'].map(viewTarget => node({viewTarget}));
  const buttons = views.slice(1).map(view => node({viewTarget: view.dataset.view}));
  const nodes = new Map();
  const get = id => { if (!nodes.has(id)) nodes.set(id, node()); return nodes.get(id); };
  get('event-center-tabs').querySelectorAll = () => buttons;
  for (const id of ['nav-market', 'nav-research', 'nav-backtest']) get(id).querySelector = () => get(id + '-summary');
  const context = vm.createContext({console, URLSearchParams, window: {innerWidth: 1200}, document: {
    addEventListener() {}, getElementById: get,
    querySelector(selector) { return selector.startsWith('.view[') ? views.find(v => selector.includes(`"${v.dataset.view}"`)) : get(selector); },
    querySelectorAll(selector) { return selector === '.view' ? views : selector === '.nav-item' ? links : []; }
  }});
  const run = code => vm.runInContext(code, context);
  run(fs.readFileSync('src/quant_news_monitor/ui/app.js', 'utf8'));
  run('globalThis.refreshes=0;globalThis.saved=0;refreshSocial=()=>refreshes++;setSocialView=value=>globalThis.socialTab=value;saveStartupPreferences=()=>saved++');
  for (const view of ['social', 'trump', 'feed', 'movements', 'alerts', 'signals']) {
    run(`setView('${view}')`);
    assert.equal(get('event-center-tabs').hidden, false);
    assert.equal(get('page-title').textContent, '事件中心');
    assert.ok(links[0].classes.has('active'));
    assert.equal(buttons.filter(b => b.classes.has('active')).length, 1);
    assert.equal(views.filter(v => v.classes.has('active')).length, 1);
  }
  assert.equal(run('socialTab'), 'trump');
  assert.equal(run('refreshes'), 2);
  run('setView("social", {refresh:false})');
  assert.equal(run('refreshes'), 2);
  run('setView("overview")');
  assert.equal(get('event-center-tabs').hidden, true);
  assert.ok(!links[0].classes.has('active'));
});

test('mini event group preserves every old link, query and last event subview', () => {
  const {storage} = fixture();
  for (const tab of ['feed', 'movements', 'alerts', 'sentiment', 'social']) {
    const page = loadPage('monitor', {tab});
    assert.equal(page.data.inEvents, true);
    assert.equal(page.data.sectionIndex, 0);
    assert.equal(page.data.title, '事件中心');
    assert.equal(page.onShareAppMessage().path, '/pages/monitor/index?tab=' + tab);
  }
  const page = loadPage('monitor', {tab:'social'});
  page.refresh = () => {};
  page.queryChange({detail:{value:'NVDA'}});
  page.chooseSection({detail:{value:2}});
  assert.equal(page.data.tab, 'watchlist');
  assert.equal(page.data.inEvents, false);
  page.queryChange({detail:{value:'AAPL'}});
  page.chooseSection({detail:{value:0}});
  assert.equal(page.data.tab, 'social');
  assert.equal(page.data.query, 'NVDA');
  assert.equal(storage.get('signal.monitor.preferences').queries.watchlist, 'AAPL');
  const reopened = loadPage('monitor');
  assert.equal(reopened.data.tab, 'social');
  assert.equal(reopened.data.query, 'NVDA');
  assert.equal(reopened.data.sections.length, 4);
  assert.equal(reopened.data.eventTabs.length, 5);
  assert.match(fs.readFileSync('legacy/miniprogram/pages/monitor/index.wxml','utf8'), /scroll-into-view="event-tab-\{\{tab\}\}"/);
  page.onHide();
});
