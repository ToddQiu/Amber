// Isolated UI flow: synthetic vendor data, no real credentials or server writes.
const {chromium}=require('playwright-core');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'), ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/sentimentrader-20261122');
const recommendations=['Smart Money Confidence','Dumb Money Confidence','Spread','50日广度','200日广度','SPY Optix','个股/ETF Optix','Trend Score','Relative Trend Score','Gold Optix'].map(name=>({name,use:'测试分类'}));
const catalog=[{id:'smart',name:'Smart Money Confidence'},{id:'spy',name:'SPY Optix'},{id:'html',name:'<img src=x onerror=alert(1)>'}];
let settings={email:'',enabled:false,configured:false,selected:[],catalog:[],recommended:recommendations,max_selection:100}, writes=[],errors=[];
(async()=>{
  const browser=await chromium.launch({headless:true}),page=await browser.newPage({viewport:{width:1366,height:768}});
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
    const url=new URL(route.request().url()), endpoint=url.pathname;
    if(endpoint.startsWith('/api/sentimentrader')){
      let data;
      if(route.request().method()==='POST'){
        const payload=JSON.parse(route.request().postData());writes.push({endpoint,keys:Object.keys(payload)});
        if(endpoint.endsWith('/settings'))settings=payload.clear?{...settings,email:'',enabled:false,configured:false,selected:[],catalog:[]}:{...settings,...payload,configured:true};
        if(endpoint.endsWith('/catalog'))settings.catalog=catalog;
      }
      if(endpoint.endsWith('/settings')||endpoint.endsWith('/catalog')){data={...settings};delete data.password;}
      else data={status:!settings.configured?'unconfigured':!settings.enabled?'disabled':!settings.selected.length?'unselected':'ready',refreshing:false,error:null,method:'测试：日频；不纳入即时情绪分数',rows:settings.enabled?settings.selected.map(id=>({id,name:catalog.find(c=>c.id===id).name,value:62.5,change:1.2,percentile:80,samples:252,date:'2026-11-20',captured_at:'2026-11-22T01:00:00Z',status:'ready',history:[{date:'2026-11-20',value:62.5}]})):[]};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const file=path.join(ui,path.basename(endpoint)||'index.html');
    if(endpoint==='/'){
      let html=fs.readFileSync(file,'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/g,'');
      html=html.replace('</body>',`<script>const state={currentView:'settings'}; async function api(url, options={}){ const r=await fetch(url,{...options,headers:{'Content-Type':'application/json'},body:options.body?JSON.stringify(options.body):undefined}); return r.json(); }</script><script src="/sentimentrader.js"></script></body>`);
      return route.fulfill({contentType:'text/html',body:html});
    }
    return fs.existsSync(file)?route.fulfill({path:file,contentType:endpoint.endsWith('.css')?'text/css':'text/javascript'}):route.fulfill({status:404,body:''});
  });
  try{
    await page.goto('http://st.test/');
    const initialHeight=await page.locator('.topbar').evaluate(e=>e.getBoundingClientRect().height);
    await page.locator('#settings-sentimentrader [data-sentimentrader-open]').evaluate(button=>button.click());
    await page.getByText('尚未配置数据账号',{exact:true}).waitFor();
    assert.equal(await page.locator('#st-recommended li').count(),10);
    assert.equal(await page.locator('#st-data-refresh').isDisabled(),true);
    await page.screenshot({path:path.join(out,'unconfigured-1366.png')});
    await page.locator('#st-email').fill('test@fixture.invalid');await page.locator('#st-password').fill('fixture-only');
    await page.locator('#st-enabled').check();await page.locator('#st-save').click();
    await page.locator('#st-catalog').click();await page.locator('#st-catalog-list input[value=smart]').check();
    await page.locator('#st-filter').fill('SPY');await page.locator('#st-catalog-list input[value=spy]').check();
    await page.locator('#st-selection-save').click();await page.locator('.st-results-table').waitFor();
    assert.equal(await page.locator('.st-results-table tbody tr').count(),2);
    assert.equal(await page.locator('#st-password').inputValue(),'');
    await page.locator('#st-config').evaluate(e=>{e.open=false;});
    const dimensions=[];
    for(const viewport of [{width:1366,height:768},{width:390,height:844}]){
      await page.setViewportSize(viewport);
      dimensions.push(await page.locator('#st-data-dialog').evaluate(e=>({width:e.clientWidth,scroll:e.scrollWidth,left:e.getBoundingClientRect().left,right:e.getBoundingClientRect().right})));
      assert.ok(dimensions.at(-1).right<=viewport.width);
      assert.ok(dimensions.at(-1).scroll<=dimensions.at(-1).width+1);
      await page.screenshot({path:path.join(out,`configured-${viewport.width}.png`)});
    }
    await page.setViewportSize({width:1366,height:768});
    assert.equal(await page.locator('.topbar').evaluate(e=>e.getBoundingClientRect().height),initialHeight);
    await page.locator('#st-config').evaluate(e=>{e.open=true;});await page.locator('#st-filter').fill('');
    assert.equal(await page.locator('#st-catalog-list img').count(),0);
    await page.locator('#st-clear').click();await page.getByText('尚未配置数据账号',{exact:true}).waitFor();
    assert.equal(await page.locator('.st-results-table').count(),0);
    await page.keyboard.press('Escape');assert.equal(await page.locator('#st-data-dialog').evaluate(e=>e.open),false);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(out,'ui-check.json'),JSON.stringify({initialHeight,dimensions,writes,errors},null,2));
    console.log(JSON.stringify({initialHeight,dimensions,writes,errors}));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
