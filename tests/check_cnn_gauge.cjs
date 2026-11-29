// Real CNN observation in an isolated UI fixture; no account data or external writes.
const {chromium}=require('playwright-core');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/briefing-sentiment-20261122');
const cnn=JSON.parse(fs.readFileSync(path.join(root,'artifacts/web-sentiment-20261122/cnn-parsed.json'),'utf8'));
cnn.captured_at='2026-11-22T04:00:00Z';
const fixture={score:58.6,label:'中性',mode:'offhours',coverage:4,total:4,basis:'休市情绪',components:[],
 cnn_blend:{status:'trial',thresholds:[20,40,60,80],cnn_weight:20},
 daily_sentiment:{cnn,history:[cnn],smart_money:{message:'公开页暂无日频读数。'}}};
(async()=>{
 const browser=await chromium.launch({headless:true}),page=await browser.newPage(),errors=[];let before=false;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>{
  const endpoint=new URL(route.request().url()).pathname;
  const name=path.basename(endpoint)||'index.html';
  const previous=path.join(out,'before/ui',name);
  const file=before&&fs.existsSync(previous)?previous:path.join(ui,name);
  if(endpoint==='/'){
   let html=fs.readFileSync(file,'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/g,'');
   html=html.replace('<div class="topbar-actions">','<div class="topbar-actions"><a class="secondary-button" href="/account">我的账号</a>');
   return route.fulfill({contentType:'text/html',body:html.replace('</body>','<script src="/market_mood.js"></script></body>')});
  }
  return fs.existsSync(file)?route.fulfill({path:file,contentType:endpoint.endsWith('.css')?'text/css':'text/javascript'}):route.fulfill({status:404,body:''});
 });
 const results=[];
 try{
  for(const viewport of [{width:1920,height:900},{width:1366,height:768},{width:1280,height:600},{width:900,height:650},{width:390,height:844}]){
   const measures=[];
   for(const baseline of [true,false]){
    before=baseline;await page.setViewportSize(viewport);await page.goto('http://gauge.test/');
    await page.evaluate(data=>renderMarketMood(data),fixture);
    const dims=await page.evaluate(()=>{
     const rect=n=>n?Object.fromEntries(['x','y','width','height','bottom','right'].map(k=>[k,n.getBoundingClientRect()[k]])):null;
     return {header:rect(document.querySelector('.topbar')),actions:rect(document.querySelector('.topbar-actions')),
      sidebar:rect(document.querySelector('.sidebar')),gauge:rect(document.getElementById('cnn-gauge')),
      dot:rect(document.getElementById('sidebar-status-dot')),footer:rect(document.querySelector('.sidebar-footer')),overflow:document.querySelector('.sidebar').scrollWidth>document.querySelector('.sidebar').clientWidth+1};
    });
    measures.push(dims);
   }
   const [old,current]=measures;
   assert.deepEqual(current.header,old.header,'Header changed');assert.deepEqual(current.actions,old.actions,'Actions moved');
   if(viewport.width>760){
    assert.ok(current.gauge.height>0);assert.ok(current.gauge.bottom<=current.sidebar.bottom);
    assert.ok(current.gauge.bottom>old.gauge.bottom,'Gauge did not move down');
    assert.ok(current.gauge.right<=current.sidebar.right);assert.equal(current.footer,null);
    assert.ok(current.dot.bottom<current.header.bottom);assert.ok(current.dot.right>viewport.width-16);
    assert.equal(current.overflow,false);
    assert.equal(await page.locator('#cnn-gauge-value').textContent(),'10');
    assert.equal(await page.locator('#cnn-gauge-sectors path').count(),5);
    await page.locator('#cnn-gauge').press('Enter');
    assert.equal(await page.locator('#market-mood-dialog').evaluate(e=>e.open),true);
    assert.match(await page.locator('#daily-sentiment').innerText(),/CNN 20%.*80%/);
    await page.keyboard.press('Escape');
   }else assert.equal(await page.locator('#cnn-gauge').isVisible(),false);
   await page.locator('.market-mood').focus();
   await page.screenshot({path:path.join(out,`gauge-${viewport.width}.png`)});
   results.push({viewport,...current});
  }
  await page.setViewportSize({width:1366,height:768});
  await page.evaluate(data=>{renderMarketMood({...data,score:45,label:'偏空',mode:undefined,cnn_blend:{...data.cnn_blend,thresholds:[41,49.58,55.6,64.6]}});},fixture);
  assert.equal(await page.locator('.market-mood').getAttribute('data-tone'),'bear');
  await page.evaluate(data=>renderMarketMood({...data,daily_sentiment:{...data.daily_sentiment,cnn:{...data.daily_sentiment.cnn,score:0}}}),fixture);
  assert.equal(await page.locator('#cnn-gauge-value').textContent(),'0');
  assert.equal(await page.locator('#cnn-gauge-needle').getAttribute('hidden'),null);
  await page.evaluate(()=>renderMarketMood({score:null,label:'数据不足',coverage:0,components:[],daily_sentiment:{}}));
  assert.equal(await page.locator('#cnn-gauge-value').textContent(),'—');
  assert.equal(await page.locator('#cnn-gauge-needle').getAttribute('hidden'),'');
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(out,'ui-check.json'),JSON.stringify({results,errors},null,2));
  console.log(JSON.stringify({layouts:results.length,headerAndActionsUnchanged:true,errors}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
