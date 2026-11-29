const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const base=process.argv[2],out=process.argv[3];
if(!base||!out)throw Error('Isolated fixture URL and screenshot folder required');
(async()=>{
 const browser=await chromium.launch({headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];fs.mkdirSync(out,{recursive:true});
 page.on('pageerror',error=>errors.push(error.message));
 try{
  await page.goto(base);await page.locator('[data-view-target="portfolio"]').first().click();await page.locator('#pr-account [name="base_currency"]').waitFor();
  assert.equal(await page.locator('#pr-account [name="base_currency"]').inputValue(),'USD');
  assert.match(await page.locator('#pr-allocation').innerText(),/490/);
  await page.locator('#pr-account [name="base_currency"]').selectOption('CNY');await page.locator('#pr-account button').click();
  await page.waitForFunction(()=>document.querySelector('#pr-allocation').textContent.includes('3,430'));
  assert.match(await page.locator('#pr-allocation').innerText(),/ETF 重复敞口/);
  const dashboard=await (await page.request.get(base+'/api/dashboard')).json();assert.equal(dashboard.portfolio.positions[0].average_cost,100);assert.equal(dashboard.portfolio.account.principal,2800);
  await page.locator('#add-position-button').click();await page.locator('#position-market').selectOption('US');await page.locator('#position-symbol').fill('AAPL');
  await page.waitForFunction(()=>document.querySelector('#position-name').value==='Apple Inc.');assert.equal(await page.locator('#position-name').getAttribute('readonly'),'');
  await page.locator('#position-currency').selectOption('HKD');assert.equal(await page.locator('#position-currency').inputValue(),'USD');
  await page.locator('#position-dialog .close-dialog').first().click();
  await page.screenshot({path:path.join(out,'desktop-account.png')});
  await page.locator('#nav-research summary').click();await page.locator('#research-tabs [data-tab="cards"]').click();
  await page.locator('#pr-freeze').locator('..').locator('summary').click();await page.locator('#pr-freeze textarea').fill('QA research conditions; not investment advice');
  await page.locator('#pr-freeze button').click();await page.waitForFunction(()=>document.querySelector('#pr-backtest').textContent.includes('待到期'));
  const state=await (await page.request.get(base+'/api/portfolio/research')).json();assert.equal(state.records.length,1);assert.equal(state.records[0].direction,0);
  await page.screenshot({path:path.join(out,'desktop-event.png')});
  for(const width of [320,390,768,1440]){
   await page.setViewportSize({width,height:900});await page.locator('#portfolio-event-research').scrollIntoViewIfNeeded();
   const overflow=await page.locator('#portfolio-event-research').evaluate(el=>el.getBoundingClientRect().right>innerWidth+2);assert.equal(overflow,false,'research overflows '+width);
   await page.screenshot({path:path.join(out,'research-'+width+'.png')});
  }
  assert.deepEqual(errors,[]);console.log('PASS account base switch, no aliases, quote currency guard, frozen records, desktop/mobile widths.');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
