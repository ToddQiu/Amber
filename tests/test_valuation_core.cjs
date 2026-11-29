const {test}=require('node:test');
const assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/valuation_core.js');
const base={basis:'fcff',flow_mode:'growth',cash_timing:'current',cashflow:100,years:5,growth:2,discount:10,terminal_growth:2,shares:10,debt:200,cash:100,claims:0,price:100};
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-7*Math.max(1,Math.abs(b)),`${a} != ${b}`);
const metric=(r,name)=>r.metrics.find(m=>m.label===name).value;
const meta={name:'Formula test',target:'US:DEMO',currency:'USD',data_as_of:'2025-01-01',price_as_of:'2025-01-02',source_url:'https://example.com/financials',notes:''};

test('FCFF Gordon identity, debt bridge, annual cash timing and sensitivity',()=>{
  const r=C.calculate('dcf',base);
  close(r.value,(100*1.02/.08-200+100)/10);
  close(r.rows[0].cash,102);close(r.rows[0].pv,102/1.1);
  close(r.sensitivity.values[2][2],r.value);
  assert.ok(r.sensitivity.values[0][2]>r.value);
  assert.ok(r.sensitivity.values[2][4]>r.value);
});
test('FCFE never subtracts debt again',()=>{
  close(C.calculate('dcf',{...base,basis:'fcfe'}).value,127.5);
  close(C.calculate('dcf',{...base,basis:'fcfe',debt:undefined,cash:undefined,claims:undefined}).value,127.5);
});
test('explicit loss-to-profit flows do not need a hidden base or growth',()=>{
  const flows=[-100,0,40,80,100];
  const r=C.calculate('dcf',{...base,flow_mode:'explicit',cashflow:'',growth:'',flows});
  const pv=flows.reduce((s,f,i)=>s+f/1.1**(i+1),0)+100*1.02/.08/1.1**5;
  close(r.value,(pv-100)/10);
  assert.equal(r.rows[0].cash,-100);
  assert.throws(()=>C.calculate('dcf',{...base,flow_mode:'explicit',flows:[1,2]}),/数量/);
  assert.throws(()=>C.calculate('dcf',{...base,flow_mode:'explicit',flows:[1,2,3,4,-1]}),/终年/);
});
test('DDM uses per-share dividends and ignores company bridge',()=>{
  close(C.calculate('ddm',{...base,cashflow:3}).value,3*1.02/.08);
});
test('undefined or zero inputs are not silently substituted',()=>{
  for(const value of ['',null,undefined,NaN,Infinity,true,' '])assert.throws(()=>C.calculate('dcf',{...base,cashflow:value}));
  assert.throws(()=>C.calculate('dcf',{...base,shares:0}));
  assert.throws(()=>C.calculate('dcf',{...base,discount:2}),/严格大于/);
  assert.throws(()=>C.calculate('dcf',{...base,years:2.5}),/整数/);
  close(C.calculate('dcf',{...base,debt:0,cash:0}).value,127.5);
  assert.throws(()=>C.calculate('dcf',{...base,cashflow:-1}),/基期/);
});
test('negative residual equity is labelled, not upside or safety margin',()=>{
  const r=C.calculate('dcf',{...base,debt:20000});
  assert.ok(r.value<0);assert.ok(r.warnings.some(t=>t.includes('非正')));
  assert.ok(!r.metrics.some(m=>m.label==='相对估值的安全边际'));
});
test('reverse CF0 and CF1 use distinct exact Gordon equations',()=>{
  const r=C.calculate('reverse',{...base,price:117.5});
  close(metric(r,'单阶段隐含永续增速'),2);
  close(metric(r,'两阶段隐含前期增速'),2);
  close(metric(r,'反算价值差'),0);
  const next=C.calculate('reverse',{...base,cash_timing:'next',cashflow:102,price:117.5});
  close(metric(next,'单阶段隐含永续增速'),2);
  close(metric(next,'两阶段隐含前期增速'),2);
});
test('reverse two-stage round-trip with independent explicit growth',()=>{
  const priced=C.calculate('dcf',{...base,growth:14});
  close(metric(C.calculate('reverse',{...base,price:priced.value}),'两阶段隐含前期增速'),14);
  const r=C.calculate('reverse',{...base,cash_timing:'next',years:1});
  assert.equal(metric(r,'两阶段隐含前期增速'),null);
  assert.throws(()=>C.calculate('reverse',{...base,cashflow:0}));
});
test('PE PB PS and enterprise multiple use appropriate denominators',()=>{
  for(const type of ['pe','pb'])close(C.calculate('multiples',{...base,multiple_type:type,measure:5,multiple:20}).value,100);
  close(C.calculate('multiples',{...base,multiple_type:'ps',measure:500,multiple:3}).value,150);
  close(C.calculate('multiples',{...base,multiple_type:'ev_ebitda',measure:100,multiple:10}).value,90);
  assert.throws(()=>C.calculate('multiples',{multiple_type:'pe',measure:-5,multiple:10}));
});
test('IRR zero, positive, negative, missing return and rejected multiple-investment flows',()=>{
  close(C.irr(100,[110]),.1);close(C.irr(100,[100]),0);close(C.irr(100,[80]),-.2);
  close(C.irr(100,[10,10,110]),.1);
  assert.equal(C.irr(100,[0,0]),null);assert.throws(()=>C.irr(100,[10,-10,120]));
});
test('investment IRR differs from required return and earnings reverse meets hurdle',()=>{
  const x={price:100,eps:5,growth:10,exit_pe:20,years:5,discount:12,dividend:2};
  const r=C.calculate('return',x),irr=metric(r,'假设现金流的年化IRR')/100;
  close(r.rows.reduce((s,row)=>s+row.cash/(1+irr)**row.year,0),100);
  close(metric(r,'必要回报率门槛'),12);
  const hurdle=metric(r,'满足门槛所需EPS增速');
  close(C.calculate('return',{...x,growth:hurdle}).value,100);
  close(C.calculate('return',{...x,dividend:0}).metrics[0].value,10);
});
test('CAPM and market-weighted after-tax WACC',()=>{
  const r=C.calculate('capital',{rf:4,beta:1.1,erp:5,kd:6,tax:25,debt_weight:20});
  close(metric(r,'股权必要回报率 Ke'),9.5);close(metric(r,'加权资本成本 WACC'),8.5);
  assert.equal(r.value,null);
});
test('price difference and safety margin have different denominators',()=>{
  const r=C.calculate('multiples',{multiple_type:'pe',measure:5,multiple:20,price:80});
  close(metric(r,'估值相对参考价差'),25);close(metric(r,'相对估值的安全边际'),20);
});
test('sensitivity excludes invalid rate-growth pairs',()=>{
  const r=C.calculate('dcf',{...base,discount:3,terminal_growth:2});
  assert.equal(r.sensitivity.values[0][2],null);
  assert.equal(r.sensitivity.values[1][2],null);
});
test('portable snapshots validate dates, source and name and copy inputs',()=>{
  const x={...base},s=C.snapshot('dcf',meta,x);x.cashflow=1;
  assert.equal(s.inputs.cashflow,100);
  for(const bad of [{name:''},{target:'AAPL'},{currency:'EUR'},{data_as_of:'2025-02-30'},{source_url:'javascript:alert(1)'},{source_url:'https://user:password@example.com'}])assert.throws(()=>C.snapshot('dcf',{...meta,...bad},base));
});
