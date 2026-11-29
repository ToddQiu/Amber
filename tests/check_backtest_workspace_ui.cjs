const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));fs.mkdirSync(out,{recursive:true});
  try{
    await page.goto(base);await page.locator('#nav-backtest > summary').click();
    await page.locator('#research-backtest-nav').focus();await page.keyboard.press('Enter');
    await page.locator('#bt-book option[value="default"]').waitFor({state:'attached'});
    await page.locator('#bt-form [name="capital"]:enabled').fill('200000');await page.locator('#bt-form [name="benchmark"]').fill('US:AAPL');
    await page.locator('#bt-form [name="benchmark"]').press('Tab');
    await page.locator('#bt-form button[type="submit"]').click();await page.locator('#bt-risk-title').waitFor();
    assert.equal(await page.locator('#backtest-current-title').innerText(),'回测工作台');assert.ok(await page.locator('#research-cards-panel').isHidden());
    assert.equal(await page.locator('#backtest-system').evaluate(el=>el.tagName),'DIV');
    assert.equal(await page.locator('#bt-period-title + p + div tbody tr').count(),2);
    await page.locator('#bt-name').fill('QA standalone report');await page.locator('#bt-save').click();
    await page.waitForFunction(()=>document.querySelector('#bt-status').textContent.includes('已保存完整'));
    const canvasPixels=await page.locator('#bt-chart').evaluate(c=>Array.from(c.getContext('2d').getImageData(0,0,c.width,c.height).data).filter((v,i)=>i%4===3&&v>0).length);
    assert.ok(canvasPixels>100,'net value canvas is nonblank');
    for(const width of [1440,768,390,320]){
      await page.setViewportSize({width,height:1000});
      if(width<=760&&await page.locator('#nav-backtest').evaluate(el=>el.open))await page.locator('#nav-backtest > summary').click();
      await page.locator('#bt-form').scrollIntoViewIfNeeded();
      const bounds=await page.locator('#research-backtest-panel').evaluate(el=>({right:el.getBoundingClientRect().right,viewport:innerWidth,overflow:el.scrollWidth-el.clientWidth}));
      assert.ok(bounds.right<=bounds.viewport+2&&bounds.overflow<=2,JSON.stringify(bounds));
      await page.screenshot({path:path.join(out,`backtest-${width}.png`)});
      await page.locator('#bt-risk-title').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(out,`backtest-report-${width}.png`)});
    }
    await page.setViewportSize({width:1440,height:1000});await page.reload();
    await page.locator('#bt-book option[value="default"]').waitFor({state:'attached'});
    assert.ok(await page.locator('#research-backtest-panel').isVisible());assert.equal(await page.locator('#bt-form [name="capital"]').inputValue(),'200000');
    await page.locator('#bt-archives').selectOption({label:(await page.locator('#bt-archives option').nth(1).textContent())});
    await page.locator('#bt-open').click();await page.locator('#bt-risk-title').waitFor();
    const response=await page.request.post(base+'/api/portfolios',{data:{name:'QA second book '+Date.now()}});assert.ok(response.ok());const other=await response.json();
    await page.locator('#backtest-refresh').click();await page.locator(`#bt-book option[value="${other.id}"]`).waitFor({state:'attached'});
    await page.locator('#bt-book:enabled').selectOption(other.id);await page.waitForFunction(()=>document.querySelector('#bt-book').disabled===false&&document.querySelector('#bt-output').hidden);
    assert.equal(await page.locator('#bt-archives option').count(),1);
    await page.locator('#bt-book').selectOption('default');await page.locator('#bt-archives option').nth(1).waitFor({state:'attached'});
    assert.equal(await page.locator('#bt-form [name="capital"]').inputValue(),'200000');
    assert.deepEqual(errors,[]);console.log('PASS: visible research navigation, keyboard, reports, four widths, canvas, saved route/preferences, archive replay, book isolation');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
