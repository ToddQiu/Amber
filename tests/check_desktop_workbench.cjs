// Full desktop boot with isolated synthetic API responses; never changes owner data.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const output=path.join(root,'docs/desktop-recovery-20261014');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c',
  'import sys,json;sys.path.insert(0,"tests");from test_startup_snapshots import ui_fixture;print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8',timeout:60000}));
const now=fixture.dashboard.generated_at;
const news={market:'US',symbol:'MU',title:'Micron reports quarterly revenue',title_zh:'美光公布季度营收',title_translation_status:'translated',news_summary:'Memory demand increases',news_summary_zh:'存储需求增加',news_summary_translation_status:'translated',url:'https://example.com/news/one',source:'测试媒体',published_at:now,score:.3,polarity:'bullish',analysis_summary:'合成测试资料，不是真实财报。',risk_flags:[]};
fixture.dashboard.news=[news];fixture.dashboard.alerts=[{...news,alert_created_at:now}];
fixture.dashboard.movements=[{market:'HK',symbol:'2697',name:'真健康醫療 - B',change_pct:-2},{market:'US',symbol:'MU',name:'美光',change_pct:3},{market:'US',symbol:'EMPTY',name:'缺失报价',change_pct:null}].map(item=>({...item,detected_at:now,price:100,intensity_score:30,reason_summary:'合成异动，原因待核实',reason_category:'unconfirmed'}));
fixture.dashboard.movement_scope={markets:['US','HK'],count:3};
fixture.dashboard.portfolio.runtime.errors=['MU: URLError SSL UNEXPECTED_EOF_WHILE_READING'];
for(const [key,name,price,unit]of [['OIL','WTI 原油',70,'USD / 桶'],['US5Y','美债（五年期）',4.3,'年化收益率 %']]){
  fixture.assets.assets.push({...fixture.assets.assets[0],key,name,price,unit,symbol:key,delayed:true,quote_status:'delayed',change_bps:2});
  for(const row of fixture.assets.probabilities.filter(row=>row.asset==='GOLD'))fixture.assets.probabilities.push({...row,asset:key});
}
fixture.assets.news=[{...news,asset:'GOLD',summary:'测试黄金媒体来源',direction:'neutral',impact_score:0}];
const research={settings:{enabled:true},runtime:{},summary:{total:0,pending:0,evaluated:0,missing:0,input_count:0,analysis_count:0},records:[],groups:[],total:0};
(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],reports=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')){
      const data=url.pathname==='/api/dashboard'?fixture.dashboard:url.pathname==='/api/assets'?fixture.assets:
        url.pathname==='/api/news'?{news:[news],language:url.searchParams.get('language') || 'all',generated_at:now,runtime:{}}:
        url.pathname==='/api/social'?fixture.social:url.pathname==='/api/research'?research:
        url.pathname==='/api/research/companies'?{companies:[],method:'测试资料'}:
        url.pathname==='/api/fundamentals'?{items:[],runtime:{enabled:true,scope:'测试'}}:
        url.pathname==='/api/research/earnings'?{items:[],total:0,coverage:{},runtime:{},today:'2026-10-14'}:
        url.pathname==='/api/indices'?{schema_version:1,quotes:[],updated_at:now}:{items:[],total:0};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const name=path.basename(url.pathname)||'index.html',file=path.join(ui,name);
    if(fs.existsSync(file))return route.fulfill({path:file,contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.svg')?'image/svg+xml':'text/html'});
    return route.fulfill({status:404,body:''});
  });
  try{
    await page.goto('http://stock-workbench.test/');
    await page.waitForFunction(()=>startupMemory.ready && state.assets?.assets.length===4);
    assert.equal(await page.locator('#overview-compass').isVisible(),true);
    assert.equal(await page.locator('#overview-layout [data-layout="compass"]').getAttribute('aria-pressed'),'true');
    assert.doesNotMatch(await page.locator('[data-view="overview"]').innerText(),/sample|布局预览|市场罗盘预览/i);
    await page.evaluate(()=>applyStartupPreferences({version:1,overviewLayout:'list',controls:{'news-language':'zh','news-search':'保留搜索'}}));
    assert.equal(await page.evaluate(()=>workbenchState.layout),'compass');
    assert.equal(await page.evaluate(()=>state.newsLanguage),'all');
    assert.equal(await page.locator('#news-search').inputValue(),'保留搜索');
    await page.locator('#news-search').evaluate(node=>{node.value='';});
    assert.equal(await page.locator('.app-shell > .topbar').count(),1);
    assert.equal(await page.locator('#window-controls button').count(),3);
    assert.equal(await page.locator('#window-controls').isVisible(),false);
    for(const selector of ['body','#page-title','#manual-news-button','.movement-symbol','.asset-current-price strong']){
      assert.match(await page.locator(selector).first().evaluate(node=>getComputedStyle(node).fontFamily),/^"?KaiTi"?(?:,|$)/,selector);
    }
    assert.ok(await page.getByRole('img',{name:'STock',exact:true}).isVisible());
    await page.locator('#manual-news-button').focus();await page.keyboard.press('Enter');
    assert.equal(await page.locator('#manual-dialog').evaluate(node=>node.open),true);
    await page.keyboard.press('Escape');
    await page.evaluate(()=>updateScanButton(true));
    assert.equal(await page.locator('#scan-button').isDisabled(),true);
    assert.match(await page.locator('#scan-button .window-action-label').innerText(),/检测中/);
    await page.evaluate(()=>updateScanButton(false));
    assert.equal(await page.locator('#scan-button').isEnabled(),true);
    assert.equal(await page.locator('#metric-watch').count(),0);
    assert.doesNotMatch(await page.locator('#overview-freshness').innerText(),/URLError|UNEXPECTED_EOF/);
    await page.locator('#overview-freshness [data-diagnostic-key="portfolio"]').click();
    assert.equal(await page.evaluate(()=>state.currentView),'settings');
    await page.locator('#data-diagnostics [data-status-key="portfolio"] summary').click();
    assert.match(await page.locator('#data-diagnostics').innerText(),/UNEXPECTED_EOF/);
    await page.locator('#data-diagnostics [data-status-key="portfolio"] summary').click();
    await page.locator('#nav-research summary').click();
    await page.locator('#research-tabs [data-tab="cards"]').click();
    await page.locator('#strategy-search').fill('保留筛选');
    for(const tab of ['etf','landscape','earnings','forecasts','inputs','stats','cards']){
      const group=tab==='etf'?'#nav-market':['forecasts','inputs','stats'].includes(tab)?'#nav-backtest':'#nav-research';
      if(!await page.locator(group).evaluate(node=>node.open))await page.locator(group+' summary').click();
      if(tab==='landscape')await page.locator('#research-tabs [data-tab="cards"]').click();
      if(tab==='stats')await page.locator('#backtest-tabs [data-tab="inputs"]').click();
      await page.locator(`${tab==='etf'?'#market-nav':tab==='landscape'?'#company-research-views':tab==='stats'?'#research-evidence-views':group==='#nav-backtest'?'#backtest-tabs':'#research-tabs'} [data-tab="${tab}"]`).click();
      await page.waitForFunction(tab=>!document.getElementById(`research-${tab}-panel`).hidden,tab);
    }
    assert.equal(await page.locator('#strategy-search').inputValue(),'保留筛选');
    await page.evaluate(async()=>{
      const paths=[],original=api;
      api=async path=>{paths.push(path);return original(path);};
      researchState.tab='inputs';await refreshResearch();
      api=original;
      if(paths.some(path=>path.startsWith('/api/research?')))throw Error('Sources must not wait for forecast statistics');
    });
    await page.locator('#nav-market summary').click();
    await page.locator('.nav-item[data-view-target="signals"]').click();
    await page.waitForFunction(()=>document.querySelectorAll('.event-row').length===4);
    await page.locator('#event-timeline .event-title').first().click();
    assert.equal(await page.locator('dialog[open]').count(),1);
    assert.equal(await page.locator('#detail-title').innerText(),news.title);
    assert.match(await page.locator('#detail-original').innerText(),/美光公布季度营收/);
    assert.match(await page.locator('#detail-news-summary').innerText(),/Memory demand increases[\s\S]*存储需求增加/);
    await page.evaluate(()=>{
      const original=state.dashboard.news[0];
      openDetail({...original,title_zh:null,title_translation_status:'pending'});
      renderNews(document.getElementById('all-news'),[original]);
    });
    assert.match(await page.locator('#detail-original').innerText(),/美光公布季度营收/);
    await page.keyboard.press('Escape');
    await page.locator('#event-search').fill('美光');
    await page.locator('#event-center-tabs [data-view-target="movements"]').click();
    await page.locator('[data-movement-sort]:visible').click();
    assert.equal(await page.locator('.movement-symbol').first().innerText(),'真健康醫療 - B');
    assert.equal(await page.locator('.movement-symbol').last().innerText(),'EMPTY');
    await page.locator('#event-center-tabs [data-view-target="signals"]').click();
    assert.equal(await page.locator('#event-search').inputValue(),'美光');
    await page.evaluate(()=>{setOverviewLayout('list');saveStartupPreferences();return flushStartupMemory();});
    await page.reload();await page.waitForFunction(()=>startupMemory.ready && state.currentView==='signals');
    assert.equal(await page.evaluate(()=>workbenchState.layout),'list');
    assert.equal(await page.locator('#event-search').inputValue(),'美光');
    assert.equal(await page.evaluate(()=>state.movementSortDirection),'asc');
    for(const width of [1920,1440,1280,1024,768,760,390,320]){
      await page.setViewportSize({width,height:900});
      for(const view of ['overview','signals','movements','assets','research','indices']){
        await page.evaluate(view=>setView(view,{refresh:false}),view);
        if(view==='overview')await page.locator('#overview-layout [data-layout="compass"]').click();
        const dimensions=await page.evaluate(()=>({scroll:document.documentElement.scrollWidth,width:innerWidth}));
        if(dimensions.scroll>width+1)console.log('Overflow:',await page.evaluate(()=>
          [...document.querySelectorAll('body *')].filter(node=>{const r=node.getBoundingClientRect();return r.width && (r.right>innerWidth+1 || node.scrollWidth>node.clientWidth+1 && getComputedStyle(node).overflowX==='visible');})
            .slice(-20).map(node=>({tag:node.tagName,id:node.id,class:node.className,right:node.getBoundingClientRect().right,width:node.clientWidth,scroll:node.scrollWidth}))));
        if(dimensions.scroll>width+1)await page.screenshot({path:path.join(output,'overflow-diagnostic.png')});
        assert.ok(dimensions.scroll<=width+1,`${view} ${width} document overflow: ${JSON.stringify(dimensions)}`);
        const chrome=await page.evaluate(()=>{
          const rect=selector=>{const r=document.querySelector(selector).getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom};};
          return {header:rect('.topbar'),main:rect('.main-area'),sidebar:rect('.sidebar'),title:rect('.page-heading'),identity:rect('.window-identity')};
        });
        assert.equal(chrome.header.left,0);assert.equal(chrome.header.right,width);
        assert.ok(chrome.title.left>=chrome.identity.right,`title overlaps brand: ${view} ${width}`);
        assert.ok(chrome.main.top>=chrome.header.bottom,`content overlaps header: ${view} ${width}`);
        if(width>760)assert.ok(chrome.sidebar.top>=chrome.header.bottom,`navigation overlaps header: ${width}`);
        if(width<=760 && ['overview','signals'].includes(view)){
          const targets=await page.locator('.topbar-actions > button').evaluateAll(nodes=>nodes.map(node=>node.getBoundingClientRect().height));
          assert.ok(targets.every(height=>height>=44),`touch targets: ${width}`);
        }
        if(view==='overview' && [1440,390].includes(width))await page.screenshot({path:path.join(output,`window-header-${width}.png`),clip:{x:0,y:0,width,height:180}});
        if(view==='assets'){
          const columns=await page.locator('.asset-monitor-four>.asset-monitor-column').evaluateAll(nodes=>nodes.map(node=>({top:node.getBoundingClientRect().top,left:node.getBoundingClientRect().left,width:node.clientWidth,scroll:node.scrollWidth})));
          if(width>=1024)assert.equal(new Set(columns.map(node=>Math.round(node.top))).size,1,`four columns at ${width}`);
          assert.ok(columns.every(node=>node.scroll<=node.width+1),`column overflow at ${width}: ${JSON.stringify(columns)}`);
        }
        if([1440,390].includes(width))await page.screenshot({path:path.join(output,`${view}-${width}.png`)});
        reports.push({view,width,...dimensions});
      }
    }
    await page.setViewportSize({width:1440,height:900});
    await page.evaluate(()=>setView('overview',{refresh:false}));
    await page.locator('.compass-east').focus();await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(()=>state.currentView),'social');
    await page.locator('#nav-research summary').focus();await page.keyboard.press('Enter');
    assert.equal(await page.locator('#nav-research').evaluate(node=>node.open),true);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(output,'ui-check.json'),JSON.stringify({scope:'Full application with synthetic API fixture, no owner data mutations',reports,pageErrors:errors,checks:['combined timeline and source/alert dedup','detail opens and Escape closes','sort and filters persist reload','8 research sections clickable','4 asset columns at desktop widths','compass keyboard navigation','raw diagnostics collapsed','KPI strip removed']},null,2));
    console.log(`PASS ${reports.length} view/viewport cases, navigation, sorting, reload, diagnostics and compass`);
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
