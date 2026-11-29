const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);if(!base||!out)throw Error('Isolated fixture URL and screenshot folder required');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));fs.mkdirSync(out,{recursive:true});
 try{
  await page.goto(base);await page.locator('[data-view-target="portfolio"]').first().click();
  await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click();
  await page.locator('#portfolio-insights').waitFor();
  await page.locator('.pr-account-settings summary').click();
  assert.equal(await page.locator('#pr-account [name=owner]').inputValue(),'QA analyst');
  await page.locator('#pr-account [name=top5_limit]').fill('75');await page.locator('#pr-account button').click();
  await page.waitForFunction(()=>state.dashboard.portfolio.account.top5_limit===75);
  await page.locator('#pr-risk-basis').selectOption('invested');assert.match(await page.locator('#pr-allocation').innerText(),/证券市值为分母/);
  await page.locator('#pr-risk-window').selectOption('120');await page.locator('#pr-allocation details').first().locator('summary').click();
  assert.match(await page.locator('#pr-allocation').innerText(),/120日窗口/);
  await page.locator('.pr-account-settings summary').click();
  await page.locator('#portfolio-insights').screenshot({path:path.join(out,'risk-desktop.png')});
  await page.locator('#pr-open-research').click();await page.locator('#pr-panel-events').waitFor();
  assert.match(await page.locator('#pr-results').innerText(),/软件与云服务/);
  assert.match(await page.locator('#pr-results').innerText(),/相对基准差值/);
  await page.locator('#portfolio-event-research').screenshot({path:path.join(out,'events-desktop.png')});
  await page.locator('#pr-tab-events').focus();await page.keyboard.press('ArrowRight');
  assert.equal(await page.locator('#pr-tab-propagation').getAttribute('aria-selected'),'true');
  assert.match(await page.locator('#pr-propagation').innerText(),/样本不足|采样口径/);
  await page.keyboard.press('ArrowRight');await page.locator('#pr-panel-review').waitFor();
  for(const [key,value] of Object.entries({author:'Team QA',note:'Evidence A',expectation:'Source consensus pending',confirmation:'Guidance improves',invalidation:'Event cancelled'}))await page.locator(`#pr-freeze [name=${key}]`).fill(value);
  await page.reload();await page.locator('[data-view-target="portfolio"]').first().click();await page.getByRole('button',{name:'打开组合 默认组合',exact:true}).click();await page.locator('#pr-open-research').click();await page.locator('#pr-tab-review').click();
  assert.equal(await page.locator('#pr-freeze [name=note]').inputValue(),'Evidence A');
  await page.locator('#pr-freeze button').first().click();await page.waitForFunction(()=>document.getElementById('pr-backtest').innerText.includes('Team QA'));
  let snapshot=await (await page.request.get(base+'/api/portfolio/research')).json();assert.equal(snapshot.records.length,1);assert.equal(snapshot.records[0].method,'event-forward-v2');
  await page.locator('.pr-record summary').first().click();await page.locator('[data-revise]').first().click();
  await page.locator('#pr-freeze [name=note]').fill('Evidence B revised');await page.locator('#pr-freeze button').first().click();
  await page.waitForFunction(()=>document.getElementById('pr-backtest').innerText.includes('v2'));
  snapshot=await (await page.request.get(base+'/api/portfolio/research')).json();assert.equal(snapshot.records.length,2);assert.ok(snapshot.records.some(r=>r.note==='Evidence A'));assert.ok(snapshot.records.some(r=>r.version===2));
  const downloadPromise=page.waitForEvent('download');await page.locator('#pr-export').click();const download=await downloadPromise;assert.equal(download.suggestedFilename(),'STock-private-research.json');
  await page.locator('#pr-record-filter').fill('nothing-matches');assert.match(await page.locator('#pr-backtest').innerText(),/暂无匹配/);await page.locator('#pr-record-filter').fill('');
  for(const width of [1920,1440,1024,768,390,320]){
   await page.setViewportSize({width,height:1000});
   for(const tab of ['events','propagation','review']){
    await page.locator('#pr-tab-'+tab).click();
    const geometry=await page.locator('#portfolio-event-research').evaluate(node=>({width:innerWidth,right:node.getBoundingClientRect().right,overflow:node.scrollWidth-node.clientWidth}));
    assert.ok(geometry.right<=geometry.width+2&&geometry.overflow<=2,JSON.stringify({width,tab,geometry}));
    if(width===390&&tab==='review')await page.locator('#portfolio-event-research').screenshot({path:path.join(out,'review-mobile.png')});
   }
  }
  await page.locator('#pr-return-portfolio').click();await page.locator('#portfolio-book-detail').waitFor();assert.equal(await page.locator('.portfolio-position-row').count(),2);
  assert.deepEqual(errors,[]);console.log('PASS research desktop: account rules, basis/window, benchmark, industry peers, keyboard tabs, draft restore, immutable revision, export, six widths, return.');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
