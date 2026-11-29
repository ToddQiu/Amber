// Real WeChat IDE elements, isolated test storage and synthetic network only.
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const automator=require('../.qa-runtime/node_modules/miniprogram-automator');
const out=process.env.MINI_NATIVE_REPORT_DIR||path.resolve(__dirname,'../docs/wechat-release/qa-mobile');

(async()=>{
  let mini;
  try{mini=await automator.connect({wsEndpoint:process.env.MINI_WS||'ws://127.0.0.1:9420'});}
  catch(error){fs.mkdirSync(out,{recursive:true});fs.writeFileSync(path.join(out,'native-connection.json'),JSON.stringify({at:new Date().toISOString(),status:'blocked',error:error.message},null,2));throw error;}
  const results=[],exceptions=[],mocked=[],warnings=[];let failure,failurePage,system,phase='setup',isolated=false;
  fs.mkdirSync(out,{recursive:true});mini.on('exception',event=>exceptions.push(event));
  const mock=async(name,fn)=>{await mini.mockWxMethod(name,fn);mocked.push(name);};
  async function settled(route,previousId){
    let page;
    for(let i=0;i<40;i++){
      page=await mini.currentPage();
      // A route can appear in the stack before WeChat finishes its native transition.
      if(page&&page.id!==previousId&&page.path===route.replace(/^\//,'')){await page.waitFor(1000);return page;}await new Promise(resolve=>setTimeout(resolve,100));
    }
    console.error('Runtime stack',await mini.evaluate(()=>getCurrentPages().map(p=>({route:p.route,error:p.data.error,saving:p.data.saving}))));
    throw Error('Expected route '+route+', found '+(page&&page.path));
  }
  async function tap(page,selector){phase='tap '+selector;console.log(phase);
    const element=await page.$(selector);assert.ok(element,'Missing tappable '+selector);
    if(selector.startsWith('.editor-actions'))await mini.callWxMethod('hideKeyboard').catch(()=>{});
    else {const offset=await element.offset();await mini.pageScrollTo(Math.max(0,offset.top-100));}
    await page.waitFor(250);await element.tap();await page.waitFor(250);}
  async function fill(page,key,value){phase='input '+key;console.log(phase);const element=await page.$('[data-key="'+key+'"]');assert.ok(element,'Missing input '+key);await element.input(value);}
  async function section(page,index){phase='picker '+index;console.log(phase);await(await page.$('picker.section-select')).trigger('change',{value:index});await page.waitFor(200);}
  async function shot(name){if(process.env.MINI_SHOTS!=='1')return;phase='screenshot '+name;console.log(phase);await new Promise(resolve=>setTimeout(resolve,700));try{await mini.screenshot({path:path.join(out,'native-'+name+'.png')});}catch(error){warnings.push(phase+': '+error.message);}}
  try{
    system=await mini.systemInfo();
    await mini.evaluate(()=>{
      if(typeof wx.getStorageSync!=='function'||typeof wx.setStorageSync!=='function')throw Error('Restart the IDE project before testing: storage API unavailable');
      const app=getApp();app.__mobileQA={};app.__mobileQAMethods={getStorageSync:wx.getStorageSync,setStorageSync:wx.setStorageSync,removeStorageSync:wx.removeStorageSync};
      wx.getStorageSync=key=>getApp().__mobileQA[key];
      wx.setStorageSync=(key,value)=>{getApp().__mobileQA[key]=JSON.parse(JSON.stringify(value));};
      wx.removeStorageSync=key=>{delete getApp().__mobileQA[key];};
    });
    isolated=true;
    await mock('showModal',()=>({confirm:false,cancel:true}));
    await(await mini.switchTab('/pages/settings/index')).callMethod('clear');
    await mock('request',options=>{
      const now=new Date().toISOString(),time=Math.floor((Date.now()-3600000)/60000)*60,url=options.url;let data;
      if(url.includes('feed.mix.sina.com.cn'))data={result:{status:{code:0},data:[{title:'[合成测试] 苹果营收增长，微软营收下降',intro:'仅供操作测试，不是真实新闻。苹果营收增长。微软营收下降。',ctime:String(Math.floor(Date.now()/1000)),url:'https://finance.sina.com.cn/synthetic-mobile-qa.shtml',media_name:'合成测试'}]}};
      else if(url.includes('fundsuggest.eastmoney.com'))data={ErrCode:0,Datas:[{CODE:'000001',NAME:'[合成测试] 基金',FundBaseInfo:{FCODE:'000001',SHORTNAME:'[合成测试] 基金',FTYPE:'混合'}}]};
      else if(url.includes('/candles'))data=Array.from({length:60},(_,i)=>[time+i*60,99+i,102+i,100+i,101+i,1]);
      else if(url.includes('/finance/chart/')){const symbol=decodeURIComponent(url.split('/chart/')[1].split('?')[0]),minute=url.includes('interval=1m');data={chart:{result:[{meta:{symbol,currency:'USD',dataGranularity:minute?'1m':url.includes('interval=1wk')?'1wk':'1d',regularMarketTime:time,regularMarketPrice:101},timestamp:[time-60,time],indicators:{quote:[{open:[100,101],high:[102,103],low:[99,100],close:[101,102],volume:[1,2]}]}}]}};}
      else if(url.includes('gold-api.com'))data={symbol:'XAU',currency:'USD',price:100,updatedAt:now};
      else if(url.includes('/ticker'))data={price:'100',time:now};
      else if(url.includes('/stats'))data={open:'99'};
      else if(url.includes('stock.finance.sina.com.cn'))data={minLine_1d:[['',100,0,0,0,now.slice(0,19).replace('T',' ')]]};
      else if(url.includes('fred.stlouisfed.org'))data='observation_date,DGS5\n2026-01-02,4.00';
      else if(url.includes('api.fund.eastmoney.com'))data={ErrCode:0,Data:{LSJZList:[{FSRQ:'2026-01-02',DWJZ:'1.01'}]}};
      if(data!==undefined)return {statusCode:200,data};throw Error('[Synthetic test] source unavailable');
    });
    let page=await mini.switchTab('/pages/research/index');await page.waitFor(300);
    for(let index=0;index<8;index++){
      await section(page,index);assert.equal(await page.data('tabIndex'),index);
      if(index===2){await shot('research-directory');await tap(page,'.list-item');let detail=await settled('pages/detail/index');assert.equal(await detail.data('error'),'');assert.ok((await detail.data('sections')).length);await shot('company');await mini.navigateBack();page=await settled('pages/research/index');}
      if(index===1){assert.equal((await page.data('etfCards')).length,4);await shot('etf');}
      results.push('Research section '+index+' picker event');
    }
    await section(page,0);await tap(page,'.controls .primary');page=await settled('pages/editor/index');
    await fill(page,'name','[合成测试] 移动研究');await fill(page,'target','US:MSFT');
    await tap(page,'.next-group');assert.equal(await page.data('activeGroup'),'business');await fill(page,'facts','合成事实，不代表真实财报');
    await shot('editor-facts');await mini.navigateBack();page=await settled('pages/research/index');
    await tap(page,'.controls .primary');page=await settled('pages/editor/index');assert.equal((await page.data('fields')).find(row=>row.key==='name').value,'[合成测试] 移动研究');
    await tap(page,'.editor-actions .primary');page=await settled('pages/research/index');
    let stored=await mini.evaluate(()=>getApp().__mobileQA['signal.workspace.v1']);assert.equal(stored.cards.length,1);
    await tap(page,'.list-item');page=await settled('pages/detail/index');assert.equal(await page.data('canEdit'),true);
    await tap(page,'.controls .primary');page=await settled('pages/editor/index');await(await page.$('picker.group-picker')).trigger('change',{value:4});
    await fill(page,'review','[合成测试] 复盘版本');await tap(page,'.editor-actions .primary');page=await settled('pages/detail/index');
    stored=await mini.evaluate(()=>getApp().__mobileQA['signal.workspace.v1']);assert.equal(stored.cards.length,2);assert.equal(stored.cards[0].review,'');
    assert.equal((await page.data('versions')).length,2);results.push('Research create / native back draft / reopen / save / edit / immutable versions via element taps');

    page=await mini.switchTab('/pages/portfolio/index');await tap(page,'.controls .primary');page=await settled('pages/editor/index');
    await fill(page,'name','[合成测试] 微软');await fill(page,'symbol','MSFT');await tap(page,'.next-group');
    await fill(page,'quantity','2');await fill(page,'cost','100');await tap(page,'.editor-actions .primary');page=await settled('pages/portfolio/index');
    assert.equal((await page.data('rows')).length,1);await tap(page,'.list-item');page=await settled('pages/detail/index');
    await tap(page,'.controls .secondary');page=await settled('pages/chart/index');await page.waitFor(500);assert.equal(await page.data('hasChart'),true);await shot('stock-chart');
    await mini.navigateBack();page=await mini.switchTab('/pages/portfolio/index');await tap(page,'.position .icon');
    stored=await mini.evaluate(()=>getApp().__mobileQA['signal.workspace.v1']);assert.equal(stored.positions.length,1);results.push('Holding add / detail / chart / cancel deletion via element taps');

    page=await mini.navigateTo('/pages/monitor/index?tab=funds');await(await page.$('.search')).input('测试');await tap(page,'.search-row .primary');await page.waitFor(300);
    assert.equal((await page.data('rows')).length,1);await tap(page,'.secondary[data-index="0"]');page=await settled('pages/editor/index');
    assert.equal((await page.data('fields')).find(row=>row.key==='market').value,'FUND');await mini.navigateBack();page=await settled('pages/monitor/index');
    assert.equal((await page.data('rows')).length,1);results.push('Fund search / add holding / return retains results via element taps');
    for(let index=0;index<8;index++){await section(page,index);assert.equal(await page.data('tabIndex'),index);results.push('Monitor section '+index+' picker event');}
    await section(page,4);await tap(page,'.list-item');page=await settled('pages/detail/index');assert.equal(await page.data('error'),'');
    assert.ok((await page.data('sources')).length);await shot('news-detail');
    const analyses=await page.data('newsAnalyses');if(analyses.length){const previousId=page.id;await tap(page,'.list-item');page=await settled('pages/detail/index',previousId);assert.equal(await page.data('error'),'');assert.match(await page.data('title'),/归属分析/);results.push('News per-company analysis opens from detail');}
    results.push('News list opens native second-level source detail');

    await mini.navigateTo('/pages/chart/index?target=ASSET%3ABTC');page=await settled('pages/chart/index');await page.waitFor(500);
    assert.equal(await page.data('hasChart'),true);await shot('btc-minute');
    await tap(page,'.chart-modes button[data-key="daily"]');await page.waitFor(300);assert.equal(await page.data('mode'),'daily');assert.equal(await page.data('hasChart'),true);
    await tap(page,'.chart-modes button[data-key="weekly"]');await page.waitFor(300);assert.equal(await page.data('mode'),'weekly');await shot('btc-weekly');
    results.push('Chart minute / daily / weekly mode taps');
    page=await mini.navigateTo('/pages/detail/index?kind=company&id=missing-test-only');assert.ok(await page.data('error'));await tap(page,'.controls .secondary');assert.ok(await page.data('error'));results.push('Unknown detail has working retry');
    page=await mini.switchTab('/pages/settings/index');assert.equal(await page.data('version'),require('../miniprogram/config').version);await shot('settings');
    await tap(page,'.secondary');await page.waitFor(async()=>!(await page.data('checking')));
    const checks=await page.data('checks');assert.equal(checks.length,9);assert.ok(checks.every(row=>row.phase==='ok'));
    results.push('All nine source diagnostics validate synthetic samples via native button tap');
    assert.deepEqual(exceptions,[]);
  }catch(error){failure=error;warnings.push('Failure phase: '+phase);if(isolated)try{const page=await mini.currentPage();failurePage={path:page.path,data:await page.data()};console.error(JSON.stringify(failurePage));}catch(_){};try{await shot('failure');}catch(_){};}
  finally{
    // Unload synthetic editors before restoring persistence, so drafts cannot enter real storage.
    if(isolated)await mini.switchTab('/pages/settings/index').then(page=>page.callMethod('clear')).catch(()=>{});
    for(const method of mocked.reverse())await mini.restoreWxMethod(method).catch(()=>{});
    await mini.evaluate(()=>{const app=getApp();if(app.__mobileQAMethods)Object.assign(wx,app.__mobileQAMethods);delete app.__mobileQAMethods;delete app.__mobileQA;}).catch(()=>{});
    await mini.reLaunch('/pages/overview/index').catch(()=>{});
    mini.disconnect();
    fs.writeFileSync(path.join(out,'native-mobile-report.json'),JSON.stringify({at:new Date().toISOString(),scope:'WeChat IDE element taps and picker/input events; synthetic isolated data. Not physical-device or production-network acceptance.',screenshotsRequested:process.env.MINI_SHOTS==='1',system,results,exceptions,warnings,failurePage,failure:failure&&failure.stack||null},null,2));
  }
  if(failure)throw failure;console.log('Passed '+results.length+' native mobile flow checks with '+exceptions.length+' runtime exceptions.');
})().catch(error=>{console.error(error.stack);process.exitCode=1;});
