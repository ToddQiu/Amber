const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core'),B=require('../src/quant_news_monitor/ui/backtest_core');
const DAY=86400000,now=Date.parse('2026-10-22T20:00:00Z');
function sample(i,platform='news',count=20){const at=now-(250-i)*DAY;return {target:'US:AAPL',platform,date:new Date(at).toISOString().slice(0,10),observed_at:new Date(at).toISOString(),count,total:100,source:platform,coverage:'fixed',source_url:'https://example.org',closed:true,complete:true};}
function rows(){return Array.from({length:240},(_,i)=>sample(i,'news',i%17<2?85:10+i%13));}
function history(){return {currency:'USD',source:'synthetic QA',points:Array.from({length:250},(_,i)=>({time:sample(i).date,close:100+i/5+3*Math.sin(i),adjusted_close:100+i/5+3*Math.sin(i)}))};}
test('sparse, incomplete and late-received histories cannot become valid signals',()=>{
 for(const bad of [{total:2,count:1},{complete:false},{closed:false},{observed_at:new Date(now).toISOString()}]){
  const series=C.attention(rows().map(r=>({...r,...bad})),'US:AAPL',now).news;
  assert.ok(series.every(r=>r.z===null));
 }
 assert.deepEqual(C.attention([],'US:AAPL',now),{});
 assert.deepEqual(C.attention(rows().map(r=>({...r,date:r.date+'T12:00:00Z'})),'US:AAPL',now),{});
 assert.deepEqual(C.attention(rows().map(r=>({...r,observed_at:r.date})),'US:AAPL',now),{});
});
test('shrinkage uses prior data; sparse noise and body duplicates do not create heat',()=>{
 const data=rows(),points=C.attention(data,'US:AAPL',now).news;
 const r=points[100];assert.ok(r.smoothed<r.share&&r.smoothed>0||r.smoothed>r.share&&r.smoothed<1);
 const prefix=C.attention(data.slice(0,101),'US:AAPL',now).news;
 assert.deepEqual(points[100],prefix[100]);
 assert.equal(C.dedupePosts([{text:'same text',platform:'X',url:'https://x.com/1',published_at:sample(1).observed_at,observed_at:sample(2).observed_at},{text:'same text',platform:'X',url:'https://x.com/2',published_at:sample(1).observed_at,observed_at:sample(2).observed_at}],now).length,1);
});
test('a revision cannot replace the first sealed input used by past signals',()=>{
 const data=rows(),before=C.attention(data,'US:AAPL',now).news;
 const revised={...data[100],count:99,observed_at:sample(102).observed_at};
 assert.deepEqual(C.attention([revised,...data],'US:AAPL',now).news,before);
});
test('coverage changes require a new baseline; synchronous attention is not propagation',()=>{
 const data=rows();data[100].cohort='changed';assert.equal(C.attention(data,'US:AAPL',now).news[100].z,null);
 const both=rows().flatMap(r=>[r,{...r,platform:'social',source:'social'}]);
 const p=C.propagation(both,'US:AAPL','news','social',now);assert.equal(p.qualified,false);assert.ok(p.zeroCorrelation>.999);
 assert.equal(C.propagation(both,'US:AAPL','news','missing',now).qualified,false);
});
test('training chooses a real synthetic lag; held-out reversal fails',()=>{
 let seed=13;const counts=Array.from({length:250},()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return 10+seed%70;});
 const both=Array.from({length:240},(_,i)=>[sample(i,'news',counts[i]),sample(i,'social',counts[Math.max(0,i-2)])]).flat();
 const p=C.propagation(both,'US:AAPL','news','social',now);assert.equal(p.best.lag,2);assert.equal(p.qualified,true);
 const revised=both.map(r=>r.platform==='social'&&Date.parse(r.date)>Date.parse(sample(175).date)?{...r,count:100-r.count}:r);
 const fail=C.propagation(revised,'US:AAPL','news','social',now);assert.equal(fail.best.lag,p.best.lag);assert.equal(fail.qualified,false);
});
test('backtest compares two versions on identical holdout dates, charges costs and replays inputs',()=>{
 const r=C.attentionBacktest(rows(),'US:AAPL','news',history(),B,{fee_bps:10,slippage_bps:10},now);
 assert.equal(r.runs.length,2,r.status);assert.equal(r.runs[0].result.audit.from,r.runs[1].result.audit.from);
 for(const run of r.runs){assert.match(run.result.strategy_label,/重建/);assert.equal(run.snapshot.attention_model.origin,'historical_rule_reconstruction');assert.deepEqual(B.run(JSON.parse(JSON.stringify(run.snapshot))),run.result);assert.ok(run.result.metrics.fees>0);assert.ok(run.result.metrics.slippage>0);
  assert.ok(run.result.fills.every(f=>!f.signal_date||f.date>f.signal_date));
 }
 const zero=C.attentionBacktest(rows(),'US:AAPL','news',history(),B,{fee_bps:0,slippage_bps:0},now);
 assert.ok(r.runs[1].result.metrics.net_return<zero.runs[1].result.metrics.net_return);
 assert.equal(C.attentionBacktest(rows().slice(0,30),'US:AAPL','news',history(),B,{},now).runs.length,0);
});
test('future prices never enter the holdout and missing adjustments stop comparisons',()=>{
 const h=history();h.points[1].adjusted_close=null;
 assert.match(C.attentionBacktest(rows(),'US:AAPL','news',h,B,{},now).status,/暂停/);
 assert.equal(C.attentionBacktest(rows(),'US:AAPL','news',history(),B,{fee_bps:-1},now).runs.length,0);
});
test('mini renders algorithm diagnostics and refuses to archive missing samples',()=>{
 const {fixture,loadPage}=require('./mini_harness.cjs');fixture();const p=loadPage('portfolio-research');p.onShow();
 assert.match(p.data.heatStatus,/90/);assert.equal(p.data.heatRows.length,0);p.saveHeat();assert.match(p.data.heatSaved,/先/);p.onHide();
});
test('mini saves both reconstructed versions privately, and changing costs invalidates them',()=>{
 const {fixture,loadPage}=require('./mini_harness.cjs'),{storage}=fixture();
 const books=require('../legacy/miniprogram/services/portfolio_books'),w=require('../legacy/miniprogram/services/workspace');
 storage.set(books.key('signal.portfolio-research.v1'),{target:'US:AAPL',attention:rows(),histories:{'US:AAPL':history()},events:[],peers:[]});
 const p=loadPage('portfolio-research');p.setData({from:'news'});p.onShow();assert.equal(p.data.heatRows.length,2,p.data.heatStatus);
 const before=JSON.stringify(w.read().positions);p.saveHeat();assert.match(p.data.heatSaved,/已保存/);
 const archives=w.read().inputs.filter(r=>r.archive_kind==='backtest');assert.equal(archives.length,2);assert.ok(archives.every(r=>r.payload.snapshot.attention_model));
 assert.equal(JSON.stringify(w.read().positions),before);p.heatInput({currentTarget:{dataset:{key:'heatFee'}},detail:{value:'10'}});assert.equal(p.data.heatRows.length,0);p.onHide();
});
