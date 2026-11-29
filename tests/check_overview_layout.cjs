// Synthetic portfolios only; never send writes to the running application.
const {chromium}=require('playwright');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/overview-compact-20261024');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c',
  'import sys,json;sys.path.insert(0,"tests");from test_startup_snapshots import ui_fixture;print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8'}));
const now=fixture.dashboard.generated_at,book=fixture.dashboard.portfolio;
book.id='default';book.name='默认组合';book.updated_at=now;
Object.assign(book.summary,{position_count:8,base_valuation_complete:true,valuation_current:true,
  stale_valued_count:0,total_pnl_pct:2.35,total_pnl_base:2350,total_market_value_base:102350,
  daily_pnl_base:-550,daily_pnl_complete:true,principal_base:100000,principal_status:'available',net_assets_base:102350});
book.runtime={status:'live',errors:[]};
fixture.dashboard.portfolios=[book,{...structuredClone(book),id:'chengdu',name:'成都持仓',summary:{...book.summary,principal_base:800000,net_assets_base:825304.5}}];
fixture.dashboard.news=[{market:'US',symbol:'MU',title:'美光披露新一轮资本开支计划',summary:'公开披露显示资本开支将按项目进展分批落实，实际产能释放仍取决于投产和客户验证。',
  source:'测试公告',url:'https://example.com/research',published_at:now,discovered_at:now,analyzed_at:now,
  score:.2,evidence_status:'supported',analysis_summary:'新增投入可能增强供给能力，同时增加近期现金支出。需结合需求和回款验证回报。'}];
fixture.dashboard.alerts=[];
fixture.dashboard.runtime={...fixture.dashboard.runtime,scan_in_progress:true,last_run:{finished_at:now,errors:[]}};
fixture.dashboard.freshness={news_published_at:now,news_collected_at:now,news_analyzed_at:now};
fixture.assets.assets=[{key:'GOLD',name:'黄金',price:2000,change_24h:-.55,quote_status:'live'},
  {key:'BTC',name:'Bitcoin',price:65000,change_24h:-1.21,quote_status:'live'},
  {key:'OIL',name:'WTI 原油',price:73,change_24h:4.38,quote_status:'delayed'},
  {key:'US5Y',name:'美债（五年期）',price:3.7,change_bps:3.7,quote_status:'closed'}].map(item=>({...item,currency:'USD',price_time:now}));

(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[],layouts=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(()=>localStorage.setItem('quantify.startup.preferences.v1',JSON.stringify({version:1,presentationVersion:2,view:'overview',overviewLayout:'list',state:{movementSortDirection:'asc'}})));
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')){
      if(route.request().method()!=='GET'){writes.push(url.pathname);return route.abort();}
      let data={items:[],total:0};
      if(url.pathname==='/api/dashboard')data=fixture.dashboard;
      else if(url.pathname==='/api/news')data={news:fixture.dashboard.news,runtime:fixture.dashboard.runtime};
      else if(url.pathname==='/api/assets')data=fixture.assets;
      else if(url.pathname==='/api/social')data=fixture.social;
      else if(url.pathname==='/api/features')data={features:[],blocked:[],checked_at:now};
      else if(url.pathname==='/api/research/companies')data={companies:[]};
      else if(url.pathname==='/api/research/earnings')data={items:[],total:0,offset:0,coverage:{companies:0,liquid_popular:0,unknown_dates:0},runtime:{}};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const file=path.join(ui,path.basename(url.pathname)||'index.html');
    return fs.existsSync(file)?route.fulfill({path:file,contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.svg')?'image/svg+xml':'text/html'}):route.fulfill({status:404,body:''});
  });
  try{
    await page.goto('http://stock-overview.test');
    await page.waitForFunction(()=>startupMemory.ready&&state.dashboard&&state.assets);
    await page.evaluate(()=>setView('overview',{refresh:false}));
    assert.equal(await page.locator('#overview-layout').count(),0);
    assert.equal(await page.locator('.compass-point').count(),8);
    assert.equal(await page.locator('.compass-focus').count(),1);
    assert.equal(await page.locator('#holdings-events .holding-event').count(),1);
    assert.equal(await page.locator('.overview-portfolio-metrics [data-metric]').count(),10);
    assert.equal(await page.locator('.freshness-quote').count(),4);
    assert.equal(await page.evaluate(()=>state.movementSortDirection),'asc');
    const measure=async(width,scenario)=>{
      await page.setViewportSize({width,height:1000});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      const result=await page.locator('.overview-workspace').evaluate(n=>{
        const compass=n.querySelector('#overview-compass').getBoundingClientRect(),data=n.querySelector('#overview-freshness').getBoundingClientRect();
        const clipped=[...n.querySelectorAll('strong,small,dd,dt,button,time')].filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>e.className||e.tagName);
        return {width:innerWidth,overflow:n.scrollWidth>n.clientWidth+1,clipped,compassWidth:n.querySelector('.compass-dial').getBoundingClientRect().width,compassHeight:compass.height,
          sideBySide:compass.right<data.left&&Math.abs(compass.top-data.top)<2,stacked:compass.bottom<=data.top,
          visibleDetail:getComputedStyle(document.querySelector('.overview-grid')).display!=='none'};
      });
      layouts.push({...result,scenario});
      assert.equal(result.overflow,false,JSON.stringify(result));assert.deepEqual(result.clipped,[],JSON.stringify(result));
      assert.ok(result.compassWidth<=320&&result.compassHeight<=330,JSON.stringify(result));
      assert.ok(width>900?result.sideBySide:result.stacked,JSON.stringify(result));assert.ok(result.visibleDetail);
      const holding=await page.locator('.compass-focus').evaluate(n=>({
        bodySize:getComputedStyle(n.querySelector('.holding-event-notes')).fontSize,
        headingSize:getComputedStyle(n.querySelector('h2')).fontSize,
        clipped:[...n.querySelectorAll('h2,h3,dt,dd,a')].some(e=>e.scrollWidth>e.clientWidth+1),
        sourceHeight:n.querySelector('.holding-event-source').getBoundingClientRect().height
      }));
      assert.equal(holding.bodySize,'12px');assert.equal(holding.headingSize,'14px');assert.equal(holding.clipped,false);
      assert.ok(holding.sourceHeight>=(width<=540?44:28));
      if(!process.env.NO_SCREENSHOTS&&scenario==='normal'&&[1440,390].includes(width)){
        await page.locator('[data-view="overview"]').evaluate(n=>n.scrollTop=0);
        await page.screenshot({path:path.join(out,`overview-${width}.png`)});
        await page.locator('.compass-focus').screenshot({path:path.join(out,`holdings-compact-${width}.png`)});
      }
    };
    for(const width of [1920,1440,1280,1024,900,768,390,320])await measure(width,'normal');
    await page.setViewportSize({width:1440,height:1000});
    for(const [direction,view,tab] of [['northwest','portfolio'],['north','assets'],['northeast','indices'],['west','signals'],['east','social'],['southwest','backtest'],['south','research','cards'],['southeast','research','earnings']]){
      await page.evaluate(()=>setView('overview',{refresh:false}));
      await page.locator(`.compass-${direction}`).focus();
      await page.evaluate(()=>renderCompass());
      assert.ok(await page.locator(`.compass-${direction}`).evaluate(n=>n===document.activeElement));
      await page.keyboard.press('Enter');
      assert.equal(await page.evaluate(()=>state.currentView),view);
      if(tab)assert.equal(await page.evaluate(()=>researchState.tab),tab);
    }
    await page.evaluate(()=>setView('overview',{refresh:false}));
    await page.locator('[data-overview-portfolio="chengdu"]').focus();
    await page.evaluate(()=>renderFreshnessStatus());
    assert.equal(await page.evaluate(()=>document.activeElement.dataset.overviewPortfolio),'chengdu');
    await page.locator('#holdings-events .event-title').focus();
    await page.evaluate(()=>renderOverview());
    assert.ok(await page.locator('#holdings-events .event-title').evaluate(n=>n===document.activeElement));
    await page.keyboard.press('Enter');await page.locator('#detail-dialog').waitFor({state:'visible'});
    await page.keyboard.press('Escape');
    await page.evaluate(()=>{
      state.dashboard.portfolios[1].name='成都团队二级市场长期投资组合（测试长名称及缺失行情）';
      state.dashboard.portfolios[1].summary.valuation_current=false;
      state.dashboard.portfolios.push({...state.dashboard.portfolios[1],id:'third',name:'海外美元组合'});
      state.liveNews.runtime.last_run.errors=['数据源 bing-news-rss 失败: RuntimeError: SSL EOF','数据源 yahoo-finance-rss 失败: TimeoutError'];
      renderFreshnessStatus();
    });
    for(const width of [1440,1024,390,320])await measure(width,'long-name-stale-errors');
    assert.match(await page.locator('.freshness-portfolios').innerText(),/待估值确认/);
    assert.doesNotMatch(await page.locator('.freshness-news').innerText(),/RuntimeError|SSL EOF/);
    const scroll=await page.evaluate(()=>{const list=document.querySelector('.overview-portfolios');list.scrollTop=list.scrollHeight;const old=list.scrollTop;list.focus();renderFreshnessStatus();return {old,current:document.querySelector('.overview-portfolios').scrollTop,focused:document.activeElement.className};});
    assert.ok(scroll.old>0);assert.equal(scroll.current,scroll.old);assert.equal(scroll.focused,'overview-portfolios');
    await page.evaluate(()=>{state.dashboard.portfolios=[];state.dashboard.portfolio={positions:[],summary:{position_count:0}};state.dashboard.news=[];state.liveNews.news=[];renderOverview();});
    assert.match(await page.locator('#holdings-events').innerText(),/尚未录入/);
    assert.equal(await page.locator('.compass-point').count(),8);
    assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
    const report={layouts,errors,writes,checks:['merged-layout','eight-keyboard-shortcuts','focus-on-refresh','all-portfolio-metrics','original-source-detail','legacy-preference-ignored','long-names','empty-state','stale-data','no-raw-errors','scroll-retained']};
    fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
