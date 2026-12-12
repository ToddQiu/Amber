const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const {fixture,loadPage}=require('./mini_harness.cjs');
const now=Date.now(),DAY=86400000,at=new Date(now).toISOString();
const history=(adjusted=true,count=80)=>({source:'QA fixture',currency:'CNY',points:Array.from({length:count},(_,i)=>({time:new Date(now-(count-i)*DAY).toISOString(),close:10+i/10+Math.sin(i)/20,...(adjusted?{adjusted_close:5+i/20+Math.sin(i)/40}:{}),volume:100}))});
const metric=(value,currency='ratio',period)=>({value,currency,period,basis:'QA matched metric',as_of:at});
const bank=(target,name)=>({target,name,market:'CN',industry:'Major Banks',sector:'Finance',observed_at:at,source:'QA fixture',source_url:'https://example.com/financials',pe:metric(6),market_cap:metric(1000,'CNY'),dividend_yield:metric(5,'percent'),pb:metric(.6,'ratio','2026H1'),roe:metric(10,'percent','2026H1')});
const own=bank('CN:601988.SS','Bank A'),other={...bank('CN:601398.SS','Bank B'),pe:metric(5),dividend_yield:metric(6,'percent'),market_cap:metric(2000,'CNY'),roe:metric(8,'percent','2026H1')};
const positions=[{market:'CN',symbol:'601988.SS',name:'Bank A',value:800,currency:'CNY',sector:'Finance'},{market:'US',symbol:'AAPL',value:200,currency:'USD'}];

test('narrative explains evidence, interpretation and checks with fixed total-assets denominator',()=>{
 const report=C.portfolioReport(positions,{cash_base:1000,base_currency:'CNY'}, {},[own],{}, {basis:'invested'});
 assert.equal(report.sections.length,7);assert.equal(report.model.max,40);assert.equal(report.model.top5,50);
 assert.ok(report.sections.every(r=>r.fact&&r.meaning&&r.action));
 assert.match(report.sections[6].fact,/-8%/);assert.match(report.sections[6].fact,/-5%/);
 assert.match(report.sections[2].fact,/80%/);assert.match(report.sections[2].fact,/200/);
 assert.match(report.sections[4].meaning,/不是未来同步上涨概率/);
});
test('missing valuations, negative positions and unknown cash never produce a false complete stress result',()=>{
 for(const [rows,cash] of [[[{...positions[0],value:null}],0],[positions,null],[[{...positions[0],value:-1}],10]]){
  const report=C.portfolioReport(rows,{cash_base:cash});assert.match(report.sections[6].fact,/暂停/);
 }
 assert.equal(C.portfolioReport([],{cash_base:100}).sections.length,2);
});
test('bank alternatives explain cheaper PE and dividend yield but not size as superiority',()=>{
 const classified=positions.map(r=>({...r,sector:r.sector||'Technology'}));
 const result=C.peerInsights(own.target,[own,other],classified,{cash_base:0,sector_limit:50})[0];
 assert.match(result.advantages.join(' '),/PE 5 对 6/);assert.match(result.advantages.join(' '),/股息率 6 对 5/);
 assert.match(result.tradeoffs.join(' '),/ROE 8 对 10/);assert.match(result.context.join(' '),/规模不是/);
 assert.match(result.impact,/80%/);assert.match(result.impact,/不改变行业总敞口/);
 assert.match(result.unknown.join(' '),/不良贷款率/);assert.match(result.note,/派息率/);
 assert.equal(result.status,'有相对优势，也有明确取舍');assert.match(result.conclusion,/而不是直接买入/);
});
test('missing evidence, stale dates, mixed markets and periods cannot drive recommendations',()=>{
 assert.equal(C.peerInsights(own.target,[own,{...other,market:'HK'}]).length,0);
 const missing={...other,pe:null,dividend_yield:null,roe:null,pb:null,market_cap:null};
 assert.equal(C.peerInsights(own.target,[own,missing])[0].advantages.length,0);
 const stale={...other,pe:{...other.pe,as_of:new Date(now-200*DAY).toISOString()},roe:{...other.roe,period:'2025FY'}};
 const result=C.peerInsights(own.target,[own,stale])[0];assert.ok(!result.advantages.some(r=>r.startsWith('PE')));assert.ok(!result.tradeoffs.some(r=>r.startsWith('ROE')));
});
test('peer volatility uses identical 60-return windows and verified adjusted prices',()=>{
 const h=history(),rows=C.researchMetrics([own,other],{[own.target]:h,[other.target]:h});
 assert.ok(rows[0].volatility.value>0);assert.ok(C.peers(own.target,rows)[0].comparison.find(r=>r.metric==='volatility').delta===0);
 assert.equal(C.researchMetrics([own],{[own.target]:history(false)})[0].volatility,null);
 const mismatched=C.researchMetrics([own,other],{[own.target]:h,[other.target]:{...h,points:h.points.slice(0,-1)}});
 assert.equal(C.peers(own.target,mismatched)[0].comparison.find(r=>r.metric==='volatility').delta,null);
});
test('90-day earnings outlook includes next month but does not annualize quarterly estimates',()=>{
 const e={target:own.target,title:'季度财报',date:new Date(now+35*DAY).toISOString().slice(0,10),observed_at:at,source_url:'https://example.com/earnings',status:'estimated',eps_forecast:.24,eps_basis:'下一财季'};
 const outlook=C.earningsOutlook([e,{...e,title:'cancelled',status:'cancelled'},{...e,title:'no source',source_url:''},{...e,title:'old',date:new Date(now-DAY).toISOString()}],own.target,history());
 assert.equal(outlook.events.length,1);assert.match(outlook.events[0].forecastText,/0.24/);assert.match(outlook.events[0].forecastText,/币种未核验/);assert.match(outlook.note,/不自动乘四/);
 assert.equal(outlook.price,history().points[79].close);assert.notEqual(outlook.price,history().points[79].adjusted_close);
 const independent=C.earningsOutlook([e,{...e,source_url:'https://example.org/earnings',date:new Date(now+36*DAY).toISOString().slice(0,10)}],own.target,history());assert.equal(independent.events.length,2);assert.match(independent.note,/多个候选/);
});
test('reverse model shows break-even earnings, conditional valuation and sensitivity without fake consensus',()=>{
 const result=C.valuationScenario({price:10,currency:'CNY',priceDate:at,priceSource:'QA'}, {annual_eps:'2',multiple:'6',period:'FY2027',basis:'Analyst assumption, not consensus'});
 assert.equal(result.required,10/6);assert.equal(result.impliedPE,5);assert.equal(result.value,12);assert.equal(result.scenarios.length,9);assert.equal(result.scenarios[4].value,12);
 assert.match(result.note,/不是目标价或上涨概率/);assert.match(result.note,/不是相对上一财年增长率/);
});
test('reverse model refuses missing, quarterly, negative and overflow inputs',()=>{
 const input={annual_eps:2,multiple:6,period:'FY2027',basis:'Test assumption'};
 for(const patch of [{annual_eps:''},{annual_eps:0},{annual_eps:-1},{multiple:Infinity},{multiple:0},{period:'2027Q1'},{period:''},{basis:''},{annual_eps:1e308}])assert.throws(()=>C.valuationScenario({price:10,currency:'CNY'}, {...input,...patch}));
 assert.throws(()=>C.valuationScenario({price:null},input));
});

test('valuation never infers quote currency solely from listing market',()=>{
 const h=history();delete h.currency;const outlook=C.earningsOutlook([],own.target,h);
 assert.equal(outlook.currency,'');assert.throws(()=>C.valuationScenario(outlook,{annual_eps:2,multiple:6,period:'FY2027',basis:'QA'}),/币种未核验/);
});

test('peer impact does not present partial valuation as complete portfolio weight',()=>{
 const held=[positions[0],{market:'US',symbol:'MSFT',value:null,currency:'USD'}];
 const result=C.peerInsights(own.target,[own,other],held,{cash_base:0})[0];
 assert.match(result.impact,/估值资料不全/);assert.doesNotMatch(result.impact,/占总资产/);
});

test('unknown sectors and cash cannot disappear from peer concentration context',()=>{
 for(const account of [{cash_base:0},{}]){
  const result=C.peerInsights(own.target,[own,other],positions,account)[0];
  assert.match(result.impact,/暂停完整行业占比判断/);assert.doesNotMatch(result.impact,/目前占总资产/);
 }
});
test('mini scenario drafts survive reopen, stay per target, and enter immutable judgment text',()=>{
 const {storage}=fixture(),books=require('../legacy/miniprogram/services/portfolio_books');wx.pageScrollTo=()=>{};
 storage.set(books.key('signal.portfolio-research.v1'),{histories:{'US:AAPL':{...history(),currency:'USD'}},peers:[],events:[]});
 let page=loadPage('portfolio-research');page.onShow();
 for(const [key,value] of Object.entries({annual_eps:'2',multiple:'6',period:'FY2027',basis:'QA assumption'}))page.valuationInput({currentTarget:{dataset:{key}},detail:{value}});
 assert.equal(page.data.valuationRows.length,9);page.useValuation();assert.match(page.data.expectation,/年度EPS假设 2/);assert.equal(page.data.tab,3);
 page=loadPage('portfolio-research');page.onShow();assert.equal(page.data.valuation_annual_eps,'2');
 page.setData({target:'US:MSFT'});page.render();assert.equal(page.data.valuation_annual_eps,'');assert.equal(page.data.valuationNote,'');
});
