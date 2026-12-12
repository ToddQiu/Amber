const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {fixture,loadPage}=require('./mini_harness.cjs');
const event=(dataset={},value='')=>({currentTarget:{dataset},detail:{value}});

test('mini merges financial tabs, links calendar selection and keeps original detail routes',()=>{
  const {calls}=fixture(),page=loadPage('research');page.onShow();page.tabChange(event({key:'earnings'}));
  assert.equal(page.data.tabs.filter(row=>['earnings','fundamentals'].includes(row.key)).length,1);
  page.pickerChange(event({key:'daysIndex'},'3'));
  page.open(event({index:0}));assert.equal(page.data.financialSymbol,page.data.rows[0].symbol);
  page.openEarning();assert.match(calls.at(-1)[1].url,/kind=earning/);
  const ref=require('../legacy/miniprogram/static/research_reference'),known=ref.fundamentals[0];
  const index=page.data.financialSymbols.indexOf(known.symbol);page.financialChange(event({},String(index)));
  assert.equal(page.data.financial.available,true);assert.equal(page.data.financial.symbol,known.symbol);
  page.openFinancial();assert.match(calls.at(-1)[1].url,/kind=fundamental/);
  const restored=loadPage('research');assert.equal(restored.data.financialSymbol,known.symbol);page.onHide();
});

test('mini missing report clears previous metrics and legacy company-financial memory opens merged center',()=>{
  const {storage}=fixture();storage.set('signal.research.preferences',{tab:'fundamentals',queries:{fundamentals:'MSFT'},financialSymbol:'MISSING'});
  const page=loadPage('research');page.render();assert.equal(page.data.tab,'earnings');assert.equal(page.data.query,'MSFT');
  assert.equal(page.data.financial.symbol,'MISSING');assert.equal(page.data.financial.available,false);assert.equal(page.data.financial.metrics.length,0);
  assert.match(page.data.financial.note,/不以其他公司/);page.onHide();
});

test('desktop legacy financial preference migrates and late snapshots cannot change edited financial selection',()=>{
  const nodes=new Map(),get=id=>{if(!nodes.has(id))nodes.set(id,{value:'',type:'text'});return nodes.get(id);};
  const ctx=vm.createContext({window:{},document:{getElementById:get,querySelectorAll:s=>s.split(',').map(part=>part.trim()).includes('#research-tabs button')?[{dataset:{tab:'earnings'}}]:[],addEventListener(){}},URLSearchParams,
    researchState:{},earningsState:{offset:0,selectedSymbol:'',selectionEdited:false},state:{}});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/startup_memory.js','utf8'),ctx);
  vm.runInContext('applyStartupPreferences({version:1,presentationVersion:2,research:{tab:"fundamentals"},earningsSelected:"MSFT",earningsOffset:100})',ctx);
  assert.equal(ctx.researchState.tab,'earnings');assert.equal(ctx.earningsState.selectedSymbol,'MSFT');assert.equal(ctx.earningsState.offset,100);
  ctx.earningsState.selectionEdited=true;ctx.earningsState.selectedSymbol='NVDA';get('earnings-search').value='NVDA';
  vm.runInContext('applyStartupPreferences({version:1,presentationVersion:2,earningsSelected:"MSFT",earningsOffset:0,controls:{"earnings-search":"old"}})',ctx);
  assert.equal(ctx.earningsState.selectedSymbol,'NVDA');assert.equal(get('earnings-search').value,'NVDA');
});
