const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('src/quant_news_monitor/ui/investment.js', 'utf8');

test('exposure hides the direct column and sorts all rows before pagination', () => {
  const rows = Array.from({length:61}, (_, i) => ({name:`Asset ${i}`,key:`US:${i}`,direct:5,indirect:i,total:i+5,pct:i-1,sources:[]}));
  rows.push({name:'Unknown',key:'US:UNKNOWN',direct:0,indirect:null,total:null,pct:null,sources:[]});
  const before = JSON.stringify(rows), tables = [], M = {tab:'exposure',mode:'actual',page:0,search:'',exposureKey:'pct',exposureOrder:'desc',extraFunds:{}};
  let focused = false;
  const root = {innerHTML:'',querySelectorAll:()=>[],querySelector:()=>({focus:()=>{focused=true;}})};
  const plan = {funds:{}};
  const context = vm.createContext({M,root,C:{exposure:()=>({rows,missing:[],breakdown:[]})},
    actualRows:()=>[],exposureFunds:()=>({}),icon:()=>'',toolbar:()=>'',esc:String,num:String,money:v=>`<td>${v}</td>`,
    table:(headers,items)=>{tables.push({headers:Array.from(headers),items:Array.from(items)});return '';},
    current:()=>({plan}),plan});
  vm.runInContext(source.slice(source.indexOf('  function sortHeader('),source.indexOf('  function icon(')),context);
  vm.runInContext(source.slice(source.indexOf('  function renderExposure('),source.indexOf('  function renderResearch(')), context);
  const render = () => { tables.length=0; vm.runInContext('renderExposure(plan)',context);return tables[0]; };
  let result=render();
  assert.equal(result.headers.length,5);
  assert.ok(!result.headers.includes('直接持有'));
  assert.equal(result.items.length,50);
  assert.match(result.items[0], /<strong>Asset 60<\/strong>/);
  assert.equal((result.items[0].match(/<td/g)||[]).length,5);
  assert.match(result.items[0], /<td>60<\/td><td>65<\/td><td class="money"><meter [^>]*value="59"[^>]*><\/meter>59%<\/td>/);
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
  for(const key of ['name','indirect','total','source','date']) {
    vm.runInContext(`toggleSort({dataset:{sort:'${key}'}})`,context);
    assert.equal(M.exposureKey,key);
  }
  assert.equal(JSON.stringify(rows),before);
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
  });
  assert.equal(result.complete,false);
  assert.deepEqual(result.missing,[]);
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
  assert.match(csv,/100,10,110,/);
  const text=C.exposureCsv([{...intel,name:'=X,"a"\nB'}],'USD','配置计划',null);
  assert.match(text,/"'=X,""a"" B"/);
  assert.equal(text.split('\n').length,2);
});
