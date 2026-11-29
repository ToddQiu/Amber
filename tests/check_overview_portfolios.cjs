// Synthetic fixture; no production state or upstream requests are modified.
const {chromium}=require('playwright');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/overview-portfolios-20261023');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c','import sys,json;sys.path.insert(0,"tests");from test_startup_snapshots import ui_fixture;print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8'}));
const team='c'.repeat(32),now=fixture.dashboard.generated_at;
const position=fixture.dashboard.portfolio.positions[0];
const empty={position_count:0,base_valuation_complete:true,valuation_complete:true,principal_base:null,net_assets_base:0,total_market_value_base:0,total_pnl_base:0,total_cost_base:0,daily_pnl_complete:true,principal_status:'unset'};
const summary={position_count:8,base_valuation_complete:true,valuation_complete:true,stale_valued_count:0,
  principal_base:1000,net_assets_base:1320,total_market_value_base:1100,cash_base:220,total_cost_base:1000,
  total_pnl_base:100,total_pnl_pct:10,daily_pnl_base:100,daily_pnl_complete:true,principal_status:'available'};
fixture.dashboard.portfolio={...fixture.dashboard.portfolio,id:'default',name:'默认组合',positions:[],summary:empty};
fixture.dashboard.portfolios=[{id:'default',name:'默认组合',base_currency:'CNY',summary:empty,updated_at:now},
  {id:team,name:'成都持仓',base_currency:'USD',summary,updated_at:now}];
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[],layouts=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')){
      if(route.request().method()!=='GET'){writes.push(url.pathname);return route.abort();}
      let data={items:[],total:0};
      if(url.pathname==='/api/dashboard'){
        data=structuredClone(fixture.dashboard);
        if(url.searchParams.get('portfolio_id')===team)data.portfolio={...data.portfolio,id:team,name:'成都持仓',base_currency:'USD',summary,positions:Array.from({length:8},(_,i)=>({...position,symbol:'TEST'+i})),runtime:{...data.portfolio.runtime,status:'live'}};
      }else if(url.pathname==='/api/portfolios')data={portfolios:fixture.dashboard.portfolios};
      else if(url.pathname==='/api/assets')data=fixture.assets;
      else if(url.pathname==='/api/news')data={news:[],runtime:fixture.dashboard.runtime};
      else if(url.pathname==='/api/social')data=fixture.social;
      else if(url.pathname==='/api/research/companies')data={companies:[]};
      else if(url.pathname==='/api/features')data={features:[],blocked:[],checked_at:now};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const file=path.join(ui,path.basename(url.pathname)||'index.html');
    return fs.existsSync(file)?route.fulfill({path:file,contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.svg')?'image/svg+xml':'text/html'}):route.fulfill({status:404,body:''});
  });
  try{
    await page.goto('http://stock-portfolio-overview.test');
    await page.waitForFunction(()=>startupMemory.ready&&state.dashboard&&state.assets);
    const band=page.locator('.freshness-portfolios'),book=band.locator('.overview-portfolio').nth(1);
    assert.equal(await band.locator('.overview-portfolio').count(),2);
    assert.doesNotMatch(await band.innerText(),/当前无持仓|添加持仓后显示/);
    assert.match(await book.innerText(),/成都持仓/);assert.match(await book.innerText(),/8 项 · USD/);
    assert.match(await book.locator('[data-metric="cost-return"]').innerText(),/\+10\.00%.*\+\$100\.00/);
    assert.match(await book.locator('[data-metric="daily-return"]').innerText(),/\+10\.00%/);
    assert.match(await book.locator('[data-metric="capital-change"]').innerText(),/\+\$320\.00.*\+32\.00%/);
    assert.match(await book.locator('[data-metric="principal"]').innerText(),/\$1,000\.00/);
    await page.evaluate(()=>{window.qaBooks=state.dashboard.portfolios;state.dashboard.portfolios=qaBooks.slice(1);renderFreshnessStatus();});
    for (const width of [1920,1440,390,320]) {
      await page.setViewportSize({width,height:1000});
      assert.equal(await band.evaluate(n=>{
        const list=n.querySelector('.overview-portfolios'), row=list.firstElementChild;
        return row.getBoundingClientRect().width >= list.clientWidth - 5 && row.scrollWidth <= row.clientWidth + 1;
      }), true, `Single portfolio fills available width at ${width}`);
    }
    await page.evaluate(()=>{state.dashboard.portfolios=qaBooks;delete window.qaBooks;renderFreshnessStatus();});
    await page.setViewportSize({width:1440,height:1000});
    const render=async change=>page.evaluate(change=>{Object.assign(state.dashboard.portfolios[1].summary,change);renderFreshnessStatus();},change);
    await render({principal_base:null,principal_status:'unset'});
    assert.match(await book.locator('[data-metric="principal"]').innerText(),/未设置/);
    assert.match(await book.locator('[data-metric="capital-change"]').innerText(),/本金未设置/);
    assert.match(await book.locator('[data-metric="cost-return"]').innerText(),/\+10\.00%/);
    await render({base_valuation_complete:false});
    assert.equal(await book.locator('[data-metric="cost-return"] dd').innerText(),'--');
    assert.equal(await book.locator('[data-metric="net-assets"] dd').innerText(),'--');
    await render(summary);
    await page.evaluate(()=>{state.dashboard._startup_cache='old';renderFreshnessStatus();});
    assert.equal(await book.locator('[data-metric="daily-return"] dd').innerText(),'--');
    assert.match(await book.innerText(),/上次估值/);
    await page.evaluate(()=>{delete state.dashboard._startup_cache;renderFreshnessStatus();});
    await band.locator('[data-overview-portfolio="'+team+'"]').focus();
    assert.equal(await page.evaluate(()=>{renderFreshnessStatus();return document.activeElement.dataset.overviewPortfolio;}),team);
    for(const width of [1920,1440,1024,768,390,320]){
      await page.setViewportSize({width,height:1000});
      const geometry=await band.evaluate(n=>({width:innerWidth,overflow:n.scrollWidth>n.clientWidth+1,
        clipped:[...n.querySelectorAll('dt,dd,button')].some(e=>e.scrollWidth>e.clientWidth+1)}));
      layouts.push(geometry);
      if(!process.env.NO_SCREENSHOTS&&[1440,390].includes(width))await band.screenshot({path:path.join(out,'summary-'+width+'.png')});
    }
    await page.evaluate(()=>{state.dashboard.portfolios[1].name='成都全球产业长期投资组合'.repeat(5);Object.assign(state.dashboard.portfolios[1].summary,{principal_base:1e12,net_assets_base:1e12-100});renderFreshnessStatus();});
    assert.equal(await band.evaluate(n=>n.scrollWidth<=n.clientWidth+1),true,'Long name and amounts fit');
    await page.evaluate(()=>document.getElementById('runtime-title').textContent='检测完成，有警告');
    assert.equal(await page.locator('[data-view="overview"]').evaluate(n=>n.scrollWidth<=n.clientWidth+1),true,'Long runtime status fits narrow overview');
    const keptScroll=await page.evaluate(()=>{const list=document.querySelector('.overview-portfolios');list.scrollTop=90;const before=list.scrollTop;renderFreshnessStatus();return [before,document.querySelector('.overview-portfolios').scrollTop];});
    assert.equal(keptScroll[0],keptScroll[1]);
    await page.evaluate(team=>{state.dashboard.portfolios[1].name='成都持仓';renderFreshnessStatus();document.querySelector('[data-overview-portfolio="'+team+'"]').focus();},team);
    await page.keyboard.press('Enter');
    await page.waitForFunction(team=>portfolioContext.id===team&&portfolioContext.detail&&!portfolioContext.switching,team);
    assert.equal(await page.evaluate(()=>state.currentView),'portfolio');
    assert.equal(await page.locator('#portfolio-book-detail').isVisible(),true);
    assert.equal(await page.evaluate(()=>state.dashboard.portfolio.positions.length),8);
    assert.deepEqual(layouts.filter(r=>r.overflow||r.clipped),[]);
    assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
    const report={layouts,checks:['empty-selected-book-with-funded-team','per-book-currency','cost-vs-daily-vs-principal','missing-principal','partial-valuation','startup-cache','refresh-focus-and-scroll','long-name-and-amounts','open-exact-book'],errors,writes};
    fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
