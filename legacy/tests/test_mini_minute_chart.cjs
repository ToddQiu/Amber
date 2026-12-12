const test=require('node:test');
const assert=require('node:assert/strict');
const {fixture,loadPage}=require('./mini_harness.cjs');
const at=Math.floor((Date.now()-3600000)/60000)*60;
const payload=symbol=>({chart:{result:[{meta:{symbol,dataGranularity:'1m',regularMarketTime:at+60,regularMarketPrice:101,currency:'USD'},
  timestamp:[at,at+60],indicators:{quote:[{open:[100,102],high:[103,104],low:[99,100],close:[102,101],volume:[10,20]}]}}]}});
function canvasFixture(){
  const commands=[];
  const ctx={};
  for(const method of ['setFillStyle','fillRect','setStrokeStyle','setLineWidth','beginPath','moveTo','lineTo','stroke','draw'])ctx[method]=(...args)=>commands.push([method,args]);
  wx.createCanvasContext=()=>ctx;
  wx.createSelectorQuery=()=>{let callback;const query={in:()=>query,select:()=>query,boundingClientRect:value=>{callback=value;return query;},exec:()=>callback({width:320})};return query;};
  return commands;
}

test('all stock market minute charts request 1m and preserve real OHLC',async()=>{
  for(const [target,symbol] of [['US:MU','MU'],['CN:600519','600519.SS'],['HK:700','0700.HK'],['KR:005930','005930.KS']]){
    const {requests}=fixture(),quotes=require('../miniprogram/services/quotes');
    const pending=quotes.chart(target,'intraday');
    assert.match(requests[0].url,/interval=1m&range=1d/);
    requests[0].success({statusCode:200,data:payload(symbol)});
    const result=await pending;
    assert.equal(result.lineOnly,false);assert.equal(result.interval,'1m');assert.equal(result.points[0].open,100);
    assert.equal(Date.parse(result.points[1].time)-Date.parse(result.points[0].time),60000);
  }
});

test('BTC requests sixty-second Coinbase buckets, not five-minute buckets',async()=>{
  const {requests}=fixture(),q=require('../miniprogram/services/quotes'),pending=q.chart('ASSET:BTC','intraday');
  assert.match(requests[0].url,/granularity=60$/);
  requests[0].success({statusCode:200,data:[[at+60,100,104,102,101,20],[at,99,103,100,102,10]]});
  const result=await pending;assert.equal(result.interval,'1m');assert.equal(result.points[0].open,100);assert.match(result.note,/300 根/);
});

test('gold, oil and yield minute charts expose real reference instruments, never generate OHLC from observations',async()=>{
  for(const [asset,symbol,label] of [['GOLD','GC=F',/不是 XAU/],['OIL','CL=F',/WTI 连续期货/],['US5Y','^FVX',/不是债券价格/]]){
    const {requests,storage}=fixture(),q=require('../miniprogram/services/quotes'),pending=q.chart('ASSET:'+asset,'intraday');
    assert.match(requests[0].url,/interval=1m/);assert.match(requests[0].url,/includePrePost=false/);
    requests[0].success({statusCode:200,data:payload(symbol)});
    const result=await pending;assert.equal(result.lineOnly,false);assert.equal(result.points[0].open,100);assert.match(result.note,label);
    assert.equal(storage.has('signal.quotes.v1'),false);
  }
});

test('minute parser merges in-bucket updates and rejects a mismatched source interval',()=>{
  fixture();const q=require('../miniprogram/services/quotes'),data=payload('MU'),row=data.chart.result[0];
  row.timestamp=[at,at+30];
  const result=q.parseYahoo(data,'US:MU','intraday');assert.equal(result.points.length,1);
  assert.deepEqual([result.points[0].open,result.points[0].high,result.points[0].low,result.points[0].close,result.points[0].volume],[100,104,99,101,20]);
  row.meta.dataGranularity='5m';assert.throws(()=>q.parseYahoo(data,'US:MU','intraday'),/周期.*不符/);
});

test('native minute chart draws bodies/wicks, selects correct OHLC and can navigate every minute',()=>{
  fixture();const commands=canvasFixture(),page=loadPage('chart',{target:'ASSET:BTC'});page.ready=true;
  page.result={lineOnly:false,points:Array.from({length:200},(_,i)=>({time:new Date((at+i*60)*1000).toISOString(),open:100+i,high:102+i,low:99+i,close:101+i}))};
  page.draw();assert.equal(page.data.mode,'intraday');assert.ok(page.displayPoints.length<60);assert.equal(page.displayPoints.at(-1).close,300);
  assert.equal(commands.filter(([method])=>method==='fillRect').length,1+page.displayPoints.length);
  const first=page.displayPoints[0];page.inspect({detail:{x:page.xAt(0)}});assert.match(page.data.latest,new RegExp('开 '+first.open));
  page.windowChange({detail:{value:0}});assert.equal(page.displayPoints[0].open,100);
  page.latestWindow();assert.equal(page.displayPoints.at(-1).close,300);
});

test('NAV stays a line, saved unsupported fund minute preference is ignored, and error clears inspection',async()=>{
  const {storage}=fixture();storage.set('signal.chart.preferences',{'FUND:000001':'intraday'});
  const commands=canvasFixture(),page=loadPage('chart',{target:'FUND:000001'});page.ready=true;
  assert.equal(page.data.mode,'daily');assert.equal(page.data.modes[0].disabled,true);
  page.result={lineOnly:true,points:[{time:'2026-10-01',close:1},{time:'2026-10-02',close:1.1}]};page.draw();
  assert.equal(commands.filter(([method])=>method==='fillRect').length,1);
  const q=require('../miniprogram/services/quotes');q.chart=async()=>{throw Error('来源暂不可用');};await page.load();
  assert.equal(page.displayPoints,null);page.inspect({detail:{x:100}});assert.equal(page.data.latest,'');assert.match(page.data.error,/来源暂不可用/);
});
