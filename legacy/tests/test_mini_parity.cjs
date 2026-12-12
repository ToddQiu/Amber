const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {fixture,loadPage}=require('./mini_harness.cjs');
const event=(dataset={},value='')=>({currentTarget:{dataset},detail:{value}});
const input=()=>({name:'[合成测试] 微软研究',target:'US:MSFT',kind:'stock',stance:'neutral',data_as_of:'2026-10-10',horizon:'一年',facts:'测试事实',scenarios:{},evidence:[]});
function workspace(){return require('../miniprogram/services/workspace');}
function position(extra={}){return {name:'[合成] 微软',market:'US',symbol:'MSFT',currency:'USD',quantity:'10',cost:'100',manual_price:'90',price_date:'2026-10-10',...extra};}

test('cards preserve immutable versions, reject conflict/unsafe evidence, do not turn leads into verified judgments',()=>{
  const {storage}=fixture(),w=workspace();const first=w.saveCard(input());
  assert.equal(first.assessment_status,'insufficient');assert.equal(w.saveCard({...first,base_version:1}).version,1);
  const second=w.saveCard({...first,review:'新复盘',base_version:1});assert.equal(second.version,2);assert.equal(w.versions(first.id)[1].review,'');
  assert.throws(()=>w.saveCard({...first,review:'冲突',base_version:1}),/更新/);
  assert.throws(()=>w.saveCard({...input(),evidence:[{url:'https://safe.com@evil.com',role:'support',excerpt:'不安全'}]}));
  assert.throws(()=>w.saveCard({...input(),data_as_of:'2026-02-30'}));
  assert.equal(storage.size,1);assert.equal(w.cards().length,1);
});
test('storage failures leave prior research intact and malformed stored data is not overwritten',()=>{
  const {storage}=fixture(),w=workspace();const first=w.saveCard(input()),before=JSON.stringify(storage.get(w.KEY));
  wx.setStorageSync=()=>{throw Error('full');};assert.throws(()=>w.saveCard({...first,review:'change',base_version:1}));assert.equal(JSON.stringify(storage.get(w.KEY)),before);
  storage.set(w.KEY,{schema:0});assert.throws(()=>w.read(),/格式异常/);
});
test('asset math handles principal, missing FX and quotes, never treats CNY/USD as 1:1',()=>{
  fixture();const w=workspace();w.savePosition(position());w.saveAccount({principal:'10000',cash:'100',USD:'7',HKD:'',KRW:''});
  let result=w.portfolio();assert.equal(result.total,6400);assert.equal(result.loss_pct,36);assert.equal(result.rows[0].daily_pnl,null);
  result=w.portfolio([{market:'US',symbol:'MSFT',price:110,previous_close:100,currency:'USD',source:'合成来源',price_time:new Date().toISOString(),quote_status:'delayed'}]);
  assert.equal(result.total,7800);assert.equal(result.rows[0].daily_pnl,100);
  w.savePosition(position({symbol:'NVDA',manual_price:'',price_date:''}));result=w.portfolio();assert.equal(result.total,null);assert.equal(result.loss_pct,null);
  w.saveAccount({principal:'0',cash:'0',USD:'',HKD:'',KRW:''});assert.equal(w.portfolio().total,null);assert.equal(w.portfolio().loss_pct,null);
  assert.throws(()=>w.savePosition(position({quantity:'NaN'})));assert.throws(()=>w.savePosition(position({manual_price:'90',price_date:''})));
  w.clearPositions();assert.equal(w.portfolio().total,0);
  w.savePosition(position({quantity:'0',manual_price:'',price_date:''}));assert.equal(w.portfolio().total,0);assert.equal(w.portfolio().rows[0].pnl_pct,null);
});
test('forward records reject old/future/unidentified quotes, gaps remain missing rather than backfilled',()=>{
  fixture();const w=workspace(),quote={key:'GOLD',price:100,source:'合成来源',price_time:new Date().toISOString(),quote_status:'live'};
  const row=w.freeze({stance:'bullish',horizon:'15m'},quote,{news:[]});assert.equal(w.statistics()[0].pending,1);
  assert.throws(()=>w.freeze({stance:'bearish',horizon:'15m'},quote,{}),/待核对/);
  assert.throws(()=>w.freeze({stance:'bullish',horizon:'1h'},{...quote,price_time:'2000-01-01T00:00:00Z'},{}));
  assert.throws(()=>w.freeze({stance:'bullish',horizon:'1h'},{...quote,price_time:'2999-01-01T00:00:00Z'},{}));
  assert.throws(()=>w.freeze({stance:'bullish',horizon:'1h'},{...quote,source:''},{}));
  const realNow=Date.now;Date.now=()=>new Date(row.due_at).getTime()+60*1000;
  try{w.advance([{...quote,price:101,price_time:new Date(Date.now()).toISOString()}]);assert.equal(w.read().forecasts[0].actual_pct,1.0000000000000009);
    const btc=w.freeze({stance:'bearish',horizon:'15m'},{...quote,key:'BTC',price_time:new Date(Date.now()).toISOString()},{});
    Date.now=()=>new Date(btc.due_at).getTime()+86400000;w.advance([{...quote,key:'BTC',price:80,price_time:new Date(Date.now()).toISOString()}]);
    assert.equal(w.read().forecasts[1].status,'missing');assert.equal(w.statistics().find(row=>row.asset==='BTC'&&row.horizon==='15m').evaluated,0);
  }finally{Date.now=realNow;}
});
test('ETF uses desktop overlap math, retains negative/cash items and missing snapshots are not zero',()=>{
  fixture();const etf=require('../miniprogram/services/etf'),files=require('../miniprogram/services/files');
  const a=files.parseHoldings('公司,代码,权重,类型\n"A, inc",AAA,70,stock\n现金,USD,31,cash\n负项目,BBB,-1,stock','IGV','2026-10-10');
  const b=files.parseHoldings('公司,代码,权重\nA,AAA,20\nB,CCC,80','BUG','2026-10-10');
  assert.equal(etf.etfStatistics(a).total,100);assert.equal(a.holdings.length,3);assert.deepEqual(etf.etfOverlap(a,b),{weight:20,count:1});
  assert.equal(etf.etfOverlap(a,undefined),null);assert.throws(()=>files.parseHoldings('公司,代码,权重\nA,AAA,','IGV','2026-10-10'));
  assert.throws(()=>files.csvRows('"unclosed'));assert.equal(a.holdings[0].name,'A, inc');
  assert.throws(()=>files.csvRows('"bad"unexpected,1'));
  assert.throws(()=>files.parseHoldings('公司,代码,权重\nA,AAA,  ','IGV','2026-10-10'));
  assert.equal(files.csvRows('"line\nnext","a""b"')[0][0],'line\nnext');
  assert.equal(files.csvCell('=SUM(1,2)'),"\"'=SUM(1,2)\"");assert.equal(files.csvCell(-1),'"-1"');
});
test('research and backtest validation sections preserve search and details',()=>{
  const {calls}=fixture(),page=loadPage('research');page.onShow();assert.equal(page.data.tabs.length,3);
  for(const key of ['cards','etf','earnings','forecasts','inputs','stats']){page.tabChange(event({key}));assert.equal(page.data.tab,key);assert.equal(typeof page.data.total,'number');assert.equal(page.data.inValidation,['forecasts','inputs','stats'].includes(key));}
  page.tabChange(event({key:'landscape'}));assert.equal(page.data.total,25);page.open(event({index:0}));assert.match(calls.at(-1)[1].url,/kind=company/);
  const detail=loadPage('detail',{kind:'company',id:'microsoft'});detail.onShow();assert.equal(detail.data.error,'');assert.ok(detail.data.sections.length>=10);assert.equal(detail.data.scenarios.length,3);
  detail.createResearch();assert.match(calls.at(-1)[1].url,/seed=/);
  page.tabChange(event({key:'earnings'}));page.pickerChange(event({key:'daysIndex'},'3'));assert.ok(page.data.total>30);
  page.paginate(event({step:1}));assert.equal(page.data.page,1);page.queryChange(event({},'No such 999999 company'));assert.equal(page.data.total,0);assert.equal(page.data.page,0);
  page.onHide();
});
test('news opens a second-level native detail with sources and unknown IDs give an actionable error',()=>{
  const {calls}=fixture(),nav=require('../miniprogram/services/navigation');
  workspace().saveInbox({title:'[合成测试] 微软研究消息',summary:'仅用于详情导航测试',source:'Synthetic fixture',url:'https://example.com/test-news',target:'US:MSFT',published_at:new Date().toISOString()});
  const news=nav.allNews();assert.ok(news.length);
  const page=loadPage('detail',{kind:'news',id:news[0].id});page.onShow();assert.equal(page.data.error,'');assert.ok(page.data.sources[0].url);assert.equal(page.data.canResearch,true);
  page.source(event({index:0}));assert.equal(calls.at(-1)[0],'clipboard');
  const unknown=loadPage('detail',{kind:'news',id:'notfound'});unknown.onShow();assert.match(unknown.data.error,/未找到/);
  const stock=loadPage('detail',{kind:'instrument',id:'US:UNKNOWN'});stock.onShow();assert.equal(stock.data.canChart,true);
  const nonlisted=loadPage('detail',{kind:'company',id:'a16z'});nonlisted.onShow();assert.equal(nonlisted.data.canChart,false);
  const monitor=loadPage('monitor',{tab:'watchlist'});monitor.onShow();const index=monitor.data.rows.findIndex(row=>row.key==='COMPANY:microsoft');
  monitor.open(event({index}));assert.match(calls.at(-1)[1].url,/kind=company&id=microsoft/);monitor.onHide();
});
test('editor saves research and evidence, keeps drafts on hide and private share links contain no holdings',async()=>{
  const {storage}=fixture(),page=loadPage('editor',{kind:'card'});
  page.input(event({key:'name'},'测试'));page.input(event({key:'target'},'US:MSFT'));page.input(event({key:'facts'},'测试事实'));
  page.addEvidence();page.evidenceInput(event({index:0,key:'url'},'https://example.com/test'));page.evidenceInput(event({index:0,key:'excerpt'},'测试摘录'));
  page.onHide();assert.ok(storage.get(page.draftKey));await page.save();assert.equal(page.data.error,'');assert.equal(workspace().cards().length,1);assert.equal(storage.get(page.draftKey),undefined);
  const row=workspace().cards()[0],detail=loadPage('detail',{kind:'card',id:row.id});detail.onShow();assert.equal(detail.data.canEdit,true);
  assert.equal(detail.onShareAppMessage().path,'/pages/research/index');assert.doesNotMatch(JSON.stringify(detail.onShareAppMessage()),/测试事实|MSFT|card-/);
});
test('portfolio delete and clear require confirmation, cancel changes nothing',()=>{
  const {modals}=fixture(),w=workspace(),row=w.savePosition(position()),page=loadPage('portfolio');page.onShow();page.remove(event({id:row.id}));
  assert.equal(w.read().positions.length,1);modals.at(-1).success({confirm:false});assert.equal(w.read().positions.length,1);
  page.clear();modals.at(-1).success({confirm:true});assert.equal(w.read().positions.length,0);assert.equal(page.data.count,0);
});
test('Yahoo parser verifies symbol, positive OHLC, extended session and currency; no realtime claim',()=>{
  fixture();const q=require('../miniprogram/services/quotes'),at=Math.floor(Date.now()/1000);
  const payload={chart:{result:[{meta:{symbol:'MSFT',currency:'USD',regularMarketPrice:101,regularMarketTime:at-600,chartPreviousClose:100,currentTradingPeriod:{post:{start:at-300,end:at+1000}}},timestamp:[at],indicators:{quote:[{open:[101],high:[103],low:[100],close:[102],volume:[100]}]}}]}};
  const result=q.parseYahoo(payload,'US:MSFT');assert.equal(result.quote.price,102);assert.equal(result.quote.session,'post');assert.equal(result.quote.quote_status,'delayed');
  assert.throws(()=>q.parseYahoo(payload,'US:AAPL'));assert.throws(()=>q.parseYahoo({chart:{result:[{}]}},'US:MSFT'));
  payload.chart.result[0].indicators.quote[0].high=[90];assert.equal(q.parseYahoo(payload,'US:MSFT').points.length,0);
});
test('opening a multi-month daily/weekly chart never uses the range baseline as daily P&L',()=>{
  fixture();const q=require('../miniprogram/services/quotes'),at=Math.floor(Date.now()/1000);
  const payload={chart:{result:[{meta:{symbol:'MSFT',currency:'USD',regularMarketPrice:102,regularMarketTime:at,chartPreviousClose:50},timestamp:[at-86400,at],indicators:{quote:[{open:[100,101],high:[101,103],low:[99,100],close:[100,102]}]}}]}};
  assert.equal(q.parseYahoo(payload,'US:MSFT','daily').quote.previous_close,100);
  assert.equal(q.parseYahoo(payload,'US:MSFT','weekly').quote.previous_close,null);
  payload.chart.result[0].timestamp=[at-3*86400,at-2*86400];assert.equal(q.parseYahoo(payload,'US:MSFT','daily').quote.previous_close,null);
});
test('social does not collect unexpressed discussions or mislabel news as native platform posts',()=>{
  fixture();const w=workspace();assert.throws(()=>w.saveSocial({platform:'X',stance:'neutral',excerpt:'讨论',url:'https://x.com/test'}));
  const row=w.saveSocial({platform:'Trump',stance:'bearish',excerpt:'[合成] 明确表态',url:'https://x.com/test',as_of:'2026-10-10'});assert.equal(row.platform,'Trump');
  const page=loadPage('monitor',{tab:'social'});page.onShow();assert.equal(page.data.rows.length,1);
});
test('all native buttons/events have real handlers and routes/icons exist',()=>{
  fixture();const app=require('../miniprogram/app.json'),root=path.resolve(__dirname,'../miniprogram');
  for(const route of app.pages){const pageName=route.split('/')[1],page=loadPage(pageName),source=fs.readFileSync(path.join(root,route+'.wxml'),'utf8');
    for(const match of source.matchAll(/bind(?:tap|input|change|confirm|refresh|filter|expand|favorite)="([a-zA-Z]+)"/g))assert.equal(typeof page[match[1]],'function',route+': '+match[1]);
    for(const match of source.matchAll(/src="(\/static\/[^"{}]+)"/g))assert.ok(fs.existsSync(path.join(root,match[1])),match[1]);
  }
});
test('technical indicators match desktop formulas and handle short, flat, rising and falling samples',()=>{
  const t=require('../miniprogram/services/technical');assert.equal(t.rsi([1,2,3]),null);assert.equal(t.rsi(Array(20).fill(100)),50);
  assert.equal(t.rsi(Array.from({length:40},(_,i)=>i+1)),100);assert.equal(t.rsi(Array.from({length:40},(_,i)=>40-i)),0);
  const rows=t.analyze(Array.from({length:60},(_,i)=>({close:i+1})));assert.equal(rows.find(row=>row.label==='MA20').value,50.5);
  assert.ok(Math.abs(rows.find(row=>row.label==='BOLL 上轨').value-(50.5+2*Math.sqrt(33.25)))<1e-10);
  assert.equal(rows.filter(row=>row.label.startsWith('MACD')).length,3);
});
test('research remembers per-tab searches and filters after reopening, including correct Eastern winter dates',()=>{
  fixture();const page=loadPage('research');page.onShow();page.queryChange(event({},'Microsoft'));
  page.tabChange(event({key:'landscape'}));assert.equal(page.data.query,'');page.queryChange(event({},'IBM'));
  page.pickerChange(event({key:'entityIndex'},'1'));page.tabChange(event({key:'cards'}));assert.equal(page.data.query,'Microsoft');page.onHide();
  const again=loadPage('research');again.onShow();assert.equal(again.data.query,'Microsoft');again.tabChange(event({key:'landscape'}));
  assert.equal(again.data.query,'IBM');assert.equal(again.data.entityIndex,1);again.onHide();
  const {easternDay}=require('../miniprogram/services/earnings');
  assert.equal(easternDay(Date.parse('2026-01-01T04:30:00Z')),'2025-12-31');
  assert.equal(easternDay(Date.parse('2026-07-01T04:30:00Z')),'2026-07-01');
});
test('desktop research import is local, atomic, version preserving and duplicate/conflict safe',()=>{
  const {storage}=fixture(),w=workspace(),files=require('../miniprogram/services/files'),identifier='a'.repeat(32);
  const desktop={schema_version:1,truncated:true,inputs:[{kind:'research_card',identity:identifier,version:1,observed_at:'2026-10-01T00:00:00Z',payload:{...input(),id:identifier}}]};
  const parsed=files.parseDesktopResearch(JSON.stringify(desktop));assert.equal(parsed.truncated,true);assert.deepEqual(w.importCards(parsed.rows),{imported:1,skipped:0});
  assert.deepEqual(w.importCards(parsed.rows),{imported:0,skipped:1});const row=w.cards()[0];w.saveCard({...row,review:'手机更新',base_version:1});
  assert.equal(w.cards()[0].version,2);assert.equal(w.read().inputs.length,1);assert.equal(w.read().positions.length,0);
  const before=JSON.stringify(storage.get(w.KEY)),conflict=JSON.parse(JSON.stringify(parsed.rows));conflict[0].card.facts='被修改的旧版';
  assert.throws(()=>w.importCards(conflict),/冲突/);assert.equal(JSON.stringify(storage.get(w.KEY)),before);
  desktop.inputs[0].payload.evidence=[{url:'javascript:bad',excerpt:'x',role:'support'}];assert.throws(()=>files.parseDesktopResearch(JSON.stringify(desktop)));
  const detail=loadPage('detail',{kind:'input',id:parsed.rows[0].input.id});detail.onShow();assert.equal(detail.data.private,true);
});
test('fund directory NAV validates identity/date and does not invent prior close or intraday prices',()=>{
  fixture();const q=require('../miniprogram/services/quotes');
  const data={ErrCode:0,Datas:[{CODE:'000001',NAME:'测试基金',FundBaseInfo:{FCODE:'000001',DWJZ:1.168,FSRQ:'2026-10-09',FTYPE:'混合型'}}]};
  const rows=q.parseFundSearch(data);assert.equal(rows[0].quote.price,1.168);assert.equal(rows[0].quote.previous_close,null);assert.equal(rows[0].quote.price_time,'2026-10-09');
  data.Datas[0].FundBaseInfo.FSRQ='2026-02-30';assert.equal(q.parseFundSearch(data)[0].quote,null);
  data.Datas[0].FundBaseInfo.FSRQ='2999-01-01';assert.equal(q.parseFundSearch(data)[0].quote,null);
  assert.throws(()=>q.parseFundSearch(null),/暂不可用/);
});
