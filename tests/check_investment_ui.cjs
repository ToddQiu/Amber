const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const base=process.argv[2],out=process.argv[3];if(!base||!out)throw Error('URL and output directory required');
(async()=>{
  const reset=await fetch(base+'/_qa/reset',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
  assert.equal((await reset.json()).isolated_fixture,true,'Never run mutating UI checks on the production app');
  fs.mkdirSync(out,{recursive:true});const browser=await chromium.launch({headless:true}),page=await browser.newPage({viewport:{width:1440,height:960}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
  try{
    await page.goto(base);await page.locator('[data-view-target="portfolio"]').first().click();
    await page.locator('[data-section="plan"]').click();await page.locator('#investment-assets [data-form="budget"] input[name="name"]').waitFor();
    assert.equal(await page.locator('#investment-assets input[name="budget"]').inputValue(),'1000000');
    assert.equal(await page.locator('#investment-assets input[name^="amount_"]').count(),8);
    await page.route('**/api/investment/save',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'QA save unavailable'})}));
    await page.locator('#investment-assets [data-form="budget"] input[name="name"]').fill('QA unsaved draft');
    await page.locator('#investment-assets [data-action="submit"]').click();
    await page.locator('[data-view="portfolio"]').getByText('QA save unavailable',{exact:true}).waitFor();
    assert.equal(await page.locator('#investment-assets [data-form="budget"] input[name="name"]').inputValue(),'QA unsaved draft');
    await page.unroute('**/api/investment/save');
    for(let i=0;i<8;i++)await page.locator(`[name="shock_${i}"]`).fill('-10');
    await page.locator('#investment-assets [data-action="submit"]').click();
    await page.getByText('-80,000.00',{exact:true}).waitFor();
    await page.locator('[data-section="exposure"]').click();await page.locator('[data-mode]').selectOption('target');
    await page.locator('[data-search]').fill('兆易创新');
    assert.ok((await page.locator('#investment-assets').textContent()).includes('24,340.00'));
    await page.locator('[data-search]').fill('');await page.screenshot({path:path.join(out,'desktop-exposure.png'),fullPage:false});
    await page.locator('[data-section="trades"]').click();
    await page.locator('[data-form="trade"] [name="amount"]').fill('1000');await page.locator('[data-form="trade"] [type="submit"]').click();
    await page.getByRole('cell',{name:'1,000.00',exact:true}).first().waitFor();
    await page.locator('[data-form="trade"] [name="kind"]').selectOption('buy');await page.locator('[data-form="trade"] [name="target"]').selectOption('CN:601169');
    await page.locator('[data-form="trade"] [name="quantity"]').fill('10');await page.locator('[data-form="trade"] [name="price"]').fill('5');await page.locator('[data-form="trade"] [type="submit"]').click();
    await page.getByRole('cell',{name:'950.00',exact:true}).waitFor();
    await page.locator('[data-form="trade"] [name="kind"]').selectOption('sell');await page.locator('[data-form="trade"] [name="target"]').selectOption('CN:601169');
    await page.locator('[data-form="trade"] [name="quantity"]').fill('11');await page.locator('[data-form="trade"] [name="price"]').fill('5');await page.locator('[data-form="trade"] [type="submit"]').click();
    await page.locator('[data-view="portfolio"]').getByText('方案账户：卖出数量超过持仓',{exact:true}).waitFor();
    await page.locator('#nav-research summary').click();await page.locator('#research-tabs [data-tab="cards"]').click();
    const form=page.locator('#investment-research [data-form="valuation"]');await form.waitFor();await form.locator('[name="target"]').selectOption('CN:601169');
    for(const [name,value] of Object.entries({eps:'1',growth:'0',pe:'10',discount:'0',dividends:'0',years:'4'}))await form.locator(`[name="${name}"]`).fill(value);
    await form.locator('[type="submit"]').click();await page.locator('#investment-research').getByRole('cell',{name:'10.00',exact:true}).waitFor();
    const review=page.locator('[data-form="review"]');await review.locator('[name="title"]').fill('QA 复盘记录');await review.locator('[name="body"]').fill('合成测试记录，不是投资结论。');await review.locator('[type="submit"]').click();await page.getByText('QA 复盘记录',{exact:true}).waitFor();
    await page.screenshot({path:path.join(out,'desktop-research.png'),fullPage:false});
    await page.reload();await page.locator('[data-view-target="portfolio"]').first().click();await page.locator('[data-section="trades"]').click();await page.getByRole('cell',{name:'950.00',exact:true}).waitFor();
    for(const width of [320,390,430]){
      await page.setViewportSize({width,height:844});await page.locator('[data-section="plan"]').click();
      const overflow=await page.evaluate(()=>{const root=document.querySelector('#investment-assets');return root.getBoundingClientRect().right>innerWidth+2;});assert.equal(overflow,false,'page overflow '+width);
      await page.screenshot({path:path.join(out,'web-mobile-'+width+'.png'),fullPage:false});
    }
    assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'web-report.json'),JSON.stringify({checks:['imported-plan','budget-save','ETF-overlap-24340','deposit','buy','oversell-blocked','valuation','review','reload-persistence','320-390-430-layout'],errors},null,2));
    console.log('PASS: desktop workflows and responsive layouts; no JavaScript errors.');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
