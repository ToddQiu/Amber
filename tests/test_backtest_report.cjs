const test=require('node:test'),assert=require('node:assert/strict');
const B=require('../src/quant_news_monitor/ui/backtest_core');
function sample(count=140,overrides={}){
  const points=[];let day=new Date('2025-01-01T00:00:00Z');
  while(points.length<count){
    if(![0,6].includes(day.getUTCDay())){const i=points.length,p=100+i*.12+Math.sin(i/5)*8;points.push({time:day.toISOString().slice(0,10),close:p,adjusted_close:p});}
    day.setUTCDate(day.getUTCDate()+1);
  }
  return {engine_version:B.VERSION,created_at:'2026-01-01T00:00:00Z',options:{...B.defaults,benchmark:'US:AAPL',strategy:'sma',fast:3,slow:8,...overrides},history:{source:'QA synthetic',currency:'USD',observed_at:'2026-01-01T00:00:00Z',points},records:[]};
}
const approx=(a,b)=>assert.ok(Math.abs(a-b)<1e-8,`${a} != ${b}`);
test('report preserves the original execution ledger, snapshot and schema version',()=>{
  const s=sample(),before=JSON.stringify(s),r=B.report(s);
  assert.deepEqual(r.result,B.run(s));assert.equal(JSON.stringify(s),before);
  assert.equal(r.result.engine_version,'stock-daily-v1');assert.equal(r.version,'stock-report-v1');
});
test('risk metrics reconcile with closed fills and daily equity',()=>{
  const r=B.report(sample()),daily=r.result.returns.slice(1),mean=daily.reduce((s,v)=>s+v,0)/daily.length;
  const sd=Math.sqrt(daily.reduce((s,v)=>s+(v-mean)**2,0)/(daily.length-1));
  approx(r.risk.annual_volatility,sd*Math.sqrt(252)*100);approx(r.risk.sharpe,mean/sd*Math.sqrt(252));
  const closed=r.result.fills.filter(r=>r.side==='sell'),wins=closed.filter(r=>r.pnl>0),losses=closed.filter(r=>r.pnl<0);
  if(losses.length)approx(r.risk.profit_factor,wins.reduce((s,r)=>s+r.pnl,0)/-losses.reduce((s,r)=>s+r.pnl,0));
  approx(r.risk.cost_pct,(r.result.metrics.fees+r.result.metrics.slippage)/r.result.metrics.capital*100);
});
test('empty, short and zero-volatility samples never manufacture ratios',()=>{
  const short=B.report(sample(10,{strategy:'sma',slow:30}));
  assert.equal(short.risk.sharpe,null);assert.equal(short.risk.annual_volatility,null);assert.equal(short.risk.profit_factor,null);
  assert.equal(short.periods.length,0);assert.ok(short.notes.some(t=>t.includes('没有成交')));
  const flat=sample(100,{strategy:'buy_hold',fee_bps:0,slippage_bps:0});flat.history.points.forEach(r=>{r.close=r.adjusted_close=100;});
  const r=B.report(flat);assert.equal(r.risk.annual_volatility,0);assert.equal(r.risk.sharpe,null);assert.equal(r.risk.average_win,null);assert.equal(r.risk.average_loss,null);
});
test('longest underwater duration and loss streak include unrecovered final periods',()=>{
  const s=sample(8,{strategy:'buy_hold',fee_bps:0,slippage_bps:0});
  s.history.points.forEach((r,i)=>{r.close=r.adjusted_close=[100,100,80,90,100,90,80,70][i];});
  const r=B.report(s);assert.equal(r.risk.underwater_bars,3);assert.equal(r.risk.max_losing_streak,1);
  assert.equal(r.risk.profit_factor,0);approx(r.risk.average_loss,-30000);
});
test('monthly compounded returns reproduce full strategy and benchmark return',()=>{
  const r=B.report(sample());
  approx((r.months.reduce((v,m)=>v*(1+m.net_return/100),1)-1)*100,r.result.metrics.net_return);
  approx((r.months.reduce((v,m)=>v*(1+m.benchmark_return/100),1)-1)*100,r.result.metrics.benchmark_return);
  assert.equal(r.months.reduce((n,m)=>n+m.samples,0),r.result.audit.samples);
});
test('missing benchmark stays missing in every report section',()=>{
  const r=B.report(sample(140,{benchmark:'HK:2800.HK'}));
  assert.ok(r.months.every(row=>row.benchmark_return===null));assert.ok(r.periods.every(row=>row.benchmark_return===null));
  assert.ok(r.notes.some(t=>t.includes('基准数据未通过')));
});
test('cost stress reruns with exact fee/slippage changes, keeps tax and original snapshot',()=>{
  const s=sample(140,{sell_tax_bps:12}),before=JSON.stringify(s),r=B.report(s);
  for(const row of r.stress){const expected=B.run({...s,options:{...s.options,fee_bps:s.options.fee_bps+row.extra_bps,slippage_bps:s.options.slippage_bps+row.extra_bps}});approx(row.net_return,expected.metrics.net_return);approx(row.max_drawdown,expected.metrics.max_drawdown);}
  assert.equal(JSON.stringify(s),before);
  assert.ok(B.report(sample(100,{fee_bps:1000})).stress[1].error);
});
test('chronological periods are nonoverlapping, use fixed parameters and restart cash',()=>{
  const s=sample(),r=B.report(s),[early,late]=r.periods;
  assert.equal(early.samples,98);assert.equal(late.samples,42);assert.ok(early.to<late.from);
  const expected=B.run({...s,options:{...s.options,start:late.from,end:late.to}});approx(late.net_return,expected.metrics.net_return);
  const revised=structuredClone(s);revised.history.points.slice(98).forEach(row=>{row.close=row.adjusted_close=500;});
  assert.deepEqual(B.report(revised).periods[0],early);
});
test('frozen signals and attention provenance remain intact under reports',()=>{
  const s=sample(140,{strategy:'frozen'});s.records=[{id:'frozen-1',target:'US:AAPL',direction:1,created_at:s.history.points[110].time+'T12:00:00Z'}];
  const report=B.report(s);assert.equal(report.periods[0].closed_trades,0);assert.ok(report.result.fills.every(row=>row.date>s.history.points[110].time));
  s.attention_model={version:'attention-v2'};assert.match(B.report(s).result.strategy_label,/热度规则重建/);
});
test('mini report is populated and saved inputs reproduce it',()=>{
  const {fixture,loadPage}=require('./mini_harness.cjs');fixture();
  wx.createSelectorQuery=()=>({in(){return this;},select(){return this;},boundingClientRect(){return this;},exec(){}});
  const page=loadPage('backtest');page.execute(sample());assert.equal(page.data.risk.length,6);assert.equal(page.data.periods.length,2);assert.equal(page.data.stress.length,3);
  const risk=structuredClone(page.data.risk);page.save();page.open();assert.deepEqual(page.data.risk,risk);
  page.toggle({currentTarget:{dataset:{key:'showMonths'}}});assert.equal(page.data.showMonths,true);
  page.input({currentTarget:{dataset:{key:'capital'}},detail:{value:'300000'}});assert.match(page.data.status,/上次回测/);
});
test('mini research hub links directly to the backtest page',()=>{
  const {fixture,loadPage}=require('./mini_harness.cjs'),{calls}=fixture();
  const research=loadPage('research');research.backtest();
  assert.ok(calls.some(([kind,options])=>kind==='navigate'&&options.url==='/pages/backtest/index'));
});
module.exports={sample};
