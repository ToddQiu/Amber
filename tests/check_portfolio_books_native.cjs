const automator=require('../.qa-runtime/node_modules/miniprogram-automator'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const out=process.argv[2];if(!out)throw Error('QA screenshot directory required');
const timer=setTimeout(()=>{console.error('Native QA timeout');process.exit(1);},120000);
(async()=>{
  const mini=await automator.connect({wsEndpoint:'ws://127.0.0.1:9427'}),errors=[];
  mini.on('exception',e=>errors.push(e));fs.mkdirSync(out,{recursive:true});
  try{
    await mini.evaluate(()=>{getApp().portfolioQA={};});
    await mini.mockWxMethod('getStorageSync',key=>{const app=getApp();if(!app.portfolioQA)app.portfolioQA={};return app.portfolioQA[key];});
    await mini.mockWxMethod('setStorageSync',(key,value)=>{getApp().portfolioQA[key]=value;});
    await mini.mockWxMethod('request',options=>options.fail({errMsg:'QA offline; no private requests'}));
    let page=await mini.reLaunch('/pages/portfolio/index');await page.waitFor('.book-card');
    assert.equal(await page.data('bookDetail'),false);assert.equal((await page.data('books')).length,1);
    await (await page.$('.primary')).tap();await page.waitFor('.book-editor');
    await (await page.$('.book-editor input')).input('团队Alpha科技成长');
    await (await page.$('.book-editor .primary')).tap();
    await page.waitFor(async()=>await page.data('bookDetail')===true);
    assert.equal(await page.data('bookName'),'团队Alpha科技成长');assert.equal(await page.data('count'),0);
    await (await page.$('.controls .secondary')).tap();await page.waitFor('.book-card');
    assert.equal((await page.data('books')).length,2);
    await mini.screenshot({path:path.join(out,'native-portfolios.png')});
    await (await page.$('.book-open')).tap();
    await page.waitFor(async()=>await page.data('bookName')==='默认组合');
    assert.equal(await page.data('bookDetail'),true);
    await mini.screenshot({path:path.join(out,'native-portfolio-detail.png')});
    const geometry=await mini.evaluate(()=>new Promise(resolve=>{
      wx.createSelectorQuery().selectAll('.toolbar,.controls,.totals,.book-card').boundingClientRect(rows=>{
        const width=wx.getSystemInfoSync().windowWidth;resolve({width,overflow:rows.filter(r=>r.width&&r.right>width+2).length});
      }).exec();
    }));
    assert.equal(geometry.overflow,0);assert.deepEqual(errors,[]);
    console.log('PASS native WeChat WXML compile, list/create/open/back, private in-memory storage, geometry '+geometry.width+'px.');
  }finally{for(const name of ['getStorageSync','setStorageSync','request'])await mini.restoreWxMethod(name).catch(()=>{});mini.disconnect();clearTimeout(timer);}
})().catch(e=>{clearTimeout(timer);console.error(e);process.exitCode=1;});
