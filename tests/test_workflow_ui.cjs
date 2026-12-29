const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const vm = require('node:vm');

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.style = {}; this.textContent = ''; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(name, value) { this[name] = value; }
  setCustomValidity(message) { this.validationMessage = message; }
}

function setup() {
  const calls = [], timers = new Map(), nodes = new Map();
  let timerId = 0;
  const context = vm.createContext({
    AbortController,
    document: {
      addEventListener() {},
      getElementById(id) { if (!nodes.has(id)) nodes.set(id, new Element('div')); return nodes.get(id); },
      createElement: tag => new Element(tag), createDocumentFragment: () => new Element('fragment'),
    },
    window: {
      setTimeout(fn) { timers.set(++timerId, fn); return timerId; },
      clearTimeout(id) { timers.delete(id); },
    },
    fetch: (url, options) => new Promise((resolve, reject) => {
      calls.push({url, options, resolve, reject});
      options.signal?.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), {name:'AbortError'})));
    }),
  });
  const run = code => vm.runInContext(code, context);
  run(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/app.js'), 'utf8'));
  run(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/korea_stocks.js'), 'utf8'));
  run(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/assets_view.js'), 'utf8'));
  return {calls, timers, nodes, run};
}
const response = value => ({ok: true, status: 200, json: async () => value});
const text = node => [node.textContent, ...node.children.map(text)].join(' ');

test('news retains the English headline and renders the Chinese translation below it', () => {
  const {run} = setup();
  assert.equal(run("newsTitle({title:'Apple shares rise',title_zh:'苹果股价上涨'})"), 'Apple shares rise');
  assert.equal(run("translationLabel({title:'Apple shares rise',title_zh:'苹果股价上涨',title_translation_status:'translated'})"), '中文译文（机器翻译）：苹果股价上涨');
  assert.equal(run("translationLabel({title:'Apple shares rise',title_translation_status:'pending'})"), '中文译文生成中');
  assert.equal(run("translationLabel({title:'Acme reports revenue',title_translation_status:'pending',title_source_amount_zh:'750万美元'})"), '原文金额：750万美元 · 中文译文生成中');
  assert.equal(run("newsTitle({title:'Original',title_zh:null})"), 'Original');
  const node = run("appendNewsTranslation(el('h3','','Apple shares rise'),{title:'Apple shares rise',title_zh:'苹果股价上涨'})");
  assert.equal(node.textContent, 'Apple shares rise');
  assert.equal(node.children[0].className, 'news-translation');
  assert.match(node.children[0].textContent, /苹果股价上涨/);
});

test('translation states are honest and Chinese articles are not duplicated', () => {
  const {run} = setup();
  assert.equal(run("translationLabel({title:'苹果发布新产品',title_zh:'苹果发布新产品'})"),'');
  assert.equal(run("translationLabel({title:'Gold prices rise - 富途牛牛'})"),'中文译文生成中');
  assert.equal(run("translationLabel({title:'Gold prices rise',title_translation_status:'disabled'})"),'中文翻译未开启');
  assert.match(run("translationLabel({title:'Gold prices rise',title_translation_status:'unavailable'})"),/暂不可用/);
  assert.match(run("translationLabel({summary:'Gold prices rise',summary_translation_status:'too_long'},'summary')"),/内容过长/);
  assert.equal(run("translationLabel({title:'Gold prices rise',title_zh:'Gold prices rise'})"),'中文译文生成中');
});

test('fast news does not overlap requests and cannot be replaced by an older dashboard', async () => {
  const {calls, run} = setup();
  run('renderNews = () => {}; applyNewsFilters = () => {};');
  const first = run('refreshNews()');
  await run('refreshNews()');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, '/api/news?language=all&cached=1');
  calls[0].resolve(response({generated_at:'2026-09-10T12:01:00Z', news:[{title:'New'}], runtime:{auto_enabled:true,poll_interval_seconds:1}}));
  await first;
  run("state.dashboard = {generated_at:'2026-09-10T12:01:05Z',news_as_of:'2026-09-10T12:00:59Z',news:[{title:'Old'}]}");
  assert.equal(run('currentNews()[0].title'), 'New');
  assert.equal(run('state.newsPending'), false);
});

test('one-second refresh targets the actual feed view', () => {
  const code = readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/app.js'), 'utf8');
  assert.match(code, /\["overview", "signals", "feed", "movements", "alerts"\]\.includes\(state.currentView\)/);
});

test('overview prioritizes held targets and strong evidence without changing feed order', () => {
  const {run} = setup();
  run(`var events=[{market:'US',symbol:'OTHER',score:.9,published_at:'2026-09-30T09:00:00Z'},
    {market:'KR',symbol:'005930.KS',score:-.4,published_at:'2026-09-30T08:00:00Z'},
    {market:'US',symbol:'MU',score:.6,published_at:'2026-09-30T07:00:00Z'}];
    var ranked=overviewEvents(events,[{market:'KR',symbol:'005930'},{market:'US',symbol:'MU'}]);`);
  assert.equal(run('ranked.priority.map(item=>item.symbol).join(",")'),'MU,005930.KS,OTHER');
  assert.equal(run('ranked.holdings.length'),2);
  assert.equal(run('events[0].symbol'),'OTHER');
});

test('overview ranks events once and delegates to the current renderers once', () => {
  const {run} = setup();
  run(`var calls=[], held={market:'US',symbol:'MU',score:.5}, other={market:'US',symbol:'AAPL',score:.9};
    var rank=overviewEvents, rankingCount=0;
    overviewEvents=(...args)=>{rankingCount++;return rank(...args)};
    renderNews=(container,items)=>{calls.push('news');globalThis.ranked=items};
    renderHoldingFocus=items=>{calls.push('holdings');globalThis.heldItems=items};
    renderFreshnessStatus=()=>calls.push('freshness');
    renderCompass=()=>calls.push('compass');
    renderEventCenter=()=>calls.push('events');
    state.dashboard={news:[other,held],portfolio:{positions:[{market:'US',symbol:'MU'}]}};
    renderOverview();`);
  assert.equal(run('rankingCount'),1);
  assert.equal(run('calls.join()'),'news,holdings,freshness,compass');
  assert.equal(run('ranked[0]'),run('held'));
  assert.equal(run('heldItems.length'),1);
  assert.equal(run('heldItems[0]'),run('held'));
});

test('dashboard does not render the event center again after the overview', () => {
  const {run} = setup();
  run(`var eventRenders=0;
    renderEventCenter=()=>eventRenders++;
    renderOverview=()=>renderEventCenter();
    renderAlerts=renderPulse=renderWatchlist=renderPortfolio=renderSettings=renderTrump=
      renderManualWatchlist=renderKoreaStocks=renderRuntime=renderMovements=applyNewsFilters=()=>{};
    renderDashboard({stats:{},settings:{},runtime:{},portfolio:{positions:[]}});`);
  assert.equal(run('eventRenders'),1);
});

test('local overview scopes risk and news to the held instrument while the alert archive is untouched',()=>{
  const {run}=setup();
  run(`state.currentView='overview';
    state.dashboard={portfolio:{id:'default',name:'Todd',positions:[{market:'US',symbol:'ABC'}]},
      alerts:[{id:'held',market:'US',symbol:'ABC'},{id:'unheld',market:'US',symbol:'XYZ'}],
      portfolio_risk_events:[{id:'mine',market:'US',symbol:'ABC',portfolio_id:'default'},
        {id:'other',market:'US',symbol:'ABC',portfolio_id:'second'}]};
    renderOverview=renderPulse=()=>{};
    renderAlerts=(container,items)=>{globalThis.list=items};
    renderDashboardView(state.dashboard,{force:true});`);
  assert.deepEqual(Array.from(run('list.map(row=>row.id)')),['held','mine']);
  run("state.currentView='alerts';renderDashboardView(state.dashboard,{force:true})");
  assert.equal(run('list.length'),4);
});

test('hosted overview still omits private Todd holding alerts',()=>{
  const {run}=setup();
  run(`document.documentElement={dataset:{hostedUser:"member"}};
    state.currentView='overview';
    state.dashboard={portfolio:{id:'default'},alerts:[{id:'news'}],portfolio_risk_events:[
      {id:'todd',portfolio_name:'Todd'},{id:'cd',portfolio_name:'成都持仓'}]};
    renderOverview=renderPulse=()=>{};
    renderAlerts=(container,items)=>{globalThis.overviewAlerts=items};
    renderDashboardView(state.dashboard,{force:true});`);
  assert.deepEqual(Array.from(run('overviewAlerts.map(row=>row.id)')),['news','cd']);
  assert.equal(run('state.dashboard.portfolio_risk_events.length'),2);
});

test('portfolio updates its research module explicitly after the base view', () => {
  const {run} = setup();
  run(`var updates=[], portfolio={name:'Test portfolio',positions:[]};
    document.querySelector=()=>({});
    for(const id of ['portfolio-market-value','portfolio-cost-value','portfolio-net-assets'])
      document.getElementById(id).parentElement={querySelector:()=>({classList:{toggle(){}}})};
    renderPortfolioAlerts=setPortfolioMetric=syncPortfolioSortControls=()=>{};
    window.PortfolioResearch={update:value=>{
      updates.push(value);
      globalThis.baseRendered=document.getElementById('portfolio-market-value').title;
    }};
    renderPortfolio({portfolio});`);
  assert.equal(run('updates.length'),1);
  assert.equal(run('updates[0]'),run('portfolio'));
  assert.match(run('baseRendered'),/已估值 0\/0/);
});

test('overlapping reads share a request but different endpoints remain independent', async () => {
  const {calls, run} = setup();
  const a = run('api("/api/dashboard")'), b = run('api("/api/dashboard")');
  const c = run('api("/api/assets")');
  assert.equal(calls.length, 2);
  calls[0].resolve(response({version: 1})); calls[1].resolve(response({assets: []}));
  assert.strictEqual(await a, await b); await c;
  const next = run('api("/api/dashboard")');
  assert.equal(calls.length, 3); calls[2].resolve(response({version: 2})); await next;
});

test('mutation invalidates an older pending read and the next read sees new data', async () => {
  const {calls, run} = setup();
  const old = run('api("/api/dashboard")');
  const rejected = assert.rejects(old, /数据已变更/);
  const save = run('api("/api/portfolio/adjust", {method:"POST",body:{quantity:1}})');
  calls[1].resolve(response({ok:true})); await save;
  const fresh = run('api("/api/dashboard")');
  assert.equal(calls.length, 3);
  calls[2].resolve(response({quantity:2})); assert.equal((await fresh).quantity, 2);
  calls[0].resolve(response({quantity:1})); await rejected;
});

test('read timeout releases the request and invalid JSON is not rendered as success', async () => {
  const {calls, timers, run} = setup();
  const pending = run('api("/api/dashboard")');
  const rejected = assert.rejects(pending, /读取数据超时/);
  [...timers.values()][0](); await rejected;
  assert.equal(timers.size, 0);
  const next = run('api("/api/dashboard")');
  calls[1].resolve({ok:true, status:200, json:async () => { throw new Error('invalid'); }});
  await assert.rejects(next, /无效数据/);
  assert.equal(run('pendingGetRequests.size'), 0);
});

test('HTTP backoff metadata remains available to chart handling', async () => {
  const {calls, run} = setup();
  const pending = run('api("/api/portfolio/chart")');
  calls[0].resolve({ok:false, status:502, json:async () => ({error:'等待',retry_after_seconds:120})});
  await assert.rejects(pending, error => error.status === 502 && error.retryAfterSeconds === 120);
});

test('missing, closed, stale and future Korean quotes never generate probabilities or ranges', () => {
  const {run, nodes} = setup();
  for (const quoteState of ['missing', 'closed', 'stale', 'future']) {
    run(`var sample = {korea_quotes:{market_open:true,quotes:[]},news:[],movements:[]};
      if (${JSON.stringify(quoteState)} !== 'missing') sample.korea_quotes.quotes = [{symbol:'005930.KS',price:100,
        change_pct:3,status:'live',quote_time:new Date().toISOString()}];
      if (${JSON.stringify(quoteState)} === 'closed') sample.korea_quotes.market_open=false;
      if (${JSON.stringify(quoteState)} === 'stale') sample.korea_quotes.quotes[0].quote_time=new Date(Date.now()-3600000).toISOString();
      if (${JSON.stringify(quoteState)} === 'future') sample.korea_quotes.quotes[0].quote_time=new Date(Date.now()+3600000).toISOString();
      var rows = calculateKoreaProbability(sample,KOREA_STOCK_DEFINITIONS[0]);
      var outlook = buildKoreaStockOutlook(KOREA_STOCK_DEFINITIONS[0],sample,null,sample.korea_quotes.quotes[0],rows);
      renderKoreaStockProbability(KOREA_STOCK_DEFINITIONS[0],rows);
      renderKoreaStockOutlook(KOREA_STOCK_DEFINITIONS[0],outlook);`);
    assert.equal(run('rows.every(row => row.available === false && row.up_probability === null && row.confidence === null)'), true);
    assert.equal(run('outlook.forecast.expected_low'), null);
    assert.match(text(nodes.get('kr-stock-probability-samsung')), /待确认/);
    assert.doesNotMatch(text(nodes.get('kr-stock-probability-samsung')), /(?:0|50)\.0%/);
    assert.doesNotMatch(text(nodes.get('kr-stock-outlook-samsung')), /上涨 50|下跌 50|基准区间/);
  }
});

test('probability cells distinguish missing values from a valid zero', () => {
  const {run} = setup();
  for (const value of ['null', 'undefined', 'NaN']) {
    assert.equal(run(`probabilityCell(${value}, 'up').children[0].textContent`), '--');
    assert.equal(run(`probabilityCell(${value}, 'up').children[1].children[0].style.width`), '0%');
  }
  assert.equal(run("probabilityCell(0, 'up').children[0].textContent"), '0.0 点');
});

test('fresh Korean quote produces an explicitly uncalibrated signal and ignores future news', () => {
  const {run} = setup();
  run(`var sample={korea_quotes:{market_open:true,quotes:[{symbol:'005930.KS',price:100,change_pct:1,
    status:'live',quote_time:new Date().toISOString()}]},news:[{market:'KR',symbol:'005930.KS',score:1,
    title:'Future',published_at:new Date(Date.now()+3600000).toISOString()}]};
    var rows=calculateKoreaProbability(sample,KOREA_STOCK_DEFINITIONS[0]);
    var outlook=buildKoreaStockOutlook(KOREA_STOCK_DEFINITIONS[0],sample,null,sample.korea_quotes.quotes[0],rows);`);
  assert.equal(run('rows.every(row => row.available === true && row.story_count === 0)'), true);
  assert.equal(run('outlook.summary.story_count'), 0);
  assert.match(run('outlook.forecast.text'), /尚未校准/);
});

test('stock outlook keeps signal magnitude and excludes pending stories and duplicate events', () => {
  const {run} = setup();
  run(`var def=KOREA_STOCK_DEFINITIONS[0], now=new Date().toISOString();
    var krQuote={symbol:def.symbol,price:100,change_pct:0,status:'live',quote_time:now};
    var story={market:def.market,symbol:def.symbol,evidence_status:'supported',score:.15,published_at:now,title:'Quarterly results',event_key:'results'};
    function evaluate(stories) {
      const data={news:stories,korea_quotes:{market_open:true,quotes:[krQuote]}};
      const results=calculateKoreaProbability(data,def);
      return {signal:results[0],outlook:buildKoreaStockOutlook(def,data,null,krQuote,results)};
    }
    var weak=evaluate([story]), strong=evaluate([{...story,score:.75}]);
    var noisy=evaluate([story,{...story,title:'Reprint'}, {...story,event_key:'another-key'},
      {...story,title:'Speculation',event_key:'rumour',evidence_status:'insufficient',score:-1},
      {...story,title:'Price rises',event_key:'move',evidence_status:'price_only',score:1}]);`);
  assert.ok(run('weak.signal.up_probability > 50 && weak.signal.up_probability < strong.signal.up_probability'));
  assert.equal(run('noisy.signal.up_probability'), run('weak.signal.up_probability'));
  assert.equal(run('noisy.outlook.forecast.confidence'), run('weak.outlook.forecast.confidence'));
  assert.equal(run('noisy.signal.story_count'), 1);
  assert.equal(run('noisy.outlook.summary.pending_count'), 2);
  assert.equal(run('noisy.outlook.summary.neutral_count'), 0);
});

test('news feed keeps neutral disclosures separate from unresolved and price-only stories', () => {
  const {run} = setup();
  run(`document.getElementById("news-search").value = "";
    document.getElementById("market-filter").value = "all";
    state.newsLanguage = "all";
    state.dashboard = {watchlist:[],news:[
      {evidence_status:"supported",score:-.23,title:"Supply contract cancelled"},
      {evidence_status:"neutral",score:0,title:"Earnings call scheduled"},
      {evidence_status:"insufficient",score:0,title:"Project under discussion"},
      {evidence_status:"price_only",score:0,title:"Shares rose yesterday"}
    ]};
    var shown=[];
    renderNews = (_, rows) => {shown=rows.map(row=>row.title)};
    function filterStories(value) {state.sentimentFilter=value; applyNewsFilters(); return Array.from(shown).join("|");}`);
  assert.equal(run('filterStories("neutral")'), "Earnings call scheduled");
  assert.equal(run('filterStories("bearish")'), "Supply contract cancelled");
  assert.equal(run('filterStories("pending")'), "Project under discussion|Shares rose yesterday");
});
