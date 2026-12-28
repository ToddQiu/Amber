const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const {fixture,loadPage}=require('./mini_harness.cjs');
const now=Date.parse('2026-10-22T20:00:00Z'),DAY=86400000;
function points(count=65){return Array.from({length:count},(_,i)=>({time:new Date(now-(count-i)*DAY).toISOString(),close:100+i+Math.sin(i),volume:1000+i}));}
// The archived mini-program predates the desktop disclosure rules. Both still
// use the same cash, valuation and concentration calculations.
const archivedMini=require('../legacy/miniprogram/services/portfolio_research_core');
for (const [name,core] of [['desktop',C],['archived mini-program',archivedMini]]) {
 test(name+' counts cash, combines lots and suspends concentration when a value is missing',()=>{
  const result=core.portfolio([{market:'US',symbol:'AAPL',name:'Apple',currency:'USD',sector:'Tech',value:80},{market:'US',symbol:'MSFT',value:20}],{cash_base:100,position_limit:35});
  assert.equal(result.complete,true);assert.equal(result.total,200);
  assert.equal(result.max,40);assert.equal(result.top5,50);assert.equal(result.cash,50);assert.equal(result.alerts.length,1);
  const lots=core.portfolio([{market:'US',symbol:'AAPL',value:30},{market:'US',symbol:'AAPL',value:50},{market:'US',symbol:'MSFT',value:20}],{cash_base:100});
  assert.equal(lots.max,40);assert.equal(lots.largest.length,2);assert.equal(lots.largest[0].value,80);
  const missing=core.portfolio([{market:'US',symbol:'AAPL',value:null},{market:'US',symbol:'MSFT',value:80}],{cash_base:100});
  assert.equal(missing.complete,false);assert.equal(missing.known,180);assert.equal(missing.missing,1);
  assert.equal(missing.max,null);assert.equal(missing.total,null);assert.equal(missing.top5,null);assert.deepEqual(missing.alerts,[]);
 });
}
test('returns align start AND end date; too few or constant samples have no correlation',()=>{
 const p=points();assert.ok(Math.abs(C.correlations({a:{points:p},b:{points:p}},now)[0].correlation-1)<1e-12);
 assert.equal(C.pearson(Array(30).fill(1),Array(30).fill(2)),null);
 assert.equal(C.correlations({a:{points:p.slice(0,10)},b:{points:p}},now)[0].correlation,null);
 const a=C.returns(p,now),b=C.returns(p.filter((_,i)=>i!==10),now);assert.equal([...a.keys()].filter(k=>b.has(k)).length,a.size-2);
});
test('7-day returns require 8 prices; future bars and cancelled events do not validate a freeze',()=>{
 assert.equal(C.retrospective({points:points(7)},now).return7,null);
 assert.ok(C.retrospective({points:points(8)},now).return7>0);
 const event={target:'US:AAPL',title:'Earnings',date:'2026-10-25',status:'cancelled',source_url:'https://apple.com',observed_at:new Date(now).toISOString()};
 assert.throws(()=>C.freeze('US:AAPL',{points:points()},[event],{direction:1},now));
 const frozen=C.freeze('US:AAPL',{points:points()},[{...event,status:'estimated'}],{direction:1,fee_bps:5,slippage_bps:5},now);
 assert.equal(frozen.created_at,new Date(now).toISOString());assert.equal(C.backtest([frozen],{'US:AAPL':{points:points()}},now).rows[0].status,'pending');
});
test('ETF lookthrough preserves raw weights, identifiers and negative cash across the disclosure cutoff',()=>{
 const positions=[{market:'US',symbol:'AAPL',name:'Apple',value:50},{market:'US',symbol:'IGV',value:100}];
 const funds={IGV:{as_of:'2026-10-01',holdings:[{key:'US:AAPL',name:'Apple Inc.',type:'stock',weight:10},{key:'CASH:USD',name:'Cash',type:'cash',weight:-1}]}};
 for (const [date,age,expired] of [['2026-10-15',14,false],['2026-10-16',15,true]]) {
  const result=C.lookthrough(positions,funds,{now:date,cash_base:0});
  assert.equal(result.overlaps[0].target,'US:AAPL');assert.equal(result.overlaps[0].value,60);
  assert.equal(result.rows.find(r=>r.type==='cash').value,-1);
  assert.equal(result.complete,false);
  assert.equal(result.dates[0].age_days,age);assert.equal(result.dates[0].expired,expired);
  assert.ok(result.unknown.some(message=>message.includes('披露权重合计 9.00%')));
  assert.equal(result.unknown.some(message=>message.includes('披露已过期')),expired);
 }
});
test('post dedup and imported observation time prevent retrospective backfill from becoming a tradable signal',()=>{
 const post={source:'News',title:'Same title',published_at:'2026-10-20T00:00:00Z',observed_at:'2026-10-21T00:00:00Z',url:'https://news.example/a'};
 assert.equal(C.dedupePosts([post,post,{...post,observed_at:'2027-01-01T00:00:00Z'}],now).length,1);
 const multi=[{...post,published_at:new Date(now-1000).toISOString(),market:'US',symbol:'MSFT'},{...post,published_at:new Date(now-1000).toISOString(),assessments:[{target:'US:AAPL'}]}];
 const sample=C.sampleAttention(multi,'US:AAPL',now)[0];assert.equal(sample.count,1);assert.equal(sample.total,1);
 const imported=C.validateImport({attention:[{target:'US:AAPL',platform:'X',date:'2026-09-01',count:1,total:100,source:'X',coverage:'fixed',source_url:'https://x.com/a',observed_at:'2000-01-01'}]},now);
 assert.equal(imported.attention[0].observed_at,new Date(now).toISOString());assert.ok(C.attentionPrice(imported.attention,'US:AAPL','X',{points:points()},now).every(r=>r.train===0&&r.test===0));
 assert.throws(()=>C.validateImport({attention:[{...imported.attention[0],count:101}]},now));
});
test('mini official names, currency changes and explicit historical cost conversion',()=>{
 fixture();const w=require('../legacy/miniprogram/services/workspace');
 const row=w.savePosition({name:'Orange',market:'US',symbol:'AAPL',currency:'USD',cost:780,cost_currency:'HKD',cost_fx_rate:1/7.8,cost_fx_date:'2026-10-01',quantity:2});
 assert.equal(row.name,'Apple Inc.');assert.ok(Math.abs(row.cost-100)<1e-9);assert.equal(row.original_cost,780);
 const editor=loadPage('editor',{kind:'position',id:row.id});assert.equal(editor.values.cost,780);assert.equal(editor.values.cost_currency,'HKD');assert.equal(editor.values.cost_fx_rate,1/7.8);editor.onUnload();
 w.saveAccount({base_currency:'USD',principal:1400,principal_currency:'CNY',cash:70,cash_currency:'CNY',USD:7});
 const portfolio=w.portfolio([{market:'US',symbol:'AAPL',price:120,currency:'USD',quote_status:'delayed'}]);assert.equal(portfolio.total,250);assert.equal(portfolio.loss_pct,-25);
 assert.throws(()=>w.savePosition({...row,id:'other',currency:'HKD'}),/币种/);
 const old=w.read();w.saveAccount({...old.account,base_currency:'CNY',USD:7});assert.equal(w.read().positions[0].cost,row.cost);assert.equal(w.read().account.principal,1400);
 const page=loadPage('portfolio-research');page.onShow();assert.ok(page.data.summary.length===4);assert.equal(page.data.lagBest,'样本不足，不能推断传导关系');page.onHide();
});

test('new public source parsers validate identity, timestamps and scanner metric columns',async()=>{
 fixture();const api=require('../legacy/miniprogram/services/api'),q=require('../legacy/miniprogram/services/public_quotes');
 const fields=Array(48).fill('');Object.assign(fields,{1:'Apple',2:'AAPL.OQ',3:'100',4:'99',30:'2026-01-02 16:00:00',46:'Apple Inc.'});
 const payload={code:0,data:{usAAPL:{qt:{usAAPL:fields}}}};assert.equal(q.parse(payload,'US','AAPL').price_time,'2026-01-02T21:00:00.000Z');
 assert.throws(()=>q.parse(payload,'US','MSFT'));fields[30]='2099-01-02 16:00:00';assert.throws(()=>q.parse(payload,'US','AAPL'));
 api.readSource=async(url,ttl,options)=>{assert.equal(options.body.columns.length,22);return {fetchedAt:new Date().toISOString(),data:{data:[{s:'NASDAQ:AAPL',d:['AAPL','Apple Inc.','Technology','Hardware',1000,20,1,0.5,100,1793655000,1.9,2,4,10,12,15,8,'USD','stock',['common'],true,30]}]}};};
 const rows=await require('../legacy/miniprogram/services/portfolio_research').peerMetrics([{symbol:'AAPL',exchange:'NASDAQ'}]);assert.equal(rows[0].pe.value,20);assert.equal(rows[0].eps_forecast,1.9);assert.match(rows[0].earnings_date,/^2026-/);
 assert.equal(rows[0].dividend_yield.value,1);assert.equal(rows[0].payout_ratio.value,30);assert.equal(rows[0].payout_ratio.provider_field,'dividend_payout_ratio_ttm');
 api.readSource=async(url,ttl,options)=>{assert.match(url,/\/china\/scan$/);assert.equal(options.body.filter[0].right,'Major Banks');assert.deepEqual(options.body.range,[0,16]);return {fetchedAt:new Date().toISOString(),data:{data:[{s:'SSE:601398',d:['601398','ICBC','Finance','Major Banks',1000,null,3,2,100,null,null,.6,2,10,12,15,null,'CNY','stock',['common'],true,null]}]}};};
 const banks=await require('../legacy/miniprogram/services/portfolio_research').peerMetrics([],'CN','Major Banks');assert.equal(banks[0].target,'CN:601398.SS');assert.equal(banks[0].market_cap.currency,'CNY');assert.equal(banks[0].pe,null);
});

test('mini native-currency sort remains valid without unrelated CNY rates',()=>{
 fixture();const w=require('../legacy/miniprogram/services/workspace');
 for(const [symbol,price] of [['AAPL',10],['MSFT',20]])w.savePosition({market:'US',symbol,currency:'USD',quantity:1,cost:5,manual_price:price,price_date:'2026-01-01'});
 w.saveAccount({base_currency:'USD',principal_currency:'USD',cash:0});
 const page=loadPage('portfolio');page.setData({sortIndex:1});page.render();assert.equal(page.data.rows[0].symbol,'MSFT');assert.equal(page.data.total,'30.00');
});
test('mini quote refresh is bounded parallel and renders incremental progress without dropping cached rows',async()=>{
 fixture();const w=require('../legacy/miniprogram/services/workspace'),q=require('../legacy/miniprogram/services/quotes');for(const symbol of ['AAPL','MSFT','NVDA','MU'])w.savePosition({market:'US',symbol,name:'Alias',currency:'USD',quantity:1,cost:1});
 let active=0,peak=0;q.refresh=async()=>{active++;peak=Math.max(peak,active);await new Promise(r=>setTimeout(r,5));active--;throw Error('synthetic offline');};q.refreshRates=async()=>{};
 const page=loadPage('portfolio');page.visible=true;await page.refresh();assert.equal(peak,3);assert.equal(page.data.loading,false);assert.equal(page.data.rows.length,4);assert.match(page.data.error,/synthetic offline/);
});

test('leaving research during refresh releases the spinner and rejects late UI writes',async()=>{
 fixture();const service=require('../legacy/miniprogram/services/portfolio_research'),page=loadPage('portfolio-research');let finish,valid;
 service.refresh=async(target,progress,active)=>{valid=active;await new Promise(r=>finish=r);};page.onShow();const pending=page.refresh();assert.equal(page.data.loading,true);page.onHide();page.onShow();assert.equal(page.data.loading,false);assert.equal(valid(),false);finish();await pending;assert.equal(page.data.loading,false);
});

test('industryExposure expands 3x leveraged ETFs and preserves unmapped holdings without losing value',()=>{
 const positions=[
  {market:'US',symbol:'SOXL',value:100},
  {market:'US',symbol:'INTC',value:50},
  {market:'US',symbol:'MP',value:50},
  {market:'HK',symbol:'0700.HK',value:100},
 ];
 const total=C.industryExposure(positions,{cash_base:100},{basis:'total'});
 assert.equal(total.nominalTotal,300);
 assert.equal(total.effectiveTotal,500);
 assert.equal(total.netAssets,400);
 const semi=total.rows.find(r=>r.name==='半导体');
 assert.deepEqual(semi.tickers,['SOXL (3x)','INTC']);
 assert.equal(semi.nominal,150);
 assert.equal(semi.effective,350);
 assert.ok(Math.abs(semi.nominalWeight-50)<1e-9);
 assert.ok(Math.abs(semi.effectiveWeight-70)<1e-9);
 assert.ok(Math.abs(semi.netWeight-87.5)<1e-9);
 assert.ok(Math.abs(semi.weightChange-20)<1e-9);
 const unmapped=total.rows.find(r=>r.name==='未分类');
 assert.deepEqual(unmapped.tickers,['HK:0700.HK']);
 assert.equal(unmapped.effective,100);
});
