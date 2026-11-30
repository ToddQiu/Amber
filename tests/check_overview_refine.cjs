// Isolated overview fixture; no live accounts or external requests.
const {chromium}=require('playwright-core');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/overview-refine-20261122');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c',
  'import sys,json;sys.path.insert(0,"tests");from test_startup_snapshots import ui_fixture;print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8'}));
const now=new Date().toISOString();
fixture.assets.current_quotes={BTC:{key:'BTC',price:60000,change_24h:.84,price_time:now,quote_status:'live'},GOLD:{key:'GOLD',price:3539,change_24h:-1,price_time:now,quote_status:'live'}};
fixture.assets.oil_reference={symbol:'xyz:CL',name:'xyz:CL 原油永续',price:83.76,change_24h:-1.25,unit:'USD/桶',price_time:now,source:'trade.xyz / Hyperliquid',quote_status:'live'};
const reports=['morning','close'].map(kind=>({id:kind,market:'GLOBAL',kind,session_date:'2026-11-22',created_at:now,status:'ready',revision:1,news_count:5,pdf:{status:'ready',filename:'测试报.pdf'},report:{market:'GLOBAL',kind,session_date:'2026-11-22',generated_at:now,window:{timezone:'Asia/Shanghai',start:now,end:now},summary:'隔离界面测试，不代表真实行情。',news:Array.from({length:5},(_,i)=>({title:`重点新闻 ${i+1}`,url:'https://example.test/news',analysis:'检查正文滚动、排版与引用展示。',published_at:now,source:'测试来源'})),focus:[],sources:[],limitations:[]}}));
const briefings={reports,markets:[],schedule:{next_morning_at:now},settings:{enabled:true,auto_export_pdf:true,morning_time:'08:30',close_time:'18:00'}};
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({headless:true});
  const page=await browser.newPage(),errors=[],writes=[],measures=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')){
      let data={items:[],total:0};
      if(route.request().method()!=='GET'){
        writes.push(url.pathname);
        if(url.pathname==='/api/briefings/settings'){briefings.settings=JSON.parse(route.request().postData());data={saved:true};}
        else return route.abort();
      }else if(url.pathname==='/api/dashboard')data=fixture.dashboard;
      else if(url.pathname==='/api/news')data={news:fixture.dashboard.news,runtime:fixture.dashboard.runtime};
      else if(url.pathname==='/api/assets')data=fixture.assets;
      else if(url.pathname==='/api/social')data=fixture.social;
      else if(url.pathname==='/api/briefings')data=briefings;
      else if(url.pathname==='/api/briefings/report')data=reports.find(r=>r.id===url.searchParams.get('id'));
      else if(url.pathname==='/api/market-mood')data={score:61.1,label:'偏多',mode:'offhours',coverage:3,components:[]};
      else if(url.pathname==='/api/research/companies')data={companies:[]};
      else if(url.pathname==='/api/features')data={features:[],blocked:[]};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const name=path.basename(url.pathname)||'index.html',file=path.join(ui,name);
    if(name==='index.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:fs.readFileSync(file,'utf8').replace('<html lang="zh-CN">','<html lang="zh-CN" data-hosted-user="qa">')});
    return fs.existsSync(file)?route.fulfill({path:file,contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'image/svg+xml'}):route.fulfill({status:404,body:''});
  });
  try{
    await page.setViewportSize({width:1280,height:600});
    await page.goto('http://overview.test');
    await page.waitForFunction(()=>state.dashboard && state.assets && window.Briefings);
    await page.evaluate(()=>setView('overview',{refresh:false}));
    await page.waitForFunction(()=>document.getElementById('briefing-pdf-view').hidden===false);
    assert.equal(await page.locator('#page-title').isVisible(),false);
    assert.equal(await page.locator('.oil-quote-basis').count(),0);
    const oil=page.locator('.freshness-quote[data-asset="OIL"]');
    assert.match(await oil.innerText(),/WTI · xyz:CL.*[-−]1\.25%.*实时/s);
    assert.doesNotMatch(await oil.innerText(),/83\.76|USD/);
    assert.equal(await page.locator('.overview-market-heading').count(),0);
    for(const id of ['briefing-history','briefing-open','briefing-evidence'])assert.equal(await page.locator('#'+id).isVisible(),false,id);
    for(const [width,height] of [[1920,1080],[1366,768],[1280,600],[390,844]]){
      await page.setViewportSize({width,height});
      await page.evaluate(()=>{document.querySelector('[data-view="overview"]').dataset.section='briefing';});
      await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
      const m=await page.evaluate(()=>{
        const box=s=>{const r=document.querySelector(s).getBoundingClientRect();return {top:r.top,bottom:r.bottom,height:r.height}};
        return {width:innerWidth,height:innerHeight,header:box('.topbar'),tools:box('#briefing-tools'),preview:box('#briefing-preview'),grid:box('.overview-grid'),news:box('#overview-news'),pageOverflow:document.documentElement.scrollWidth>innerWidth+1};
      });
      assert.ok(m.tools.bottom<=m.preview.top+1,JSON.stringify(m));
      assert.ok(m.preview.height>50,JSON.stringify(m));
      assert.equal(m.pageOverflow,false,JSON.stringify(m));
      if(width>760){assert.ok(m.grid.bottom<=height+1,JSON.stringify(m));assert.equal(m.header.height,58);}
      measures.push(m);await page.screenshot({path:path.join(out,`overview-${width}.png`),fullPage:true});
    }
    await page.setViewportSize({width:1280,height:600});
    await page.selectOption('#briefing-kind','close');
    await page.waitForFunction(()=>document.getElementById('briefing-latest-title').textContent.includes('晚报'));
    assert.match(await page.locator('#briefing-pdf-view').getAttribute('href'),/id=close/);
    await page.locator('#briefing-settings summary').click();
    await page.locator('#briefing-settings-form input[name="auto_export_pdf"]').uncheck();
    await page.locator('#briefing-settings-form button[type="submit"]').click();
    await page.waitForFunction(()=>!document.querySelector('#briefing-settings-form button').disabled);
    assert.ok(writes.includes('/api/briefings/settings'));
    assert.equal(briefings.settings.auto_export_pdf,false);
    await page.evaluate(()=>setView('portfolio',{refresh:false}));
    assert.equal(await page.locator('#page-title').isVisible(),true);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(out,'layout.json'),JSON.stringify({measures,writes,errors},null,2));
    console.log(JSON.stringify({measures,writes,errors}));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
