const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);if(!base||!out)throw Error('URL and private screenshot directory required');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(base,{waitUntil:'domcontentloaded'});
  await page.locator('[data-view-target="portfolio"]').first().click();
  await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click({timeout:60000});
  await page.locator('#investment-tab-analysis').click();
  await page.locator('#pr-classifications tbody tr').first().waitFor({timeout:60000});
  await page.waitForFunction(()=>state.dashboard?.portfolio?.positions?.length>0);
  const count=await page.evaluate(()=>state.dashboard.portfolio.positions.length);
  assert.equal(await page.locator('#pr-classifications tbody tr').count(),count);
  assert.ok(await page.locator('#pr-classifications a').count()>0);
  const rows=await page.evaluate(()=>STockPortfolioResearch.classificationRows(state.dashboard.portfolio.positions));
  assert.ok(rows.every(r=>r.description&&r.as_of&&r.source_url.startsWith('https://')));
  fs.mkdirSync(out,{recursive:true});
  for(const width of [1440,390]){
   await page.setViewportSize({width,height:1000});
   await page.locator('#pr-classifications').scrollIntoViewIfNeeded();
   const box=await page.locator('#pr-classifications').boundingBox();
   assert.ok(box.x>=-1&&box.x+box.width<=width+1,'Classification panel overflows at '+width);
   await page.locator('#pr-classifications').screenshot({path:path.join(out,'classifications-'+width+'.png')});
  }
  await page.reload({waitUntil:'domcontentloaded'});
  await page.locator('[data-view-target="portfolio"]').first().click();
  await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click({timeout:60000});
  await page.locator('#investment-tab-analysis').click();
  await page.waitForFunction(n=>document.querySelectorAll('#pr-classifications tbody tr').length===n,count);
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({count,checks:['visible evidence','desktop/mobile containment','reload cache','no page errors'],passed:true}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
