// Native IDE flow checks use an isolated in-memory store, never the owner's real data.
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const automator=require('../.qa-runtime/node_modules/miniprogram-automator');
const out=path.resolve(__dirname,'../docs/wechat-release/qa-parity');
const timeout=setTimeout(()=>{console.error('Native flow checks timed out');process.exit(1);},180000);
(async()=>{
  const mini=await automator.connect({wsEndpoint:'ws://127.0.0.1:9420'});
  if(!mini)throw new Error('Automation did not connect');
  const results=[],exceptions=[],mocked=[];
  mini.on('exception',value=>exceptions.push(value));fs.mkdirSync(out,{recursive:true});
  async function mock(name,fn){await mini.mockWxMethod(name,fn);mocked.push(name);}
  const event=(key,value)=>({currentTarget:{dataset:{key}},detail:{value}});
  try{
    await mini.evaluate(()=>{getApp().__signalQA={};});
    await mock('getStorageSync',key=>getApp().__signalQA[key]);
    await mock('setStorageSync',(key,value)=>{getApp().__signalQA[key]=JSON.parse(JSON.stringify(value));});
    await mock('removeStorageSync',key=>{delete getApp().__signalQA[key];});
    await mock('request',options=>options.fail({errMsg:'[Synthetic QA] network deliberately disabled'}));
    await mock('navigateBack',()=>{});
    let page=await mini.navigateTo('/pages/editor/index?kind=watch');
    for(const [key,value]of Object.entries({key:'HK:00700',name:'[合成验收] 腾讯',brief:'仅用于原生流程测试'}))await page.callMethod('input',event(key,value));
    await page.callMethod('save');assert.equal(await page.data('error'),'');
    let stored=await mini.evaluate(()=>getApp().__signalQA['signal.workspace.v1']);assert.equal(stored.watchlist.length,1);
    page=await mini.navigateTo('/pages/monitor/index?tab=watchlist');
    let rows=await page.data('rows'),index=rows.findIndex(row=>row.key==='HK:00700');assert.ok(index>=0);assert.equal(rows[index].custom,true);
    await page.callMethod('favorite',{currentTarget:{dataset:{key:'HK:00700'}}});
    assert.deepEqual(await mini.evaluate(()=>getApp().__signalQA['signal.workspace.v1'].favorites),['HK:00700']);
    await mini.screenshot({path:path.join(out,'native-watchlist-flow-0.5.png')});results.push('自建股票池与关注');
    page=await mini.navigateTo('/pages/editor/index?kind=card');
    for(const [key,value]of Object.entries({name:'[合成验收] 微软',target:'US:MSFT',facts:'不代表真实财报',data_as_of:'2026-10-10'}))await page.callMethod('input',event(key,value));
    await page.callMethod('save');assert.equal(await page.data('error'),'');
    stored=await mini.evaluate(()=>getApp().__signalQA['signal.workspace.v1']);assert.equal(stored.cards.length,1);const card=stored.cards[0];
    page=await mini.navigateTo('/pages/detail/index?kind=card&id='+encodeURIComponent(card.id));assert.equal(await page.data('canEdit'),true);
    await mini.screenshot({path:path.join(out,'native-card-detail-flow-0.5.png')});
    page=await mini.navigateTo('/pages/editor/index?kind=card&id='+encodeURIComponent(card.id));
    await page.callMethod('input',event('review','[合成验收] 新复盘'));await page.callMethod('save');
    stored=await mini.evaluate(()=>getApp().__signalQA['signal.workspace.v1']);assert.equal(stored.cards.length,2);assert.equal(stored.cards[1].version,2);assert.equal(stored.cards[0].review,'');results.push('新建研究、编辑、不可变历史');
    page=await mini.navigateTo('/pages/editor/index?kind=position');
    for(const [key,value]of Object.entries({name:'[合成验收] 微软',symbol:'MSFT',quantity:'2',cost:'100',manual_price:'90',price_date:'2026-10-10'}))await page.callMethod('input',event(key,value));
    await page.callMethod('save');assert.equal(await page.data('error'),'');
    page=await mini.navigateTo('/pages/editor/index?kind=account');
    for(const [key,value]of Object.entries({principal:'2000',cash:'100',USD:'7'}))await page.callMethod('input',event(key,value));
    await page.callMethod('save');assert.equal(await page.data('error'),'');
    page=await mini.switchTab('/pages/portfolio/index');assert.equal(await page.data('error'),'');
    await mini.screenshot({path:path.join(out,'native-position-flow-0.5.png')});
    stored=await mini.evaluate(()=>getApp().__signalQA['signal.workspace.v1']);assert.equal(stored.positions[0].quantity,2);assert.equal(stored.account.principal,2000);
    await mock('showModal',options=>options.success&&options.success({confirm:false}));
    await page.callMethod('remove',{currentTarget:{dataset:{id:stored.positions[0].id}}});
    assert.equal((await mini.evaluate(()=>getApp().__signalQA['signal.workspace.v1'])).positions.length,1);results.push('本金、仓位、取消删除');
    page=await mini.switchTab('/pages/research/index');await page.callMethod('tabChange',{currentTarget:{dataset:{key:'etf'}}});
    assert.equal((await page.data('etfCards')).length,4);assert.ok((await page.data('rows')).length);await mini.screenshot({path:path.join(out,'native-etf-flow-0.5.png')});results.push('四 ETF 比较与完整持仓');
    page=await mini.navigateTo('/pages/editor/index?kind=forecast');
    const fields=await page.data('fields');assert.ok(fields.some(row=>row.key==='fee_bps'));assert.ok(fields.some(row=>row.key==='up_probability'));
    await mini.screenshot({path:path.join(out,'native-forecast-policy-flow-0.5.png')});results.push('前向记录成本/主观概率字段');
    page=await mini.switchTab('/pages/settings/index');assert.equal(await page.data('version'),require('../miniprogram/config').version);
    assert.ok(await page.$('button[bindtap="restore"]')||await page.$('.secondary'));await mini.screenshot({path:path.join(out,'native-settings-flow-0.5.png')});results.push('备份恢复入口');
    assert.deepEqual(exceptions,[]);
    fs.writeFileSync(path.join(out,'native-flows-0.5.json'),JSON.stringify({scope:'Native WeChat IDE; isolated synthetic store; no network/phone acceptance',results,exceptions},null,2));
    console.log('Passed '+results.length+' native IDE flow groups; real device data was not changed.');
  }finally{
    for(const name of mocked.reverse())await mini.restoreWxMethod(name).catch(()=>{});
    await mini.evaluate(()=>{delete getApp().__signalQA;}).catch(()=>{});
    await mini.switchTab('/pages/research/index').catch(()=>{});mini.disconnect();clearTimeout(timeout);
  }
})().catch(error=>{clearTimeout(timeout);console.error(error.stack);process.exitCode=1;});
