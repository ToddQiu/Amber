const test=require('node:test');
const assert=require('node:assert/strict');
const {fixture,loadPage}=require('./mini_harness.cjs');
const event=(key,value)=>({currentTarget:{dataset:{key}},detail:{value}});

test('M01 manual asset example: 10 shares at USD90, USD/CNY7, CNY100 cash gives 6400 and 36% loss',async()=>{
  fixture();const w=require('../miniprogram/services/workspace');
  let page=loadPage('editor',{kind:'position'});
  for(const [key,value]of Object.entries({name:'[说明书练习] 微软',symbol:'MSFT',quantity:'10',cost:'100',manual_price:'90',price_date:'2026-10-11'}))page.input(event(key,value));
  await page.save();assert.equal(page.data.error,'');
  page=loadPage('editor',{kind:'account'});
  for(const [key,value]of Object.entries({principal:'10000',cash:'100',USD:'7'}))page.input(event(key,value));
  await page.save();assert.equal(page.data.error,'');
  const result=w.portfolio();assert.equal(result.total,6400);assert.equal(result.loss_pct,36);
  assert.equal(result.rows[0].pnl,-100);assert.equal(result.rows[0].daily_pnl,null);
  page=loadPage('portfolio');page.render();assert.equal(page.data.total,'6400.00');assert.equal(page.data.loss,'36.00');
});

test('M02 manual cleanup and backup: clear resets account but retains research; restoring returns exact amounts',()=>{
  fixture();const w=require('../miniprogram/services/workspace');
  w.savePosition({name:'[说明书练习] 微软',market:'US',symbol:'MSFT',currency:'USD',quantity:10,cost:100,manual_price:90,price_date:'2026-10-11'});
  w.saveAccount({principal:10000,cash:100,USD:7});
  const first=w.saveCard({name:'[说明书练习] 研究',target:'US:MSFT',stance:'neutral',facts:'练习资料，未核验',data_as_of:'2026-10-11',scenarios:{},evidence:[]});
  const second=w.saveCard({...first,base_version:1,review:'练习复盘'});assert.equal(second.version,2);
  const backup=w.exportData();w.clearPositions();assert.equal(w.read().positions.length,0);assert.equal(w.read().account.principal,null);
  assert.equal(w.read().account.cash,0);assert.deepEqual(w.read().account.rates,{CNY:1});assert.equal(w.versions(first.id).length,2);
  w.restoreBackup(backup);assert.equal(w.portfolio().total,6400);assert.equal(w.cards()[0].version,2);
});

test('M03 manual source handling: detail copies the original link; news-derived research remains an unverified lead',()=>{
  const context=fixture(),w=require('../miniprogram/services/workspace');
  const row=w.saveInbox({title:'[说明书练习] 苹果营收增长，而微软营收下滑',summary:'纯练习，非真实新闻。苹果营收增长，微软营收下滑。',
    url:'https://example.com/stock-manual-practice',source:'说明书练习',target:'US:MSFT'});
  const news=require('../miniprogram/services/navigation').allNews().find(item=>item.url===row.payload.url);
  const detail=loadPage('detail',{kind:'news',id:news.id});detail.onShow();assert.equal(detail.data.error,'');
  detail.source({currentTarget:{dataset:{index:0}}});assert.equal(context.calls.find(row=>row[0]==='clipboard')[1].data,'https://example.com/stock-manual-practice');
  detail.createResearch();const navigation=context.calls.find(row=>row[0]==='navigate');assert.ok(navigation);
  const url=new URL(navigation[1].url,'https://local.invalid'),seed=context.storage.get('signal.draft.'+url.searchParams.get('seed'));
  assert.equal(seed.evidence[0].role,'lead');assert.equal(detail.onShareAppMessage().path,'/pages/research/index');
});
