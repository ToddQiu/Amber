const test=require('node:test');
const assert=require('node:assert/strict');
const {fixture,loadPage}=require('./mini_harness.cjs');
const input=(key,value)=>({currentTarget:{dataset:{key}},detail:{value}});
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
function drawing(){
  wx.createCanvasContext=()=>Object.fromEntries(['setFillStyle','fillRect','setStrokeStyle','setLineWidth','beginPath','moveTo','lineTo','stroke','draw'].map(key=>[key,()=>{}]));
  wx.createSelectorQuery=()=>{let callback;const query={in:()=>query,select:()=>query,boundingClientRect:fn=>{callback=fn;return query;},exec:()=>callback({width:320})};return query;};
}
const chart=()=>({target:'ASSET:BTC',source:'Synthetic test only',note:'Not a live quote',lineOnly:false,points:[
  {time:'2026-01-01T00:00:00Z',open:100,high:102,low:99,close:101},
  {time:'2026-01-01T00:01:00Z',open:101,high:103,low:100,close:102}]});

test('new stock charts start on minute candles while existing period preferences and fund NAV are preserved',()=>{
  const {storage}=fixture();assert.equal(loadPage('chart',{target:'US:MSFT'}).data.mode,'intraday');
  storage.set('signal.chart.preferences',{'US:MSFT':'weekly'});assert.equal(loadPage('chart',{target:'US:MSFT'}).data.mode,'weekly');
  assert.equal(loadPage('chart',{target:'FUND:000001'}).data.mode,'daily');
});

test('WeChat encoded route parameters open charts, composite details and watch editors exactly once',()=>{
  const {storage}=fixture(),nav=require('../miniprogram/services/navigation'),w=require('../miniprogram/services/workspace');
  assert.equal(nav.parameter('US%3AMSFT'),'US:MSFT');assert.equal(nav.parameter('%E0%A4'), '');
  assert.equal(nav.parameter('US%253AMSFT'),'US%3AMSFT');assert.equal(nav.parameter('x'.repeat(513)),'');
  storage.set('signal.chart.preferences',{'US:MSFT':'weekly'});
  assert.equal(loadPage('chart',{target:'US%3AMSFT'}).data.mode,'weekly');
  assert.equal(loadPage('chart',{target:'ASSET%3AGOLD'}).data.target,'ASSET:GOLD');
  assert.equal(loadPage('chart',{target:'FUND%3A000001'}).data.mode,'daily');
  w.saveWatch({key:'US:MSFT',name:'Microsoft',brief:'Synthetic company'});
  const editor=loadPage('editor',{kind:'watch',id:'US%3AMSFT'});assert.equal(editor.values.name,'Microsoft');editor.onUnload();
  const detail=loadPage('detail',{kind:'instrument',id:'US%3AMSFT'});detail.onShow();
  assert.equal(detail.data.error,'');assert.equal(detail.data.target,'US:MSFT');assert.equal(detail.data.canChart,true);
});

test('rapid taps open one page, a full stack redirects, and failures permit retry/back fallback',()=>{
  const {calls}=fixture(),nav=require('../miniprogram/services/navigation');
  nav.detail('company','microsoft');nav.detail('company','microsoft');
  assert.equal(calls.filter(([kind])=>kind==='navigate').length,1);
  calls[0][1].fail();nav.detail('company','microsoft');
  assert.equal(calls.filter(([kind])=>kind==='navigate').length,2);
  global.getCurrentPages=()=>Array(9).fill({});wx.redirectTo=options=>calls.push(['redirect',options]);
  try{nav.detail('company','nvidia');assert.equal(calls.at(-1)[0],'redirect');}finally{delete global.getCurrentPages;}
  nav.back('/pages/portfolio/index');calls.at(-1)[1].fail();
  assert.deepEqual(calls.at(-1),['tab',{url:'/pages/portfolio/index'}]);
});

test('editor native back persists drafts and grouped fields; keyboard listeners detach',()=>{
  const {storage}=fixture();let listener,detached;
  wx.onKeyboardHeightChange=fn=>{listener=fn;};wx.offKeyboardHeightChange=fn=>{detached=fn;};
  const page=loadPage('editor',{kind:'card'});
  assert.equal(page.data.groups.length,6);
  page.input(input('name','Mobile draft'));page.input(input('facts','Synthetic evidence'));
  page.changeGroup({detail:{value:3}});page.input(input('bullish_thesis','Conditional case'));
  listener({height:300});assert.equal(page.data.keyboardHeight,300);
  page.onUnload();assert.equal(detached,listener);
  assert.equal(storage.get(page.draftKey).value.facts,'Synthetic evidence');
  const reopened=loadPage('editor',{kind:'card'});
  assert.equal(reopened.values.name,'Mobile draft');assert.equal(reopened.values.bullish_thesis,'Conditional case');
  assert.equal(reopened.data.fields.find(row=>row.key==='facts').group,'business');reopened.onUnload();
});

test('social and forward draft select values survive closing; validation is visible at Save',async()=>{
  const {storage,calls}=fixture();
  for(const [kind,key,value]of [['social','platform','Threads'],['forecast','asset','BTC']]){
    storage.set('signal.edit.'+kind+'.',{kind,value:{[key]:value,stance:'bearish',note:'Saved note'}});
    const page=loadPage('editor',{kind});assert.equal(page.values[key],value);assert.equal(page.values.stance,'bearish');page.onUnload();
  }
  const page=loadPage('editor',{kind:'card'});await page.save();
  assert.ok(page.data.error);assert.equal(page.data.saving,false);assert.ok(calls.some(([kind,options])=>kind==='toast'&&options.title===page.data.error));page.onUnload();
});

test('fund results survive render/return and stale search responses cannot replace the new query',async()=>{
  fixture();const quotes=require('../miniprogram/services/quotes'),requests=[];
  quotes.searchFunds=()=>{const next=deferred();requests.push(next);return next.promise;};
  const page=loadPage('monitor',{tab:'funds'});page.visible=true;page.queryChange({detail:{value:'Alpha'}});
  const first=page.refresh();page.queryChange({detail:{value:'Beta'}});const second=page.refresh();
  requests[1].resolve([{key:'FUND:000001',symbol:'000001',name:'Chinese result matching an alias',brief:'Test'}]);await second;
  requests[0].resolve([{key:'FUND:000002',symbol:'000002',name:'Wrong old result'}]);await first;
  assert.equal(page.data.rows[0].symbol,'000001');page.render();assert.equal(page.data.rows.length,1);
  page.chooseTab({detail:{value:6}});page.chooseTab({detail:{value:7}});
  assert.equal(page.data.query,'Beta');assert.equal(page.data.rows[0].symbol,'000001');page.onHide();
});

test('switching monitor sections invalidates an in-flight fund failure and its spinner',async()=>{
  fixture();const quotes=require('../miniprogram/services/quotes'),pending=deferred();quotes.searchFunds=()=>pending.promise;
  const page=loadPage('monitor',{tab:'funds'});page.visible=true;page.queryChange({detail:{value:'Test'}});const refreshing=page.refresh();
  page.chooseTab({detail:{value:6}});pending.reject(Error('Stale request failed'));await refreshing;
  assert.equal(page.data.tab,'watchlist');assert.equal(page.data.loading,false);assert.equal(page.data.error,'');page.onHide();
});

test('automatic render does not overwrite an unfinished alert threshold',()=>{
  fixture();const page=loadPage('monitor',{tab:'alerts'});page.render();page.input(input('gold','2.5'));
  page.render();assert.equal(page.data.gold,'2.5');page.saveAlerts();
  assert.equal(require('../miniprogram/services/workspace').read().alertSettings.gold,2.5);assert.equal(page.alertDirty,false);page.onHide();
});

test('a detail whose record disappeared clears stale data and action buttons',()=>{
  fixture();const w=require('../miniprogram/services/workspace');w.savePosition({name:'Test position',market:'US',symbol:'MSFT',currency:'USD',quantity:1,cost:100});
  const id=w.read().positions[0].id,page=loadPage('detail',{kind:'position',id});page.onShow();
  assert.equal(page.data.canEdit,true);assert.equal(page.data.canChart,true);w.removePosition(id);page.onShow();
  assert.ok(page.data.error);assert.equal(page.data.canEdit,false);assert.equal(page.data.canChart,false);assert.equal(page.row,null);assert.deepEqual(page.data.sections,[]);
});

test('chart cache is bounded, mode isolated, tolerates bad storage and does not require a successful write',()=>{
  const {storage}=fixture(),q=require('../miniprogram/services/quotes');
  for(let i=0;i<10;i++)q.rememberChart('US:T'+i,'daily',chart());
  assert.equal(storage.get('signal.charts.v1').length,8);assert.equal(q.cachedChart('US:T0','daily'),null);
  assert.equal(q.cachedChart('US:T9','intraday'),null);assert.equal(q.cachedChart('US:T9','daily').points.length,2);
  storage.set('signal.charts.v1',[{target:'US:T9',mode:'daily',result:{source:'Bad',points:[{},{}]}}]);assert.equal(q.cachedChart('US:T9','daily'),null);
  wx.setStorageSync=()=>{throw Error('Full');};assert.doesNotThrow(()=>q.rememberChart('ASSET:BTC','intraday',chart()));
});

test('chart cold start displays its dated cache; a failed refresh retains it but another mode never reuses it',async()=>{
  fixture();drawing();const q=require('../miniprogram/services/quotes');q.rememberChart('ASSET:BTC','intraday',chart());
  const pending=deferred();q.chart=()=>pending.promise;const page=loadPage('chart',{target:'ASSET:BTC'});page.ready=true;
  const loading=page.load();assert.equal(page.data.hasChart,true);assert.equal(page.data.cached,true);assert.ok(page.data.latest.includes('2026'));
  pending.reject(Error('Offline'));await loading;assert.equal(page.data.hasChart,true);assert.match(page.data.error,/Offline/);
  page.setData({mode:'daily'});await page.load();assert.equal(page.data.hasChart,false);assert.equal(page.result,null);assert.equal(page.data.latest,'');page.onUnload();
});

test('late minute response cannot replace a newly selected daily chart',async()=>{
  fixture();drawing();const q=require('../miniprogram/services/quotes'),minute=deferred(),day=deferred();q.chart=(_,mode)=>mode==='intraday'?minute.promise:day.promise;
  const page=loadPage('chart',{target:'ASSET:BTC'});page.ready=true;const first=page.load();page.setData({mode:'daily'});const second=page.load();
  day.resolve({...chart(),name:'Daily result'});await second;minute.resolve({...chart(),name:'Old minute result'});await first;
  assert.equal(page.data.name,'Daily result');assert.equal(page.renderedKey,'ASSET:BTC|daily');page.onUnload();
});

const sinaRows=day=>[0,1].map(index=>({d:day+' 09:3'+index+':00',o:'100',h:'102',l:'99',c:'101',v:'10'}));
const jsonp=rows=>'/* provider comment */\nstockChart('+JSON.stringify(rows)+');';
test('Sina fallback parses data, rejects scripts/bad OHLC, and preserves the last real session without premarket invention',()=>{
  fixture();const q=require('../miniprogram/services/quotes'),rows=sinaRows('2026-01-05');
  const result=q.parseSinaMinutes(jsonp([...sinaRows('2026-01-02'),...rows,
    {...rows[0],d:'2026-01-05 08:30:00'},{...rows[0],d:'2026-01-05 09:32:00',h:'1'},
    {...rows[0],d:'2099-01-05 09:32:00'},{...rows[0],d:'2026-02-30 09:30:00'},
    {...rows[0],c:'100.5'}]),'US:MSFT');
  assert.equal(result.points.length,2);assert.equal(result.points[0].close,100.5);assert.equal(result.points[0].time,'2026-01-05T14:30:00.000Z');
  assert.equal(result.quote.previous_close,null);assert.equal(result.quote.change_pct,null);assert.equal(result.quote.session,'regular');
  assert.match(result.note,/不含盘前盘后/);assert.match(result.note,/不保证实时/);
  assert.throws(()=>q.parseSinaMinutes('stockChart([]);globalThis.injected=true','US:MSFT'));
  assert.throws(()=>q.parseSinaMinutes('wrongCallback([])','US:MSFT'));
  assert.throws(()=>q.parseSinaMinutes(jsonp(rows),'ASSET:GOLD'));
  assert.throws(()=>q.parseSinaMinutes(jsonp(rows),'US:GC=F'));
  assert.equal(global.injected,undefined);
});

test('minute fallback uses New York summer/winter offsets around DST weekends',()=>{
  fixture();const q=require('../miniprogram/services/quotes');
  for(const [day,hour]of [['2026-03-06','14'],['2026-03-09','13'],['2025-10-31','13'],['2025-11-03','14']]){
    const result=q.parseSinaMinutes(jsonp(sinaRows(day)),'US:MSFT');assert.equal(result.points[0].time,day+'T'+hour+':30:00.000Z');
  }
});

test('US minute chart falls back on Yahoo failures through the already allowed Sina domain',async()=>{
  const {requests,storage}=fixture(),q=require('../miniprogram/services/quotes');
  const pending=q.chart('US:MSFT','intraday');requests[0].success({statusCode:403,data:'Blocked'});
  await new Promise(resolve=>setImmediate(resolve));requests[1].success({statusCode:403,data:'Blocked'});
  await new Promise(resolve=>setImmediate(resolve));assert.match(requests[2].url,/stock\.finance\.sina\.com\.cn\/usstock.*symbol=MSFT&type=1/);
  assert.equal(requests[2].dataType,'text');requests[2].success({statusCode:200,data:jsonp(sinaRows('2026-01-05'))});
  const result=await pending;assert.equal(result.interval,'1m');assert.equal(result.points.length,2);assert.match(result.source,/新浪/);
  assert.equal(storage.get('signal.quotes.v1')[0].symbol,'MSFT');
});

test('an unavailable device cache cannot turn a successful US quote into a chart error',async()=>{
  fixture();const q=require('../miniprogram/services/quotes'),api=require('../miniprogram/services/api');
  wx.getStorageSync=()=>{throw Error('Storage unavailable');};wx.setStorageSync=()=>{throw Error('Full');};
  assert.doesNotThrow(()=>api.cached('market'));assert.deepEqual(q.readQuotes(),[]);
  assert.equal(loadPage('chart',{target:'US:MSFT'}).data.mode,'intraday');
  api.readSource=async url=>{if(url.includes('yahoo'))throw Error('Unavailable');return {data:jsonp(sinaRows('2026-01-05'))};};
  assert.equal((await q.chart('US:MSFT','intraday')).points.length,2);
});

test('a long extended-session chart still gets a bounded, explicitly labelled cache',()=>{
  fixture();const q=require('../miniprogram/services/quotes'),result=chart();
  result.points=Array.from({length:960},(_,i)=>({...result.points[0],time:new Date(Date.UTC(2026,0,5,9,i)).toISOString()}));
  q.rememberChart('US:MSFT','intraday',result);const saved=q.cachedChart('US:MSFT','intraday');
  assert.equal(saved.points.length,400);assert.equal(saved.points[399].time,result.points[959].time);
  assert.match(saved.note,/400/);assert.equal(result.points.length,960);
});

test('leaving an in-flight forecast save cancels the write and preserves its draft',async()=>{
  const {storage,calls}=fixture(),api=require('../miniprogram/services/api'),w=require('../miniprogram/services/workspace');
  const pending=deferred();api.snapshot=()=>pending.promise;let freezes=0;w.freeze=()=>{freezes++;};
  const page=loadPage('editor',{kind:'forecast'});page.input(input('note','Unfinished research'));
  const saving=page.save();page.onUnload();pending.resolve({data:{assets:[{key:'GOLD'}],news:[]}});await saving;
  assert.equal(freezes,0);assert.equal(storage.get(page.draftKey).value.note,'Unfinished research');
  assert.equal(calls.filter(([type])=>['back','tab'].includes(type)).length,0);
});

test('a late save failure after leaving cannot overwrite a reopened editor or show an unrelated toast',async()=>{
  const {calls}=fixture(),api=require('../miniprogram/services/api'),pending=deferred();api.snapshot=()=>pending.promise;
  const page=loadPage('editor',{kind:'forecast'}),saving=page.save();page.onHide();page.onShow();
  pending.reject(Error('Old connection failed'));await saving;
  assert.equal(page.data.error,'');assert.equal(page.data.saving,false);assert.equal(calls.filter(([type])=>type==='toast').length,0);page.onUnload();
});
