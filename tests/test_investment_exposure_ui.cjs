const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('src/quant_news_monitor/ui/investment.js', 'utf8');

test('company share classes and gold miner funds roll up once, with the original legs in CSV',()=>{
  const C=require('../src/quant_news_monitor/ui/investment_core');
  const inputs=[['GOOG',11598.65],['AIPO',10000],['GDXU',20000]].map(([symbol,amount])=>({symbol,market:'US',name:symbol,amount}));
  const funds={
    'US:AIPO':{holdings:[{key:'US:GOOGL',name:'Alphabet Inc',weight:7.1863}]},
    'US:GDXU':{as_of:'2026-12-18',weight_basis:'index_reference',risk_holdings:[
      {key:'US:GDX',name:'Gold Miners',type:'fund',weight:157.43165},
      {key:'US:GDXJ',name:'Junior Gold Miners',type:'fund',weight:46.78025}]}
  };
  const before=JSON.stringify(funds);
  const result=C.exposure(inputs,funds,null,{amount:8401.35,currency:'CNY',name:'库存现金',source:'手动录入'});
  assert.equal(result.denominator,50000);
  assert.equal(result.rows.length,3);
  const [gold,alphabet,cash]=result.rows;
  assert.equal(gold.code,'GDX / GDXJ');
  assert.equal(gold.sources.length,1);
  assert.ok(Math.abs(gold.sources[0].weight-204.2119)<1e-8);
  assert.equal(gold.total,40842.38);
  assert.ok(Math.abs(gold.pct-81.68476)<1e-8);
  assert.deepEqual(gold.parts.map(p=>Number(p.sources[0].amount.toFixed(2))),[31486.33,9356.05]);
  assert.deepEqual([alphabet.name,alphabet.direct,alphabet.total,alphabet.sources.length],['Alphabet',11598.65,12317.28,1]);
  assert.equal(cash.total,8401.35);
  const csv=C.exposureCsv(result.rows,'CNY','当前持仓',result.denominator);
  assert.equal(csv.split('\r\n').length,4);
  assert.match(csv,/US:GOOG \/ 直接持有 \/ 11598\.65；US:GOOGL \/ US:AIPO \/ 718\.63/);
  assert.match(csv,/US:GDX \/ US:GDXU \/ 31486\.33；US:GDXJ \/ US:GDXU \/ 9356\.05/);
  assert.equal(JSON.stringify(funds),before);
});

test('one class stays unchanged and similar tickers or markets never silently merge',()=>{
  const C=require('../src/quant_news_monitor/ui/investment_core');
  const inputs=['GOOG','TXN','TXNM'].map(symbol=>({symbol,market:'US',name:'Same',amount:100}));
  inputs.push({symbol:'GOOGL',market:'ASSET',name:'Same',amount:100});
  const result=C.exposure(inputs,{});
  assert.equal(result.rows.length,4);
  assert.ok(result.rows.every(r=>!r.parts));
  inputs.push({symbol:'GOOGL',market:'US',name:'Alphabet',amount:null});
  const grouped=C.exposure(inputs,{});
  const a=grouped.rows.find(r=>r.parts);
  assert.equal(a.total,null);
  assert.equal(a.pct,null);
  assert.equal(grouped.denominator,null);
  assert.equal(a.parts[0].direct,100);
});

test('fund settlement legs keep their signs and do not change spendable cash or the denominator',()=>{
  const C=require('../src/quant_news_monitor/ui/investment_core');
  const positions=['AIPO','BUG'].map(symbol=>({symbol,market:'US',name:symbol,amount:100}));
  const result=C.exposure(positions,{
    'US:AIPO':{holdings:[{type:'cash',name:'Cash & Other',weight:1}]},
    'US:BUG':{holdings:[{type:'cash',name:'CASH',weight:2},{type:'other',name:'OTHER PAYABLE & RECEIVABLES',weight:-0.5},
      {type:'other',name:'Unknown instrument',weight:3}]}},null,{name:'库存现金',amount:50,currency:'CNY',source:'手动录入'});
  assert.equal(result.denominator,250);
  assert.equal(result.rows.length,3);
  assert.equal(result.rows.find(r=>r.cash).total,50);
  const row=result.rows.find(r=>r.key==='GROUP:CASH');
  assert.equal(row.total,2.5);
  assert.equal(row.pct,1);
  assert.deepEqual(row.sources.map(s=>s.amount),[1,1.5]);
  assert.equal(row.parts.length,3);
});

test('exposure separates direct holdings and sorts all rows before pagination', () => {
  const rows = Array.from({length:61}, (_, i) => ({name:`Asset ${i}`,key:`US:${i}`,direct:5,indirect:i,total:i+5,pct:i-1,sources:[]}));
  rows.push({name:'Unknown',key:'US:UNKNOWN',direct:0,indirect:null,total:null,pct:null,sources:[]});
  const before = JSON.stringify(rows), tables = [], M = {tab:'exposure',mode:'actual',page:0,search:'',exposureKey:'pct',exposureOrder:'desc',extraFunds:{}};
  let focused = false;
  const root = {innerHTML:'',querySelectorAll:()=>[],querySelector:()=>({focus:()=>{focused=true;}})};
  const plan = {funds:{}};
  const context = vm.createContext({M,root,state:{},C:{exposure:()=>({rows,missing:[],breakdown:[]})},
    actualRows:()=>[],exposureFunds:()=>({}),icon:()=>'',toolbar:()=>'',esc:String,num:String,money:v=>`<td>${v}</td>`,
    table:(headers,items)=>{tables.push({headers:Array.from(headers),items:Array.from(items)});return '';},
    current:()=>({plan}),plan});
  vm.runInContext(source.slice(source.indexOf('  function sortHeader('),source.indexOf('  function icon(')),context);
  vm.runInContext(source.slice(source.indexOf('  function renderExposure('),source.indexOf('  function renderResearch(')), context);
  const render = () => { tables.length=0; vm.runInContext('renderExposure(plan)',context);return tables[0]; };
  let result=render();
  assert.equal(result.headers.length,6);
  assert.match(result.headers[1],/直接持有/);
  assert.equal(result.items.length,50);
  assert.match(result.items[0], /<strong>Asset 60<\/strong>/);
  assert.equal((result.items[0].match(/<td/g)||[]).length,6);
  assert.match(result.items[0], /<td>5<\/td><td>60<\/td><td>65<\/td><td class="money"><meter min="0" max="100" value="59".*?>59%<\/span><\/td>/);
  assert.equal(M.exposureView.rows.length,62);
  M.page=1;
  vm.runInContext("toggleSort({dataset:{sort:'pct'}})",context);
  assert.equal(M.page,0);
  assert.equal(M.exposureOrder,'asc');
  assert.equal(focused,true);
  result=render();
  assert.match(result.items[0], /<strong>Asset 0<\/strong>/);
  M.page=1;result=render();
  assert.match(result.items.at(-1), /Unknown/);
  M.exposureOrder='desc';result=render();
  assert.match(result.items.at(-1), /Unknown/);
  M.search='Asset 60';result=render();
  assert.equal(M.page,0);assert.equal(result.items.length,1);
  assert.equal(M.exposureView.rows.length,1);
  M.search='no matches';result=render();assert.equal(result.items.length,0);
  M.search='';M.page=0;
  for(const key of ['name','direct','indirect','total','source','date']) {
    vm.runInContext(`toggleSort({dataset:{sort:'${key}'}})`,context);
    assert.equal(M.exposureKey,key);
  }
  assert.equal(JSON.stringify(rows),before);
  M.exposureKey='pct';M.exposureOrder='desc';
  rows[0].pct=24.32;
  rows[1].pct=128.25;
  M.search='Asset 0';
  assert.match(render().items[0], /max="100" value="24\.32".*?>24\.32%<\/span>/);
  M.search='';
  result=render();
  assert.match(result.items[0], /max="100" value="100".*?>128\.25%<\/span>/);
  assert.match(result.items.find(html=>html.includes('Asset 0<')), /max="100" value="24\.32"/);
  rows[0].direct=0;
  rows[1].direct=0;
  rows.push({name:'Small direct',key:'US:D',direct:1,indirect:0,total:1,pct:0.1,sources:[]});
  M.exposureKey='direct';
  render();
  assert.ok(M.exposureView.rows.findIndex(r=>r.key==='US:D')<M.exposureView.rows.findIndex(r=>r.key==='US:1'));
});

test('missing direct market value keeps the stock visible without inventing exposure',()=>{
  const C=require('../src/quant_news_monitor/ui/investment_core');
  const result=C.exposure([{market:'US',symbol:'INTC',name:'Intel',amount:null},
    {market:'US',symbol:'SOXL',name:'SOXL',amount:100}],{'US:SOXL':{holdings:[{key:'US:INTC',name:'Intel',weight:4}]}});
  assert.equal(result.rows.length,1);
  const r=result.rows[0];
  assert.deepEqual([r.directMissing,r.direct,r.indirect,r.total,r.pct],[true,null,4,null,null]);
  assert.match(C.exposureCsv(result.rows,'CNY','当前持仓',result.denominator),/直接持有金额待补/);
});

test('same underlying merges fund legs while preserving direct holdings and separate products in CSV',()=>{
  const C=require('../src/quant_news_monitor/ui/investment_core');
  const inputs=['SOXL','ABC','INTC'].map(symbol=>({market:'US',symbol,amount:100,name:symbol}));
  const stock={key:'US:INTC',name:'Intel',weight:5,type:'stock'};
  const swap={key:'INDEX:ICESEMIT',name:'NYSE 半导体指数互换',weight:20,type:'index'};
  const result=C.exposure(inputs,{
    'US:SOXL':{weight_basis:'notional_exposure',risk_incomplete:true,as_of:'2026-12-18',
      risk_holdings:[...Array(9).fill(swap),stock]},
    'US:ABC':{holdings:[stock],as_of:'2026-12-17'}
  },null,null,{now:'2026-12-21'});
  assert.equal(result.complete,false);
  assert.equal(result.missing.length,2);
  assert.match(result.missing.join(' '),/SOXL：.*尚未完全展开/);
  assert.match(result.missing.join(' '),/ABC：披露权重合计 5.00%/);
  assert.equal(result.total,300);
  assert.equal(result.rows.length,2);
  const [index,intel]=result.rows;
  assert.equal(index.sources.length,1);
  assert.equal(index.sources[0].amount,180);
  assert.equal(index.sources[0].weight,180);
  assert.equal(index.pct,60);
  assert.deepEqual([intel.direct,intel.indirect,intel.total,intel.sources.length],[100,10,110,2]);
  const csv=C.exposureCsv(result.rows,'CNY','当前持仓',result.denominator);
  assert.equal(csv.charCodeAt(0),0xfeff);
  assert.equal(csv.split('\r\n').length,3);
  assert.match(csv,/US:SOXL 贡献金额/);
  assert.match(csv,/180,180,"2026-12-18"/);
  assert.match(csv,/US:ABC 贡献金额/);
  assert.match(csv,/不完整：SOXL：.*尚未完全展开/);
  assert.match(csv,/100,10,110,/);
  const text=C.exposureCsv([{...intel,name:'=X,"a"\nB'}],'USD','配置计划',null);
  assert.match(text,/"'=X,""a"" B"/);
  assert.equal(text.split('\n').length,2);
});

test('SOXL physical, estimated index and directly owned shares use one row and disclose the estimate',()=>{
  const C=require('../src/quant_news_monitor/ui/investment_core');
  const inputs=['SOXL','INTC'].map(symbol=>({market:'US',symbol,amount:100,name:symbol}));
  const stock={key:'US:INTC',name:'Intel',weight:5,type:'stock'};
  const result=C.exposure(inputs,{'US:SOXL':{weight_basis:'notional_exposure',as_of:'2026-12-21',
    swap_proxy:{symbol:'SOXX',as_of:'2026-12-18'},risk_holdings:[stock,{...stock,weight:12,estimated_via:'SOXX'}]}});
  assert.equal(result.rows.length,1);
  const row=result.rows[0];
  assert.deepEqual([row.direct,row.indirect,row.total,row.sources.length,row.sources[0].estimated],[100,17,117,1,12]);
  assert.match(C.exposureCsv(result.rows,'CNY','当前持仓',200),/12,"SOXX","2026-12-18"/);
});
