const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const vm = require('node:vm');

function setup(sharedBook) {
  const nodes = new Map(), calls = [], scheduled = [], intervals = new Map();
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, {
      id, dataset: {}, textContent: '', hidden: false, checked: false,
      classList: {toggle() {}, add() {}, remove() {}},
      setAttribute() {}, removeAttribute() {},
      querySelector: selector => selector === 'summary' ? node(`${id}-summary`) : null,
      querySelectorAll: () => [],
    });
    return nodes.get(id);
  };
  const context = vm.createContext({
    URLSearchParams,
    localStorage: {getItem() { return null; }},
    document: {
      documentElement: {dataset: {sharedBook}},
      addEventListener() {}, getElementById: node,
      querySelector: selector => node(selector), querySelectorAll: () => [],
    },
    window: {
      innerWidth: 1200,
      setTimeout: callback => { scheduled.push(callback); return scheduled.length; },
      setInterval: callback => { const id = intervals.size + 1; intervals.set(id, callback); return id; },
      clearInterval: id => intervals.delete(id),
      PortfolioBooks: {syncHeader() {}, render: data => calls.push({name: 'books', id: data.portfolio.id})},
    },
    recordRender: (name, data) => calls.push({name, data}),
  });
  const run = code => vm.runInContext(code, context);
  run(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/app.js'), 'utf8'));
  run(`
    renderOverview = () => recordRender('overview', state.dashboard);
    renderPortfolio = data => recordRender('portfolio', data);
    renderSettings = data => recordRender('settings', data);
    renderWatchlist = data => recordRender('watchlist', data);
    renderManualWatchlist = data => recordRender('manual-watchlist', data);
    renderKoreaStocks = data => recordRender('korea-stocks', data);
    renderTrump = data => recordRender('trump', data);
    renderRuntime = data => recordRender('runtime', data);
    renderPulse = data => recordRender('pulse', data);
    renderMovements = data => recordRender('movements', data);
    renderAlerts = (container, data) => recordRender(container.id, data);
    applyNewsFilters = () => recordRender('feed', state.dashboard);
    api = async () => { recordRender('network'); return state.dashboard; };
    showToast = () => {};
  `);
  const render = data => { context.input = data; run('renderDashboard(input)'); };
  const count = name => calls.filter(call => call.name === name).length;
  return {calls, count, run, render, scheduled, intervals, context};
}

function dashboard({id = 'default', quantity = 1, generatedAt = '2026-11-08T01:00:00Z'} = {}) {
  return {
    generated_at: generatedAt,
    stats: {window_hours: 72}, runtime: {auto_enabled: false},
    settings: {poll_interval_seconds: 30},
    portfolio: {id, generated_at: generatedAt, positions: [{market: 'US', symbol: 'TEST', quantity}]},
    alerts: [], portfolio_risk_events: [], news: [], watchlist: [],
    sentiment_by_symbol: [], movements: [], movement_stats: {},
    trump: {posts: [], factors: [], runtime: {}},
  };
}

test('overview renders its visible modules without rebuilding hidden portfolio or settings', () => {
  const {render, count} = setup();
  render(dashboard());
  for (const name of ['overview', 'overview-alerts', 'pulse']) assert.equal(count(name), 1, name);
  for (const name of ['portfolio', 'books', 'settings', 'watchlist', 'manual-watchlist', 'korea-stocks', 'trump', 'all-alerts', 'feed', 'movements']) {
    assert.equal(count(name), 0, `${name} is hidden`);
  }
});

test('background runtime ticks keep the overview content mounted', () => {
  const {render, count} = setup();
  render(dashboard());
  for (let tick=1;tick<=3;tick++) {
    const next=dashboard();
    next.runtime={...next.runtime,last_checked_at:`tick-${tick}`,scan_in_progress:tick%2===0};
    next.news_refresh={last_checked_at:`tick-${tick}`,pending:tick%2===0};
    next.freshness={news_collected_at:`tick-${tick}`};
    render(next);
  }
  assert.equal(count('runtime'),4,'status continues updating');
  for(const name of ['overview','overview-alerts','pulse'])assert.equal(count(name),1,name);
});

test('news polling paints new content but does not force overview repaint for worker status alone', async () => {
  const {render,count,run,context}=setup();
  render(dashboard());
  let tick=0,news=[];
  context.readNews=async()=>({news,runtime:{last_checked_at:++tick,scan_in_progress:tick%2===0,auto_enabled:true,poll_interval_seconds:5},news_refresh:{last_checked_at:tick}});
  run('api=readNews');
  await run('refreshNews()');await run('refreshNews()');
  assert.equal(count('overview'),1);
  news=[{market:'US',symbol:'TEST',title:'A new confirmed event',published_at:'2026-11-08T01:10:00Z'}];
  await run('refreshNews()');
  assert.equal(count('overview'),2,'new news is still rendered');
  await run('refreshNews()');
  assert.equal(count('overview'),2,'the following runtime-only tick is quiet');
});

test('identical portfolio snapshots skip repaint despite new generation time, but changed quantities repaint', () => {
  const {render, count, run} = setup();
  run("state.currentView = 'portfolio'");
  render(dashboard());
  render(dashboard({generatedAt: '2026-11-08T01:00:10Z'}));
  assert.equal(count('portfolio'), 1);
  assert.equal(count('books'), 1);
  assert.equal(run('state.dashboard.generated_at'), '2026-11-08T01:00:10Z', 'the latest response is still retained');
  render(dashboard({quantity: 2, generatedAt: '2026-11-08T01:00:20Z'}));
  assert.equal(count('portfolio'), 2);
  assert.equal(count('books'), 2);
});

test('switching to portfolio paints the retained current snapshot before any refresh request', () => {
  const {render, count, run, scheduled, calls} = setup();
  render(dashboard({quantity: 4}));
  calls.length = 0;
  run("setView('portfolio')");
  assert.equal(count('portfolio'), 1);
  assert.equal(count('books'), 1);
  assert.equal(calls.find(call => call.name === 'portfolio').data.portfolio.positions[0].quantity, 4);
  assert.equal(count('network'), 0, 'the cached view is usable while its deferred refresh is pending');
  assert.ok(scheduled.length > 0, 'the usual refresh remains scheduled');
});

test('view switches still paint retained data when network refresh is explicitly disabled', () => {
  const {render, count, run, scheduled, calls} = setup();
  render(dashboard());
  calls.length = 0;
  run("setView('portfolio', {refresh:false})");
  assert.equal(count('portfolio'), 1);
  assert.equal(count('books'), 1);
  assert.equal(scheduled.length, 0);
  assert.equal(count('network'), 0);
});

test('portfolio identity participates in the repaint signature even when positions match', () => {
  const {render, count, run, calls} = setup();
  run("state.currentView = 'portfolio'; portfolioContext.id = 'book-a'");
  render(dashboard({id: 'book-a'}));
  run("portfolioContext.id = 'book-b'");
  render(dashboard({id: 'book-b'}));
  assert.equal(count('portfolio'), 2);
  assert.equal(count('books'), 2);
  assert.equal(calls.filter(call => call.name === 'portfolio').at(-1).data.portfolio.id, 'book-b');
  render(dashboard({id: 'book-a', quantity: 99}));
  assert.equal(count('portfolio'), 2, 'late responses from another portfolio remain ignored');
  assert.equal(run('state.dashboard.portfolio.id'), 'book-b');
});

test('forced repaint uses the retained dashboard even when its visible signature is unchanged', () => {
  const {render, count, run} = setup();
  run("state.currentView = 'portfolio'");
  render(dashboard());
  run('renderDashboardView()');
  assert.equal(count('portfolio'), 1);
  run('renderDashboardView(undefined, {force:true})');
  assert.equal(count('portfolio'), 2);
  assert.equal(count('books'), 2);
});

test('each dashboard-backed view invokes its visible renderer', () => {
  for (const [view, renderer] of [
    ['settings', 'settings'], ['watchlist', 'watchlist'], ['feed', 'feed'],
    ['alerts', 'all-alerts'], ['korea-stocks', 'korea-stocks'], ['social', 'trump'],
  ]) {
    const {render, count, run} = setup();
    run(`state.currentView = ${JSON.stringify(view)}`);
    render(dashboard());
    assert.equal(count(renderer), 1, view);
    assert.equal(count('portfolio'), 0, `${view} must not rebuild portfolio`);
    assert.equal(count('overview'), 0, `${view} must not rebuild overview`);
  }
});

test('scan polling reads only runtime until completion then refreshes the current snapshot', async () => {
  const {run,context,intervals}=setup(), paths=[];
  let running=true;
  context.fetchRuntime=async path=>{paths.push(path);return {runtime:{scan_in_progress:running}};};
  run("api=fetchRuntime; refreshDashboard=async()=>recordRender('completed-refresh'); pollScanStatus()");
  const tick=[...intervals.values()][0];
  await tick();await tick();assert.deepEqual(paths,['/api/runtime','/api/runtime']);
  assert.equal(run('state.scanPoller !== null'),true);
  running=false;await tick();assert.equal(intervals.size,0);
  assert.equal(run('state.scanPoller'),null);
});

test('runtime and lazy details follow the selected portfolio',()=>{
  const {run}=setup();run("portfolioContext.id='book-b'");
  assert.equal(run("portfolioRequestPath('/api/runtime')"),'/api/runtime?portfolio_id=book-b');
  assert.equal(run("portfolioRequestPath('/api/portfolio/details?market=US&symbol=MU')"),'/api/portfolio/details?market=US&symbol=MU&portfolio_id=book-b');
});

test('shared deep link starts in the desktop detail and scopes native plan downloads',()=>{
  const {run}=setup('default');
  assert.equal(run('portfolioContext.detail'),true);
  assert.equal(run('portfolioContext.id'),'default');
  assert.equal(run("portfolioRequestPath('/api/investment/export?id=plan')"),
    '/api/investment/export?id=plan&portfolio_id=default&shared_book=default');
  assert.equal(run("portfolioRequestPath('/api/portfolio/records?portfolio_id=default')"),
    '/api/portfolio/records?portfolio_id=default');
});

test('hosted fetch scopes desktop holdings, research disclosures and files while preserving personal APIs',async()=>{
  const {context,run}=setup('chengdu');
  context.location=new URL('https://example.test/account/shared?book=chengdu');
  Object.assign(context,{URL,Request,Headers});
  context.document.documentElement.dataset.hostedUser='member';
  const calls=[];
  context.window.fetch=async(input,options)=>{
    calls.push({url:new URL(input instanceof Request?input.url:input,context.location),options});
    return new Response();
  };
  run(readFileSync(resolve(__dirname,'../src/quant_news_monitor/ui/hosted_session.js'),'utf8'));
  for(const path of ['/api/dashboard?details=0','/api/runtime','/api/portfolio/chart',
      '/api/portfolio/instrument-analysis.pdf','/api/portfolio/analysis.pdf','/api/portfolio/export.xlsx',
      '/api/investment','/api/news/instrument?market=CN&symbol=601169','/api/research/inputs?kind=etf_holdings']){
    await context.window.fetch(path);
    const {url,options}=calls.at(-1);
    assert.equal(url.searchParams.get('portfolio_id'),'chengdu',path);
    assert.equal(options.headers.get('X-STock-Shared-Book'),'chengdu',path);
  }
  for(const path of ['/api/portfolios','/api/analysis-skills','/api/analysis/credential',
      '/api/research/inputs?kind=notes','/api/research/cards']){
    await context.window.fetch(path);
    const {url,options}=calls.at(-1);
    assert.equal(url.searchParams.has('portfolio_id'),false,path);
    assert.equal(options.headers.get('X-STock-Shared-Book'),null,path);
    assert.equal(options.headers.get('X-STock-Workspace'),'member',path);
  }
  await context.window.fetch('/api/research/cards?shared_book=chengdu',{method:'POST',body:'{}'});
  const card=calls.at(-1);
  assert.equal(card.options.headers.get('X-STock-Shared-Book'),'chengdu');
  assert.equal(card.url.searchParams.get('portfolio_id'),'chengdu');
});

test('whitelist edits repaint the visible stock pool when monitoring inputs are unchanged',()=>{
  const {run,render,count}=setup();run("state.currentView='watchlist'");
  const initial=dashboard();initial.stock_whitelist=[];render(initial);
  render({...dashboard(),stock_whitelist:[{market:'US',symbol:'TEST',analysis:'研究',reason:'加入原因'}]});
  assert.equal(count('watchlist'),2);
});
