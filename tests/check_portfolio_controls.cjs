const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const path = require('node:path');
const {chromium} = require('playwright');

(async () => {
  const fixture=spawn(path.resolve('.venv/Scripts/python.exe'),['-X','utf8','-u','tests/research_ui_fixture.py'],{windowsHide:true});
  let browser;
  try {
    const url=await new Promise((resolve,reject)=>{
      let output='';const timer=setTimeout(()=>reject(new Error('Fixture startup timed out')),30000);
      fixture.stdout.on('data',chunk=>{output+=chunk;const match=output.match(/UI_TEST_URL=(http:\/\/[^\s]+)/);if(match){clearTimeout(timer);resolve(match[1]);}});
      fixture.stderr.on('data',chunk=>{output+=chunk;});
      fixture.on('exit',code=>{clearTimeout(timer);reject(new Error(`Fixture exited ${code}: ${output}`));});
    });
    browser=await chromium.launch({channel:'msedge',headless:true});
    const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.goto(url);
    await page.waitForFunction(()=>document.querySelector('#connection-message').textContent.includes('已连接'));
    await page.locator('.nav-item[data-view-target="portfolio"]').click();
    assert.equal(await page.locator('#portfolio-clear-button').isDisabled(),true);
    const add=async()=>{
      await page.evaluate(async()=>{
        for(const item of [
          {market:'CN',symbol:'600519',name:'测试股票',quantity:10,average_cost:100,currency:'CNY'},
          {market:'FUND',symbol:'110022',name:'测试基金',quantity:20,average_cost:1.5,currency:'CNY'}
        ])await api('/api/portfolio/positions',{method:'POST',body:item});
        await refreshDashboard();
      });
    };
    await add();
    assert.equal(await page.locator('.portfolio-position-row').count(),2);
    assert.equal(await page.locator('#portfolio-clear-button').isEnabled(),true);
    const watchCount=await page.evaluate(()=>state.dashboard.watchlist.length);
    for(const [width,height] of [[1440,1000],[1024,768],[390,844]]) {
      await page.setViewportSize({width,height});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true,`Page overflow ${width}`);
      const bad=await page.locator('.portfolio-intro-actions,.portfolio-actions,.portfolio-position-row').evaluateAll(nodes=>
        nodes.filter(node=>node.scrollWidth>node.clientWidth+2).map(node=>node.className));
      assert.deepEqual(bad,[],`Control overflow ${width}`);
      if(width!==1024)await page.screenshot({path:path.resolve(`data/portfolio-controls-${width}.png`),fullPage:width===390});
    }
    await page.setViewportSize({width:1440,height:1000});
    const stockRow=page.locator('.portfolio-position-row').filter({hasText:'测试股票'});
    await stockRow.getByRole('button',{name:'加仓 测试股票',exact:true}).click();
    await page.locator('#position-adjust-form [name="quantity"]').fill('2');
    await page.locator('#position-adjust-form [name="execution_price"]').fill('120');
    await page.locator('#position-adjust-submit').click();
    await page.waitForFunction(()=>state.dashboard.portfolio.positions.find(row=>row.market==='CN').quantity===12);
    assert.equal(await page.evaluate(()=>state.dashboard.portfolio.positions.find(row=>row.market==='CN').average_cost),103.333333);
    await stockRow.getByRole('button',{name:'减仓 测试股票',exact:true}).click();
    await page.locator('#position-adjust-form [name="quantity"]').fill('3');
    await page.locator('#position-adjust-form [name="execution_price"]').fill('125');
    await page.locator('#position-adjust-submit').click();
    await page.waitForFunction(()=>state.dashboard.portfolio.positions.find(row=>row.market==='CN').quantity===9);
    page.once('dialog',dialog=>dialog.dismiss());
    await stockRow.getByRole('button',{name:'删除 测试股票 的持仓记录',exact:true}).click();
    assert.equal(await page.locator('.portfolio-position-row').count(),2);
    page.once('dialog',dialog=>dialog.accept());
    await stockRow.getByRole('button',{name:'删除 测试股票 的持仓记录',exact:true}).click();
    await page.waitForFunction(()=>state.dashboard.portfolio.positions.length===1);
    assert.equal(await page.evaluate(()=>state.dashboard.watchlist.length),watchCount);
    await page.evaluate(async()=>{
      await api('/api/portfolio/positions',{method:'POST',body:{market:'CN',symbol:'600519',name:'测试股票',quantity:4,average_cost:80,currency:'CNY'}});
      await refreshDashboard();
    });
    await page.locator('#portfolio-search').fill('测试股票');
    assert.equal(await page.locator('.portfolio-position-row').count(),1);
    let clearMessage='';page.once('dialog',async dialog=>{clearMessage=dialog.message();await dialog.dismiss();});
    await page.locator('#portfolio-clear-button').click();
    assert.match(clearMessage,/全部 2 项/);
    assert.equal(await page.evaluate(()=>state.dashboard.portfolio.positions.length),2);
    await page.route('**/api/portfolio/positions',route=>route.request().method()==='DELETE'
      ? route.fulfill({status:500,contentType:'application/json',body:JSON.stringify({error:'Test backup failure'})}) : route.continue());
    page.once('dialog',dialog=>dialog.accept());await page.locator('#portfolio-clear-button').click();
    await page.waitForFunction(()=>document.querySelector('#toast-region').textContent.includes('Test backup failure'));
    assert.equal(await page.evaluate(()=>state.dashboard.portfolio.positions.length),2);
    assert.equal(await page.locator('#portfolio-clear-button').isEnabled(),true);
    await page.unroute('**/api/portfolio/positions');
    let deletes=0;
    await page.route('**/api/portfolio/positions',async route=>{
      if(route.request().method()==='DELETE') {
        deletes++;assert.equal(route.request().postDataJSON().confirmed,true);
        await new Promise(resolve=>setTimeout(resolve,250));
      }
      await route.continue();
    });
    page.once('dialog',dialog=>dialog.accept());
    await page.locator('#portfolio-clear-button').click();
    await page.waitForFunction(()=>state.portfolioDeletePending);
    assert.equal(await page.locator('#portfolio-clear-button').isDisabled(),true);
    await page.evaluate(()=>removePortfolioPosition());
    await page.waitForFunction(()=>state.dashboard.portfolio.positions.length===0 && !state.portfolioDeletePending);
    assert.equal(deletes,1);
    assert.equal(await page.locator('#portfolio-clear-button').isDisabled(),true);
    for(const id of ['portfolio-market-value','portfolio-cost-value','portfolio-total-pnl','portfolio-daily-pnl'])
      assert.match(await page.locator(`#${id}`).textContent(),/0\.00/);
    assert.match(await page.locator('#portfolio-analysis-title').textContent(),/等待录入/);
    assert.equal(await page.locator('#portfolio-risk-level').textContent(),'待分析');
    assert.equal(await page.evaluate(()=>state.dashboard.watchlist.length),watchCount);
    await page.locator('#portfolio-search').fill('');
    await page.locator('#add-position-button').click();
    await page.locator('#position-market').selectOption('CN');
    await page.locator('#position-form [name="symbol"]').fill('600519');
    await page.locator('#position-form [name="name"]').fill('重新录入的测试持仓');
    await page.locator('#position-form [name="quantity"]').fill('5');
    await page.locator('#position-form [name="average_cost"]').fill('90');
    await page.locator('#position-form button[type="submit"]').click();
    await page.waitForFunction(()=>state.dashboard.portfolio.positions.length===1);
    assert.equal(await page.evaluate(()=>state.dashboard.portfolio.positions[0].quantity),5);
    assert.equal(await page.locator('#portfolio-clear-button').isEnabled(),true);
    assert.deepEqual(errors,[]);
    console.log('PASS: add/buy/sell/delete/cancel; clear all including filtered funds; failure/retry/double-submit; zero totals; re-add; desktop/mobile');
  } finally {
    if(browser)await browser.close();fixture.kill();
    if(fixture.exitCode===null)await new Promise(resolve=>fixture.once('exit',resolve));
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
