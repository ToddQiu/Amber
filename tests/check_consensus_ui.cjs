const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);
if(!base||!out)throw Error('Isolated fixture URL and output directory required');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage(),errors=[];
 page.on('pageerror',e=>errors.push(e.message));fs.mkdirSync(out,{recursive:true});
 try{
  await page.goto(base);await page.locator('[data-view-target="portfolio"]').first().click();
  await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click();await page.locator('#investment-tab-analysis').click();
  await page.locator('[data-research-target="US:AAPL"]').first().click();
  const section=page.locator('#pr-consensus');await section.waitFor();
  assert.match(await section.innerText(),/自动一致预期/);assert.match(await section.innerText(),/先核对/);
  assert.equal(await page.locator('#pr-consensus-assumption').count(),0);
  await page.locator('#pr-valuation [name=multiple]').fill('25');
  await page.locator('#pr-consensus-unit').focus();await page.keyboard.press('Space');
  await page.locator('#pr-consensus-draft').waitFor();assert.match(await section.innerText(),/相对一致预期差/);
  await page.locator('#pr-consensus-assumption').click();assert.equal(await page.locator('#pr-valuation [name=annual_eps]').inputValue(),'10');
  assert.equal(await page.locator('#pr-valuation [name=multiple]').inputValue(),'25');
  const periods=await page.locator('#pr-consensus-period option').evaluateAll(ns=>ns.map(n=>n.value));
  await page.locator('#pr-consensus-period').selectOption(periods[1]);await page.locator('#pr-consensus-assumption').click();
  assert.equal(await page.locator('#pr-valuation [name=annual_eps]').inputValue(),'15');
  await page.locator('#pr-consensus-draft').click();assert.match(await page.locator('#pr-freeze [name=expectation]').inputValue(),/年度一致预期EPS 15/);
  await page.locator('#pr-tab-events').click();
  for(const width of [1440,768,390,320]){
   await page.setViewportSize({width,height:1000});await section.scrollIntoViewIfNeeded();
   const size=await section.evaluate(n=>({right:n.getBoundingClientRect().right,width:innerWidth,overflow:n.scrollWidth-n.clientWidth}));
   assert.ok(size.right<=size.width+2&&size.overflow<=2,JSON.stringify(size));
   await page.screenshot({path:path.join(out,`consensus-${width}.png`)});
  }
  await page.reload();await page.locator('[data-view-target="portfolio"]').first().click();
  if(await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).isVisible())await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click();
  await page.locator('#investment-tab-analysis').click();await page.locator('[data-research-target="US:AAPL"]').first().click();
  await section.waitFor();assert.equal(await page.locator('#pr-consensus-unit').isChecked(),false);
  assert.equal(await page.locator('#pr-valuation [name=annual_eps]').inputValue(),'15');assert.deepEqual(errors,[]);
  console.log('PASS consensus UI: annual selection, keyboard confirmation, independent scenarios, draft, reload, 1440/768/390/320px');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
