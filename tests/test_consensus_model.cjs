const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const {fixture,loadPage}=require('./mini_harness.cjs');
const now=Date.parse('2026-10-23T00:00:00Z'),at=new Date(now).toISOString(),DAY=86400000;
const annual=(patch={})=>({fiscalEnd:'Jun 2027',consensusEPSForecast:10,highEPSForecast:12,lowEPSForecast:8,noOfEstimates:20,up:4,down:1,...patch});
const payload=(rows=[annual()])=>({data:{symbol:'msft',yearlyForecast:{asOf:null,rows},quarterlyForecast:{rows:[annual({consensusEPSForecast:999})]}}});
const snap=(rows)=>({...C.consensusSnapshot(payload(),'US:MSFT',at),annual:payload(rows).data.yearlyForecast});
const outlook={price:200,priceDate:new Date(now-DAY).toISOString(),currency:'USD',priceSource:'QA'};
const run=(s=snap(),o=outlook,options={confirmedUnit:true})=>C.consensusModel('US:MSFT',s,o,options,now);
test('annual consensus preserves fiscal month and never annualizes quarterly EPS',()=>{
 const m=run();assert.equal(m.selected.eps,10);assert.equal(m.selected.period,'2027-06');assert.equal(m.selected.samples,20);
 assert.equal(m.sourceAsOf,'来源未注明');assert.equal(m.forwardPE,20);assert.equal(m.dispersion,40);
 assert.match(m.unitNote,/未单列预测币种/);assert.match(m.note,/不是置信区间/);
});
test('reverse model uses independent PE scenarios with the correct sign and unit',()=>{
 const m=run(),at10=m.grid.find(r=>r.multiple===10),at20=m.grid.find(r=>r.multiple===20);
 assert.equal(m.grid.length,6);assert.equal(at10.required,20);assert.equal(at10.gap,100);assert.equal(at10.value,100);assert.equal(at10.change,-50);
 assert.equal(at20.gap,0);assert.equal(at20.low,160);assert.equal(at20.high,240);
 assert.equal(run(snap(),{...outlook,price:300}).grid.find(r=>r.multiple===10).gap,200);
 assert.equal(run(snap(),{...outlook,price:300}).grid.find(r=>r.multiple===10).multiple,10);
});
test('currency and per-share confirmation cannot be inferred from listing market',()=>{
 assert.equal(run(snap(),outlook,{}).grid.length,0);assert.match(run(snap(),outlook,{}).reason,/先核对/);
 assert.equal(run(snap(),{...outlook,currency:''}).grid.length,0);
 assert.equal(C.consensusModel('HK:0700.HK',snap(),outlook,{confirmedUnit:true},now).grid.length,0);
 assert.equal(C.consensusModel('US:AAPL',snap(),outlook,{confirmedUnit:true},now).selected,null);
});
test('missing, zero, negative, single estimate and non-finite values fail closed',()=>{
 for(const patch of [{consensusEPSForecast:null},{consensusEPSForecast:0},{consensusEPSForecast:-1},{consensusEPSForecast:true},{noOfEstimates:1},{noOfEstimates:null},{consensusEPSForecast:1e308}])assert.equal(run(snap([annual(patch)])).grid.length,0,JSON.stringify(patch));
 const invalidRange=run(snap([annual({highEPSForecast:5})]));assert.equal(invalidRange.dispersion,null);assert.ok(invalidRange.grid.every(r=>r.low===null&&r.high===null));
 const negativeLow=run(snap([annual({lowEPSForecast:-1})]));assert.ok(negativeLow.grid.every(r=>r.low===null));assert.match(negativeLow.reason,/低端EPS非正/);
});
test('stale snapshots, old prices, expired or duplicate fiscal periods are not fresh forecasts',()=>{
 for(const time of [now-8*DAY,now+DAY])assert.equal(run({...snap(),observed_at:new Date(time).toISOString()}).grid.length,0);
 assert.match(run({...snap(),annual:{...snap().annual,asOf:new Date(now-8*DAY).toISOString()}}).reason,/旧预期变新/);
 assert.equal(run(snap(),{...outlook,priceDate:new Date(now-8*DAY).toISOString()}).grid.length,0);
 assert.equal(run(snap([annual({fiscalEnd:'Jun 2026'})])).grid.length,0);
 assert.match(run(snap([annual(),annual()])).reason,/重复/);
 assert.equal(run(snap([annual({fiscalEnd:'Q1 2027'})])).selected,null);
 assert.equal(run(snap(),outlook,{confirmedUnit:true,period:'2099-06'}).selected,null);
});
test('strict source envelope rejects wrong symbols and nonannual payloads',()=>{
 assert.throws(()=>C.consensusSnapshot(payload(),'US:AAPL',at));
 assert.throws(()=>C.consensusSnapshot({data:{symbol:'MSFT',quarterlyForecast:payload().data.quarterlyForecast}},'US:MSFT',at));
 assert.throws(()=>C.consensusSnapshot(payload(Array(9).fill(annual())),'US:MSFT',at));
 assert.throws(()=>C.consensusSnapshot(payload([{}]),'US:MSFT',at));
});
test('mini auto-loads without overwriting manual assumptions, resets confirmation on new evidence',()=>{
 fixture();wx.pageScrollTo=()=>{};const service=require('../legacy/miniprogram/services/portfolio_research');let current=snap();current.observed_at=new Date().toISOString();
 const data={histories:{'US:MSFT':{...outlook,points:[{time:new Date(Date.now()-DAY).toISOString(),close:200}]}},consensus:{'US:MSFT':current},events:[],peers:[],imports:[],records:[],posts:[],errors:[]};
 service.read=()=>data;const page=loadPage('portfolio-research');page.setData({target:'US:MSFT'});page.render();
 page.setData({valuation_multiple:'25',valuation_annual_eps:'99',valuation_period:'FY2028',valuation_basis:'manual'});page.render();
 assert.equal(page.data.valuation_annual_eps,'99');assert.equal(page.data.consensus.grid.length,0);
 page.consensusUnit({detail:{value:true}});assert.equal(page.data.consensus.grid.length,6);
 page.consensusAssumption();assert.equal(page.data.valuation_annual_eps,'10');assert.equal(page.data.valuation_multiple,'25');assert.equal(page.data.valuation_period,'FY 2027-06');
 page.consensusDraft();assert.match(page.data.expectation,/年度一致预期EPS 10/);assert.equal(page.data.tab,3);
 const frozenText=page.data.expectation;data.consensus['US:MSFT']={...current,observed_at:new Date(Date.now()-1000).toISOString()};page.render();
 assert.equal(page.data.consensusConfirmed,false);assert.equal(page.data.consensus.grid.length,0);assert.equal(page.data.expectation,frozenText);page.onHide();
});
test('mini source refresh fetches only selected symbol and keeps old consensus on failure',async()=>{
 fixture();const api=require('../legacy/miniprogram/services/api'),quotes=require('../legacy/miniprogram/services/quotes'),service=require('../legacy/miniprogram/services/portfolio_research');
 assert.ok(require('../legacy/miniprogram/services/direct').DOMAINS.includes('https://api.nasdaq.com'));
 let calls=0,fail=false;api.readSource=async url=>{if(!url.includes('api.nasdaq.com'))throw Error('QA other source offline');calls++;assert.ok(url.endsWith('/MSFT/earnings-forecast'));if(fail)throw Error('QA offline');return {data:payload(),fetchedAt:new Date().toISOString()};};
 quotes.chart=async()=>({source:'QA',currency:'USD',points:[{time:new Date(Date.now()-DAY).toISOString(),close:200}]});api.news=()=>[];
 await service.refresh('US:MSFT');const first=service.read().consensus['US:MSFT'];assert.equal(first.annual.rows[0].consensusEPSForecast,10);
 fail=true;await service.refresh('US:MSFT');assert.deepEqual(service.read().consensus['US:MSFT'],first);assert.equal(calls,2);assert.ok(service.read().errors.some(s=>s.includes('年度一致预期未更新')));
});
