// Isolated browser UI with a recorded public CNN response, no account or portfolio writes.
const {chromium}=require('playwright-core');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/web-sentiment-20261122');
const cnn=JSON.parse(fs.readFileSync(path.join(out,'cnn-parsed.json'),'utf8'));
cnn.captured_at='2026-11-22T04:00:00Z';
const daily={cnn,history:[cnn],schedule:'每日北京时间07:15采集。',method:'独立参考，暂不改变顶部情绪评分。',smart_money:{message:'公开说明页没有带日期的最新读数。'}};
(async()=>{
 const browser=await chromium.launch({headless:true}),page=await browser.newPage({viewport:{width:1366,height:768}}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>{
  const endpoint=new URL(route.request().url()).pathname;
  const file=path.join(ui,path.basename(endpoint)||'index.html');
  if(endpoint==='/'){
   let html=fs.readFileSync(file,'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/g,'');
   return route.fulfill({contentType:'text/html',body:html.replace('</body>','<script src="/market_mood.js"></script></body>')});
  }
  return fs.existsSync(file)?route.fulfill({path:file,contentType:endpoint.endsWith('.css')?'text/css':'text/javascript'}):route.fulfill({status:404,body:''});
 });
 try{
  await page.goto('http://daily.test/');
  const height=await page.locator('.topbar').evaluate(e=>e.getBoundingClientRect().height);
  await page.evaluate(data=>{renderDailySentiment(data);document.querySelector('.market-mood').click();},daily);
  await page.locator('#daily-parts summary').click();
  assert.equal(await page.locator('.daily-component').count(),7);
  await page.evaluate(data=>renderDailySentiment(data),daily);
  assert.equal(await page.locator('#daily-parts').evaluate(e=>e.open),true);
  assert.match(await page.locator('#daily-sentiment').innerText(),/9\.67.*极度恐惧/);
  assert.equal(await page.locator('#daily-sentiment a').getAttribute('href'),'https://edition.cnn.com/markets/fear-and-greed');
  const sizes=[];
  for(const viewport of [{width:1366,height:768},{width:390,height:844}]){
   await page.setViewportSize(viewport);
   const dims=await page.locator('#market-mood-dialog').evaluate(e=>({width:e.clientWidth,scroll:e.scrollWidth,right:e.getBoundingClientRect().right}));
   sizes.push(dims); assert.ok(dims.scroll<=dims.width+1); assert.ok(dims.right<=viewport.width);
   await page.screenshot({path:path.join(out,`daily-${viewport.width}.png`)});
  }
  await page.setViewportSize({width:1366,height:768});
  assert.equal(await page.locator('.topbar').evaluate(e=>e.getBoundingClientRect().height),height);
  await page.evaluate(data=>renderDailySentiment({...data,cnn:{...data.cnn,stale:true},error:'暂不可用'}),daily);
  assert.match(await page.locator('#daily-sentiment').innerText(),/超过4天未更新/);
  await page.evaluate(()=>renderDailySentiment({refreshing:true}));
  assert.match(await page.locator('#daily-sentiment').innerText(),/正在采集/);
  await page.evaluate(()=>renderDailySentiment({error:'<img src=x onerror=alert(1)>'}));
  assert.equal(await page.locator('#daily-sentiment img').count(),0);
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#market-mood-dialog').evaluate(e=>e.open),false);
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(out,'ui-check.json'),JSON.stringify({height,sizes,errors},null,2));
  console.log(JSON.stringify({height,sizes,errors}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
