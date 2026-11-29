const test=require('node:test');
const assert=require('node:assert/strict');
const {fixture,loadPage}=require('./mini_harness.cjs');
const event=(dataset={},value='')=>({currentTarget:{dataset},detail:{value}});
const ws=()=>require('../miniprogram/services/workspace');
const position={name:'[合成] 微软',market:'US',symbol:'MSFT',currency:'USD',quantity:2,cost:100,manual_price:110,price_date:'2026-10-10',business:'合成业务'};
test('full local backup restores all records/FX/favorites in one write; cancel/failure leaves originals intact',()=>{
  const {storage,modals}=fixture(),w=ws();w.savePosition(position);w.saveAccount({principal:2000,cash:100,USD:7});
  w.saveWatch({key:'HK:00700',name:'[合成] 腾讯',brief:'合成简介',reviewedAt:'2026-10-10'});
  const favorites=require('../miniprogram/services/favorites');favorites.toggle('HK:00700');
  const content=w.exportData();w.clearPositions();favorites.clear();w.restoreBackup(content);
  assert.equal(w.portfolio().total,1640);assert.deepEqual(favorites.read(),['HK:00700']);assert.equal(w.read().watchlist.length,1);
  const before=JSON.stringify(storage.get(w.KEY));wx.setStorageSync=()=>{throw Error('disk full');};
  assert.throws(()=>w.restoreBackup(content),/disk full/);assert.equal(JSON.stringify(storage.get(w.KEY)),before);
  wx.chooseMessageFile=options=>options.success({tempFiles:[{path:'/synthetic.json',size:100}]});
  wx.getFileSystemManager=()=>({readFile:options=>options.success({data:content})});
  const page=loadPage('settings');page.restore();modals.at(-1).success({confirm:false});assert.equal(JSON.stringify(storage.get(w.KEY)),before);
});
test('malformed or hostile backups never overwrite private data; numeric strings normalize before asset sums',()=>{
  const {storage}=fixture(),w=ws();w.savePosition(position);w.saveAccount({principal:2000,cash:100,USD:7});
  const original=w.exportData(),before=JSON.stringify(storage.get(w.KEY));
  for(const alter of [v=>{v.account=null;},v=>{v.account.rates.USD=-1;},v=>{v.positions[0].manual_price=0;},v=>{v.positions.push(v.positions[0]);},
    v=>{v.alertSettings.gold=0;},v=>{v.cards=[{id:'x',version:0}];},v=>{v.favorites=['__proto__'];}]){
    const value=JSON.parse(original);alter(value);assert.throws(()=>w.restoreBackup(JSON.stringify(value)));assert.equal(JSON.stringify(storage.get(w.KEY)),before);
  }
  assert.throws(()=>w.restoreBackup(original.replace('"schema": 1','"schema": 1, "__proto__": {}')),/不安全/);
  const value=JSON.parse(original);value.account.cash='100';value.positions[0].quantity='2';w.restoreBackup(JSON.stringify(value));
  assert.equal(w.portfolio().total,1640);assert.equal(typeof w.read().account.cash,'number');
});
test('backup byte budget counts Chinese/emoji rather than JS UTF-16 length',()=>{
  fixture();const {bytes}=require('../miniprogram/services/validation');assert.equal(bytes('A中文😀'),11);
  const w=ws(),before=w.exportData();assert.throws(()=>w.change(value=>{value.inputs=[{id:'big',text:'中'.repeat(250000)}];}),/容量/);
  assert.equal(w.exportData(),before);
});
test('custom watchlist supports editing/removal with private positions/research unaffected and real routes',async()=>{
  const {calls,modals}=fixture(),w=ws(),editor=loadPage('editor',{kind:'watch'});
  for(const [key,value]of Object.entries({key:'HK:00700',name:'[合成] 腾讯',brief:'合成业务'}))editor.input(event({key},value));
  await editor.save();assert.equal(editor.data.error,'');w.savePosition(position);
  const monitor=loadPage('monitor',{tab:'watchlist'});monitor.onShow();let index=monitor.data.rows.findIndex(row=>row.key==='HK:00700');assert.ok(index>=0);
  monitor.open(event({index}));assert.match(calls.at(-1)[1].url,/kind=instrument/);
  monitor.editWatch(event({key:'HK:00700'}));assert.match(calls.at(-1)[1].url,/kind=watch/);
  monitor.favorite(event({key:'HK:00700'}));assert.ok(require('../miniprogram/services/favorites').read().includes('HK:00700'));
  monitor.removeWatch(event({key:'HK:00700'}));modals.at(-1).success({confirm:false});assert.equal(w.read().watchlist.length,1);
  monitor.removeWatch(event({key:'HK:00700'}));modals.at(-1).success({confirm:true});assert.equal(w.read().watchlist.length,0);assert.equal(w.read().positions.length,1);
  assert.deepEqual(require('../miniprogram/services/favorites').read(),[]);monitor.onHide();
});
test('real weekly OHLC preserves first open/extrema/last close and sums volume, never fabricates line OHLC',()=>{
  fixture();const q=require('../miniprogram/services/quotes'),rows=[
    {time:'2026-10-06T00:00:00Z',open:12,high:15,low:11,close:14,volume:2},
    {time:'2026-10-05T00:00:00Z',open:10,high:13,low:9,close:12,volume:1},
    {time:'2026-10-12T00:00:00Z',open:14,high:16,low:13,close:15,volume:3}];
  const weekly=q.weekly(rows);assert.equal(weekly.length,2);assert.equal(weekly[0].open,10);assert.equal(weekly[0].high,15);
  assert.equal(weekly[0].low,9);assert.equal(weekly[0].close,14);assert.equal(weekly[0].volume,3);assert.equal(weekly[0].partial,true);
  const line=q.weekly(rows.map(row=>({time:row.time,close:row.close})));assert.equal(line[0].close,14);assert.equal(line[0].open,undefined);
});
test('XLSX imports multiple ETF sheets, percentage cells, negative/cash/future rows with distinct dates atomically',()=>{
  fixture();const files=require('../miniprogram/services/files'),XLSX=require('../.qa-runtime/xlsx/node_modules/xlsx');
  const book=XLSX.utils.book_new();
  for(const [symbol,date]of [['IGV','2026-10-02'],['WCLD','2026-10-05']]){
    const sheet=XLSX.utils.aoa_to_sheet([['持仓日期',date],['公司','代码','权重','类型'],['合成公司','TEST',0.2,'stock'],['现金','USD',81,'cash'],['期货','FUT',-1,'future']]);
    sheet.C3.z='0.00%';XLSX.utils.book_append_sheet(book,sheet,symbol);
  }
  const buffer=XLSX.write(book,{type:'array',bookType:'xlsx'}),funds=files.parseWorkbook(buffer,'2026-01-01');
  assert.deepEqual(Object.keys(funds),['IGV','WCLD']);assert.equal(funds.IGV.as_of,'2026-10-02');assert.equal(funds.WCLD.as_of,'2026-10-05');
  assert.equal(funds.IGV.holdings[0].weight,20);assert.equal(funds.IGV.holdings[2].weight,-1);assert.equal(funds.IGV.holdings[2].type,'future');
  assert.throws(()=>files.parseWorkbook(new ArrayBuffer(200)),/有效/);
  const data=new Uint8Array(buffer.slice(0)),view=new DataView(data.buffer);let modified=false;
  for(let i=0;i<data.length-46;i++)if(view.getUint32(i,true)===0x02014b50){view.setUint32(i+24,9000000,true);modified=true;break;}
  assert.ok(modified);assert.throws(()=>files.parseWorkbook(data.buffer),/展开/);
});
test('Excel ambiguity/malformed weights refuses entire import, CSV retains explicit zero weights',()=>{
  fixture();const files=require('../miniprogram/services/files'),XLSX=require('../.qa-runtime/xlsx/node_modules/xlsx');
  const book=XLSX.utils.book_new(),sheet=XLSX.utils.aoa_to_sheet([['持仓','2026-10-05'],['下载','2026-10-06'],['公司','代码','权重'],['合成','TEST',10]]);
  XLSX.utils.book_append_sheet(book,sheet,'IGV');assert.throws(()=>files.parseWorkbook(XLSX.write(book,{type:'array',bookType:'xlsx'})),/多个日期/);
  const fund=files.parseHoldings('公司,代码,权重\n合成,TEST,0','IGV','2026-10-05');assert.equal(fund.holdings[0].weight,0);
});
test('paper returns match desktop both sides including neutral; costs are frozen and grouped, Brier compares 0.5 baseline',()=>{
  fixture();const w=ws(),p=require('../miniprogram/services/paper'),quote={key:'BTC',price:100,source:'[合成]test',price_time:new Date().toISOString(),quote_status:'live'};
  const policy={fee_bps:10,slippage_bps:20},long=p.returns(1,100,110,policy),short=p.returns(-1,100,90,policy);
  assert.equal(long.entry_fill,100.2);assert.equal(long.exit_fill,109.78);assert.ok(Math.abs(long.net_return_pct-((109.78/100.2-1)-0.001*(1+109.78/100.2))*100)<1e-10);
  assert.ok(Math.abs(short.net_return_pct-((1-90.18/99.8)-0.001*(1+90.18/99.8))*100)<1e-10);assert.equal(p.returns(0,100,110,policy).net_return_pct,0);
  assert.throws(()=>p.policy({fee_bps:10000}));assert.throws(()=>w.freeze({stance:'bullish',horizon:'1h',up_probability:70},quote,{}));
  const first=w.freeze({stance:'bullish',horizon:'15m',up_probability:.7,...policy},quote,{}),now=Date.now;
  try{Date.now=()=>Date.parse(first.due_at)+60000;w.advance([{...quote,price:110,price_time:new Date(Date.now()).toISOString()}]);
    const result=w.statistics().find(row=>row.asset==='BTC'&&row.horizon==='15m');assert.equal(result.probability_samples,1);assert.ok(Math.abs(result.brier-.09)<1e-10);
    assert.equal(result.baseline_brier,.25);assert.equal(result.trades,1);assert.ok(result.net_return_pct<result.gross_return_pct);
    const second=w.freeze({stance:'bearish',horizon:'15m',fee_bps:0,slippage_bps:0},{...quote,price_time:new Date(Date.now()).toISOString()},{});
    assert.equal(w.statistics().filter(row=>row.asset==='BTC'&&row.horizon==='15m').length,2);
    const detail=loadPage('detail',{kind:'stat',id:result.asset+':'+result.horizon+':'+result.cohort});detail.onShow();assert.equal(detail.data.error,'');assert.equal(detail.data.private,true);
    assert.ok(detail.data.sections.some(row=>row.label==='可靠性分箱'));assert.equal(w.read().forecasts.find(row=>row.id===second.id).up_probability,null);
  }finally{Date.now=now;}
});
test('all desktop input kinds/analyses and forward archive preserve originals privately without changing live forecasts',()=>{
  const {storage}=fixture(),w=ws(),files=require('../miniprogram/services/files');
  const inputs={schema_version:1,truncated:true,inputs:[{id:10,kind:'news',identity:'US:MSFT:https://example.com',version:2,observed_at:'2026-10-10T00:00:00Z',
    payload:{title:'[合成]新闻'},analyses:[{engine:'rules',output:{stance:'bearish',reason:'[合成]'}}]}]};
  const parsed=files.parseDesktopArchive(JSON.stringify(inputs));assert.equal(parsed.truncated,true);assert.deepEqual(w.importArchive(parsed.rows),{imported:1,skipped:0});
  assert.deepEqual(w.importArchive(parsed.rows),{imported:0,skipped:1});assert.deepEqual(w.read().inputs[0].payload,inputs.inputs[0]);
  const before=JSON.stringify(storage.get(w.KEY));parsed.rows[0].payload.payload.title='冲突';assert.throws(()=>w.importArchive(parsed.rows),/冲突/);assert.equal(JSON.stringify(storage.get(w.KEY)),before);
  const forwards={schema_version:1,records:[{id:'a'.repeat(32),asset:'GOLD',horizon:'24h',created_at:'2026-10-01T00:00:00Z',status:'evaluated',inputs:{snapshot:'[合成]'}}]};
  w.importArchive(files.parseDesktopArchive(JSON.stringify(forwards)).rows);assert.equal(w.read().forecasts.length,0);
  const page=loadPage('research');page.onShow();page.tabChange(event({key:'forecasts'}));assert.equal(page.data.rows.length,1);assert.equal(page.data.rows[0].kind,'input');
  const detail=loadPage('detail',{kind:'input',id:page.data.rows[0].id});detail.onShow();assert.equal(detail.data.private,true);assert.equal(detail.onShareAppMessage().path,'/pages/research/index');page.onHide();
});
test('manual news keeps original time unknown, deduplicates current feed but preserves revisions, never shares private text',async()=>{
  const {storage}=fixture(),w=ws(),nav=require('../miniprogram/services/navigation');
  const first=w.saveInbox({title:'[合成] 原始新闻',summary:'合成摘录',source:'[合成] 手动',url:'https://example.com/test',target:'US:MSFT'});
  assert.equal(first.payload.published_at,null);assert.equal(first.payload.stance,'unknown');
  assert.equal(w.saveInbox(first.payload).id,first.id);const second=w.saveInbox({...first.payload,title:'[合成] 原文更新'});assert.equal(second.version,2);
  assert.equal(w.read().inputs.length,2);const news=nav.allNews().filter(row=>row.url==='https://example.com/test');assert.equal(news.length,1);
  const page=loadPage('detail',{kind:'news',id:news[0].id});page.onShow();assert.equal(page.data.private,true);assert.equal(page.onShareAppMessage().path,'/pages/research/index');
  page.createResearch();const drafts=[...storage.entries()].filter(([key])=>key.startsWith('signal.draft.'));assert.equal(drafts.at(-1)[1].data_as_of,'');
  assert.throws(()=>w.saveInbox({...first.payload,published_at:'2026-10-10 12:00'}),/时区/);
  const editor=loadPage('editor',{kind:'inbox'});assert.ok(editor.data.fields.some(row=>row.key==='published_at'));
});
test('portfolio/monitor searches, sort, per-tab queries and ADR inputs survive reopen; clearing preferences keeps private data',()=>{
  fixture();const w=ws();w.savePosition(position);const portfolio=loadPage('portfolio');portfolio.onShow();portfolio.queryChange(event({},'微软'));portfolio.sortChange(event({},'3'));
  const reopened=loadPage('portfolio');assert.equal(reopened.data.query,'微软');assert.equal(reopened.data.sortIndex,3);
  const monitor=loadPage('monitor',{tab:'feed'});monitor.onShow();monitor.queryChange(event({},'黄金'));monitor.tabChange(event({key:'korea'}));monitor.input(event({key:'ratio'},'2'));
  monitor.queryChange(event({},'海力士'));monitor.onHide();const again=loadPage('monitor');assert.equal(again.data.tab,'korea');assert.equal(again.data.query,'海力士');assert.equal(again.data.ratio,'2');
  again.tabChange(event({key:'feed'}));assert.equal(again.data.query,'黄金');again.onHide();loadPage('settings').clear();assert.equal(w.read().positions.length,1);
  assert.equal(loadPage('portfolio').data.query,'');assert.equal(loadPage('monitor').data.tab,'feed');
});
test('original analysis opens a real private secondary page and large raw previews do not erase complete exports',()=>{
  const {calls,modals}=fixture(),w=ws();w.change(value=>value.inputs.push({id:'desktop-input-test',name:'[合成] 输入',payload:{kind:'news',identity:'US:MSFT:test',observed_at:'2026-10-10T00:00:00Z',version:1,
    payload:{title:'[合成] 新闻',summary:'长'.repeat(31000),url:'https://example.com/test'},analyses:[{engine:'[合成] rules',target:'US:MSFT',started_at:'2026-10-10T00:00:01Z',completed_at:'2026-10-10T00:00:02Z',metadata:{evaluation_role:'observed_sentiment_not_timed_forecast'},output:{score:0,summary:'[合成] 待确认'}}]}}));
  const page=loadPage('detail',{kind:'input',id:'desktop-input-test'});page.onShow();assert.equal(page.data.analyses.length,1);assert.equal(page.data.canExport,true);
  assert.ok(page.data.sections.some(row=>row.value.includes('显示前 30000 字')));page.analysis(event({id:page.data.analyses[0].id}));assert.match(calls.at(-1)[1].url,/kind=analysis/);
  const analysis=loadPage('detail',{kind:'analysis',id:page.data.analyses[0].id});analysis.onShow();assert.equal(analysis.data.error,'');assert.equal(analysis.data.private,true);
  page.exportRecord();modals.at(-1).success({confirm:true});const write=calls.find(row=>row[0]==='file');assert.ok(write[1].data.includes('长'.repeat(31000)));
  assert.equal(analysis.onShareAppMessage().path,'/pages/research/index');
});
