// Isolated fixtures: no production holdings, API writes or external news requests.
const {chromium}=require('playwright');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/holding-focus-20261023');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c','import sys,json;sys.path.insert(0,"tests");from test_startup_snapshots import ui_fixture;print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8'}));
const now=fixture.dashboard.generated_at;
const event={market:'US',symbol:'MU',title:'Micron reports earnings growth',title_zh:'美光公布盈利增长',title_translation_status:'translated',
  news_summary:'Earnings improved; cash flow remains a key follow-up.',news_summary_zh:'盈利改善，现金流仍是后续观察重点。',news_summary_translation_status:'translated',
  source:'合成测试来源',url:'https://example.com/earnings',published_at:now,analyzed_at:now,evidence_status:'supported',event_type:'earnings',score:.25,horizon:'1-5d',
  analysis_summary:'盈利改善可能支持估值，但需核实现金流能否同步改善，不能仅据标题推断股价将上涨。',risk_flags:['测试数据，仅验证显示。'],analysis_metadata:{expected_baseline_available:false}};
fixture.dashboard.news=[event];fixture.dashboard.portfolio.name='测试组合';
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}});
  const errors=[],writes=[],layouts=[];page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')){
      if(route.request().method()!=='GET'){writes.push(url.pathname);return route.abort();}
      let data={items:[],total:0};
      if(url.pathname==='/api/dashboard')data=fixture.dashboard;
      else if(url.pathname==='/api/news')data={news:fixture.dashboard.news,runtime:fixture.dashboard.runtime};
      else if(url.pathname==='/api/portfolios')data={portfolios:fixture.dashboard.portfolios||[]};
      else if(url.pathname==='/api/assets')data=fixture.assets;
      else if(url.pathname==='/api/social')data=fixture.social;
      else if(url.pathname==='/api/features')data={features:[],blocked:[],checked_at:now};
      else if(url.pathname==='/api/research/companies')data={companies:[]};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const file=path.join(ui,path.basename(url.pathname)||'index.html');
    return fs.existsSync(file)?route.fulfill({path:file,contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.svg')?'image/svg+xml':'text/html'}):route.fulfill({status:404,body:''});
  });
  try{
    await page.goto('http://stock-holding-focus.test');
    await page.waitForFunction(()=>startupMemory.ready&&state.dashboard&&state.assets);
    const focus=page.locator('.compass-focus'),article=focus.locator('.holding-event');
    await article.waitFor();assert.equal(await article.count(),1);
    for(const text of ['来源摘要','关联持仓','影响解读','后续观察','风险与限制','测试组合','中文译文（机器翻译）','持有 2 股'])assert.ok((await focus.innerText()).includes(text),text);
    await article.locator('button').focus();await page.keyboard.press('Enter');
    await page.locator('#detail-dialog').waitFor({state:'visible'});
    assert.equal(await page.locator('#detail-title').innerText(),event.title);
    await page.keyboard.press('Escape');
    assert.equal(await article.locator('a').getAttribute('href'),event.url);
    for(const selector of ['button','a']){
      await article.locator(selector).focus();
      assert.equal(await page.evaluate(()=>{const key=document.activeElement.dataset.holdingEvent;renderCompass();return document.activeElement.dataset.holdingEvent===key;}),true,'Refresh retains '+selector+' focus');
    }
    const collect=async width=>{
      await page.setViewportSize({width,height:1000});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      layouts.push(await focus.evaluate(n=>({width:innerWidth,overflow:n.scrollWidth>n.clientWidth+1,
        clipped:[...n.querySelectorAll('h3,button,dt,dd,a')].some(e=>e.scrollWidth>e.clientWidth+1)})));
    };
    for(const width of [1920,1440,1024,768,390,320]){
      await collect(width);
      if(!process.env.NO_SCREENSHOTS&&[1440,390].includes(width)){
        await focus.scrollIntoViewIfNeeded();await page.screenshot({path:path.join(out,'focus-'+width+'.png')});
      }
    }
    const minimumContrast=await focus.evaluate(n=>{
      const lum=c=>c.match(/[\d.]+/g).slice(0,3).map(v=>{v=Number(v)/255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
      const b=lum(getComputedStyle(n).backgroundColor);
      return Math.min(...[...n.querySelectorAll('h2,button,span,dt,dd,strong,p,a')].map(e=>{const a=lum(getComputedStyle(e).color);return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);}));
    });
    assert.ok(minimumContrast>=4.5,`Contrast ${minimumContrast}`);
    await page.evaluate(()=>{
      const item=state.dashboard.news[0];
      Object.assign(item,{title:'超长标题'.repeat(80),news_summary:'<img src=x onerror=alert(1)>'.repeat(10),analysis_summary:'分析内容'.repeat(180)});
      state.liveNews={news:[item,{...item,url:'javascript:alert(1)',fingerprint:'conflict',evidence_status:'mixed',title:'多空冲突'},
        {...item,url:'',fingerprint:'missing',evidence_status:'insufficient',title:'证据不足',news_summary:'',summary:''},
        {...item,symbol:'NOTHELD',fingerprint:'unheld'}]};renderCompass();
    });
    assert.equal(await article.count(),3);assert.equal(await focus.locator('img').count(),0);
    assert.equal(await focus.locator('a').count(),1);assert.match(await focus.innerText(),/多空并存/);assert.match(await focus.innerText(),/当前仅有新闻标题/);
    assert.doesNotMatch(await focus.innerText(),/NOTHELD/);
    await collect(320);await collect(1440);
    await page.evaluate(()=>{state.liveNews={news:[]};renderCompass();});
    assert.match(await focus.innerText(),/当前窗口暂无匹配事件/);
    await page.evaluate(()=>{state.dashboard.portfolio.positions=[];renderCompass();});
    assert.match(await focus.innerText(),/尚未录入持仓/);
    assert.deepEqual(layouts.filter(row=>row.overflow||row.clipped),[]);assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
    const report={layouts,minimumContrast,checks:['expanded-evidence','translations','holding-attribution','keyboard-details','source-link','refresh-focus','long-text','unsafe-url','mixed-and-insufficient','empty-states'],errors,writes};
    fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
