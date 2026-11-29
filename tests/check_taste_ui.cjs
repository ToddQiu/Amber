const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const path = require('node:path');
const {chromium} = require('playwright');

(async () => {
  const fixture = spawn(path.resolve('.venv/Scripts/python.exe'), ['-X','utf8','-u','tests/research_ui_fixture.py'], {windowsHide:true});
  let browser;
  try {
    const url = await new Promise((resolve,reject) => {
      let output = ''; const timer = setTimeout(() => reject(new Error('Fixture startup timed out')),30000);
      fixture.stdout.on('data',chunk => {output += chunk; const match = output.match(/UI_TEST_URL=(http:\/\/[^\s]+)/); if(match) {clearTimeout(timer);resolve(match[1]);}});
      fixture.stderr.on('data',chunk => {output += chunk;});
      fixture.on('exit',code => {clearTimeout(timer);reject(new Error(`Fixture exited ${code}: ${output}`));});
    });
    browser = await chromium.launch({channel:'msedge',headless:true});
    const page = await browser.newPage({viewport:{width:1440,height:1000}}), errors = [], defects = [];
    page.on('pageerror',error => errors.push(error.message));
    const now = new Date().toISOString();
    const news = [0,1,2].map(index => ({market:'US',symbol:'NVDA',fingerprint:`ui-test-${index}`,
      title:`[测试数据] 公司研究事件 ${index+1}：业务进展与成本变化仍需核实`,title_zh:`[测试数据] 公司研究事件 ${index+1}：业务进展与成本变化仍需核实`,
      source:'测试来源',url:'https://example.com/ui-test',published_at:now,discovered_at:now,analyzed_at:now,
      score:0,polarity:'neutral',event_type:'earnings',evidence_status:'insufficient',analysis_summary:'测试资料，不是投资判断',
      impact_reason:'[测试数据] 缺少预期基准，不作超预期判断。'}));
    await page.route('**/api/dashboard',async route => {
      const response = await route.fetch(), data = await response.json();
      data.news = news; data.news_as_of = now; data.stats.news_count = news.length;
      await route.fulfill({response,json:data});
    });
    await page.route('**/api/news?*',route => route.fulfill({json:{news,generated_at:now,runtime:{auto_enabled:false,poll_interval_seconds:20}}}));
    await page.goto(url);
    await page.waitForFunction(() => document.querySelector('#connection-message').textContent.includes('已连接'));
    await page.waitForFunction(() => document.querySelector('.nav-icon svg')?.getBBox().width > 0);
    assert.match(await page.locator('#holdings-events').textContent(),/尚未录入持仓/);
    assert.ok(await page.locator('#holdings-events').evaluate(node => node.getBoundingClientRect().height < 100));
    const stable = await page.evaluate(() => {const row=document.querySelector('#overview-news').firstElementChild;row.focus();renderOverview();return row===document.querySelector('#overview-news').firstElementChild && document.activeElement===row;});
    assert.equal(stable,true);
    await page.locator('.skip-link').focus(); await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(() => document.activeElement.id),'main-content');

    await page.route('**/api/research/cards**',async route => {
      if(route.request().method()==='GET') await new Promise(resolve => setTimeout(resolve,700));
      await route.continue();
    });
    await page.locator('#nav-research summary').click();
    await page.locator('#research-tabs [data-tab="cards"]').click();
    await page.locator('#research-request-status').waitFor({state:'visible'});
    assert.equal(await page.locator('#research-forecasts-panel').isVisible(),false);
    assert.equal(await page.locator('#research-settings-button').isVisible(),false);
    assert.equal(await page.locator('#research-request-status .skeleton-row').count(),3);
    await page.waitForFunction(() => researchState.cards && !document.querySelector('#research-refresh').disabled);
    assert.ok(await page.locator('#strategy-search').evaluate(node => node.getBoundingClientRect().width >= 320));
    await page.unroute('**/api/research/cards**');
    await page.route('**/api/research/companies',route => route.fulfill({status:503,json:{error:'UI test outage'}}));
    await page.locator('#company-research-views [data-tab="landscape"]').click();
    await page.waitForFunction(() => document.querySelector('#research-request-status').classList.contains('error'));
    assert.equal(await page.locator('#research-cards-panel').isVisible(),false);
    assert.equal(await page.locator('#research-refresh').isEnabled(),true);
    await page.unroute('**/api/research/companies');
    await page.locator('#research-refresh').click();
    await page.waitForFunction(() => researchState.landscape && document.querySelector('#research-request-status').hidden);
    await page.locator('.toast').waitFor({state:'hidden'});
    assert.equal(await page.locator('#company-list .company-row').count(),25);
    await page.locator('#company-search').fill('Microsoft');
    await page.evaluate(() => refreshResearch());
    assert.equal(await page.locator('#company-search').inputValue(),'Microsoft');
    await page.locator('#company-reset').click();

    await page.evaluate(async () => {
      await api('/api/portfolio/positions',{method:'POST',body:{market:'CN',symbol:'600519',name:'[测试数据] 长公司名称与业务部门用于检查换行',quantity:10,average_cost:123.456,currency:'CNY'}});
      await refreshDashboard();
    });
    const navigate = async view => {
      const button = page.locator(`.nav-item[data-view-target="${view}"]`);
      if(!await button.isVisible()) await page.locator('#nav-market summary').click();
      await button.click();
      await page.evaluate(() => {window.scrollTo(0,0);document.querySelector('.view.active').scrollTop=0;});
    };
    const views=['overview','portfolio','movements','social','assets','korea-stocks','feed','alerts','watchlist','research','settings'];
    for(const [width,height] of [[1440,1000],[1024,768],[900,720],[2400,1200],[375,812],[390,844]]) {
      await page.setViewportSize({width,height});
      for(const view of views) {
        await navigate(view);
        const overflow = await page.evaluate(() => {const view=document.querySelector('.view.active');return document.documentElement.scrollWidth>innerWidth+1 || view.scrollWidth>view.clientWidth+1;});
        if(overflow) defects.push(`${view} overflows at ${width}px`);
        const unnamed = await page.locator('.view.active .icon-button:visible').evaluateAll(nodes => nodes.filter(node => !node.textContent.trim() && !node.getAttribute('aria-label') && !node.title).length);
        if(unnamed) defects.push(`${view} has ${unnamed} unnamed tools`);
        if([1440,390].includes(width) && ['overview','portfolio','assets','research'].includes(view))
          await page.screenshot({path:path.resolve(`data/taste-after-${view}-${width}.png`)});
      }
    }
    await navigate('feed'); await page.locator('#news-search').fill('保留筛选');
    await navigate('overview'); await navigate('feed');
    assert.equal(await page.locator('#news-search').inputValue(),'保留筛选');
    await navigate('portfolio');
    assert.match(await page.locator('#portfolio-risk-level').textContent(),/估值不全/);
    const sizes=await page.locator('.portfolio-actions button').evaluateAll(nodes => nodes.map(node => ({width:node.getBoundingClientRect().width,height:node.getBoundingClientRect().height})));
    assert.equal(sizes.every(size => size.width>=44 && size.height>=44),true);
    await page.emulateMedia({reducedMotion:'reduce'});
    assert.ok(await page.locator('#portfolio-refresh-button').evaluate(node => parseFloat(getComputedStyle(node).transitionDuration) < .01));
    const contrast = await page.evaluate(() => {
      const root=getComputedStyle(document.documentElement);
      const luminance = hex => {const values=hex.trim().slice(1).match(/.{2}/g).map(value => parseInt(value,16)/255).map(v => v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return values[0]*.2126+values[1]*.7152+values[2]*.0722;};
      const ratio=(a,b) => {const x=luminance(a),y=luminance(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);};
      return ['--ink','--muted','--faint'].flatMap(name => ['--surface','--bg'].map(surface => ratio(root.getPropertyValue(name),root.getPropertyValue(surface)))).concat(ratio('#ffffff',root.getPropertyValue('--info')));
    });
    assert.ok(contrast.every(value => value>=4.5),`Text token contrast: ${contrast}`);
    assert.deepEqual(errors,[]); assert.deepEqual(defects,[]);
    console.log('PASS: 66 viewport/view checks; real icon geometry; empty/slow/error/recovery; native keyboard focus; preserved filters; long names; 44px actions; reduced motion; text contrast');
  } finally {
    if(browser) await browser.close(); fixture.kill();
    if(fixture.exitCode===null) await new Promise(resolve => fixture.once('exit',resolve));
  }
})().catch(error => {console.error(error);process.exitCode=1;});
