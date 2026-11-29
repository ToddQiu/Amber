// Runs only an isolated copy. Native storage and requests are mocked and restored.
const automator=require('../.qa-runtime/node_modules/miniprogram-automator'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const project=process.argv[2],base=process.argv[3],out=process.argv[4];
if(!project||!project.includes('STock-Excel-QA-')||!base||!out)throw Error('Isolated project, fixture URL and output directory required');
const timer=setTimeout(()=>{console.error('Native QA timed out');process.exit(1);},180000);
(async()=>{
  const reset=await fetch(base+'/_qa/reset',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});assert.equal((await reset.json()).isolated_fixture,true);
  const rows=(await (await fetch(base+'/api/investment')).json()).items;
  console.log('Fixture loaded; connecting to WeChat IDE');
  const mini=await automator.connect({wsEndpoint:'ws://127.0.0.1:9427'});
  console.log('Connected; installing isolated storage mocks');
  const exceptions=[];mini.on('exception',value=>exceptions.push(value));
  try {
    await mini.mockWxMethod('getStorageSync',(key,plans)=>key==='stock.investment.plans.v1'?plans:undefined,rows);
    await mini.mockWxMethod('setStorageSync',()=>{});await mini.mockWxMethod('request',options=>options.fail({errMsg:'QA: network not required'}));
    console.log('Mocks installed; opening investment page');
    let page=await mini.reLaunch('/pages/investment/index?tab=plan');await page.waitFor('.page-title');assert.equal(await page.data('error'),'');assert.equal((await page.data('targets')).length,8);
    for(const tab of ['plan','trades','exposure','research']){
      await (await page.$('.tabs button[data-id="'+tab+'"]')).tap();
      await page.waitFor(async()=>await page.data('tab')===tab);
      if(tab==='exposure'){await page.waitFor('input.search');await (await page.$('picker[data-key="modeIndex"]')).trigger('change',{value:1});await page.waitFor(async()=>await page.data('modeIndex')===1);}
      assert.equal(await page.data('error'),'');assert.ok(await page.$('.page-title'));
      await mini.screenshot({path:path.join(out,'native-'+tab+'.png')});
    }
    await (await page.$('.tabs button[data-id="exposure"]')).tap();await page.waitFor('input.search');await (await page.$('input.search')).input('兆易创新');await page.waitFor(async()=>await page.data('query')==='兆易创新');
    const exposures=await page.data('exposures');assert.equal(exposures.length,1);assert.equal(exposures[0].totalText,'24340.00');
    assert.deepEqual(exceptions,[]);fs.writeFileSync(path.join(out,'native-report.json'),JSON.stringify({scope:'WeChat IDE compiled native page; mocked storage/network, not physical phone acceptance',targets:8,tabs:4,exceptions},null,2));
    console.log('PASS: native WeChat compile and four new module views, ETF total 24340.00.');
  }catch(error){console.error('Native exceptions:',JSON.stringify(exceptions));throw error;}
  finally{for(const name of ['getStorageSync','setStorageSync','request'])await mini.restoreWxMethod(name).catch(()=>{});mini.disconnect();clearTimeout(timer);}
})().catch(e=>{clearTimeout(timer);console.error(e.stack);process.exitCode=1;});
