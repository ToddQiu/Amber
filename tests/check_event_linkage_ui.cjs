const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);
if(!base||!out)throw Error('Isolated fixture URL and output directory required');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage(),errors=[];
 page.on('pageerror',e=>errors.push(e.message));fs.mkdirSync(out,{recursive:true});
 try{
  const open=async()=>{
   await page.goto(base);await page.locator('[data-view-target="portfolio"]').first().click();
   const button=page.getByRole('button',{name:'打开组合 默认组合',exact:true});if(await button.isVisible())await button.click();
   await page.locator('#investment-tab-analysis').click();await page.locator('[data-research-target="US:AAPL"]').first().click();
   await page.locator('#pr-event-linkage').waitFor();
  };
  await open();const section=page.locator('#pr-event-linkage');
  assert.match(await section.innerText(),/过去7日与未来14日事件联动/);assert.match(await section.innerText(),/相对变化不明显/);
  await section.getByText('价格路径与计算口径',{exact:true}).click();assert.equal(await section.locator('tbody tr').count(),8);
  await section.getByText('事件证据与缺项 · 1 条匹配',{exact:true}).click();assert.match(await section.innerText(),/QA synthetic event evidence/);
  for(const width of [1440,768,390,320]){
   await page.setViewportSize({width,height:1000});await section.scrollIntoViewIfNeeded();
   const bounds=await section.evaluate(n=>({right:n.getBoundingClientRect().right,width:innerWidth,overflow:n.scrollWidth-n.clientWidth}));
   assert.ok(bounds.right<=bounds.width+2&&bounds.overflow<=2,JSON.stringify(bounds));
   await page.screenshot({path:path.join(out,`event-linkage-${width}.png`)});
  }
  await page.setViewportSize({width:1440,height:1000});
  await section.locator('[data-event-draft]').first().focus();await page.keyboard.press('Enter');
  await page.locator('#pr-freeze').waitFor();assert.match(await page.locator('#pr-freeze [name=note]').inputValue(),/QA Earnings/);
  assert.equal(await page.locator('#pr-freeze [name=direction]').inputValue(),'0');
  const selected=await page.locator('#pr-freeze [name=event_key]').inputValue();assert.ok(selected);
  await page.locator('#pr-freeze [name=note]').fill('Manual verification\n'+await page.locator('#pr-freeze [name=note]').inputValue());
  await open();await page.locator('#pr-tab-review').click();assert.match(await page.locator('#pr-freeze [name=note]').inputValue(),/^Manual verification/);
  assert.equal(await page.locator('#pr-freeze [name=event_key]').inputValue(),selected);
  await page.locator('#pr-freeze [name=author]').fill('QA analyst');
  await page.locator('#pr-freeze').getByRole('button',{name:'冻结判断',exact:true}).click();
  await page.waitForFunction(()=>document.getElementById('pr-draft-state').textContent.includes('判断已冻结'));
  const saved=await page.request.get(base+'/api/portfolio/research').then(r=>r.json());
  assert.equal(saved.records.length,1);assert.equal(saved.records[0].inputs.events.length,1);assert.equal(saved.records[0].inputs.posts.length,1);
  assert.equal(saved.records[0].event_key,selected);assert.match(saved.records[0].note,/^Manual verification/);
  await page.locator('#pr-backtest summary').click();assert.match(await page.locator('#pr-backtest').innerText(),/日程跟踪/);
  await page.screenshot({path:path.join(out,'event-linkage-frozen.png')});assert.deepEqual(errors,[]);
  console.log('PASS event linkage: timeline, evidence, 4 widths, keyboard draft, reload, HTTP freeze, source snapshot and followup');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
