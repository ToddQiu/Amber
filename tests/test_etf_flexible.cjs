const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {fixture,loadPage}=require('./mini_harness.cjs');
const etf=require('../legacy/miniprogram/services/etf');
function market(symbol='QQQ',count=65){return {meta:{symbol,instrumentType:'ETF'},timestamp:Array.from({length:count},(_,i)=>1700000000+i*86400),indicators:{adjclose:[{adjclose:Array.from({length:count},(_,i)=>100+i)}]}};}

test('editable ETF selection normalizes, deduplicates, bounds and rejects malformed codes',()=>{
  assert.deepEqual(etf.parseEtfSelection('qqq， SOXX spy qqq'),['QQQ','SOXX','SPY']);
  for(const input of ['', 'A B C D E F G','../QQQ','https://a','<script>'])assert.throws(()=>etf.parseEtfSelection(input));
});
test('analysis changes with ETF data, refuses stock identity, and never fills missing samples with zero',()=>{
  assert.equal(etf.etfMarketAnalysis(market('QQQ'),'SPY'),null);
  assert.equal(etf.etfMarketAnalysis({...market(),meta:{symbol:'QQQ',instrumentType:'EQUITY'}},'QQQ'),null);
  assert.equal(etf.etfMarketAnalysis(market(), 'QQQ').stance,'趋势偏多');
  const short=etf.etfMarketAnalysis(market('QQQ',10),'QQQ');
  assert.equal(short.change20,null);assert.equal(short.change60,null);assert.equal(short.stance,'样本不足');
  assert.match(etf.etfAnalysis(null,market(),'QQQ').facts[0],/完整持仓缺失/);
  assert.equal(etf.etfMeta('QQQ',market()).fee,null);
});
test('custom ETF overlap uses selected symbols, not the former four-fund list',()=>{
  const fund=weight=>({as_of:'2026-10-15',holdings:[{key:'US:AAA',symbol:'AAA',type:'stock',name:'A',weight}]});
  const rows=etf.etfCompareRows({SOXX:fund(20),SPY:fund(10)},{symbols:['SOXX','SPY']});
  assert.equal(rows.length,1);assert.equal(rows[0].weights.SOXX,20);assert.deepEqual(etf.etfOverlap(fund(20),fund(10)),{weight:10,count:1});
});
test('mini ETF refresh reads only the selected public ticker and keeps private data local',async()=>{
  const {requests}=fixture(),w=require('../legacy/miniprogram/services/workspace');
  w.change(value=>{value.principal=12345;});const before=w.read();
  const page=loadPage('research');page.visible=true;page.setData({tab:'etf',fundSymbols:['QQQ']});
  const pending=page.refresh();assert.equal(requests.length,1);
  assert.match(requests[0].url,/chart\/QQQ\?interval=1d&range=3mo$/);assert.equal(requests[0].data,undefined);
  requests[0].success({statusCode:200,data:{chart:{result:[market()]}},header:{}});
  await pending;assert.equal(page.data.etfCards[0].stance,'趋势偏多');assert.equal(page.data.loading,false);
  assert.deepEqual(w.read(),before);page.onUnload();
});
test('mini accepts custom import and remembers editable comparison without losing saved holdings',()=>{
  fixture();const w=require('../legacy/miniprogram/services/workspace'),files=require('../legacy/miniprogram/services/files');
  const fund=files.parseHoldings('公司,代码,权重\nTest,AAA,12','QQQ','2026-10-15');
  w.change(data=>{data.funds.QQQ=fund;});
  const page=loadPage('research');page.setData({tab:'etf',etfDraft:'QQQ, SOXX'});page.etfApply();
  assert.deepEqual(page.data.fundSymbols,['QQQ','SOXX']);assert.equal(page.data.etfCards[0].count,1);
  const reopened=loadPage('research');assert.deepEqual(reopened.data.fundSymbols,['QQQ','SOXX']);
  assert.equal(w.read().funds.QQQ.holdings.length,1);page.onUnload();reopened.onUnload();
});
test('desktop late response cannot replace a newer comparison selection',async()=>{
  let resolveOld;const elements=new Map();
  const context=vm.createContext({document:{addEventListener(){},getElementById(id){if(!elements.has(id))elements.set(id,{textContent:''});return elements.get(id);}},
    api:path=>path.includes('SOXX')?new Promise(resolve=>{resolveOld=resolve;}):Promise.resolve({symbol:'QQQ',market:market(),warnings:[]}),URL,URLSearchParams});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/research.js','utf8'),context);
  vm.runInContext('renderEtfResearch=()=>{};researchState.etfSymbols=["SOXX"]',context);
  const old=vm.runInContext('loadEtfSelection()',context);
  vm.runInContext('researchState.etfSymbols=["QQQ"]',context);await vm.runInContext('loadEtfSelection()',context);
  resolveOld({symbol:'SOXX',market:market('SOXX'),warnings:[]});await old;
  assert.equal(vm.runInContext('researchState.etfRemote.SOXX',context),undefined);
  assert.equal(vm.runInContext('researchState.etfRemote.QQQ.symbol',context),'QQQ');
});
test('late startup preferences never overwrite an ETF selection or filter already edited this session',()=>{
  const elements=new Map(),context=vm.createContext({window:{},document:{addEventListener(){},querySelectorAll(){return [];},getElementById(id){if(!elements.has(id))elements.set(id,{value:'',type:'text'});return elements.get(id);}},URL,URLSearchParams});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/research.js','utf8'),context);
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/startup_memory.js','utf8'),context);
  vm.runInContext('var state={};researchState.etfSymbols=["SOXX","SPY"];researchState.etfSelected="SOXX";researchState.etfSelectionEdited=true;document.getElementById("etf-overlap-search").value="NVDA"',context);
  vm.runInContext('applyStartupPreferences({version:1,presentationVersion:2,controls:{"etf-overlap-search":"MSFT"},research:{etfSymbols:["IGV","BUG"],etfSelected:"BUG",etfPair:["IGV","BUG"]}})',context);
  assert.equal(vm.runInContext('researchState.etfSymbols.join(",")',context),'SOXX,SPY');
  assert.equal(vm.runInContext('researchState.etfSelected',context),'SOXX');
  assert.equal(elements.get('etf-overlap-search').value,'NVDA');
  assert.equal(vm.runInContext('researchState.etfPair',context),null);
});
