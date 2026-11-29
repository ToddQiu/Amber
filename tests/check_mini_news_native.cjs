// Native IDE acceptance uses synthetic news and an isolated store, never owner records.
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const automator=require('../.qa-runtime/node_modules/miniprogram-automator');
const out=path.resolve(__dirname,'../docs/wechat-release/qa-parity');
const timer=setTimeout(()=>{console.error('Native news check timed out');process.exit(1);},120000);
(async()=>{
  const mini=await automator.connect({wsEndpoint:'ws://127.0.0.1:9420'});if(!mini)throw Error('Native IDE did not connect');
  const results=[],exceptions=[],mocked=[];mini.on('exception',value=>exceptions.push(value));fs.mkdirSync(out,{recursive:true});
  async function mock(name,result){await mini.mockWxMethod(name,result);mocked.push(name);}
  try{
    console.log('Connected; isolating native news storage.');
    await mini.evaluate(()=>{getApp().__signalNewsQA={store:{}};});
    await mock('getStorageSync',key=>getApp().__signalNewsQA.store[key]);
    await mock('setStorageSync',(key,value)=>{getApp().__signalNewsQA.store[key]=JSON.parse(JSON.stringify(value));});
    await mock('removeStorageSync',key=>{delete getApp().__signalNewsQA.store[key];});
    await mock('request',{statusCode:200,data:{result:{status:{code:0},data:[
      {title:'[合成验收] 苹果营收增长，而微软营收下滑',intro:'苹果营收增长。微软公布营收下滑。',
        url:'https://finance.sina.com.cn/synthetic-company.shtml',ctime:String(Math.floor(Date.now()/1000)),media_name:'[合成测试]'},
      {title:'[合成验收] 黄金走势资料',intro:'黄金价格变化仍需核验。',url:'https://finance.sina.com.cn/synthetic-gold.shtml',
        ctime:String(Math.floor(Date.now()/1000)),media_name:'[合成测试]'}]}}});
    let setup=await mini.switchTab('/pages/settings/index');await setup.callMethod('clear');
    console.log('Rendering overview.');
    let page=await mini.switchTab('/pages/overview/index');await page.waitFor(1000);
    let model=await page.data('model');assert.ok(model.dailySummary.total>=2);
    assert.ok(model.sentiments.some(row=>row.id==='US:MSFT'&&row.bearish>0));
    await mini.screenshot({path:path.join(out,'native-overview-news-0.6.png')});results.push('首页 24h 汇总与新闻情绪');
    console.log('Opening sentiment and sorting.');
    page=await mini.navigateTo('/pages/monitor/index?tab=sentiment');
    await page.callMethod('sortChange',{detail:{value:'2'}});let rows=await page.data('rows');assert.equal(rows[0].id,'US:MSFT');
    const title=await (await page.$('.page-title')).size();assert.ok(parseFloat(title.height)<40);
    const item=await page.$('.list-item'),size=await item.size();assert.ok(parseFloat(size.width)>350);
    await mini.screenshot({path:path.join(out,'native-sentiment-0.6.png')});await item.tap();await page.waitFor(3500);
    page=await mini.currentPage();assert.equal(page.path,'pages/detail/index');assert.ok((await page.data('relatedNews')).length);
    results.push('情绪排序与真实列表点击');
    console.log('Opening related news and assessment.');
    await (await page.$('.list-item')).tap();await page.waitFor(3500);page=await mini.currentPage();
    assert.ok((await page.data('newsAnalyses')).length===2);await mini.screenshot({path:path.join(out,'native-news-detail-0.6.png')});
    await (await page.$('.list-item')).tap();await page.waitFor(3500);page=await mini.currentPage();
    assert.ok((await page.data('sections')).some(row=>row.label==='语句归属与排除'));
    await mini.screenshot({path:path.join(out,'native-news-analysis-0.6.png')});results.push('新闻二级页与独立公司证据页');
    console.log('Checking research prefill.');
    await (await page.$('button[bindtap="createResearch"]')).tap();await page.waitFor(3500);page=await mini.currentPage();
    assert.equal(page.path,'pages/editor/index');assert.ok((await page.data('fields')).find(row=>row.key==='facts').value);
    results.push('分析证据预填个人研究');
    page=await mini.switchTab('/pages/research/index');await page.callMethod('tabChange',{currentTarget:{dataset:{key:'etf'}}});
    assert.equal((await page.data('etfCards')).length,4);await mini.screenshot({path:path.join(out,'native-etf-0.6.png')});results.push('四只 ETF 研究保持可达');
    page=await mini.switchTab('/pages/settings/index');assert.equal(await page.data('version'),'0.6.0-direct');assert.equal((await page.data('sources')).length,9);
    await mini.screenshot({path:path.join(out,'native-source-status-0.6.png')});results.push('直连与九来源状态');
    assert.deepEqual(exceptions,[]);assert.equal(await mini.evaluate(()=>getApp().__signalNewsQA.store['signal.workspace.v1']),undefined);
    fs.writeFileSync(path.join(out,'native-news-0.6.json'),JSON.stringify({scope:'Native IDE; isolated synthetic news; not phone network acceptance',results,exceptions},null,2));
    console.log('Passed '+results.length+' native news/research/source flow groups.');
  }finally{
    for(const name of mocked.reverse())await mini.restoreWxMethod(name).catch(()=>{});
    await mini.evaluate(()=>{delete getApp().__signalNewsQA;}).catch(()=>{});
    mini.disconnect();clearTimeout(timer);
  }
})().catch(error=>{clearTimeout(timer);console.error(error.stack);process.exitCode=1;});
