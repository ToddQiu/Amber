// Running-app UI check; all API mutations are blocked in this isolated browser.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const base=process.argv[2]||'http://127.0.0.1:8765';
const out=path.resolve(__dirname,'../artifacts/overview-compass-20261023');
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],mutations=[],layouts=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/api/**',route=>{
    if(route.request().method()!=='GET'){mutations.push(route.request().url());return route.abort();}
    return route.continue();
  });
  try{
    await page.goto(base);
    await page.waitForFunction(()=>startupMemory.ready&&state.dashboard&&state.assets,undefined,{timeout:60000});
    await page.locator('[data-view-target="overview"]').click();
    await page.locator('[data-layout="compass"]').click();
    const quotes=await page.locator('.freshness-quote').evaluateAll(nodes=>nodes.map(n=>({key:n.dataset.asset,change:n.querySelector('.freshness-change').textContent,status:n.querySelector('.freshness-quote-status').textContent,time:n.querySelector('time').textContent})));
    assert.deepEqual(quotes.map(r=>r.key),['GOLD','BTC','OIL','US5Y']);
    assert.equal(await page.locator('.compass-quote,.compass-observations').count(),0);
    assert.equal(await page.locator('.compass-point').count(),8);
    const books=await page.evaluate(()=>overviewPortfolioBooks(state.dashboard).map(book=>({id:book.id,count:book.summary.position_count})));
    assert.deepEqual(await page.locator('.freshness-portfolios [data-overview-portfolio]').evaluateAll(nodes=>nodes.map(n=>n.dataset.overviewPortfolio)),books.map(book=>book.id));
    assert.doesNotMatch(await page.locator('.freshness-portfolios').innerText(),/当前无持仓|添加持仓后显示/);
    assert.ok(await page.locator('.compass-dial').evaluate(n=>n.clientWidth>=700));
    assert.ok(quotes.every(r=>r.change==='--'||(r.key==='US5Y'?r.change.endsWith(' bp'):r.change.endsWith('%'))));
    for(const width of [1920,1440,1024,768,390,320]){
      await page.setViewportSize({width,height:1000});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      const geometry=await page.evaluate(()=>{
        const nodes=[...document.querySelectorAll('.compass-point,.compass-center')];
        const rects=nodes.map(n=>{const r=n.getBoundingClientRect();return {name:n.className,l:r.left,r:r.right,t:r.top,b:r.bottom};});
        const collisions=rects.flatMap((a,i)=>rects.slice(i+1).filter(b=>Math.min(a.r,b.r)-Math.max(a.l,b.l)>1&&Math.min(a.b,b.b)-Math.max(a.t,b.t)>1).map(b=>[a.name,b.name]));
        const overview=document.querySelector('[data-view="overview"]');
        const quoteOverflow=[...document.querySelectorAll('.freshness-quote')].some(n=>n.scrollWidth>n.clientWidth+1);
        const clippedText=[...document.querySelectorAll('.compass-point strong,.compass-point span,.freshness-quote>*')].filter(n=>n.getClientRects().length).some(n=>n.scrollWidth>n.clientWidth+1);
        const overflow=overview.scrollWidth>overview.clientWidth+1||overview.getBoundingClientRect().right>innerWidth+1;
        const overflowNodes=overflow?[...overview.querySelectorAll('*')].filter(n=>n.getClientRects().length&&n.getBoundingClientRect().right>innerWidth+1).map(n=>({className:n.className,text:n.textContent.slice(0,80)})).slice(0,8):[];
        return {width:innerWidth,overflow,overflowNodes,quoteOverflow,clippedText,collisions};
      });
      layouts.push(geometry);
      if(!process.env.NO_SCREENSHOTS&&[1440,390].includes(width)){
        await page.locator('[data-view="overview"]').evaluate(node=>node.scrollTop=0);
        await page.screenshot({path:path.join(out,'overview-'+width+'.png')});
        await page.locator('#overview-compass').screenshot({path:path.join(out,'compass-'+width+'.png')});
      }
    }
    fs.writeFileSync(path.join(out,'layouts.json'),JSON.stringify(layouts,null,2));
    assert.deepEqual(layouts.filter(r=>r.overflow||r.quoteOverflow||r.clippedText||r.collisions.length),[],'Responsive layout defects');
    await page.setViewportSize({width:1440,height:1000});
    const contrast=await page.evaluate(()=>{
      const rgb=c=>c.match(/[\d.]+/g).slice(0,3).map(Number);
      const lum=c=>rgb(c).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
      const background=n=>{while(n){const c=getComputedStyle(n).backgroundColor;if(c!=='rgba(0, 0, 0, 0)')return c;n=n.parentElement;}return 'rgb(255, 255, 255)';};
      return [...document.querySelectorAll('.compass-point strong,.compass-point span,.compass-center strong,.freshness-quote button,.freshness-cell span,.freshness-cell strong,.freshness-cell small,.freshness-cell time,.compass-focus h2')].map(n=>{
        const a=lum(getComputedStyle(n).color),b=lum(background(n));return {label:n.textContent.slice(0,30),ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)};
      });
    });
    assert.ok(contrast.every(r=>r.ratio>=4.5),JSON.stringify(contrast.filter(r=>r.ratio<4.5)));
    for(const [direction,target,tab]of [['northwest','portfolio'],['north','assets'],['northeast','indices'],['west','signals'],['east','social'],['southwest','research','backtest'],['south','research','cards'],['southeast','research','earnings']]){
      await page.locator('.compass-'+direction).focus();await page.keyboard.press('Enter');
      assert.equal(await page.evaluate(()=>state.currentView),target);
      if(tab){
        assert.equal(await page.evaluate(()=>researchState.tab),tab);
        await page.locator('#research-'+tab+'-panel').waitFor({state:'visible'});
      }
      await page.locator('[data-view-target="overview"]').click();
    }
    await page.locator('.compass-east').focus();
    assert.equal(await page.evaluate(()=>{renderCompass();return document.activeElement.classList.contains('compass-east');}),true,'Refresh preserves keyboard focus');
    await page.locator('.freshness-quote[data-asset="BTC"] button').focus();
    assert.equal(await page.evaluate(()=>{renderFreshnessStatus();return document.activeElement.closest('.freshness-quote')?.dataset.asset;}),'BTC','Quote refresh preserves keyboard focus');
    await page.locator('[data-layout="list"]').click();
    assert.equal(await page.locator('.overview-grid').isVisible(),true);
    if(!process.env.NO_SCREENSHOTS)await page.screenshot({path:path.join(out,'list-1440.png')});
    await page.locator('[data-layout="compass"]').click();
    assert.deepEqual(errors,[]);assert.deepEqual(mutations,[]);
    const report={layouts,quotes,books,contrastMinimum:Math.min(...contrast.map(r=>r.ratio)),keyboardDestinations:8,listMode:true,errors,mutations};
    fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
