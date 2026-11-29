// Read-only smoke test of the running owner's service. No POST, edits or trades.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const output=path.resolve(__dirname,'../docs/desktop-recovery-20261014');
(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],mutations=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/api/**',route=>{
    if(route.request().method()!=='GET'){mutations.push(route.request().url());return route.abort();}
    return route.continue();
  });
  try{
    await page.goto('http://127.0.0.1:8765/',{timeout:45000});
    await page.waitForFunction(()=>startupMemory.ready && state.dashboard && state.assets,{timeout:45000});
    for(const file of ['workbench.js','workbench.css','annotations.js','annotations.css','indices.js','indices.css']){
      const response=await page.request.get(`http://127.0.0.1:8765/${file}`);assert.equal(response.status(),200,file);
    }
    await page.locator('#nav-research summary').click();
    await page.locator('#research-tabs [data-tab="earnings"]').click();
    await page.waitForFunction(()=>researchState.fundamentals?.items.length>1);
    const fundamentalCount=await page.locator('#fundamental-company option').count();
    assert.ok(fundamentalCount>1);
    await page.locator('#fundamental-company').selectOption('MSFT');
    await page.locator('#fundamental-records h3').filter({hasText:'MSFT'}).waitFor();
    await page.screenshot({path:path.join(output,'live-fundamentals.png')});
    await page.locator('#nav-backtest summary').click();
    await page.locator('#backtest-tabs [data-tab="inputs"]').click();
    await page.waitForFunction(()=>researchState.inputs && Array.isArray(researchState.inputs.items)
      && document.getElementById('research-request-status').hidden
      && document.querySelectorAll('#annotation-source-sites a').length>0,undefined,{timeout:45000});
    const sourceCount=await page.locator('#annotation-source-sites a').count();
    await page.screenshot({path:path.join(output,'live-sources.png')});
    await page.evaluate(()=>setView('indices'));
    await page.waitForFunction(()=>indicesState.data?.quotes.length===4 && !indicesState.pending);
    const indices=await page.evaluate(()=>indicesState.data.quotes.map(row=>({name:row.name,price:row.price,status:row.status,quote_time:row.quote_time})));
    assert.ok(indices.every(row=>Number.isFinite(row.price)&&row.price>0));
    assert.equal(new Set(await page.locator('.index-card').evaluateAll(nodes=>nodes.map(node=>Math.round(node.getBoundingClientRect().top)))).size,1);
    await page.screenshot({path:path.join(output,'live-indices.png')});
    await page.evaluate(()=>setView('social'));
    await page.locator('[data-social-view="trump"]').click();
    await page.waitForFunction(()=>socialState.data?.trump?.runtime?.source_mode==='public_rss'
      && ['connected','error'].includes(socialState.data.trump.runtime.status));
    const policy=await page.evaluate(()=>{
      const data=socialState.data.trump,runtime=data.runtime;
      return {sourceMode:runtime.source_mode,connected:runtime.connected,status:runtime.status,
        refreshing:runtime.refresh_in_progress,count:data.posts.length,errors:runtime.errors};
    });
    if (!policy.refreshing) assert.equal(await page.locator('#trump-refresh-button').isEnabled(),true);
    assert.equal(await page.locator('#trump-status-text').innerText(),policy.connected?'公开媒体已连接':'连接异常');
    if (!policy.connected) assert.ok(policy.errors.length>0,'unavailable public sources must disclose errors');
    assert.doesNotMatch(await page.locator('#social-trump-panel').innerText(),/X API 已连接|最新 X 帖文/);
    await page.screenshot({path:path.join(output,'live-policy.png')});
    await page.evaluate(()=>setView('signals'));
    await page.locator('.event-title').first().click();
    assert.equal(await page.locator('dialog[open]').count(),1);await page.keyboard.press('Escape');
    await page.evaluate(()=>setView('assets'));
    await page.screenshot({path:path.join(output,'live-assets.png')});
    await page.evaluate(()=>setView('overview'));
    await page.locator('#overview-layout [data-layout="compass"]').click();
    await page.screenshot({path:path.join(output,'live-compass.png')});
    assert.deepEqual(mutations,[]);assert.deepEqual(errors,[]);
    const result={time:new Date().toISOString(),mode:'running service, new isolated browser, GET only',fundamentalCount,sourceCount,policy,indices,pageErrors:errors,mutations};
    fs.writeFileSync(path.join(output,'live-check.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
