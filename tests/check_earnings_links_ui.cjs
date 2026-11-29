// Intercepted full UI with isolated synthetic events. No app server is started.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const output=path.join(root,'docs/earnings-links-20261007');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c',
  'import sys,json; sys.path.insert(0,"tests"); from test_startup_snapshots import ui_fixture; print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8'}));
const catalog=JSON.parse(fs.readFileSync(path.join(root,'src/quant_news_monitor/company_landscape.json'),'utf8'));
const targets=[{market:'US',symbol:'MS',name:'摩根士丹利'},{market:'US',symbol:'MSFT',name:'微软'}];
const dashboard=fixture.dashboard;
dashboard.watchlist=targets.map(item=>({...dashboard.watchlist[0],...item}));
dashboard.portfolio.positions=targets.map((item,index)=>({...dashboard.portfolio.positions[0],...item,id:'test-'+index,weight_pct:50}));
Object.assign(dashboard.portfolio.summary,{position_count:2,priced_count:2,valued_count:2,total_market_value_cny:2800,total_cost_cny:2520,total_pnl_cny:280});
dashboard.news=targets.map((item,index)=>({...item,id:'news-'+index,score:.3,polarity:'bullish',source:'离线测试',url:'https://example.com/research',
  confidence:.6,event_type:'earnings',title:item.name+'业绩预告与业务跟踪',title_zh:item.name+'业绩预告与业务跟踪',analysis_summary:'合成新闻，仅用于界面验证。',
  published_at:'2026-10-07T15:00:00Z',discovered_at:'2026-10-07T15:01:00Z'}));
dashboard.alerts=dashboard.news;
dashboard.news_as_of='2026-10-07T15:01:00Z';dashboard.stats.news_count=2;dashboard.stats.watch_count=2;
const annotations={items:targets.map((item,index)=>({...item,earnings_date:index?'2026-10-27':'2026-10-14',
  session:index?'unknown':'before_open',date_status:'estimated',sources:[{name:'测试来源',date:index?'2026-10-27':'2026-10-14'}]})),
  runtime:{collected_at:'2026-10-07T15:59:00Z',interval_seconds:21600,stale:false},today:'2026-10-07',timezone:'America/New_York'};
const cards={total:2,items:targets.map((item,index)=>({id:'strategy-'+index,name:item.name,target:'US:'+item.symbol,stance:'neutral',
  version:1,scenarios:{bullish:{},neutral:{},bearish:{}},evidence:[],fundamentals:'离线研究卡，仅用于布局验证。'}))};
let failure=false;

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||chromium.executablePath(),headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage(),errors=[],metrics=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(()=>{
    const NativeDate=Date;
    window.Date=class extends NativeDate {constructor(...args){super(...(args.length?args:['2026-10-07T16:00:00Z']));}static now(){return NativeDate.parse('2026-10-07T16:00:00Z');}};
  });
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')){
      if(url.pathname==='/api/research/earnings/annotations'&&failure)return route.fulfill({status:503,contentType:'application/json',body:'{"error":"测试来源暂不可用"}'});
      const data=url.pathname==='/api/dashboard'?dashboard:url.pathname==='/api/assets'?fixture.assets:
        url.pathname==='/api/research/earnings/annotations'?annotations:url.pathname==='/api/research/companies'?catalog:
        url.pathname==='/api/research/cards'?cards:url.pathname==='/api/social'?fixture.social:
        url.pathname==='/api/news'?{news:dashboard.news,generated_at:'2026-10-07T16:00:00Z',language:'zh',runtime:dashboard.runtime}:{items:[],total:0};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const name=url.pathname==='/'?'index.html':path.basename(url.pathname),file=path.join(ui,name);
    if(fs.existsSync(file))return route.fulfill({path:file,contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.html')?'text/html':name.endsWith('.css')?'text/css':'image/svg+xml'});
    return route.fulfill({status:404,body:''});
  });
  const navigate=async view=>{
    const nav=page.locator('.nav-item[data-view-target="'+view+'"]');
    if(!await nav.isVisible())await page.locator('#nav-market summary').click();
    await nav.click();
  };
  const record=async(width,view)=>{
    if(width===390&&view==='portfolio')await page.locator('#portfolio-position-list [data-instrument-earnings]').first().scrollIntoViewIfNeeded();
    const result=await page.evaluate(()=>{
      const view=document.querySelector('.view.active'),notes=[...view.querySelectorAll('[data-instrument-earnings]')].filter(n=>n.offsetParent!==null);
      return {width:innerWidth,view:view.dataset.view,pageOverflow:document.documentElement.scrollWidth>innerWidth+1,
        viewOverflow:view.scrollWidth>view.clientWidth+1,notes:notes.length,
        noteOverflow:notes.some(n=>n.scrollWidth>n.clientWidth+1),font:notes[0]?getComputedStyle(notes[0]).fontSize:null};
    });
    assert.equal(result.pageOverflow,false);assert.equal(result.viewOverflow,false);assert.equal(result.noteOverflow,false);
    assert.ok(result.notes>0);metrics.push(result);
    await page.screenshot({path:path.join(output,view+'-'+width+'.png'),fullPage:false});
  };
  try{
    await page.goto('https://quantify.test/');
    await page.waitForFunction(()=>startupMemory.ready&&instrumentEarningsState.items.has('US:MS')&&state.liveNews);
    for(const id of ['overview-news','overview-alerts','sentiment-pulse','watchlist-table','portfolio-position-list']){
      assert.match(await page.locator('#'+id).textContent(),/2026\/10\/14/);
    }
    assert.match(await page.locator('#overview-news').textContent(),/7天后.*盘前/);
    assert.match(await page.locator('#overview-news').textContent(),/2026\/10\/27.*20天后/);
    // Repaint must not replace focused rows, regardless of which module is visible.
    const stable=await page.evaluate(()=>{
      const row=document.querySelector('#overview-news .news-row');row.focus();
      const note=row.querySelector('[data-instrument-earnings]');
      registerInstrumentEarnings(instrumentEarningsState.data);
      return document.activeElement===row&&row.querySelector('[data-instrument-earnings]')===note;
    });assert.ok(stable);
    for(const width of [1440,390]){
      await page.setViewportSize({width,height:width===390?844:1000});
      for(const view of ['overview','portfolio','research']){
        await navigate(view);
        if(view==='research')await page.waitForFunction(()=>researchState.cards?.items.length===2);
        await record(width,view);
      }
    }
    const before=await page.evaluate(()=>instrumentEarningsState.items.get('US:MS').earnings_date);
    failure=true;await page.evaluate(()=>refreshInstrumentEarnings());
    assert.match(await page.locator('#strategy-cards').textContent(),/同步失败.*待确认/);
    assert.equal(await page.evaluate(()=>instrumentEarningsState.items.get('US:MS').earnings_date),before);
    failure=false;annotations.items[0].earnings_date='2026-10-15';annotations.items[0].sources[0].date='2026-10-15';
    await page.evaluate(()=>refreshInstrumentEarnings());
    for(const id of ['overview-news','overview-alerts','sentiment-pulse','watchlist-table','portfolio-position-list','strategy-cards']){
      assert.match(await page.locator('#'+id).textContent(),/2026\/10\/15.*8天后/);
      assert.doesNotMatch(await page.locator('#'+id).textContent(),/同步失败/);
    }
    await page.evaluate(async()=>{saveStartupPreferences();await flushStartupMemory();});
    // Hide all reads to prove the global annotations also restore from IndexedDB.
    failure=true;await page.reload({waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>state.currentView==='research'&&instrumentEarningsState.items.has('US:MS'));
    assert.match(await page.locator('#strategy-cards').textContent(),/2026\/10\/15.*旧目录待确认|2026\/10\/15.*同步失败/);
    assert.equal(errors.length,0,errors.join('\n'));
    const report={mode:'intercepted full application; synthetic prices, dates and events; no production server',
      metrics,pageErrors:errors,checks:['all primary identity surfaces','MS/MSFT distinction','stable focus',
        'desktop/mobile wrapping','failed-read retention','global date update','startup memory']};
    fs.writeFileSync(path.join(output,'ui-check.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
