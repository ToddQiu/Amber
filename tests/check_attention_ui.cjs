const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage(),errors=[];
 page.on('pageerror',e=>errors.push(e.message));fs.mkdirSync(out,{recursive:true});
 try{
  await page.goto(base);await page.locator('[data-view-target="portfolio"]').first().click();
  const button=page.getByRole('button',{name:'打开组合 默认组合',exact:true});if(await button.isVisible())await button.click();
  await page.locator('#investment-tab-analysis').click();await page.locator('[data-research-target="US:AAPL"]').first().click();
  await page.locator('#pr-tab-propagation').click();await page.getByRole('button',{name:'运行新旧对照',exact:true}).focus();await page.keyboard.press('Enter');
  await page.locator('#pr-heat-save:enabled').waitFor();assert.match(await page.locator('#pr-heat-result').innerText(),/attention-v2/);
  assert.match(await page.locator('#pr-propagation').innerText(),/未通过/);
  for(const width of [1440,768,390,320]){
   await page.setViewportSize({width,height:1000});await page.locator('#pr-heat-result').scrollIntoViewIfNeeded();
   const bounds=await page.locator('#pr-panel-propagation').evaluate(el=>({right:el.getBoundingClientRect().right,width:innerWidth,overflow:el.scrollWidth-el.clientWidth}));
   assert.ok(bounds.right<=bounds.width+2&&bounds.overflow<=2,JSON.stringify(bounds));
   await page.screenshot({path:path.join(out,`attention-${width}.png`)});
  }
  await page.setViewportSize({width:1440,height:1000});await page.locator('#pr-heat-fee').fill('10');assert.ok(await page.locator('#pr-heat-save').isDisabled());
  await page.locator('#pr-heat-run').click();await page.locator('#pr-heat-save').click();await page.waitForFunction(()=>document.querySelector('#pr-heat-status').textContent.includes('已保存两份'));
  const archives=await page.request.get(base+'/api/portfolio/backtests').then(r=>r.json());assert.equal(archives.items.length,2);
  for(const row of archives.items){const saved=await page.request.get(base+'/api/portfolio/backtests?id='+row.id).then(r=>r.json());assert.equal(saved.snapshot.options.fee_bps,10);assert.ok(saved.snapshot.attention_model.rows.length>90);}
  if(!await page.locator('#research-backtest-nav').isVisible())await page.locator('#nav-backtest > summary').click();
  await page.locator('#research-backtest-nav').click();await page.locator('#bt-archives option').nth(1).waitFor({state:'attached'});
  await page.locator('#bt-archives').selectOption(archives.items[0].id.toString());await page.locator('#bt-open').click();await page.waitForFunction(()=>document.querySelector('#bt-status').textContent.includes('重算'));
  assert.match(await page.locator('#bt-output h4').first().innerText(),/热度规则重建/);assert.deepEqual(errors,[]);
  console.log('PASS: four widths, keyboard action, fee invalidation, private snapshot save and existing backtest replay');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
