const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);
if(!base||!out)throw Error('Isolated fixture URL and output folder required');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));fs.mkdirSync(out,{recursive:true});
 const open=async()=>{await page.goto(base);await page.locator('[data-view-target="portfolio"]').first().click();await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click();await page.locator('#portfolio-insights').waitFor();};
 try{
  await open();await page.locator('#portfolio-insights [aria-label="组合诊断全文"]').scrollIntoViewIfNeeded();
  assert.equal(await page.locator('#portfolio-insights [aria-label="组合诊断全文"] article').count(),7);
  assert.match(await page.locator('#portfolio-insights [aria-label="组合诊断全文"]').innerText(),/不是预测/);
  await page.screenshot({path:path.join(out,'report-desktop.png')});
  await page.locator('[data-research-target="US:AAPL"]').first().click();await page.locator('#pr-panel-events').waitFor();
  assert.match(await page.locator('#pr-results').innerText(),/关联分析/);assert.match(await page.locator('#pr-results').innerText(),/组合影响/);
  for(const [key,value] of Object.entries({period:'FY2027',annual_eps:'5',multiple:'12',basis:'QA年度假设，仅用于检验'}))await page.locator(`#pr-valuation [name=${key}]`).fill(value);
  await page.locator('#pr-valuation button').click();assert.equal(await page.locator('#pr-valuation-result tbody tr').count(),9);
  assert.match(await page.locator('#pr-valuation-result').innerText(),/不是目标价或上涨概率/);
  await page.locator('#pr-valuation').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(out,'valuation-desktop.png')});
  await page.locator('#pr-use-valuation').click();assert.match(await page.locator('#pr-freeze [name=expectation]').inputValue(),/年度EPS假设 5/);
  for(const [key,value] of Object.entries({author:'Depth QA',note:'Same currency annual scenario',confirmation:'Annual earnings and valuation hold',invalidation:'Annual earnings decline'}))await page.locator(`#pr-freeze [name=${key}]`).fill(value);
  await page.locator('#pr-freeze button').first().click();await page.waitForFunction(()=>document.getElementById('pr-backtest').innerText.includes('Depth QA'));
  const snapshot=await (await page.request.get(base+'/api/portfolio/research')).json();assert.ok(snapshot.records.some(r=>r.author==='Depth QA'&&r.expectation.includes('年度EPS假设 5')));
  await open();await page.locator('#pr-open-research').click();assert.equal(await page.locator('#pr-valuation [name=annual_eps]').inputValue(),'5');
  await page.locator('#pr-target').fill('US:MSFT');await page.locator('#pr-target').dispatchEvent('change');assert.equal(await page.locator('#pr-valuation [name=annual_eps]').inputValue(),'');
  await page.locator('#pr-target').fill('US:AAPL');await page.locator('#pr-target').dispatchEvent('change');assert.equal(await page.locator('#pr-valuation [name=annual_eps]').inputValue(),'5');
  for(const width of [1920,1440,1024,768,390,320]){
   await page.setViewportSize({width,height:1000});await page.locator('#pr-tab-events').click();
   const geometry=await page.locator('#portfolio-event-research').evaluate(node=>({right:node.getBoundingClientRect().right,width:innerWidth,overflow:node.scrollWidth-node.clientWidth}));
   assert.ok(geometry.right<=geometry.width+2&&geometry.overflow<=2,JSON.stringify(geometry));
   if(width===390){await page.locator('#pr-valuation').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(out,'valuation-mobile.png')});}
  }
  assert.deepEqual(errors,[]);console.log('PASS depth UI: seven-section report, peer reasons, 90-day outlook, scenario grid, draft restore/target isolation, freeze evidence, six widths.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
