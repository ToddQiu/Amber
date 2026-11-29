// Synthetic responses only; no production reads, writes or provider requests.
const {chromium}=require('playwright');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/data-status-20261023');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c','import sys,json;sys.path.insert(0,"tests");from test_startup_snapshots import ui_fixture;print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8'}));
const raw='数据源 bing-news-rss 失败: RuntimeError: SPCX: OSError: www.bing.com 暂不可用（URLError），30 秒后重试';
fixture.dashboard.runtime.last_run={errors:[raw,raw],finished_at:fixture.dashboard.generated_at,fetched:42,inserted:1,analyzed:1,alert_count:0};
fixture.dashboard.runtime.scan_in_progress=true;
fixture.dashboard.runtime.auto_enabled=true;
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')){
      const data=url.pathname==='/api/dashboard'?fixture.dashboard:url.pathname==='/api/assets'?fixture.assets:
        url.pathname==='/api/news'?{generated_at:fixture.dashboard.generated_at,news:fixture.dashboard.news,runtime:fixture.dashboard.runtime}:
        url.pathname==='/api/social'?fixture.social:url.pathname==='/api/research/companies'?{companies:[]}:
        url.pathname==='/api/features'?{features:[],blocked:[],checked_at:fixture.dashboard.generated_at}:{items:[],total:0};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const name=path.basename(url.pathname)||'index.html',file=path.join(ui,name);
    return fs.existsSync(file)?route.fulfill({path:file,contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.svg')?'image/svg+xml':'text/html'}):route.fulfill({status:404,body:''});
  });
  try{
    await page.goto('http://stock-data-status.test');
    await page.waitForFunction(()=>startupMemory.ready&&state.dashboard&&state.assets);
    const overview=page.locator('#overview-freshness');
    assert.match(await overview.innerText(),/Bing 新闻：连接暂时中断/);
    assert.match(await overview.innerText(),/采集中 · 上轮有提醒/);
    assert.doesNotMatch(await overview.textContent(),/RuntimeError|OSError|URLError|www\.bing|秒后重试/);
    assert.equal(await overview.locator('details').count(),0);
    const height=await overview.locator('.freshness-cell').first().evaluate(n=>n.clientHeight);
    await page.locator('[data-diagnostic-key="news"]').focus();await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(()=>state.currentView),'settings');
    assert.equal(await page.locator('#data-status-news').evaluate(n=>n===document.activeElement),true);
    assert.equal(await page.locator('#data-diagnostics .data-status-item').first().locator('.data-status-messages li').count(),1);
    assert.doesNotMatch(await page.locator('#data-diagnostics').innerText(),/RuntimeError/);
    await page.locator('[data-status-key="news"] summary').click();
    assert.match(await page.locator('#data-diagnostics').innerText(),/RuntimeError/);
    const opened=await page.evaluate(()=>{renderFreshnessStatus();return document.querySelector('[data-status-key="news"]').open;});
    assert.equal(opened,true);
    await page.waitForFunction(()=>document.getElementById('feature-health-status').textContent.includes('检查于'));
    await page.screenshot({path:path.join(out,'settings-1440.png')});
    await page.locator('[data-view-target="overview"]').click();
    const widths=[1440,1024,768,390,320];
    for(const width of widths){
      await page.setViewportSize({width,height:1000});
      const fit=await overview.evaluate(n=>n.scrollWidth<=n.clientWidth+1&&n.getBoundingClientRect().right<=innerWidth+1);
      assert.equal(fit,true,'Status band fits '+width);
      if([1440,390].includes(width))await overview.screenshot({path:path.join(out,'overview-'+width+'.png')});
    }
    await page.setViewportSize({width:1440,height:1000});
    const heavy=await page.evaluate(raw=>{
      state.dashboard.runtime.last_run.errors=Array(150).fill(raw+' X'.repeat(500));state.liveNews=null;
      renderFreshnessStatus();return {height:document.querySelector('.freshness-cell').clientHeight,text:document.querySelector('#overview-freshness').textContent};
    },raw);
    assert.ok(heavy.height<=height+2,'Long repeated diagnostics must not expand overview');
    assert.doesNotMatch(heavy.text,/RuntimeError|XXXXX/);
    const recovered=await page.evaluate(()=>{
      const old=structuredClone(state.dashboard);old.generated_at='2026-10-23T10:40:00+08:00';old.runtime.last_run.finished_at=old.generated_at;
      state.liveNews=old;state.dashboard.generated_at='2026-10-23T10:56:00+08:00';state.dashboard.runtime.last_run={finished_at:state.dashboard.generated_at,errors:[]};
      renderFreshnessStatus();return {count:document.querySelectorAll('#overview-freshness [data-diagnostic-key="news"]').length,text:document.querySelector('#data-diagnostics').innerText};
    });
    assert.equal(recovered.count,0);assert.doesNotMatch(recovered.text,/Bing 新闻：连接暂时中断/);
    const paused=await page.evaluate(raw=>{
      state.liveNews=null;state.dashboard.runtime.auto_enabled=false;state.dashboard.runtime.scan_in_progress=false;state.dashboard.runtime.last_run.errors=[raw];
      renderFreshnessStatus();return document.querySelector('#data-diagnostics .data-status-item').textContent;
    },raw);
    assert.match(paused,/自动采集已暂停/);
    assert.doesNotMatch(paused,/自动采集已开启/);
    assert.deepEqual(errors,[]);
    const report={widths,checks:['concise-Chinese-warning','no-raw-errors-in-overview','keyboard-settings-link','collapsed-technical-details','deduplicated-summary','150-long-errors-bounded','stale-response-recovery','paused-no-false-retry-promise'],errors};
    fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
