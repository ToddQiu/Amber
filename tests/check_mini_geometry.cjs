const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const automator=require('../.qa-runtime/node_modules/miniprogram-automator');
const out=path.resolve(__dirname,'../docs/wechat-release/qa-parity');
const timer=setTimeout(()=>process.exit(1),90000);
(async()=>{
  const mini=await automator.connect({wsEndpoint:'ws://127.0.0.1:9420'});if(!mini)throw Error('No native IDE connection');
  const report=[];
  try{
    await mini.mockWxMethod('getStorageSync',()=>undefined);await mini.mockWxMethod('setStorageSync',()=>{});
    await mini.mockWxMethod('request',options=>options.fail({errMsg:'[Synthetic QA] intentionally offline'}));
    const screen=await mini.systemInfo();
    for(const route of ['research','monitor']){
      let page=route==='research'?await mini.switchTab('/pages/research/index'):await mini.navigateTo('/pages/monitor/index?tab=watchlist');
      if(route==='research')await page.callMethod('tabChange',{currentTarget:{dataset:{key:'etf'}}});
      await page.waitFor(500);
      const icons=await page.$$('.toolbar .icon'),sizes=[];
      for(const icon of icons){const size=await icon.size();sizes.push(size);assert.ok(Math.abs(parseFloat(size.width)-44)<=1,route+' icon width '+size.width);assert.ok(Math.abs(parseFloat(size.height)-44)<=1);}
      const title=await (await page.$('.page-title')).size();assert.ok(parseFloat(title.height)<40,route+' title must not wrap per character');
      if(route==='monitor'){const row=await (await page.$('.list-item')).size();assert.ok(parseFloat(row.width)>=screen.windowWidth-40,'Full-width native list row');}
      await mini.screenshot({path:path.join(out,'native-'+route+'-geometry-0.5.png')});report.push({route,title,icons:sizes});
    }
    let page=await mini.navigateTo('/pages/chart/index?target=ASSET:BTC');
    await mini.evaluate(()=>{const page=getCurrentPages().slice(-1)[0];page.requestId=(page.requestId||0)+1;page.ready=true;
      const points=Array.from({length:60},(_,index)=>({time:new Date(Date.UTC(2026,9,1+index)).toISOString(),open:100+index*.2,close:100+index*.2+Math.sin(index)*.5,high:101+index*.2,low:99+index*.2}));
      page.result={points,lineOnly:false};page.setData({mode:'weekly',error:'',loading:false,source:'[合成验收] 图形测试，非真实行情',note:'只验证原生 canvas 绘制'});page.draw();});
    await page.waitFor(500);await mini.screenshot({path:path.join(out,'native-weekly-canvas-0.5.png')});report.push({route:'chart',scope:'Synthetic native canvas; screenshot inspection required'});
    fs.writeFileSync(path.join(out,'native-geometry-0.5.json'),JSON.stringify({scope:'Native IDE geometry, not phone network acceptance',report},null,2));
    console.log('Native icon/title/list dimensions passed; weekly canvas screenshot captured.');
  }finally{
    for(const method of ['getStorageSync','setStorageSync','request'])await mini.restoreWxMethod(method).catch(()=>{});
    await mini.switchTab('/pages/research/index').catch(()=>{});mini.disconnect();clearTimeout(timer);
  }
})().catch(error=>{clearTimeout(timer);console.error(error.stack);process.exitCode=1;});
