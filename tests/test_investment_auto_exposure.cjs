const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const C=require('../src/quant_news_monitor/ui/investment_core');
const source=fs.readFileSync('src/quant_news_monitor/ui/investment.js','utf8');
const helpers=source.slice(source.indexOf('  function actualRows('),source.indexOf('  function reference('));
const exposure=source.slice(source.indexOf('  function renderExposure('),source.indexOf('  function renderResearch('));
const flush=()=>new Promise(resolve=>setImmediate(resolve));

function harness(){
  const pending=[], renders=[];
  const M={mode:'actual',tab:'exposure',extraFunds:{},fundChecks:{},sourceGeneration:0,exposureSignature:'',page:0,search:'',exposureKey:'total',exposureOrder:'desc'};
  const state={dashboard:{portfolio:{positions:[]}}},portfolioContext={id:'one'};
  const root={innerHTML:'',contains:()=>false};
  const context=vm.createContext({M,state,portfolioContext,root,C,document:{activeElement:null},Date,
    current:()=>undefined,api:path=>new Promise((resolve,reject)=>pending.push({path,resolve,reject})),
    renderExposure:()=>renders.push(true)});
  vm.runInContext(helpers,context);
  return {M,state,portfolioContext,root,context,pending,renders,run:code=>vm.runInContext(code,context)};
}
const position=(symbol='588000.SS',value=1000)=>({market:'CN',symbol,name:'科创50',market_value_cny:value});

test('cash follows account currency, updates, stays outside stock and fund filters, and exports once',()=>{
  const h=harness(), portfolio=h.state.dashboard.portfolio;
  portfolio.base_currency='USD';
  portfolio.summary={cash_status:'estimated',cash_base:20,cash_details:[{amount_base:20}]};
  portfolio.positions=[{...position('600519.SS'),market_value_base:80}];
  Object.assign(h.context,{esc:String,num:String,money:String,icon:()=>'',markSort:()=>'',sortHeader:String,
    compareValues:(a,b)=>b-a,table:(headers,rows)=>rows.join(''),ledgerRows:()=>[]});
  vm.runInContext(exposure,h.context);
  h.run('updateExposure()');
  const view=()=>h.M.exposureView;
  assert.equal(view().currency,'USD');
  assert.equal(view().base,100);
  assert.equal(view().rows.find(r=>r.key==='CASH:USD').pct,20);
  const csv=C.exposureCsv(view().rows,view().currency,view().mode,view().base);
  assert.equal(csv.match(/CASH:USD/g).length,1);
  assert.match(csv,/"库存现金","当前持仓","USD",20,0,20,20,100,"自动估算"/);
  portfolio.summary={cash_status:'manual',cash_base:0};
  h.run('updateExposure()');
  assert.equal(view().base,80);
  assert.equal(view().rows.find(r=>r.cash).pct,0);
  for(const scope of ['fund','direct','overlap']){
    h.M.scope=scope;h.run('renderExposure()');
    assert.equal(view().rows.some(r=>r.cash),false);
  }
  h.M.scope='all';
  portfolio.summary={cash_status:'unavailable',cash_base:null};
  h.run('updateExposure()');
  assert.equal(view().rows.length,1);
  assert.match(h.root.innerHTML,/现金待核实/);
  h.M.mode='target';
  h.run("renderExposure({targets:[],cash_target:30,budget:200,currency:'CNY'})");
  assert.equal(view().rows[0].pct,15);
  h.M.mode='book';
  h.run("renderExposure({targets:[],trades:[{account:'A',currency:'CNY',kind:'deposit',amount:45,fee:0}],currency:'CNY'})");
  assert.equal(view().rows[0].total,45);
  assert.equal(view().rows[0].pct,100);
});
const fund=(symbol='588000.SS',date='2026-09-30',weight=25)=>({symbol,as_of:date,coverage:'disclosed_top_holdings',holdings:[{key:'CN:600519.SS',name:'A',weight}]});

test('filtered download keeps portfolio warnings even when only a direct position is visible',async()=>{
  const h=harness(), portfolio=h.state.dashboard.portfolio;
  portfolio.positions=[position(),{market:'US',symbol:'MSFT',name:'Microsoft',market_value_cny:200}];
  portfolio.summary={cash_base:50,cash_status:'manual'};
  h.run('keepFund('+JSON.stringify(fund('588000.SS',new Date().toISOString().slice(0,10),9))+')');
  h.M.scope='direct';
  let file;
  h.context.document.createElement=()=>({click(){}});
  Object.assign(h.context,{esc:String,num:String,td:String,money:String,icon:()=>'',markSort:()=>'',
    sortHeader:String,compareValues:(a,b)=>b-a,table:(headers,rows)=>rows.join(''),
    Blob,URL:{createObjectURL:blob=>{file=blob;return 'blob:test';}},today:()=>'',setTimeout(){}});
  vm.runInContext(exposure+source.slice(source.indexOf('  function downloadExposure('),source.indexOf('  async function action(')),h.context);
  h.run('renderExposure();downloadExposure()');
  const csv=await file.text();
  assert.match(csv,/US:MSFT/);
  assert.doesNotMatch(csv,/CN:600519|须与页面完整性标记一同核对/);
  assert.match(csv,/不完整：科创50：部分持仓披露/);
  assert.match(csv,/证券市值\+库存现金/);
  assert.match(csv,/,1250,/);
});

test('actual ETF exposure needs no configuration plan and retains partial disclosure weights',()=>{
  const h=harness();h.state.dashboard.portfolio.positions=[position()];
  h.run('keepFund('+JSON.stringify(fund())+')');
  Object.assign(h.context,{esc:String,num:String,td:value=>`<td>${value}</td>`,money:value=>`<td>${value}</td>`,icon:()=>'',markSort:()=>'',
    sortHeader:name=>name,compareValues:(a,b)=>b-a,table:(headers,rows)=>rows.join('')});
  vm.runInContext(exposure,h.context);h.run('renderExposure()');
  assert.doesNotMatch(h.root.innerHTML,/暂无配置方案|尚无方案/);
  assert.match(h.root.innerHTML,/部分重仓披露/);
  assert.match(h.root.innerHTML,/<td>250<\/td>/);
  assert.match(h.root.innerHTML,/<td>750<\/td>/);
  assert.match(h.root.innerHTML,/CN:600519/);
  assert.ok(!h.root.innerHTML.includes('value="target"'));
});

test('new ETFs fetch automatically, values recompute, unchanged polling does not repaint',async()=>{
  const h=harness();h.state.dashboard.portfolio.positions=[position()];
  h.run('syncPortfolio()');h.run('syncPortfolio()');
  assert.equal(h.pending.length,1);assert.match(h.pending[0].path,/588000.SS/);
  h.pending[0].resolve({fund:fund(),warnings:[],checked_at:'2026-11-29'});await flush();
  const rendered=h.renders.length;
  h.run('syncPortfolio()');assert.equal(h.renders.length,rendered);
  h.state.dashboard.portfolio.positions[0].quote_time='2026-11-29T22:00:01Z';
  h.run('syncPortfolio()');assert.equal(h.renders.length,rendered);
  h.state.dashboard.portfolio.positions[0].market_value_cny=2000;
  h.run('syncPortfolio()');assert.equal(h.renders.length,rendered+1);
  assert.equal(h.pending.length,1);
  h.state.dashboard.portfolio.positions=[position('510300.SS')];
  h.run('syncPortfolio()');assert.equal(h.pending.length,2);
  assert.match(h.pending[1].path,/510300.SS/);
});

test('late source results cannot enter another portfolio, including switch away and back',async()=>{
  const h=harness();h.state.dashboard.portfolio.positions=[position()];h.run('syncPortfolio()');
  h.M.sourceGeneration++;h.M.extraFunds={};h.M.fundChecks={};h.state.dashboard.portfolio.positions=[];
  h.pending[0].resolve({fund:fund(),warnings:[]});await flush();
  assert.deepEqual(h.M.extraFunds,{});assert.deepEqual(h.M.fundChecks,{});
});

test('disclosure refresh replaces old weights and direct CN holdings merge with indirect holdings',()=>{
  const h=harness();h.state.dashboard.portfolio.positions=[position(),{market:'CN',symbol:'600519.SS',name:'A',market_value_cny:200}];
  h.run('keepFund('+JSON.stringify(fund())+')');
  h.run('keepFund('+JSON.stringify(fund('588000.SS','2026-11-29',40))+')');
  h.run('keepFund('+JSON.stringify(fund())+')');
  const result=h.run('C.exposure(actualRows(),exposureFunds())');
  assert.equal(result.rows.length,1);assert.equal(result.rows[0].total,600);
  assert.equal(result.breakdown[0].as_of,'2026-11-29');
});

test('research snapshots immediately update externally imported holdings without fetching again',()=>{
  const h=harness();h.state.dashboard.portfolio.positions=[position()];
  h.run('keepFund('+JSON.stringify(fund())+')');
  const imported={as_of:'2026-11-29',holdings:[{key:'CN:600519.SS',name:'A',weight:60}]};
  h.context.newFunds={'CN:588000.SS':imported};
  h.run('updateFunds(newFunds)');
  assert.equal(h.run('C.exposure(actualRows(),exposureFunds()).rows[0].total'),600);
  const count=h.renders.length;h.run('updateFunds(newFunds)');
  assert.equal(h.renders.length,count);assert.equal(h.pending.length,0);
  h.context.newFunds={'CN:588000.SS':fund()};h.run('updateFunds(newFunds)');
  assert.equal(h.run('C.exposure(actualRows(),exposureFunds()).rows[0].total'),600);
});

test('leveraged and inverse funds without verified holdings are never shown as direct stocks',()=>{
  for(const type of ['leveraged_etf','inverse_etf','etn']){
    const result=C.exposure([{market:'US',symbol:'TEST',name:'Test',asset_type:type,amount:100}],{});
    assert.equal(result.rows.length,0);assert.equal(result.complete,false);
    assert.match(result.missing[0],/成分披露/);
  }
});
