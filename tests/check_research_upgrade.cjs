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
      fixture.on('exit',code=>{clearTimeout(timer);reject(new Error(`Fixture exited ${code}: ${output}`));});
      fixture.stderr.on('data',chunk=>{output+=chunk;});
    });
    browser=await chromium.launch({channel:'msedge',headless:true});
    const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.goto(url);
    await page.waitForFunction(()=>document.querySelector('#connection-message').textContent.includes('已连接'));
    assert.equal(await page.locator('.nav-list > button, .nav-list > details').count(),5);
    await page.locator('#nav-research summary').click();
    await page.locator('#research-tabs [data-tab="cards"]').click();
    await page.locator('#strategy-new').click();
    await page.locator('#strategy-editor [name="name"]').fill('测试公司');
    await page.locator('#strategy-editor [name="target"]').fill('US:TEST');
    await page.locator('#strategy-editor [name="facts"]').fill('仅测试资料，不是投资信息');
    await page.evaluate(()=>refreshResearch());
    assert.equal(await page.locator('#strategy-editor [name="facts"]').inputValue(),'仅测试资料，不是投资信息');
    const response=page.waitForResponse(r=>r.url().endsWith('/api/research/cards') && r.request().method()==='POST');
    await page.locator('#strategy-editor button[type="submit"]').click();
    const saved=await (await response).json();
    assert.equal(saved.assessment_status,'insufficient');
    await page.locator('#strategy-cards summary').click();
    await page.getByRole('button',{name:'编辑 / 复盘',exact:true}).click();
    await page.locator('#strategy-editor [name="review"]').fill('第一次复盘');
    const secondResponse=page.waitForResponse(r=>r.url().endsWith('/api/research/cards') && r.request().method()==='POST');
    await page.locator('#strategy-editor button[type="submit"]').click();
    assert.equal((await (await secondResponse).json()).version,2);
    await page.getByRole('button',{name:'版本与原始记录',exact:true}).click();
    await page.locator('.research-version-list button').first().waitFor();
    assert.equal(await page.locator('.research-version-list button').count(),2);
    await page.keyboard.press('Escape');
    await page.getByRole('button',{name:'编辑 / 复盘',exact:true}).click();
    await page.evaluate(async card=>{await api('/api/research/cards',{method:'POST',body:{...card,base_version:2,review:'另一窗口复盘'}});}, {...saved,version:2});
    await page.locator('#strategy-editor [name="review"]').fill('过期编辑不能覆盖');
    await page.locator('#strategy-editor button[type="submit"]').click();
    await page.waitForFunction(()=>document.querySelector('#strategy-error').textContent.includes('已被更新'));
    assert.equal(await page.locator('#strategy-editor [name="review"]').inputValue(),'过期编辑不能覆盖');
    await page.getByRole('button',{name:'取消',exact:true}).click();
    await page.evaluate(()=>refreshResearch());
    await page.locator('#strategy-search').fill('不存在');await page.locator('#strategy-search').press('Tab');
    await page.waitForFunction(()=>document.querySelector('#strategy-count').textContent==='0 项研究');
    await page.locator('#strategy-search').fill('');await page.locator('#strategy-search').press('Tab');
    await page.waitForFunction(()=>document.querySelector('#strategy-count').textContent==='1 项研究');
    const stable=await page.evaluate(async()=>{const row=document.querySelector('#strategy-cards details');row.querySelector('summary').focus();await refreshResearch();return row===document.querySelector('#strategy-cards details') && document.activeElement===row.querySelector('summary');});
    assert.equal(stable,true);
    await page.screenshot({path:path.resolve('data/research-upgrade-desktop.png')});
    const views=['overview','portfolio','movements','social','assets','korea-stocks','feed','alerts','watchlist','research','settings'];
    for(const [width,height] of [[1440,1000],[1024,768],[390,844]]) {
      await page.setViewportSize({width,height});
      for(const view of views) {
        await page.evaluate(view=>setView(view),view);
        assert.equal(await page.locator(`.view[data-view="${view}"]`).evaluate(node=>node.classList.contains('active')),true);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true,`${view} ${width}px`);
      }
      await page.evaluate(()=>setView('research'));
      await page.locator('#strategy-new').click();
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true,`editor ${width}px`);
      if(width===390)await page.screenshot({path:path.resolve('data/research-upgrade-mobile.png'),fullPage:true});
      await page.getByRole('button',{name:'取消',exact:true}).click();
    }
    await page.locator('#nav-market summary').focus();await page.keyboard.press('Enter');
    assert.equal(await page.locator('#nav-market').evaluate(node=>node.open),true);
    await page.locator('.nav-item[data-view-target="signals"]').click();
    await page.locator('#event-center-tabs [data-view-target="feed"]').click();
    await page.locator('#news-search').fill('保留筛选');
    await page.locator('.nav-item[data-view-target="overview"]').click();
    await page.locator('#nav-market summary').click();await page.locator('.nav-item[data-view-target="signals"]').click();
    await page.locator('#event-center-tabs [data-view-target="feed"]').click();
    assert.equal(await page.locator('#news-search').inputValue(),'保留筛选');
    assert.equal(await page.locator('#overview-freshness').textContent().then(value=>value.includes('原文')),true);
    await page.evaluate(()=>openDetail({market:'US',symbol:'MU',title:'测试标题',published_at:new Date().toISOString(),score:0,
      url:'https://example.com/fixture',evidence_status:'insufficient',analysis_summary:'推断仅供研究',risk_flags:['原文未核验']}));
    await page.locator('#detail-research').click();
    assert.equal(await page.locator('#strategy-editor [name="facts"]').inputValue(),'');
    assert.equal(await page.locator('#strategy-editor [name="fundamentals"]').inputValue(),'推断仅供研究');
    assert.equal(await page.locator('.strategy-evidence-row [name="url"]').inputValue(),'https://example.com/fixture');
    await page.getByRole('button',{name:'取消',exact:true}).click();
    assert.deepEqual(errors,[]);
    console.log('PASS: strategy create/edit/conflict/history/filter/stable focus; 11 views x 3 widths; keyboard navigation and preserved filters');
  } finally {
    if(browser)await browser.close();
    fixture.kill();
    if(fixture.exitCode===null)await new Promise(resolve=>fixture.once('exit',resolve));
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
