const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const {fixture,loadPage}=require('./mini_harness.cjs');
const now=Date.now(),at=new Date(now).toISOString(),DAY=86400000;
function company(symbol,changes={},industry='Application Software'){
 const row={target:'US:'+symbol,symbol,name:symbol,market:'US',currency:'USD',asset_type:'stock',industry,sector:'Technology',observed_at:at,source:'QA',source_url:'https://example.com/'+symbol};
 const values={pe:20,pb:2,ps:4,roe:12,npl:1,net_margin:10,fcf_margin:10,revenue_growth:20,leverage:1,volatility:30,dividend_yield:2};
 for(const [key,value] of Object.entries({...values,...changes}))row[key]=value===null?null:{value,as_of:at,basis:key+' QA',currency:['pe','pb','ps','leverage'].includes(key)?'ratio':'percent',period:'2026H1'};
 return row;
}
const own=company('A');
const analyze=(rows,t=now)=>C.peerAnalysis('US:A',[own,...rows],t);
test('industry profiles separate brokers from commercial banks; weights sum to 100',()=>{
 for(const industry of ['Major Banks','Investment Banks/Brokers','Investment Managers','Application Software','Other Metals/Minerals','Hardware']){
  const profile=C.peerProfile(industry);assert.equal(Object.values(profile.weights).reduce((a,b)=>a+b,0),100);
 }
 assert.equal(C.peerProfile('Investment Banks/Brokers').name,'券商与资产管理');
 assert.ok(!C.peerProfile('Investment Managers').metrics.includes('npl'));
});
test('neutral equals 50, improved evidence is monotone, size gives no free points',()=>{
 const equal=company('B');equal.market_cap={value:1e30};
 const better=company('C',{ps:2,pe:10,revenue_growth:30,net_margin:20});
 const result=analyze([equal,better]);assert.equal(result.candidates[0].target,'US:C');
 assert.equal(result.candidates[1].score,50);assert.ok(result.candidates[0].score>50);
 const expected=50+.5*(15*.5+10*.5+25/3+10*.5);
 assert.ok(Math.abs(result.candidates[0].score-expected)<1e-9);
 assert.ok(result.candidates[0].interval.every(x=>Math.abs(x-expected)<1e-9));
});
test('missing data never yields 50 or an invented full score; ties have equal rank',()=>{
 const sparse=company('Z',{ps:null,pe:null,revenue_growth:null,net_margin:null,fcf_margin:null});
 const result=analyze([company('B'),company('C'),sparse]);
 assert.equal(result.candidates[0].rank,1);assert.equal(result.candidates[1].rank,1);
 assert.equal(result.candidates[2].score,null);assert.equal(result.candidates[2].rank,null);
});
test('ranking uses one common basket and never reallocates missing weight',()=>{
 const result=analyze([company('B',{fcf_margin:null,ps:2}),company('C',{volatility:null,ps:2})]);
 assert.equal(result.commonCoverage,70);assert.equal(result.ranked,2);
 assert.equal(result.candidates[0].score,53.75);assert.equal(result.candidates[1].score,53.75);
 assert.equal(result.candidates[0].interval[0],38.75);
 const noCommon=analyze([company('B',{pe:null,ps:null,fcf_margin:null,pb:2}),company('C',{net_margin:null,revenue_growth:null,leverage:null})]);
 assert.ok(noCommon.candidates.filter(r=>r.score!==null).every(r=>r.coverage>=60));
});
test('same-market industry, currency and stock type are hard gates, including own ETF',()=>{
 const result=analyze([{...company('B'),asset_type:'etf'},{...company('C'),currency:'HKD'},{...company('D'),industry:'Major Banks'},{...company('E'),market:'CN'}]);
 assert.equal(result.candidates.length,0);assert.equal(result.excluded.length,4);
 assert.equal(C.peerAnalysis(own.target,[{...own,asset_type:'etn'},company('B')]).candidates.length,0);
 assert.equal(C.peers(own.target,[{...own,asset_type:'etf'},company('B')]).length,0);
});
test('future, stale, mixed-period and unknown-basis evidence is excluded',()=>{
 const b=company('B');b.ps.period='2025H1';b.pe.as_of=new Date(now+DAY).toISOString();
 b.revenue_growth.as_of=new Date(now-15*DAY).toISOString();b.fcf_margin.basis='different';
 const result=analyze([b]).candidates[0];assert.equal(result.score,null);
 assert.ok(result.evidence.filter(e=>['ps','pe','revenue_growth','fcf_margin'].includes(e.metric)).every(e=>!e.valid));
 const future={...b,observed_at:new Date(now+DAY).toISOString()};
 assert.equal(analyze([company('B'),future]).candidates[0].score,50);
});
test('snapshot scores are explicitly discounted; no period is fabricated',()=>{
 const a=company('A'),b=company('B',{ps:2});
 for(const row of [a,b])for(const [key,m] of Object.entries(row))if(m&&typeof m==='object'){
  delete m.period;m.date_kind='provider_snapshot';m.provider_field=key;
 }
 const result=C.peerAnalysis(a.target,[a,b],now),r=result.candidates[0];
 assert.equal(r.snapshotOnly,true);assert.equal(r.score,50+.5*15*.65*.5);
 assert.ok(r.interval[1]-r.interval[0]>30);assert.match(r.reason,/快照初筛/);
 assert.equal(r.evidence.find(e=>e.metric==='volatility').valid,false);
});

test('judgment boundaries identify verified periods, missing sides and source provenance',()=>{
 const a=company('A',{},'Hardware'),b=company('B',{},'Hardware');
 for(const row of [a,b]){
  row.revenue_growth.period='2026-01-01/2026-09-30';
  row.revenue_growth.filing_date='2026-10-30';
  row.revenue_growth.source='财报';row.revenue_growth.source_url='https://example.com/filing';
  row.leverage.label='负债/权益（含非付息负债）';
  delete row.pe.period;row.pe.date_kind='provider_snapshot';row.pe.provider_field='price_earnings_ttm';
 }
 b.volatility=null;
 const r=C.peerAnalysis(a.target,[a,b],now).candidates[0],e=r.evidence.find(e=>e.metric==='revenue_growth');
 assert.match(r.reason,/2026-01-01\/2026-09-30/);
 assert.deepEqual(r.boundary.snapshots,['PE']);
 assert.ok(r.boundary.missing.some(s=>s.includes('年化波动率：候选公司缺少有效数值')));
 assert.equal(e.currentFiledAt,'2026-10-30');assert.equal(e.candidateSourceUrl,'https://example.com/filing');
 assert.equal(r.evidence.find(e=>e.metric==='leverage').label,'负债/权益（含非付息负债）');
 assert.equal(r.evidence.find(e=>e.metric==='pe').reliability,.65);
});

test('different or future report periods never become verified boundaries',()=>{
 const a=company('A'),b=company('B');
 a.revenue_growth.period='2026-01-01/2026-09-30';b.revenue_growth.period='2026-01-01/2026-06-30';
 a.fcf_margin.period=b.fcf_margin.period='2099-01-01/2099-12-31';
 const r=C.peerAnalysis(a.target,[a,b],now).candidates[0];
 assert.ok(r.boundary.missing.some(s=>s.includes('2026-06-30')&&s.includes('2026-09-30')));
 assert.ok(r.boundary.missing.some(s=>s.includes('未来')));
 assert.ok(r.boundary.verified.every(s=>!s.includes('2099')));
 for(const bad of ['unknown','2026-02-30','2026-09-30/2026-01-01']){
  a.revenue_growth.period=b.revenue_growth.period=bad;
  const e=C.peerAnalysis(a.target,[a,b],now).candidates[0].evidence.find(e=>e.metric==='revenue_growth');
  assert.equal(e.valid,false);assert.match(e.reason,/无效/);
 }
});

test('verified exchange holiday gaps restore 60-return volatility without accepting unverified long gaps',()=>{
 const a=company('A',{},'Hardware'),points=[];
 for(let at=Date.parse('2026-08-01');at<=Date.parse('2026-11-27');at+=DAY){
  const dt=new Date(at),day=dt.toISOString().slice(0,10);
  if([0,6].includes(dt.getUTCDay())||day>'2026-09-30'&&day<'2026-10-08')continue;
  const close=100+points.length*.1+Math.sin(points.length);
  points.push({time:day,close,adjusted_close:close});
 }
 const history={points:points.slice(-61),source:'Verified daily prices',source_url:'https://example.com/adjusted-prices',verified_session_gaps:['2026-09-30/2026-10-08']};
 delete a.volatility;
 const valid=C.researchMetrics([a],{[a.target]:history},now)[0];
 assert.ok(Number.isFinite(valid.volatility.value));assert.match(valid.volatility.basis,/60个复权/);
 assert.equal(valid.volatility.source,'Verified daily prices');assert.equal(valid.volatility.source_url,history.source_url);
 assert.equal(C.researchMetrics([a],{[a.target]:{...history,verified_session_gaps:[]}},now)[0].volatility,null);
 assert.equal(C.researchMetrics([a],{[a.target]:{...history,verified_session_gaps:['2026-09-29/2026-10-08']}},now)[0].volatility,null);
});
test('negative PE and negative equity are not rewarded; extreme data stays bounded',()=>{
 const result=analyze([company('B',{pe:-10,leverage:-1,net_margin:-20}),company('C',{revenue_growth:1e100})]);
 const b=result.candidates.find(r=>r.symbol==='B');assert.ok(b.evidence.filter(e=>['pe','leverage'].includes(e.metric)).every(e=>!e.valid));
 assert.ok(result.candidates.every(r=>r.score===null||r.score>=0&&r.score<=100));
 const a=company('A',{},'Major Banks'),bad=company('B',{pb:-1,roe:99},'Major Banks');
 assert.equal(C.peerAnalysis(a.target,[a,bad],now).candidates[0].evidence.find(e=>e.metric==='roe').valid,false);
});
test('leave-one-out detects dependence on one factor and is deterministic',()=>{
 const rows=[company('B',{revenue_growth:40,ps:5}),company('C',{ps:3})];
 const before=JSON.stringify(rows),result=analyze(rows);assert.match(result.stability,/排序敏感/);
 assert.deepEqual(analyze(rows.slice().reverse()),result);
 assert.equal(JSON.stringify(rows),before);
});
test('source failures, sparse baskets and reporting mismatch explain non-ranking',()=>{
 const a=company('B',{revenue_growth:null,leverage:null}),b=company('C',{ps:null,fcf_margin:null});
 const result=analyze([a,b]);assert.equal(result.ranked,1);assert.match(result.candidates.find(r=>r.score===null).reason,/统一指标/);
 const invalid=company('D');invalid.source_url='javascript:alert(1)';assert.match(analyze([invalid]).excluded[0].reason,/来源/);
});
test('largest comparable group is selected by coverage, not by attractive scores',()=>{
 const industry='Investment Banks/Brokers',a=company('A',{},industry),b=company('B',{pb:null},industry),c=company('C',{pb:null},industry),d=company('D',{pe:null},industry);
 const run=rows=>C.peerAnalysis(a.target,[a,...rows],now),first=run([b,c,d]);
 assert.equal(first.ranked,2);assert.equal(first.commonCoverage,90);assert.equal(first.candidates.find(r=>r.symbol==='D').score,null);
 const excellent={...d,roe:{...d.roe,value:1000}};
 assert.equal(run([excellent,c,b]).candidates.find(r=>r.symbol==='D').score,null);
 assert.deepEqual(first.commonMetrics,run([d,c,b]).commonMetrics);
});
test('mini exposes the same engine and disclosure control without network or private writes',()=>{
 const {storage}=fixture(),books=require('../legacy/miniprogram/services/portfolio_books');
 storage.set(books.key('signal.portfolio-research.v1'),{histories:{},events:[],peers:[own,company('B',{ps:2})],records:[],imports:[]});
 const page=loadPage('portfolio-research');page.data.target=own.target;page.render();
 assert.equal(page.data.peerEngine.ranked,1);assert.match(page.data.peerEngine.candidates[0].scoreText,/100/);
 const event={currentTarget:{dataset:{target:'US:B'}}};page.togglePeer(event);assert.equal(page.data.expandedPeer,'US:B');page.togglePeer(event);assert.equal(page.data.expandedPeer,'');
});
