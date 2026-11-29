const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const [base,out]=process.argv.slice(2);
if(!base||!out)throw Error('An isolated fixture URL and output folder are required');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));fs.mkdirSync(out,{recursive:true});
 try{
  await page.route('**/api/portfolio/research',async route=>{if(route.request().method()!=='GET')return route.continue();const response=await route.fetch(),data=await response.json();for(const h of Object.values(data.histories||{}))h.currency='USD';await route.fulfill({response,json:data});});
  await page.goto(base);
  if(!await page.locator('#research-backtest-nav').isVisible())await page.locator('#nav-backtest > summary').click();
  await page.locator('#research-backtest-nav').click();await page.waitForFunction(()=>document.getElementById('bt-data-status').textContent.includes('139'));
  await page.locator('#bt-form button[type=submit]').click();await page.locator('#bt-output').waitFor();
  assert.match(await page.locator('#bt-status').innerText(),/回测已完成/);
  assert.equal(await page.locator('#bt-trades tbody tr').count(),2);
  const original=await page.locator('.bt-summary').first().innerText();
  await page.locator('#bt-name').fill('UI reproducibility');await page.locator('#bt-save').click();await page.waitForFunction(()=>document.getElementById('bt-status').textContent.includes('已保存完整'));
  const list=await (await page.request.get(base+'/api/portfolio/backtests')).json();assert.equal(list.items.length,1);assert.ok(!('snapshot' in list.items[0]));
  const stored=await (await page.request.get(base+'/api/portfolio/backtests?id='+list.items[0].id)).json();assert.equal(stored.name,'UI reproducibility');assert.ok(stored.sha256);
  const other=await (await page.request.post(base+'/api/portfolios',{data:{name:'Backtest isolation'},headers:{Origin:base}})).json();assert.ok(other.id);
  const isolated=await (await page.request.get(base+'/api/portfolio/backtests?portfolio_id='+other.id)).json();assert.deepEqual(isolated.items,[]);
  assert.equal((await page.request.get(base+'/api/portfolio/backtests?portfolio_id='+other.id+'&id='+list.items[0].id)).status(),400);
  await page.locator('#bt-form [name=capital]').fill('200000');await page.locator('#bt-form button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('.bt-summary strong')?.textContent.includes('4'));
  await page.locator('#bt-archives').selectOption(String(list.items[0].id));await page.locator('#bt-open').click();await page.waitForFunction(()=>document.getElementById('bt-status').textContent.includes('SHA-256'));assert.equal(await page.locator('.bt-summary').first().innerText(),original);
  for(const strategy of ['sma','breakout']){await page.locator('#bt-form [name=strategy]').selectOption(strategy);await page.locator('#bt-form button[type=submit]').click();await page.waitForFunction(()=>document.getElementById('bt-status').textContent.includes('回测已完成'));assert.equal(await page.locator('#bt-error').innerText(),'');}
  await page.locator('#bt-form [name=strategy]').selectOption('frozen');await page.locator('#bt-form button[type=submit]').click();await page.waitForFunction(()=>document.getElementById('bt-error').textContent.includes('尚无冻结'));assert.ok(await page.locator('#bt-output').isVisible());
  await page.locator('#bt-form [name=strategy]').selectOption('buy_hold');await page.locator('#bt-form button[type=submit]').click();await page.waitForFunction(()=>!document.getElementById('bt-error').textContent);
  const download=page.waitForEvent('download');await page.locator('#bt-export').click();const file=await download;const downloadPath=path.join(out,'snapshot.json');await file.saveAs(downloadPath);assert.ok(JSON.parse(fs.readFileSync(downloadPath)).engine_version);
  const chooser=page.waitForEvent('filechooser');await page.locator('#bt-import').click();await (await chooser).setFiles(downloadPath);await page.waitForFunction(()=>document.getElementById('bt-status').textContent.includes('回测已完成'));
  await page.route('**/api/portfolio/chart?**',route=>route.fulfill({json:stored.snapshot.history}));await page.locator('#bt-refresh').click();await page.waitForFunction(()=>document.getElementById('bt-status').textContent.includes('已取得'));
  await page.unroute('**/api/portfolio/chart?**');await page.route('**/api/portfolio/chart?**',route=>route.fulfill({status:502,json:{error:'QA offline'}}));await page.locator('#bt-refresh').click();await page.waitForFunction(()=>document.getElementById('bt-error').textContent.includes('QA offline'));assert.ok(await page.locator('#bt-output').isVisible());
  const csvDownload=page.waitForEvent('download');await page.locator('#bt-csv').click();assert.match((await csvDownload).suggestedFilename(),/csv$/);
  for(const width of [1920,1440,1024,768,390,320]){
   await page.setViewportSize({width,height:1000});await page.locator('#bt-output').scrollIntoViewIfNeeded();
   const geometry=await page.locator('#backtest-system').evaluate(node=>({right:node.getBoundingClientRect().right,width:innerWidth,overflow:node.scrollWidth-node.clientWidth}));assert.ok(geometry.right<=geometry.width+2&&geometry.overflow<=2,JSON.stringify(geometry));
   const pixels=await page.locator('#bt-chart').evaluate(canvas=>{const a=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;let count=0;for(let i=3;i<a.length;i+=4)if(a[i])count++;return count;});assert.ok(pixels>100,`blank chart at ${width}`);
   if([1440,390].includes(width))await page.screenshot({path:path.join(out,`backtest-${width}.png`)});
  }
  await page.setViewportSize({width:1440,height:1000});await page.locator('#bt-chart').focus();await page.keyboard.press('ArrowLeft');assert.ok((await page.locator('#bt-inspect').innerText()).includes('回撤'));
  assert.deepEqual(errors,[]);console.log('PASS: run, fees, archive HTTP, portfolio isolation, replay, all strategy controls, missing evidence, JSON import/export, CSV export, refresh success/failure, six widths, nonblank canvas, keyboard inspect.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
