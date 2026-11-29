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
  assert.match(result.items[0], /<td>60<\/td><td>65<\/td><td>59<\/td>/);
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
  M.search='no matches';result=render();assert.equal(result.items.length,0);
  M.search='';M.page=0;
  for(const key of ['name','indirect','total','source','date']) {
    vm.runInContext(`toggleSort({dataset:{sort:'${key}'}})`,context);
    assert.equal(M.exposureKey,key);
  }
  assert.equal(JSON.stringify(rows),before);
});
