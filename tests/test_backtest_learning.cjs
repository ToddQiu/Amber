const test=require('node:test'),assert=require('node:assert/strict');
const B=require('../src/quant_news_monitor/ui/backtest_core.js');
const L=require('../src/quant_news_monitor/ui/backtest_learning.js');
const fs=require('node:fs'),path=require('node:path');
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-8,`${a} != ${b}`);

test('tutorial example reconciles signals, fills, equity and drawdown',()=>{
  const s=L.demo(),before=JSON.stringify(s),r=B.report(s).result;
  near(r.metrics.final_equity,90000);near(r.metrics.net_return,-10);near(r.metrics.max_drawdown,-100*2/11);
  assert.equal(r.metrics.closed_trades,1);assert.equal(r.metrics.win_rate,0);assert.equal(r.metrics.annual_return,null);
  assert.deepEqual(r.fills.map(x=>[x.date,x.signal_date,x.side]),[['2025-01-07','2025-01-06','buy'],['2025-01-09',null,'sell']]);
  near(r.fills[0].units,1000);assert.equal(JSON.stringify(s),before);assert.match(s.history.source,/教学.*非真实行情/);
});
test('preflight surfaces actual requested coverage without altering execution',()=>{
  const s=L.demo();s.options.start='2024-01-01';s.options.end='2025-01-10';
  const c=L.preflight(s);assert.equal(c.ready,true);assert.equal(c.from,'2025-01-06');assert.equal(c.to,'2025-01-09');assert.equal(c.samples,4);
  assert.ok(c.warnings.some(t=>t.includes('开始日期早于')));assert.ok(c.warnings.some(t=>t.includes('结束日期超出')));
});
test('preflight explains warmup and no fills instead of claiming success',()=>{
  const s=L.demo();s.options.strategy='sma';const c=L.preflight(s);
  assert.equal(c.ready,true);assert.equal(c.required,29);assert.equal(c.warmup,0);
  assert.ok(c.warnings.some(t=>t.includes('预热')));assert.ok(c.warnings.some(t=>t.includes('不会产生')));
});
test('preflight blocks invalid prices, duplicate and incomplete candles',()=>{
  for(const mutate of [s=>delete s.history.points[0].adjusted_close,s=>s.history.points[1].time=s.history.points[0].time,s=>s.history.points[3].time='2025-01-10']){
    const s=L.demo();mutate(s);assert.equal(L.preflight(s).ready,false);
  }
});
test('benchmark failure and cached history are explicit, not zero performance',()=>{
  const s=L.demo();s.options.benchmark='US:SPY';s.history.retained_from_cache=true;
  const c=L.preflight(s);assert.equal(c.ready,true);assert.ok(c.warnings.some(t=>t.includes('基准比较暂停')));assert.ok(c.warnings.some(t=>t.includes('保留历史')));
  assert.equal(B.run(s).metrics.benchmark_return,null);
});
test('frozen records cannot be retroactively applied to old prices',()=>{
  const s=L.demo();s.options.strategy='frozen';assert.equal(L.preflight(s).ready,false);
  s.records=[{target:'US:DEMO',created_at:'2025-01-10T01:00:00Z',direction:1}];
  assert.equal(B.run(s).fills.length,0);assert.ok(L.preflight(s).warnings.some(t=>t.includes('不会产生')));
});
test('retained benchmark provenance remains visible after replay',()=>{
  const s=L.demo();s.options.benchmark='US:SPY';s.benchmark_history={...s.history,retained_from_cache:true};
  assert.ok(L.preflight(s).warnings.some(t=>t.includes('基准使用上次保留历史')));
  assert.equal(L.preflight(s).ready,true);
});
test('help covers every input and retains clear model limitations',()=>{
  for(const key of Object.keys(B.defaults))assert.ok(L.help[key]?.[1],key);
  assert.match(L.rules,/不是独立样本外|不能称作样本外/);assert.match(L.rules,/下一条实际存在的日线收盘/);
  assert.match(L.tutorial,/期末9万美元.*-10%.*-18.18%/);assert.match(L.help.hold_days[1],/自然日/);
});
test('desktop and mini execution kernels remain identical',()=>{
  assert.equal(fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/backtest_core.js'),'utf8'),fs.readFileSync(path.join(__dirname,'../legacy/miniprogram/services/backtest_core.js'),'utf8'));
});
test('standalone backtest navigation follows research and old workspace stays reachable',()=>{
  const html=fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/index.html'),'utf8');
  assert.ok(html.indexOf('id="nav-backtest"')>html.indexOf('id="nav-research"'));
  assert.equal((html.match(/id="research-backtest-panel"/g)||[]).length,1);
  const researchNav=html.split('id="research-tabs"')[1].split('</details>')[0];assert.doesNotMatch(researchNav,/data-tab="backtest"/);
  for(const tab of ['workbench','tutorial','rules'])assert.ok(html.includes(`data-backtest-tab="${tab}"`));
});

test('plain-language reading matches money, drawdown, and teaching limitations',()=>{
  const s=L.demo(),report=B.report(s),before=JSON.stringify({s,report}),reading=L.readout(report,s);
  assert.match(reading.items[0].text,/100,000 USD.*90,000 USD.*亏损 10,000 USD.*-10%/);
  assert.match(reading.items[1].text,/18.18%.*不是相对本金/);
  assert.ok(reading.checks.some(t=>t.includes('合成行情')));
  assert.equal(JSON.stringify({s,report}),before);
  for(const item of reading.items)assert.ok(L.help[item.help]);
});

test('missing benchmark, no fills and retained data are not turned into positive conclusions',()=>{
  const s=L.demo();s.options.strategy='sma';s.options.benchmark='US:SPY';s.history.retained_from_cache=true;
  const reading=L.readout(B.report(s),s);
  assert.match(reading.items[2].text,/缺失不是0收益/);
  assert.ok(reading.checks.some(t=>t.includes('没有成交')));
  assert.ok(reading.checks.some(t=>t.includes('保留历史')));
  s.options.benchmark='';assert.match(L.readout(B.report(s),s).items[2].text,/没有设置基准/);
});

test('relative outperformance while losing is explicitly called a loss',()=>{
  const s=L.demo();s.options.benchmark='US:SPY';s.benchmark_history=structuredClone(s.history);
  s.benchmark_history.points[3].close=80;s.benchmark_history.points[3].adjusted_close=80;
  const text=L.readout(B.report(s),s).items[2].text;
  assert.match(text,/多 10 个百分点/);assert.match(text,/虽然少亏，策略本身仍亏损/);
});

test('same-snapshot comparison is deterministic, fixed-order and keeps all shared assumptions',()=>{
  const s=L.demo();Object.assign(s.options,{fee_bps:8,slippage_bps:7,sell_tax_bps:2,allocation:40,stop_loss:5,liquidate:false});
  const before=JSON.stringify(s),rows=L.compareStrategies(s);
  assert.deepEqual(rows.map(r=>r.strategy),['buy_hold','sma','breakout']);
  for(const row of rows){
    assert.ok(!row.error);assert.equal(row.from,'2025-01-06');assert.equal(row.to,'2025-01-09');
    assert.deepEqual(row.options,{...s.options,strategy:row.strategy});
    assert.deepEqual(row.metrics,B.run({...s,options:{...s.options,strategy:row.strategy}}).metrics);
  }
  assert.ok(rows[1].notes.some(t=>t.includes('无成交')));
  assert.ok(rows[1].notes.some(t=>t.includes('预热不足')));
  assert.deepEqual(L.compareStrategies(s),rows);assert.equal(JSON.stringify(s),before);
});

test('invalid comparison rule is reported per row and never replaced with defaults',()=>{
  const s=L.demo();s.options.fast=40;s.options.slow=30;
  const rows=L.compareStrategies(s);assert.match(rows[1].error,/短均线/);
  assert.ok(!rows[0].error&&!rows[2].error);assert.equal(rows[1].metrics,undefined);
});

test('attention rebuild label cannot leak into price-only comparison rules',()=>{
  const s=L.demo();s.options.strategy='frozen';s.attention_model={version:'test-model'};
  s.records=[{target:'US:DEMO',created_at:'2025-01-05T00:00:00Z',direction:1}];
  const before=JSON.stringify(s),rows=L.compareStrategies(s);
  assert.equal(rows.length,4);
  for(const row of rows.slice(0,3))assert.equal(row.label,B.strategies[row.strategy]);
  assert.match(rows[3].label,/热度规则重建/);
  assert.ok(rows[3].notes.some(t=>t.includes('不是真正')||t.includes('不是当时')));
  assert.equal(JSON.stringify(s),before);
});

test('readout flags cost dependence and inconsistent periods without inventing validation',()=>{
  const s=L.demo();s.history.points[3].close=100.01;s.history.points[3].adjusted_close=100.01;
  const report=B.report(s);assert.ok(report.result.metrics.net_return>0);
  report.periods=[{net_return:10},{net_return:-1}];
  const reading=L.readout(report,s);
  assert.ok(reading.checks.some(t=>t.includes('低成本假设')));
  assert.ok(reading.checks.some(t=>t.includes('一正一负')));
});

test('all explicit help bindings exist and tutorial documents the comparison boundary',()=>{
  const js=fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/backtest.js'),'utf8');
  for(const [,key] of js.matchAll(/helpButton\('([^']+)'\)/g))assert.ok(L.help[key],key);
  for(const key of Object.keys(L.examples))assert.ok(L.help[key],key);
  for(const key of ['equity','excess','volatility','sharpe','profit_factor','underwater','exposure','costs','months','periods','stress','compare','signal_date','execution_date','realized','daily'])assert.ok(L.help[key]?.[1],key);
  assert.match(L.tutorial,/鼠标.*键盘.*手机/s);assert.match(L.tutorial,/固定顺序/);
  assert.match(L.tutorial,/不按收益选冠军/);
});

test('strategy comparison uses identical selected dates and warmup history on longer samples',()=>{
  const s=L.demo();s.history.points=Array.from({length:160},(_,i)=>{
    const close=100+i*.15+Math.sin(i/6)*8;
    return {time:new Date(Date.UTC(2023,0,2+i)).toISOString().slice(0,10),close,adjusted_close:close};
  });
  s.options.start=s.history.points[40].time;s.options.end=s.history.points[149].time;
  const rows=L.compareStrategies(s);
  for(const row of rows){assert.equal(row.samples,110);assert.equal(row.from,s.options.start);assert.equal(row.to,s.options.end);assert.ok(!row.notes.some(t=>t.includes('预热不足')));}
  assert.ok(rows.every(row=>row.metrics.closed_trades>0));
  assert.equal(new Set(rows.map(row=>row.metrics.net_return)).size,3);
});
