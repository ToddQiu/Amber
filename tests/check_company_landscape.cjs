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
    await page.locator('#nav-research summary').click();
    await page.locator('#research-tabs [data-tab="cards"]').click();
    await page.locator('#company-research-views [data-tab="landscape"]').click();
    await page.waitForFunction(()=>document.querySelector('#company-count').textContent==='25 / 25 家');
    assert.deepEqual(await page.locator('#company-summary strong').allTextContents(),['9','10','3','3']);
    assert.equal(await page.locator('#research-pagination').isVisible(),false);
    assert.equal(await page.evaluate(async()=> (await api('/api/research/cards')).total),0);
    const catalog=await page.evaluate(()=>researchState.landscape);
    for (const company of catalog.companies) {
      await page.locator(`[data-company-id="${company.id}"]`).click();
      assert.equal(await page.locator('#company-detail-title').textContent(),company.name);
      assert.equal(await page.locator('.company-scenario').count(),3);
      assert.equal(await page.locator('.company-sources a').first().getAttribute('href'),company.sources[0].url);
      assert.equal(await page.locator(`[data-company-id="${company.id}"]`).getAttribute('aria-pressed'),'true');
    }
    await page.locator('#company-entity').selectOption('private');
    assert.equal(await page.locator('.company-row').count(),10);
    await page.locator('#company-layer').selectOption('models');
    assert.equal(await page.locator('.company-row').count(),4);
    await page.locator('#company-search').fill('不存在');
    assert.equal(await page.locator('.company-row').count(),0);
    assert.equal(await page.locator('#company-detail-title').textContent(),'暂无匹配研究');
    await page.locator('#company-reset').click();
    await page.locator('#company-search').fill('微软');
    assert.equal(await page.locator('#company-detail-title').textContent(),'Microsoft');
    const stable=await page.evaluate(async()=>{
      const row=document.querySelector('.company-row'),detail=document.querySelector('#company-detail-title');row.focus();
      await refreshResearch({silent:true});
      return row===document.querySelector('.company-row') && document.activeElement===row && detail===document.querySelector('#company-detail-title');
    });
    assert.equal(stable,true);
    await page.locator('#company-reset').click();
    await page.locator('[data-company-id="microsoft"]').focus();await page.keyboard.press('ArrowDown');
    assert.equal(await page.locator('#company-detail-title').textContent(),'Mistral AI');
    await page.locator('#company-search').fill('NVDA');
    await page.locator('.company-module[data-module="sources"] > summary').click();
    assert.equal(await page.locator('.company-sources a').first().isVisible(),true);
    await page.getByRole('button',{name:'资料版本',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#research-detail-body').textContent.includes('官网核验日期（非发布日期）'));
    assert.equal(await page.locator('.research-version-list button').count(),1);
    await page.keyboard.press('Escape');
    await page.getByRole('button',{name:'建立研究',exact:true}).click();
    assert.equal(await page.locator('#strategy-editor [name="target"]').inputValue(),'US:NVDA');
    assert.equal(await page.locator('#strategy-editor [name="expected_baseline"]').inputValue(),'');
    assert.equal(await page.locator('.strategy-evidence-row [name="as_of"]').inputValue(),'');
    await page.locator('#strategy-editor [name="review"]').fill('待补独立反证，不是自动交易');
    await page.evaluate(()=>refreshResearch());
    assert.equal(await page.locator('#strategy-editor [name="review"]').inputValue(),'待补独立反证，不是自动交易');
    await page.locator('#company-research-views [data-tab="landscape"]').click();
    page.once('dialog',dialog=>dialog.dismiss());
    await page.getByRole('button',{name:'建立研究',exact:true}).click();
    await page.locator('#research-tabs [data-tab="cards"]').click();
    assert.equal(await page.locator('#strategy-editor [name="review"]').inputValue(),'待补独立反证，不是自动交易');
    const savedResponse=page.waitForResponse(r=>r.url().endsWith('/api/research/cards') && r.request().method()==='POST');
    await page.locator('#strategy-editor button[type="submit"]').click();
    const saved=await (await savedResponse).json();
    assert.equal(saved.target,'US:NVDA');assert.equal(saved.kind,'stock');assert.equal(saved.stance,'neutral');
    assert.equal(saved.baseline_status,'missing');assert.equal(saved.version,1);assert.equal(saved.up_probability,undefined);
    await page.locator('#company-research-views [data-tab="landscape"]').click();
    assert.equal(await page.locator('#company-search').inputValue(),'NVDA');
    await page.route('**/api/research/companies',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'Temporary fixture outage'})}));
    await page.evaluate(()=>refreshResearch({silent:true}));
    assert.match(await page.locator('#research-notice').textContent(),/Temporary fixture outage/);
    assert.equal(await page.locator('#company-detail-title').textContent(),'NVIDIA');
    await page.unroute('**/api/research/companies');await page.evaluate(()=>refreshResearch());
    await page.locator('#company-reset').click();
    await page.waitForFunction(()=>document.querySelector('#toast-region').children.length===0);
    for (const [width,height] of [[1440,1000],[1024,768],[390,844]]) {
      await page.setViewportSize({width,height});
      const listHeight=await page.locator('#company-list').evaluate(node=>node.getBoundingClientRect().height);
      if(width>760)assert.ok(listHeight>=height-164,`Company list should use the desktop height: ${listHeight}px`);
      else assert.ok(listHeight<=276,`Mobile list should not push the analysis down: ${listHeight}px`);
      for (const id of ['ain','microsoft','nvidia','mozilla']) {
        await page.locator(`[data-company-id="${id}"]`).click();
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true,`${id} ${width}px`);
        const bad=await page.locator('#research-tabs button,.company-filters select,.company-row,.company-detail').evaluateAll(nodes=>
          nodes.filter(node=>node.scrollWidth>node.clientWidth+2).map(node=>node.id || node.className));
        assert.deepEqual(bad,[],`Overflow ${id} ${width}px`);
      }
      await page.locator('[data-company-id="nvidia"]').click();
      if (width===1440 || width===390) {
        await page.locator('.view[data-view="research"]').evaluate((node,viewportWidth)=>node.scrollTop=viewportWidth===1440 ? 350 : 0,width);
        await page.screenshot({path:path.resolve(`data/ai-landscape-${width}.png`),fullPage:width===390});
      }
    }
    await page.locator('#company-search').fill('Linux');
    await page.getByRole('button',{name:'建立研究',exact:true}).click();
    assert.equal(await page.locator('#strategy-editor [name="target"]').inputValue(),'COMPANY:linuxfoundation');
    assert.equal(await page.locator('#strategy-editor [name="kind"]').inputValue(),'cvc');
    await page.getByRole('button',{name:'取消',exact:true}).click();
    await page.locator('#nav-backtest summary').click();
    await page.locator('#backtest-tabs [data-tab="inputs"]').click();
    await page.locator('#research-kind').selectOption('company_profile');
    await page.waitForFunction(()=>document.querySelector('#research-input-count').textContent==='25 个留存版本');
    assert.deepEqual(errors,[]);
    console.log('PASS: 25 profiles, entity/role/search filters, keyboard, sources/history, stable refresh, saved research, 3 viewport widths');
  } finally {
    if(browser)await browser.close();fixture.kill();
    if(fixture.exitCode===null)await new Promise(resolve=>fixture.once('exit',resolve));
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
