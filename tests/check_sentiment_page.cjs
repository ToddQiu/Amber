const {chromium}=require('playwright-core');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui'),out=path.join(root,'artifacts/sentiment-page-20261122');
const smart=JSON.parse(fs.readFileSync(path.join(out,'smart-live.json'),'utf8')),cnn=JSON.parse(fs.readFileSync(path.join(out,'cnn-live.json'),'utf8'));
let data={cnn,smart_money:{status:'ready',data:smart},refreshing:false},reads=0;
(async()=>{
 const browser=await chromium.launch({headless:true}),page=await browser.newPage({viewport:{width:1366,height:900}}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>{
  const endpoint=new URL(route.request().url()).pathname;
  if(endpoint==='/api/daily-sentiment'){reads++;return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});}
  if(endpoint.startsWith('/api/'))return route.fulfill({status:500,body:'Unexpected API'});
  const name=path.basename(endpoint)||'index.html',file=path.join(ui,name);
  if(!fs.existsSync(file))return route.fulfill({status:404,body:''});
  let body=fs.readFileSync(file,'utf8');
  if(name==='index.html')body=body.replace(/<script\b[^>]*>[\s\S]*?<\/script>/g,'').replace('<html lang="zh-CN">','<html lang="zh-CN" data-hosted-user="stock">').replace('</body>','<script src="/app.js"></script><script src="/sentimentrader.js"></script></body>');
  if(name==='app.js')body=body.replace('document.addEventListener("DOMContentLoaded", init);','');
  return route.fulfill({body,contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':name.endsWith('.svg')?'image/svg+xml':'text/html'});
 });
 try{
  await page.goto('http://daily.test/');
  await page.evaluate(()=>{
   window.researchState={tab:'cards'};renderDashboardView=()=>{};
   document.getElementById('connection-strip').hidden=true;
   document.querySelectorAll('[data-view-target]').forEach(b=>b.addEventListener('click',()=>setView(b.dataset.viewTarget)));
   document.getElementById('nav-market').open=true;
  });
  const height=await page.locator('.topbar').evaluate(n=>n.getBoundingClientRect().height);
  await page.locator('#market-nav [data-view-target="sentimentrader"]').click();
  await page.locator('.st-daily-chart').first().waitFor();
  assert.equal(await page.locator('.view.active').getAttribute('data-view'),'sentimentrader');
  assert.match(await page.locator('.st-daily-readings').innerText(),/79%.*27%.*52 个百分点/s);
  assert.equal(await page.locator('.st-daily-chart').count(),3);
  assert.equal(await page.locator('#st-data-dialog').evaluate(n=>n.open),false);
  assert.equal(await page.locator('.topbar').evaluate(n=>n.getBoundingClientRect().height),height);
  const allPoints=await page.locator('.st-daily-chart').first().locator('circle').count();
  await page.locator('#st-daily-range').selectOption('30');
  assert.ok(await page.locator('.st-daily-chart').first().locator('circle').count()<allPoints);
  await page.locator('.st-daily-table summary').first().click();
  assert.ok(await page.locator('.st-daily-table').first().locator('tbody tr').count()>10);
  await page.locator('.st-daily-table summary').first().click();
  await page.locator('#st-daily-range').selectOption('365');
  const layouts=[];
  for(const viewport of [{width:1366,height:900},{width:390,height:844}]){
   await page.setViewportSize(viewport);await page.waitForTimeout(250);
   if(viewport.width<760)await page.locator('#market-nav [data-view-target="sentimentrader"]').click();
   const box=await page.locator('[data-view="sentimentrader"]').evaluate(n=>({width:n.clientWidth,scroll:n.scrollWidth,font:getComputedStyle(n).fontFamily}));
   assert.ok(box.scroll<=box.width+1);assert.match(box.font,/Kai|楷/);
   layouts.push({viewport,...box});await page.screenshot({path:path.join(out,`daily-page-${viewport.width}.png`),fullPage:true});
  }
  data={...data,smart_money:{...data.smart_money,error:'采集失败，保留上次记录',data:{...smart,stale:true}}};
  await page.locator('#st-daily-refresh').click();await page.getByText(/已超过4天未更新/).waitFor();
  data={cnn:null,smart_money:{status:'unavailable',error:'<img src=x onerror=alert(1)>'}};
  await page.locator('#st-daily-refresh').click();await page.getByText('暂无日频读数').waitFor();
  assert.equal(await page.locator('#st-daily-results img').count(),0);
  assert.equal(await page.locator('#st-daily-results .st-daily-chart').count(),0);
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(out,'ui-check.json'),JSON.stringify({layouts,reads,errors,allPoints},null,2));
  console.log(JSON.stringify({layouts:layouts.length,reads,errors,allPoints}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
