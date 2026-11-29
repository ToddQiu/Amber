// Offline UI verification: intercepted assets and direct cached queries, no application server.
const fs=require('node:fs');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const assert=require('node:assert/strict');
const {chromium}=require('playwright');

const root=path.resolve(__dirname,'..'), ui=path.join(root,'src/quant_news_monitor/ui');
const output=path.join(root,'docs/earnings-calendar-20261007');
const python=path.join(root,'.venv/Scripts/python.exe');
const readCalendar=params=>JSON.parse(execFileSync(python,['-X','utf8','-c',
  'import json,sys; from pathlib import Path; from quant_news_monitor.config import load_config; from quant_news_monitor.config_store import ConfigStore; from quant_news_monitor.earnings_calendar import EarningsCalendar; c=EarningsCalendar(load_config("config.json").storage.database, ConfigStore(Path("config.json"))); print(json.dumps(c.query(**json.loads(sys.argv[1])),ensure_ascii=False))',
  JSON.stringify(params)],{cwd:root,encoding:'utf8'}));

(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH || chromium.executablePath(),headless:true});
  const context=await browser.newContext({viewport:{width:1440,height:1000}});
  const page=await context.newPage(), errors=[], requests=[];
  let failure=false;
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());
    requests.push(url.pathname+url.search);
    if(url.pathname==='/api/research/earnings'){
      if(failure)return route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'离线校验：来源不可用'})});
      const args=Object.fromEntries(url.searchParams);args.include_unknown=args.include_unknown==='1';args.offset=Number(args.offset || 0);
      return route.fulfill({contentType:'application/json',body:JSON.stringify(readCalendar(args))});
    }
    if(url.pathname==='/api/research/cards')return route.fulfill({contentType:'application/json',body:JSON.stringify({items:[],total:0})});
    if(url.pathname.startsWith('/api/'))return route.fulfill({contentType:'application/json',body:JSON.stringify({accepted:true})});
    if(url.pathname==='/'){
      const html=fs.readFileSync(path.join(ui,'index.html'),'utf8').replace(/<script src="\/(?:app|social|research|earnings)\.js"><\/script>/g,'');
      return route.fulfill({contentType:'text/html',body:html});
    }
    const name=path.basename(url.pathname), filename=path.join(ui,name);
    if(fs.existsSync(filename))return route.fulfill({path:filename});
    return route.fulfill({status:404,body:''});
  });
  try{
    await page.goto('https://quantify.test/');
    await page.evaluate(()=>{
      window.uiReady=[];
      const native=document.addEventListener.bind(document);
      document.addEventListener=(event,callback,...args)=>event==='DOMContentLoaded' ? window.uiReady.push(callback) : native(event,callback,...args);
    });
    for(const name of ['app.js','research.js','earnings.js'])await page.addScriptTag({content:fs.readFileSync(path.join(ui,name),'utf8')});
    await page.evaluate(()=>{
      window.uiReady.slice(1).forEach(callback=>callback());
      state.currentView='research';
      document.querySelectorAll('.view').forEach(node=>node.classList.toggle('active',node.dataset.view==='research'));
      document.querySelectorAll('[data-view-target]').forEach(node=>node.classList.toggle('active',node.dataset.viewTarget==='research'));
      document.querySelectorAll('[data-ui-icon]').forEach(node=>node.replaceChildren(uiIcon(node.dataset.uiIcon)));
      document.getElementById('page-title').textContent='研究复盘';
      document.getElementById('connection-message').textContent='离线界面校验 · 真实已采集目录 · 未连接运行中的软件';
    });
    await page.locator('#research-tabs [data-tab="earnings"]').click();
    await page.waitForFunction(()=>earningsState.data!==null && earningsState.pending===null);
    assert.ok(await page.locator('.earnings-table tbody tr').count()>0);
    await page.screenshot({path:path.join(output,'desktop.png'),fullPage:true});
    const metrics=await page.evaluate(()=>{
      const panel=document.getElementById('research-earnings-panel'), table=document.getElementById('earnings-table');
      return {pageWidth:document.documentElement.clientWidth,pageScroll:document.documentElement.scrollWidth,
        panelWidth:panel.clientWidth,panelScroll:panel.scrollWidth,tableWidth:table.clientWidth,tableScroll:table.scrollWidth,
        font:getComputedStyle(panel.querySelector('h2')).fontSize,letterSpacing:getComputedStyle(panel).letterSpacing};
    });
    assert.ok(metrics.panelScroll<=metrics.panelWidth+1);
    await page.locator('#earnings-search').fill('MSFT');
    await page.waitForFunction(()=>earningsState.data.items.length===1 && earningsState.data.items[0].symbol==='MSFT');
    assert.match(await page.locator('#earnings-table').textContent(),/MSFT/);
    await page.locator('#earnings-days').selectOption('90');
    await page.waitForFunction(()=>earningsState.pending===null);
    await page.getByRole('button',{name:'ETF 对比',exact:true}).click();
    await page.locator('#research-tabs [data-tab="earnings"]').click();
    assert.equal(await page.locator('#earnings-search').inputValue(),'MSFT');
    assert.equal(await page.locator('#earnings-days').inputValue(),'90');
    await page.waitForFunction(()=>earningsState.pending===null);
    await page.locator('#earnings-search').fill('zz-no-company');
    await page.waitForFunction(()=>earningsState.data.total===0);
    assert.match(await page.locator('#earnings-table').textContent(),/暂无/);
    await page.screenshot({path:path.join(output,'empty.png'),fullPage:true});
    await page.locator('#earnings-search').fill('NVDA');
    await page.waitForFunction(()=>earningsState.data.items[0]?.symbol==='NVDA');
    failure=true;
    await page.getByRole('button',{name:'重新读取财报目录',exact:true}).click();
    await page.waitForFunction(()=>earningsState.error.includes('来源不可用'));
    assert.match(await page.locator('#earnings-table').textContent(),/NVDA/);
    await page.screenshot({path:path.join(output,'retained-on-error.png'),fullPage:true});
    failure=false;
    await page.locator('#earnings-search').fill('');
    await page.waitForFunction(()=>earningsState.data.items.length>1 && earningsState.pending===null);
    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path:path.join(output,'mobile.png'),fullPage:false});
    const mobile=await page.evaluate(()=>{const p=document.getElementById('research-earnings-panel');return {width:p.clientWidth,scroll:p.scrollWidth,pageWidth:document.documentElement.clientWidth,pageScroll:document.documentElement.scrollWidth};});
    assert.ok(mobile.scroll<=mobile.width+1);
    await page.locator('#earnings-search').focus();
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'earnings-days');
    assert.equal(errors.length,0,errors.join('\n'));
    const report={mode:'offline-intercepted UI with live cached company directory; no production server',metrics,mobile,requests:requests.filter(s=>s.startsWith('/api/')),pageErrors:errors};
    fs.writeFileSync(path.join(output,'ui-check.json'),JSON.stringify(report,null,2));
    console.log(JSON.stringify(report,null,2));
  } finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
