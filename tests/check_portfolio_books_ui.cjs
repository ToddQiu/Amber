const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const base = process.argv[2], out = process.argv[3];
if (!base || !out) throw new Error('Isolated fixture URL and screenshot directory required');
(async () => {
  const browser = await chromium.launch({channel:'msedge', headless:true});
  const context = await browser.newContext({viewport:{width:1440,height:1000}});
  const page = await context.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('dialog', d => d.accept());
  fs.mkdirSync(out, {recursive:true});
  try {
    await page.goto(base);
    await page.locator('[data-view-target="portfolio"]').first().click();
    await page.getByRole('button', {name:'打开组合 默认组合', exact:true}).waitFor();
    assert.equal(await page.locator('#portfolio-book-detail').isVisible(), false);
    await page.getByRole('button', {name:'打开组合 默认组合', exact:true}).click();
    await page.locator('#investment-original').waitFor();
    assert.equal(await page.locator('#portfolio-market-value + small').innerText(), '折算 USD');
    assert.equal(await page.locator('#portfolio-insights').isVisible(), false);
    assert.equal(await page.locator('#portfolio-principal-form').isVisible(), true);
    assert.equal(await page.locator('.portfolio-intro h2').innerText(), '我的资产');
    assert.equal(await page.locator('#portfolio-principal-input').inputValue(), '2800.00');
    assert.equal(await page.locator('#investment-original .portfolio-workspace').count(), 1);
    assert.equal(await page.locator('#investment-original #portfolio-insights').count(), 0);
    assert.equal(await page.locator('#investment-original .portfolio-analysis-column').count(), 0);
    assert.equal(await page.locator('#portfolio-insights .portfolio-analysis-column > section').count(), 3);
    assert.equal(await page.locator('.portfolio-analysis-column').isVisible(), false);
    await page.locator('#portfolio-account-button').click();
    await page.locator('#pr-account [name="base_currency"]').waitFor();
    assert.equal(await page.locator('.portfolio-analysis-column').isVisible(), true);
    const panels=await page.locator('.portfolio-analysis-column > section').evaluateAll(nodes=>nodes.map(node=>{
      const {x,y,width,bottom}=node.getBoundingClientRect();return {x,y,width,bottom};
    }));
    assert.ok(panels.every((panel,index)=>Math.abs(panel.x-panels[0].x)<1&&Math.abs(panel.width-panels[0].width)<1&&(!index||panel.y>=panels[index-1].bottom)),'Analysis sections form one vertical column');
    assert.equal(await page.locator('#pr-account [name="base_currency"]').inputValue(), 'USD');
    assert.equal(await page.locator('.portfolio-position-row').count(), 2);
    await page.getByRole('button', {name:'返回组合列表', exact:true}).click();
    await page.getByRole('button', {name:'新建组合', exact:true}).click();
    await page.locator('#book-name').fill('团队成长组合');
    await page.locator('.portfolio-book-dialog [type="submit"]').click();
    await page.waitForFunction(() => !portfolioContext.switching && portfolioContext.id !== 'default' && portfolioContext.detail);
    await page.locator('#portfolio-book-detail').waitFor();
    const id = await page.evaluate(() => portfolioContext.id);
    assert.equal(await page.locator('.portfolio-position-row').count(), 0);
    assert.equal(await page.locator('#pr-account [name="base_currency"]').inputValue(), 'CNY');
    assert.equal(await page.locator('#investment-original').isVisible(), true);
    await page.locator('#portfolio-account-button').click();
    await page.locator('#pr-account [name="base_currency"]').selectOption('USD');
    await page.locator('#pr-account [name="principal"]').fill('500');
    await page.locator('#pr-account [name="principal_currency"]').selectOption('USD');
    await page.locator('#pr-account button').click();
    await page.waitForFunction(() => state.dashboard.portfolio.account.principal === 500);
    await page.locator('#investment-tab-holdings').click();
    assert.equal(await page.locator('#portfolio-principal-input').inputValue(), '500.00');
    assert.match(await page.locator('label[for="portfolio-principal-input"]').innerText(), /USD/);
    await page.locator('#portfolio-principal-input').fill('600');
    await page.locator('#portfolio-principal-save').click();
    await page.waitForFunction(() => state.dashboard.portfolio.account.principal === 600 && !state.portfolioPrincipalSaving);
    assert.equal(await page.locator('#pr-account [name="principal"]').inputValue(), '600');
    assert.equal(await page.evaluate(() => state.dashboard.portfolio.account.principal_currency), 'USD');
    await page.locator('#add-position-button').click();
    await page.locator('#position-market').selectOption('US');
    await page.locator('#position-symbol').fill('AAPL');
    await page.waitForFunction(() => document.getElementById('position-name').value === 'Apple Inc.');
    await page.locator('#position-form [name="quantity"]').fill('7');
    await page.locator('#position-form [name="average_cost"]').fill('200');
    await page.locator('#position-form [type="submit"]').click();
    await page.waitForFunction(() => state.dashboard.portfolio.positions[0]?.quantity === 7);
    for (const tab of ['analysis','plan','trades','exposure']) {
      await page.locator('#investment-tab-'+tab).click();
      assert.equal(await page.locator('#investment-original').isVisible(), false);
      assert.equal(await page.locator('#portfolio-insights').isVisible(), tab === 'analysis');
      assert.equal(await page.locator('.portfolio-analysis-column').isVisible(), tab === 'analysis');
      assert.equal(await page.locator('#investment-assets').isVisible(), tab !== 'analysis');
    }
    await page.locator('#investment-tab-exposure').focus();
    await page.keyboard.press('Home');
    assert.equal(await page.locator('#investment-original').isVisible(), true);
    await page.keyboard.press('ArrowRight');
    assert.equal(await page.locator('#portfolio-insights').isVisible(), true);
    await page.getByRole('button', {name:'返回组合列表',exact:true}).click();
    await page.getByRole('button', {name:'打开组合 团队成长组合',exact:true}).click();
    await page.locator('#investment-original').waitFor();
    assert.equal(await page.locator('#portfolio-insights').isVisible(), false, 'Reopening a book starts on the original asset page');
    const other = await browser.newPage();
    await other.goto(base);
    await other.locator('[data-view-target="portfolio"]').first().click();
    await other.getByRole('button', {name:'打开组合 默认组合', exact:true}).click();
    await other.waitForFunction(() => state.dashboard?.portfolio?.id === 'default');
    assert.equal(await other.locator('.portfolio-position-row').count(), 2);
    assert.equal(await page.evaluate(() => state.dashboard.portfolio.id), id);
    const original = await (await page.request.get(base + '/api/dashboard')).json();
    assert.equal(original.portfolio.positions[0].quantity, 2);
    assert.equal(original.portfolio.account.principal, 2800);
    await page.getByRole('button', {name:'重命名组合', exact:true}).filter({visible:true}).click();
    await page.locator('#book-name').fill('团队Alpha · 科技成长组合');
    await page.locator('.portfolio-book-dialog [type="submit"]').click();
    await page.waitForFunction(() => state.dashboard.portfolio.name === '团队Alpha · 科技成长组合');
    await page.getByRole('button', {name:'返回组合列表', exact:true}).click();
    await page.getByRole('button', {name:'新建组合', exact:true}).click();
    await page.locator('#book-name').fill('待删除空组合');
    await page.locator('.portfolio-book-dialog [type="submit"]').click();
    await page.waitForFunction(() => !portfolioContext.switching && state.dashboard.portfolio.name === '待删除空组合');
    await page.getByRole('button', {name:'返回组合列表', exact:true}).click();
    await page.locator('.portfolio-book').filter({hasText:'待删除空组合'}).getByRole('button',{name:'删除空组合',exact:true}).click();
    await page.waitForFunction(() => state.dashboard.portfolios.length === 2);
    for (const width of [1920,1440,1024,768,390,320]) {
      await page.setViewportSize({width,height:1000});
      const metrics = await page.locator('#portfolio-book-list').evaluate(node => ({right:node.getBoundingClientRect().right, width:innerWidth, overflow:node.scrollWidth-node.clientWidth}));
      assert.ok(metrics.right <= metrics.width + 1 && metrics.overflow <= 1, 'Portfolio list overflow at ' + width);
      const alignment = await page.locator('.portfolio-book').evaluateAll(rows => rows.map(row => {
        const actions = row.querySelector('.portfolio-book-actions'), time = row.querySelector('.portfolio-book-time');
        return {editX:actions.firstElementChild.getBoundingClientRect().left, width:actions.getBoundingClientRect().width,
          timeHeight:time.getBoundingClientRect().height, lineHeight:parseFloat(getComputedStyle(time).lineHeight),
          timeOverflow:time.scrollWidth-time.clientWidth};
      }));
      for (const row of alignment) {
        assert.ok(Math.abs(row.editX-alignment[0].editX)<1 && Math.abs(row.width-alignment[0].width)<1, 'Action columns must align at '+width);
        assert.ok(row.timeHeight<=row.lineHeight+1 && row.timeOverflow<=1, 'Quote time must fit on one line at '+width);
      }
      if ([1440,390].includes(width)) await page.locator('[data-view="portfolio"]').screenshot({path:path.join(out, 'portfolio-list-' + width + '.png')});
    }
    await page.getByRole('button', {name:'打开组合 团队Alpha · 科技成长组合', exact:true}).focus();
    await page.keyboard.press('Enter');
    await page.locator('#portfolio-book-detail').waitFor();
    for (const width of [1920,1440,1024,768,390,320]) {
      await page.setViewportSize({width,height:1000});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1), true, 'Asset page overflow at '+width);
      assert.equal(await page.locator('.portfolio-metric-band').isVisible(), true);
      assert.equal(await page.locator('#portfolio-position-list').isVisible(), true);
      if ([1440,390].includes(width)) await page.screenshot({path:path.join(out,'portfolio-assets-'+width+'.png'),fullPage:true});
    }
    await page.reload();
    await page.waitForFunction(expected => state.dashboard?.portfolio?.id === expected, id);
    assert.equal(await page.evaluate(() => portfolioContext.id), id);
    assert.deepEqual(errors, []);
    await other.close();
    console.log('PASS: list -> original asset page, separate analysis/plan/ledger/ETF tabs, reopen default, inline principal currencies, new/rename/delete, same-symbol and account isolation, independent clients, selection memory, 6 widths, keyboard.');
  } finally { await browser.close(); }
})().catch(e => {console.error(e); process.exitCode=1;});
