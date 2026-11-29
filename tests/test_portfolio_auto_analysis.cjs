const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const source=fs.readFileSync(require.resolve('../src/quant_news_monitor/ui/portfolio_research.js'),'utf8');
const loadCode=source.slice(source.indexOf('  async function load()'),source.indexOf('  function renderExposure()'));
function researchContext(values={}) {
  return vm.createContext({target:'US:AAPL',targetReady:false,companyLoading:false,companyError:'',portfolio:{positions:[]},
    rememberTarget(){},document:{hidden:false,getElementById:()=>({value:''})},...values});
}

test('opening analysis requests the selected year automatically and retries failed polling',async()=>{
  const calls=[],timers=[];let fail=true;
  const ctx=researchContext({portfolioContext:{id:'Todd'},performanceYear:2026,data:{},poll:null,loadSequence:0,
    render(){},error(){},clearTimeout(){},setTimeout(fn,delay){timers.push({fn,delay});return timers.length;},
    api:async url=>{calls.push(url);if(fail)throw Error('offline');return {portfolio_id:'Todd',performance:{year:2026,busy:false}};}});
  vm.runInContext(loadCode,ctx);
  await ctx.load();
  assert.match(calls[0],/year=2026/);
  assert.equal(timers.length,1,'failed polling must schedule recovery');
  fail=false;await timers[0].fn();
  assert.equal(ctx.data.portfolio_id,'Todd');
  assert.equal(timers.length,2);
});

test('late response from another year cannot replace the current analysis',async()=>{
  let resolve;
  const ctx=researchContext({portfolioContext:{id:'Todd'},performanceYear:2026,data:{marker:'current'},poll:null,loadSequence:0,
    render(){},error(){},clearTimeout(){},setTimeout(){},
    api:()=>new Promise(done=>{resolve=done;})});
  vm.runInContext(loadCode,ctx);
  const pending=ctx.load();ctx.performanceYear=2025;resolve({marker:'old year'});await pending;
  assert.equal(ctx.data.marker,'current');
});

test('an older overlapping poll cannot overwrite fresher results for the same portfolio and year',async()=>{
  const pending=[];
  const ctx=researchContext({portfolioContext:{id:'Todd'},performanceYear:2026,data:{},poll:null,loadSequence:0,
    render(){},error(){},clearTimeout(){},setTimeout(){},
    api:()=>new Promise(resolve=>pending.push(resolve))});
  vm.runInContext(loadCode,ctx);
  const first=ctx.load(),second=ctx.load();
  pending[1]({marker:'latest'});await second;
  pending[0]({marker:'older'});await first;
  assert.equal(ctx.data.marker,'latest');
});

test('cold company research adopts the server target and polls that company automatically',async()=>{
  const calls=[],timers=[],input={value:'US:AAPL'};
  const ctx=researchContext({portfolioContext:{id:'MH'},performanceYear:2026,data:{},poll:null,loadSequence:0,
    document:{hidden:false,getElementById:()=>input},render(){},error(){},clearTimeout(){},
    setTimeout(fn,delay){timers.push({fn,delay});},api:async url=>{calls.push(url);return {target:'CN:600177.SS',requested_target:'CN:600177.SS',company_status:{'CN:600177.SS':{state:'ready'}}};}});
  vm.runInContext(loadCode,ctx);await ctx.load();
  assert.equal(ctx.target,'CN:600177.SS');assert.equal(input.value,ctx.target);
  await timers.at(-1).fn();assert.match(calls.at(-1),/target=CN%3A600177\.SS/);
});

test('empty portfolio never reuses the removed default company',async()=>{
  const ctx=researchContext({portfolioContext:{id:'MH'},performanceYear:2026,data:{},poll:null,loadSequence:0,
    render(){},error(){},clearTimeout(){},setTimeout(){},
    api:async()=>({target:'US:AAPL',requested_target:null,company_status:{}})});
  vm.runInContext(loadCode,ctx);await ctx.load();
  assert.equal(ctx.target,'');assert.equal(ctx.targetReady,false);
  vm.runInContext(source.slice(source.indexOf('  function companyReadiness('),source.indexOf('  const targetStorageKey=')),ctx);
  assert.match(ctx.companyReadiness().message,/添加持仓后/);
});

test('removing a position refreshes analysis while valuation-only changes reuse inputs',()=>{
  let calls=0;
  const ctx=vm.createContext({data:{performance:{current_targets:['US:AAPL','US:MSFT'],busy:true}},portfolio:{},target:'US:AAPL',targetReady:true,
    document:{getElementById:()=>({})},
    setPortfolio(value){ctx.portfolio=value;},allocations(){},research:{querySelector:()=>({})},load(){calls++;}});
  const start=source.indexOf('  function updatePortfolio(');
  vm.runInContext(source.slice(start,source.indexOf("  document.getElementById('pr-account').addEventListener",start)),ctx);
  ctx.updatePortfolio({positions:[{market:'US',symbol:'AAPL',quantity:10},{market:'US',symbol:'MSFT',quantity:1}]});
  assert.equal(calls,0);
  ctx.updatePortfolio({positions:[{market:'US',symbol:'AAPL',quantity:10}]});
  assert.equal(calls,1);
  ctx.data.performance.current_targets=['US:AAPL'];ctx.updatePortfolio({positions:[]});
  assert.equal(calls,2);
  assert.equal(ctx.target,'');assert.equal(ctx.targetReady,false);
});

test('explicit company selection survives a delayed response and automatic failure retry retains cached data',async()=>{
  let finish;const calls=[],timers=[];
  const ctx=researchContext({target:'US:MSFT',targetReady:true,portfolioContext:{id:'Todd'},performanceYear:2026,data:{marker:'cached'},poll:null,loadSequence:0,
    render(){},error(){},clearTimeout(){},setTimeout(fn,delay){timers.push({fn,delay});},api:url=>{calls.push(url);return new Promise(resolve=>{finish=resolve;});}});
  vm.runInContext(loadCode,ctx);const pending=ctx.load();ctx.target='CN:600177.SS';finish({marker:'wrong company',target:'US:MSFT'});await pending;
  assert.equal(ctx.data.marker,'cached');assert.equal(ctx.target,'CN:600177.SS');
  ctx.api=async()=>{throw Error('source offline');};await ctx.load();
  assert.equal(ctx.data.marker,'cached');assert.match(ctx.companyError,/source offline/);assert.ok(timers.length);
});

test('company status distinguishes pending fetch, cached error and unsupported instruments',()=>{
  const ctx=vm.createContext({target:'CN:600177.SS',targetReady:false,companyLoading:false,companyError:'',
    data:{company_status:{}},portfolio:{positions:[]},when:String});
  vm.runInContext(source.slice(source.indexOf('  function companyReadiness('),source.indexOf('  const targetStorageKey=')),ctx);
  assert.match(ctx.companyReadiness().message,/正在读取/);
  ctx.targetReady=true;ctx.data.company_status[ctx.target]={state:'error',error:'源超时'};
  const cached=[{target:ctx.target,asset_type:'stock',industry:'Apparel',observed_at:'2026-11-29'}];
  assert.match(ctx.companyReadiness(cached).message,/源超时.*自动重试.*上次资料/);
  ctx.data.company_status[ctx.target]={state:'ready',peer_count:0,coverage_reason:'同市场同细分行业仅当前公司，无可比同行'};
  assert.match(ctx.companyReadiness(cached).message,/无可比同行/);
  ctx.target='CN:518850.SS';ctx.portfolio.positions=[{market:'CN',symbol:'518850.SS',asset_type:'etf'}];
  assert.equal(ctx.companyReadiness().unsupported,true);assert.match(ctx.companyReadiness().message,/底层持仓/);
  ctx.target='CN:204007.SS';assert.match(ctx.companyReadiness().message,/国债逆回购/);
});

test('selected company memory remains separated by account and portfolio',()=>{
  const values=new Map(),input={value:''};
  const ctx=vm.createContext({target:'CN:600177.SS',targetReady:true,portfolioContext:{id:'MH'},
    document:{documentElement:{dataset:{hostedUser:'jack'}},getElementById:()=>input},
    localStorage:{setItem:(key,value)=>values.set(key,value),getItem:key=>values.get(key)}});
  vm.runInContext(source.slice(source.indexOf('  const targetStorageKey='),source.indexOf('  function chooseTarget(')),ctx);
  ctx.rememberTarget();ctx.target='US:AAPL';ctx.restoreTarget();assert.equal(ctx.target,'CN:600177.SS');
  ctx.portfolioContext.id='Todd';ctx.target='US:GS';ctx.restoreTarget();assert.equal(ctx.target,'US:GS');ctx.rememberTarget();
  ctx.portfolioContext.id='MH';ctx.restoreTarget();assert.equal(ctx.target,'CN:600177.SS');
  ctx.document.documentElement.dataset.hostedUser='harry';ctx.target='US:MSFT';ctx.restoreTarget();assert.equal(ctx.target,'US:MSFT');
});

test('peer metrics expose their own financial source without changing the company source',()=>{
  const begin=source.indexOf('metric=(row,key)=>'),end=source.indexOf('\n',begin);
  const ctx=vm.createContext({n:v=>Number(v).toFixed(2),esc:String});
  vm.runInContext(source.slice(source.indexOf('  const source=row'),source.indexOf('  let data=')),ctx);
  vm.runInContext('const '+source.slice(begin,end).trim()+';globalThis.renderMetric=metric;',ctx);
  const row={source:'TradingView',source_url:'https://www.tradingview.com/',roe:{value:12,basis:'ROE',as_of:'2026-11-29',period:'2026Q3',currency:'percent',source:'公司财务披露',source_url:'https://example.test/financials'}};
  assert.match(ctx.renderMetric(row,'roe'),/href="https:\/\/example\.test\/financials"[^>]*>公司财务披露/);
  assert.match(ctx.renderMetric(row,'roe'),/报告期 2026Q3/);assert.equal(row.source,'TradingView');
  delete row.roe.source_url;assert.doesNotMatch(ctx.renderMetric(row,'roe'),/<a /);
  assert.equal(ctx.renderMetric(row,'pe'),'未取得');
});

test('local formulas respond to live valuations, cash and changed quantities without an AI client',()=>{
  const dates=['2025-12-31','2026-01-02','2026-01-05'];
  const history=prices=>({currency:'USD',source:'fixture adjusted',points:prices.map((v,i)=>({time:dates[i],close:v,adjusted_close:v}))});
  const histories={'US:A':history([100,110,120]),'US:B':history([100,90,80])};
  const positions=[{market:'US',symbol:'A',currency:'USD',market_value_base:50},{market:'US',symbol:'B',currency:'USD',market_value_base:50}];
  const options={year:2026,asOf:Date.parse('2026-01-06'),allowPartial:true};
  const first=C.portfolioPerformance(positions,{cash_base:0},histories,options);
  const changed=[{...positions[0],quantity:10,market_value_base:150},positions[1]];
  const next=C.portfolioPerformance(changed,{cash_base:0},histories,options);
  assert.ok(Math.abs(first.annualReturn)<1e-9);
  assert.ok(Math.abs(next.annualReturn-10)<1e-9);
  assert.equal(C.portfolio(changed,{cash_base:200}).max,37.5);
  assert.ok(Math.abs(C.portfolioPerformance(changed,{cash_base:200},histories,options).annualReturn-5)<1e-9);
});

test('analysis view computes new-listing intervals automatically and labels them separately from annual returns',()=>{
  const elements=new Map();
  function node(id){if(!elements.has(id))elements.set(id,{innerHTML:'',textContent:'',parentElement:{},
    querySelector:node,insertAdjacentHTML(){},replaceChildren(){}});return elements.get(id);}
  const dates=['2025-12-31','2026-01-02','2026-01-05'];
  const history=prices=>({currency:'USD',source:'fixture',points:prices.map((v,i)=>({time:dates[i],close:v,adjusted_close:v}))});
  const now=Date.parse('2026-01-06');
  class Clock extends Date {constructor(...args){super(...(args.length?args:[now]));}static now(){return now;}}
  const ctx=vm.createContext({C:{...C,portfolioPerformance:(p,a,h,o)=>C.portfolioPerformance(p,a,h,{...o,asOf:now})},Date:Clock,performanceYear:2026,
    data:{performance:{year:2026,histories:{'US:A':history([100,110,121]),'US:B':{...history([100,110,121]),points:history([100,110,121]).points.slice(1)}}}},
    portfolio:{positions:[{market:'US',symbol:'A',currency:'USD',market_value_base:50},{market:'US',symbol:'B',currency:'USD',market_value_base:50}],summary:{cash_base:0}},
    assets:{querySelectorAll:()=>[]},document:{getElementById:node},n:v=>v==null?'--':v.toFixed(2),when:v=>v||'未取得',esc:String,
    holdingLabel:v=>v,table:()=>'',source:()=>''});
  vm.runInContext(source.slice(source.indexOf('  function renderPerformance()'),source.indexOf('  function allocations()')),ctx);
  ctx.renderPerformance();
  const html=node('pr-performance-result').innerHTML;
  assert.match(html,/共同区间模拟收益/);assert.match(html,/10.00%/);assert.match(html,/2026-01-02 → 2026-01-05/);
  assert.doesNotMatch(html,/2026年截至模拟收益/);
  ctx.portfolio.summary.cash_base=100;ctx.renderPerformance();
  assert.match(node('pr-performance-result').innerHTML,/5.00%/);
});
