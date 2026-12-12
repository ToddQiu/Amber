const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const {fixture,loadPage}=require('./mini_harness.cjs');
const now=Date.now(),at=new Date(now).toISOString(),DAY=86400000;
const metric=(value,extra={})=>({value,currency:'percent',basis:'QA TTM',as_of:at,period:'2026Q2',...extra});
const row=()=>({target:'US:AAPL',market:'US',symbol:'AAPL',name:'Apple Inc.',industry:'Hardware',currency:'USD',asset_type:'stock',observed_at:at,source:'QA',source_url:'https://www.apple.com/',dividend_yield:metric(3),payout_ratio:metric(30)});

test('yield and payout use independent fields, percent units and distinct definitions',()=>{
 const d=C.dividendDisclosure(row(),now);assert.equal(d.yieldInfo.text,'3.00%');assert.equal(d.payout.text,'30.00%');
 assert.match(C.dividendTerms.find(r=>r.term==='派息').meaning,/已宣告不等于已到账/);
 assert.match(C.dividendTerms.find(r=>r.term==='股息率').meaning,/股价/);
 assert.match(C.dividendTerms.find(r=>r.term.startsWith('派息率')).meaning,/每股收益/);
});
test('zero is preserved; missing payout is not inferred from yield and PE',()=>{
 assert.equal(C.dividendDisclosure({...row(),payout_ratio:metric(0)},now).payout.text,'0.00%');
 assert.equal(C.dividendDisclosure({...row(),payout_ratio:null,pe:metric(10)},now).payout.text,'未取得');
 assert.equal(C.dividendDisclosure({...row(),dividend_yield:null},now).yieldInfo.text,'未取得');
 assert.equal(C.dividendDisclosure({...row(),dividend_yield:null},now).payout.text,'30.00%');
});
test('nonpositive matching earnings and negative payout are not ordinary payout ratios',()=>{
 for(const value of [0,-10])assert.equal(C.dividendDisclosure({...row(),net_income:metric(value)},now).payout.text,'不适用');
 assert.equal(C.dividendDisclosure({...row(),net_income:metric(-10,{period:'2025Q2'})},now).payout.text,'30.00%');
 assert.equal(C.dividendDisclosure({...row(),payout_ratio:metric(-30)},now).payout.text,'不适用');
 const snapshot={...row(),payout_ratio:metric(30,{period:undefined,provider_field:'dividend_payout_ratio_ttm'}),net_income:metric(-10,{period:undefined,provider_field:'net_income_ttm'})};
 assert.equal(C.dividendDisclosure(snapshot,now).payout.text,'不适用');
});
test('over-100 payout is a review flag, not a forecast; stale, future and wrong units are explicit',()=>{
 const d=C.dividendDisclosure({...row(),payout_ratio:metric(120)},now);assert.equal(d.payout.text,'120.00%');assert.match(d.note,/不直接判定未来减派/);
 for(const patch of [{currency:'ratio'},{value:NaN},{as_of:new Date(now+DAY).toISOString()},{as_of:'bad'},{basis:''}])assert.equal(C.dividendDisclosure({...row(),payout_ratio:metric(30,patch)},now).payout.text,'资料无效');
 assert.match(C.dividendDisclosure({...row(),payout_ratio:metric(30,{as_of:new Date(now-15*DAY).toISOString()})},now).payout.basis,/超过14日/);
});
test('payout does not receive a higher-is-better score or narrative advantage',()=>{
 const a=row(),b={...row(),target:'US:MSFT',symbol:'MSFT',name:'Microsoft'};
 for(const r of [a,b])for(const [key,value] of Object.entries({pe:20,pb:2,revenue_growth:10,net_margin:10,leverage:1,volatility:20}))r[key]=metric(value,{basis:key});
 const score=()=>C.peerAnalysis(a.target,[a,b],now).candidates.map(r=>({score:r.score,coverage:r.coverage,evidence:r.evidence}));
 const before=score();b.payout_ratio=metric(500);assert.deepEqual(score(),before);
 for(const industry of ['Hardware','Major Banks','Software','Investment Managers','Other Metals/Minerals'])assert.equal(C.peerProfile(industry).weights.payout_ratio,undefined);
 assert.ok(!C.peerInsights(a.target,[a,b])[0].advantages.some(v=>v.includes('派息率')));
});
test('import validates payout provenance and the mini page uses the same disclosure',()=>{
 assert.throws(()=>C.validateImport({peers:[{...row(),payout_ratio:metric('30')}]},now));
 fixture();const service=require('../legacy/miniprogram/services/portfolio_research');service.read=()=>({histories:{},events:[],peers:[row()],imports:[],records:[],posts:[],errors:[]});
 const page=loadPage('portfolio-research');page.render();assert.equal(page.data.dividends[0].payout.text,'30.00%');assert.equal(page.data.dividends[0].yieldInfo.text,'3.00%');assert.equal(page.data.dividendTerms.length,4);page.onHide();
});
