// WeChat IDE integration test. Storage/network are mocked only for this test and restored in finally.
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const automator=require('../.qa-runtime/node_modules/miniprogram-automator');
const out=path.resolve(__dirname,'../docs/wechat-release/qa-parity');
const timeout=setTimeout(()=>{console.error('WeChat IDE integration timed out');process.exit(1);},180000);
(async()=>{
  const mini=await automator.connect({wsEndpoint:'ws://127.0.0.1:9420'});
  if(!mini)throw new Error('WeChat IDE automation did not connect');
  const exceptions=[],results=[];mini.on('exception',event=>exceptions.push(event));
  fs.mkdirSync(out,{recursive:true});
  try{
    await mini.mockWxMethod('getStorageSync',()=>undefined);
    await mini.mockWxMethod('setStorageSync',()=>{});
    await mini.mockWxMethod('removeStorageSync',()=>{});
    await mini.mockWxMethod('request',options=>{options.fail({errMsg:'Synthetic integration test: network deliberately unavailable'});});
    let page=await mini.switchTab('/pages/research/index');
    const tabs=await page.data('tabs');assert.equal(tabs.length,6);
    for(const tab of [...tabs,{key:'landscape'}]){await page.callMethod('tabChange',{currentTarget:{dataset:{key:tab.key}}});
      const data=await page.data();assert.equal(data.tab,tab.key);assert.equal(data.error,'');
      assert.equal(await (await page.$('.page-title')).text(),'研究复盘');
      await mini.screenshot({path:path.join(out,'native-research-'+tab.key+'.png')});results.push({route:'research',tab:tab.key,total:data.total});}
    page=await mini.navigateTo('/pages/detail/index?kind=company&id=microsoft');
    assert.equal(await page.data('error'),'');assert.equal((await page.data('scenarios')).length,3);
    await mini.screenshot({path:path.join(out,'native-company.png')});results.push({route:'company',ok:true});
    await mini.navigateBack();page=await mini.navigateTo('/pages/editor/index?kind=card');
    assert.ok((await page.data('fields')).length>20);await mini.screenshot({path:path.join(out,'native-editor.png')});results.push({route:'editor',ok:true});
    page=await mini.switchTab('/pages/portfolio/index');assert.equal(await page.data('error'),'');await mini.screenshot({path:path.join(out,'native-portfolio.png')});results.push({route:'portfolio',ok:true});
    page=await mini.navigateTo('/pages/monitor/index?tab=korea');assert.equal(await page.data('error'),'');assert.equal((await page.data('rows')).length,2);
    await mini.screenshot({path:path.join(out,'native-korea.png')});results.push({route:'korea',ok:true});
    assert.deepEqual(exceptions,[]);
    fs.writeFileSync(path.join(out,'native-report.json'),JSON.stringify({scope:'Native WeChat IDE; mocked network/storage; not phone acceptance',results,exceptions},null,2));
    console.log('Passed '+results.length+' native WeChat IDE page checks, including six research sections and the merged company and financial views.');
  }finally{
    for(const method of ['getStorageSync','setStorageSync','removeStorageSync','request'])await mini.restoreWxMethod(method).catch(()=>{});
    await mini.switchTab('/pages/research/index').catch(()=>{});mini.disconnect();clearTimeout(timeout);
  }
})().catch(error=>{clearTimeout(timeout);console.error(error.stack);process.exitCode=1;});
