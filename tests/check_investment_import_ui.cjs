// Read-only checks: no portfolio, plan, or holding is written by this script.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const [base,bookId,out]=process.argv.slice(2);
if(!base||!bookId||!out)throw Error('URL, portfolio ID and screenshot directory required');
(async()=>{
  const books=await (await fetch(base+'/api/portfolios')).json();
  const book=books.portfolios.find(row=>row.id===bookId);
  assert.ok(book,'Portfolio exists');
  const result=await (await fetch(base+'/api/investment?portfolio_id='+encodeURIComponent(bookId))).json();
  const plans=result.items.filter(row=>!row.plan.archived).map(row=>row.plan);
  assert.ok(plans.some(p=>p.targets.length),'Imported securities exist');
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  fs.mkdirSync(out,{recursive:true});
  try{
    await page.goto(base);
    await page.locator('[data-view-target="portfolio"]').first().click();
    await page.getByRole('button',{name:'打开组合 '+book.name,exact:true}).click();
    await page.locator('#investment-tab-holdings').waitFor();
    assert.equal(await page.locator('#investment-imported').count(),0,'Removed summary must not reappear');
    const holdings=page.locator('#investment-original');
    for(const width of [1920,1440,1024,768,390,320]){
      await page.setViewportSize({width,height:1000});
      const layout=await holdings.evaluate(node=>({right:node.getBoundingClientRect().right,width:innerWidth,overflow:node.scrollWidth-node.clientWidth}));
      assert.ok(layout.right<=layout.width+1&&layout.overflow<=1,'Holdings fit '+width);
      assert.equal(await page.locator('#portfolio-position-list').isVisible(),true);
      if([1440,390].includes(width))await holdings.screenshot({path:path.join(out,'holdings-'+width+'.png')});
    }
    await page.setViewportSize({width:1440,height:1000});
    for(const plan of plans){
      const button=page.locator('#investment-tab-plan');
      await button.focus();await page.keyboard.press('Enter');
      await page.locator('#investment-assets [data-form="budget"]').waitFor();
      await page.locator('#investment-assets [data-plan]').selectOption(plan.id);
      assert.equal(await page.locator('#investment-assets [data-plan]').inputValue(),plan.id);
      assert.equal(await page.locator('#investment-assets [name="budget"]').inputValue(),String(plan.budget));
      assert.equal(await page.locator('#investment-assets [name^="amount_"]').count(),plan.targets.length);
      for(const target of plan.targets){
        assert.ok((await page.locator('#investment-assets').textContent()).includes(target.key));
        assert.ok((await page.locator('#investment-assets').textContent()).includes(target.name));
      }
      assert.equal(await page.locator('#investment-research [data-form="research"]').count(),plan.research.length);
      await page.locator('#investment-tab-holdings').click();
      if(Object.keys(plan.funds).length){
        await page.locator('#investment-tab-exposure').click();
        await page.locator('#investment-assets [data-mode]').selectOption('target');
        assert.equal(await page.locator('#investment-assets [data-plan]').inputValue(),plan.id);
        assert.equal(await page.locator('#investment-assets [data-mode]').inputValue(),'target');
        assert.ok(await page.locator('#investment-assets .investment-table tbody tr').count()>0);
        await page.locator('#investment-tab-holdings').click();
      }
    }
    await page.reload();
    await page.locator('[data-view-target="portfolio"]').first().click();
    await page.getByRole('button',{name:'打开组合 '+book.name,exact:true}).click();
    await page.locator('#investment-tab-plan').click();
    await page.waitForFunction(count=>document.querySelectorAll('#investment-assets [data-plan] option').length===count,plans.length);
    assert.equal(await page.locator('#investment-imported').count(),0);
    for(const plan of plans)assert.ok((await page.locator('#investment-assets [data-plan]').textContent()).includes(plan.name),'Import survives reload');
    assert.deepEqual(errors,[]);
    const report={book:book.name,plans:plans.length,targets:plans.reduce((n,p)=>n+p.targets.length,0),widths:[1920,1440,1024,768,390,320],checks:['summary-removed','plan-identity','codes-names-budgets','keyboard-navigation','research-records','ETF-target-mode','original-holdings-retained','reload'],errors};
    fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));
    console.log(JSON.stringify(report));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
