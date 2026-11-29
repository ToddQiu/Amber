// Offline startup/reload verification. No application server or upstream request.
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'), ui=path.join(root,'src/quant_news_monitor/ui');
const output=path.join(root,'docs/startup-memory-20261007');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c',
  'import sys,json; sys.path.insert(0,"tests"); from test_startup_snapshots import ui_fixture; print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8'}));
const earnings={items:[{symbol:'MU',name:'Micron',earnings_date:'2026-10-08',days_until:1,session:'after_close',
  date_status:'estimated',dollar_volume:150000000,average_dollar_volume:100000000,eps_forecast:1,
  fiscal_quarter:'Sep/2026',held:true,sources:[{name:'Nasdaq',date:'2026-10-08',url:'https://www.nasdaq.com/market-activity/earnings?date=2026-10-08'}]}],
  total:1,offset:0,limit:100,today:'2026-10-07',coverage:{companies:1,liquid_popular:1,unknown_dates:0},
  runtime:{collected_at:fixture.dashboard.generated_at,stale:false,warnings:[]}};

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH || chromium.executablePath(),headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1000}}), page=await context.newPage();
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  let slow=false, fail=false, release;const barrier=()=>new Promise(resolve=>{release=resolve;});let pendingBarrier=Promise.resolve();
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')) {
      if(slow)await pendingBarrier;
      if(fail)return route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'离线校验：服务暂不可用'})});
      const data=url.pathname==='/api/dashboard' ? fixture.dashboard : url.pathname==='/api/assets' ? fixture.assets :
        url.pathname==='/api/news' ? {items:[],news:[],language:'zh',generated_at:fixture.dashboard.generated_at,runtime:{}} :
        url.pathname==='/api/social' ? fixture.social : url.pathname==='/api/research/earnings' ? earnings :
        url.pathname==='/api/research/companies' ? {companies:[],reviewed_at:'2026-10-07',method:'Offline fixture'} : {items:[],total:0};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const name=url.pathname==='/' ? 'index.html' : path.basename(url.pathname), file=path.join(ui,name);
    if(fs.existsSync(file))return route.fulfill({path:file,contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.html')?'text/html':name.endsWith('.css')?'text/css':'image/svg+xml'});
    return route.fulfill({status:404,body:''});
  });
  try {
    await page.goto('https://quantify.test/');
    await page.waitForFunction(()=>startupMemory.ready && state.assets?.assets.length===2);
    await page.locator('#nav-research summary').click();
    await page.locator('#research-tabs [data-tab="earnings"]').click();
    await page.locator('#earnings-search').fill('MU');
    await page.locator('#earnings-sort').selectOption('dollar');
    await page.waitForFunction(()=>earningsState.data?.items[0]?.symbol==='MU' && !earningsState.pending);
    await page.evaluate(async()=>{saveStartupPreferences();await flushStartupMemory();});
    slow=true;pendingBarrier=barrier();
    const before=Date.now();
    await page.reload({waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>startupMemory.previewAt && state.currentView==='research' && earningsState.data?.items[0]?.symbol==='MU');
    const restoredMilliseconds=Date.now()-before;
    assert.equal(await page.locator('#earnings-search').inputValue(),'MU');
    assert.equal(await page.locator('#earnings-sort').inputValue(),'dollar');
    assert.match(await page.locator('#connection-message').textContent(),/已恢复上次快照/);
    assert.match(await page.locator('#research-runtime').textContent(),/快照|旧目录/);
    assert.equal(await page.evaluate(()=>startupMemory.ready),false);
    const guarded=await page.evaluate(async()=>{try{await api('/api/portfolio/clear',{method:'POST'});return false;}catch(error){return /正在确认/.test(error.message);}});
    assert.ok(guarded);
    await page.screenshot({path:path.join(output,'desktop-restored.png'),fullPage:false});
    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path:path.join(output,'mobile-restored.png'),fullPage:false});
    const mobile=await page.evaluate(()=>({width:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth}));
    assert.ok(mobile.scroll<=mobile.width+1);
    await page.locator('#earnings-search').focus();await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'earnings-days');
    await page.evaluate(()=>setView('assets',{refresh:false}));
    assert.equal(await page.evaluate(()=>state.assets.assets.find(a=>a.key==='BTC').price),65000);
    assert.equal(await page.evaluate(()=>state.assets.assets.every(a=>a.quote_status==='stale')),true);
    assert.equal(await page.evaluate(()=>state.assets.probabilities.every(row=>row.available===false && row.up_probability===null)),true);
    assert.match(await page.locator('#asset-live-text').textContent(),/快照/);
    await page.setViewportSize({width:1440,height:1000});
    await page.screenshot({path:path.join(output,'cached-quotes.png'),fullPage:false});
    fail=true;slow=false;release();
    await page.waitForFunction(()=>document.getElementById('connection-message').textContent.includes('同步失败'));
    assert.equal(await page.evaluate(()=>state.assets.assets.find(a=>a.key==='BTC').price),65000);
    fail=false;
    await page.evaluate(async()=>{await refreshDashboard({silent:true});await refreshAssets({silent:true});});
    assert.equal(await page.evaluate(()=>startupMemory.ready),true);
    assert.equal(await page.evaluate(()=>state.assets.assets.every(a=>a.quote_status==='live')),true);
    assert.doesNotMatch(await page.locator('#connection-message').textContent(),/已恢复/);
    await page.evaluate(async()=>{await api('/api/portfolio/clear',{method:'POST'});await flushStartupMemory();});
    assert.equal(await page.evaluate(()=>startupMemory.responses.size),0);
    assert.equal(errors.length,0,errors.join('\n'));
    const report={mode:'offline intercepted full application, synthetic prices; no production server',restoredMilliseconds,
      mobile,pageErrors:errors,checks:['module, tab, search and sort restored before delayed API responses',
        'stale quotes and timestamps retained','cached predictions disabled','mutations blocked until live configuration',
        'offline fallback','live recovery','mutation invalidation','keyboard navigation','desktop and mobile']};
    fs.writeFileSync(path.join(output,'ui-check.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
  } finally {if(release)release();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
