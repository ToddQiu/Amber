const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);
if(!base||!out)throw Error('Isolated fixture URL and output directory required');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage(),errors=[];
 page.on('pageerror',e=>errors.push(e.message));fs.mkdirSync(out,{recursive:true});
 try{
  await page.goto(base);await page.locator('[data-view-target="portfolio"]').first().click();
  await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click();
  await page.locator('#investment-tab-analysis').click();
  await page.locator('[data-research-target="US:AAPL"]').first().click();
  const ranking=page.locator('#pr-peer-ranking');await ranking.waitFor();
  assert.match(await ranking.innerText(),/STock Peer 1.0/);assert.match(await ranking.innerText(),/1 家可排序/);
  assert.match(await ranking.innerText(),/不是上涨概率/);
  const details=ranking.locator('summary').filter({hasText:'评分依据与缺项'}).first();
  await details.focus();await page.keyboard.press('Enter');assert.equal(await details.evaluate(n=>n.parentElement.open),true);
  assert.match(await ranking.innerText(),/分数贡献/);await page.keyboard.press('Enter');
  const dividends=page.locator('#pr-dividends');
  assert.match(await dividends.innerText(),/股息率 \/ 股价口径/);assert.match(await dividends.innerText(),/派息率 \/ 盈利口径/);
  assert.match(await dividends.innerText(),/3.00%/);assert.match(await dividends.innerText(),/30.00%/);assert.match(await dividends.innerText(),/120.00%/);
  const terms=dividends.locator('summary');await terms.focus();await page.keyboard.press('Enter');
  assert.match(await dividends.innerText(),/已宣告不等于已到账/);
  for(const width of [1440,768,390,320]){
   await page.setViewportSize({width,height:1000});await ranking.scrollIntoViewIfNeeded();
   const size=await ranking.evaluate(n=>({right:n.getBoundingClientRect().right,width:innerWidth,overflow:n.scrollWidth-n.clientWidth}));
   assert.ok(size.right<=size.width+2&&size.overflow<=2,JSON.stringify(size));
   await page.screenshot({path:path.join(out,`peers-${width}.png`)});
   await dividends.scrollIntoViewIfNeeded();
   const dividendSize=await dividends.evaluate(n=>({right:n.getBoundingClientRect().right,width:innerWidth,overflow:n.scrollWidth-n.clientWidth}));
   assert.ok(dividendSize.right<=dividendSize.width+2&&dividendSize.overflow<=2,JSON.stringify(dividendSize));
   await page.screenshot({path:path.join(out,`dividends-${width}.png`)});
  }
  await page.reload();await page.locator('[data-view-target="portfolio"]').first().click();
  if(await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).isVisible())await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click();
  await page.locator('#investment-tab-analysis').click();
  await page.locator('[data-research-target="US:AAPL"]').first().click();await page.locator('#pr-peer-ranking').waitFor();
  assert.deepEqual(errors,[]);console.log('PASS peer UI: ranking, evidence, keyboard disclosure, reload, 1440/768/390/320px, no page errors');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
