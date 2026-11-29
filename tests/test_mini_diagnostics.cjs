const test=require('node:test');
const assert=require('node:assert/strict');
const {fixture,loadPage}=require('./mini_harness.cjs');
const turn=()=>new Promise(resolve=>setImmediate(resolve));

function payload(url){
  const at=new Date().toISOString(),stamp=Math.floor(Date.now()/1000);
  if(url.includes('feed.mix'))return {result:{status:{code:0},data:[{title:'Synthetic news',ctime:String(stamp),url:'https://finance.sina.com.cn/test-only.shtml'}]}};
  if(url.includes('gold-api'))return {symbol:'XAU',currency:'USD',price:100,updatedAt:at};
  if(url.includes('coinbase'))return {time:at,price:'100'};
  if(url.includes('stock.finance'))return {minLine_1d:[['',100,0,0,0,at.slice(0,19).replace('T',' ')]]};
  if(url.includes('fred'))return 'observation_date,DGS5\n2026-01-02,4.00';
  if(url.includes('yahoo'))return {chart:{result:[{meta:{symbol:'MSFT',regularMarketPrice:100,regularMarketTime:stamp,dataGranularity:'1d'},timestamp:[stamp],indicators:{quote:[{open:[100],high:[101],low:[99],close:[100]}]}}],error:null}};
  if(url.includes('fundsuggest'))return {ErrCode:0,Datas:[{CODE:'000001',NAME:'Synthetic fund'}]};
  if(url.includes('tradingview'))return {data:[{s:'NASDAQ:AAPL',d:['AAPL',1000000]}]};
  if(url.includes('nasdaq'))return {data:{symbol:'msft',yearlyForecast:{rows:[{fiscalEnd:'Jun 2027',consensusEPSForecast:10,noOfEstimates:20}]}}};
  if(url.includes('gtimg')){const f=Array(48).fill('');f[1]='Apple';f[2]='AAPL.OQ';f[3]='100';f[4]='99';f[30]='2026-01-02 16:00:00';f[46]='Apple Inc.';return {code:0,data:{usAAPL:{qt:{usAAPL:f}}}};}
  return {ErrCode:0,Data:{LSJZList:[{FSRQ:'2026-01-02',DWJZ:'1.01'}]}};
}
test('all allowed hosts are checked with validated samples, bounded concurrency and no private data writes',async()=>{
  const {storage}=fixture(),seen=[];storage.set('signal.workspace.v1',{private:'do not send'});
  let active=0,max=0;
  wx.request=options=>{seen.push(options.url);max=Math.max(max,++active);setImmediate(()=>{active--;options.success({statusCode:200,data:payload(options.url)});});};
  const d=require('../miniprogram/services/diagnostics'),updates=[];
  const first=d.check(state=>updates.push(state)),second=d.check();assert.equal(first,second);
  const rows=await first;
  const total=require('../miniprogram/services/direct').DOMAINS.length;assert.equal(rows.length,total);assert.equal(rows.filter(row=>row.phase==='ok').length,total);assert.ok(max<=3);
  assert.deepEqual([...new Set(seen.map(url=>new URL(url).origin))].sort(),require('../miniprogram/services/direct').DOMAINS.slice().sort());
  assert.equal(d.state().checking,false);assert.ok(updates.some(state=>state.checking));
  assert.deepEqual([...storage.entries()],[['signal.workspace.v1',{private:'do not send'}]]);
  assert.ok(seen.every(url=>!url.includes('do%20not')));
});
test('200 responses with unusable data are not reported as successful connections',async()=>{
  fixture();wx.request=options=>options.success({statusCode:200,data:'<html>blocked</html>'});
  const rows=await require('../miniprogram/services/diagnostics').check();
  assert.ok(rows.every(row=>row.phase==='error'&&row.status==='响应数据不可用'&&row.detail));
});
test('an empty successful news response is not reported as an effective news feed',async()=>{
  fixture();wx.request=options=>options.success({statusCode:200,data:options.url.includes('feed.mix')?{result:{status:{code:0},data:[]}}:payload(options.url)});
  const rows=await require('../miniprogram/services/diagnostics').check();
  assert.equal(rows[0].phase,'error');assert.match(rows[0].detail,/没有有效资讯/);
});
test('manual checks retry a repaired domain immediately while normal reads keep the error backoff',async()=>{
  const {requests}=fixture(),api=require('../miniprogram/services/api'),url=require('../miniprogram/services/direct').URLS.gold;
  let first=api.readSource(url,60000);requests[0].fail({errMsg:'request:fail url not in domain list'});await assert.rejects(first,/request 域名/);
  await assert.rejects(api.readSource(url,60000),/request 域名/);assert.equal(requests.length,1);
  first=api.readSource(url,0,{recheck:true});requests[1].success({statusCode:200,data:payload(url)});await first;assert.equal(requests.length,2);
});
test('diagnostic cache bypass requests fresh data but does not bypass HTTP 429 or 403 backoff',async()=>{
  const {requests}=fixture(),api=require('../miniprogram/services/api'),url=require('../miniprogram/services/direct').URLS.gold;
  let task=api.readSource(url,60000);requests[0].success({statusCode:200,data:payload(url)});await task;
  await api.readSource(url,60000);assert.equal(requests.length,1);
  task=api.readSource(url,0,{recheck:true});requests[1].success({statusCode:429,header:{'Retry-After':'900'}});await assert.rejects(task,/HTTP 429/);
  await assert.rejects(api.readSource(url,0,{recheck:true}),/HTTP 429/);assert.equal(requests.length,2);
  const second=url+'?test=403';task=api.readSource(second,0);requests[2].success({statusCode:403});await assert.rejects(task,/HTTP 403/);
  await assert.rejects(api.readSource(second,0,{recheck:true}),/HTTP 403/);assert.equal(requests.length,3);
});
test('settings can be closed and recreated during a diagnostic without stale UI writes or a stuck spinner',async()=>{
  const {requests}=fixture(),old=loadPage('settings');old.onShow();
  const task=old.checkConnection();await turn();old.onUnload();
  old.setData=()=>{throw Error('Unloaded page must not be updated');};
  const current=loadPage('settings');current.onShow();assert.equal(current.data.checking,true);
  let cursor=0;
  const total=require('../miniprogram/services/direct').DOMAINS.length;
  while(cursor<total){while(cursor<requests.length)requests[cursor++].fail({errMsg:'request:fail url not in domain list'});await turn();}
  await task;await turn();assert.equal(current.data.checking,false);assert.equal(current.data.checks.length,total);assert.ok(current.data.summary.includes('未通过 '+total));
  current.onUnload();
});
test('fund NAV rejects provider errors, empty and impossible data and preserves ordered confirmed prices',()=>{
  fixture();const {parseFundHistory}=require('../miniprogram/services/quotes');
  for(const data of [null,{}, {ErrCode:null,Data:{LSJZList:[]}}, {ErrCode:0,Data:{LSJZList:[]}}, {ErrCode:0,Data:{LSJZList:[null,{FSRQ:'2099-01-01',DWJZ:'1'},{FSRQ:'2026-01-01',DWJZ:'Infinity'}]}}])assert.throws(()=>parseFundHistory(data));
  assert.deepEqual(parseFundHistory({ErrCode:'0',Data:{LSJZList:[{FSRQ:'2026-01-03',DWJZ:'1.2'},{FSRQ:'2026-01-02',DWJZ:'1.1'}]}}),[{time:'2026-01-02',close:1.1},{time:'2026-01-03',close:1.2}]);
});
