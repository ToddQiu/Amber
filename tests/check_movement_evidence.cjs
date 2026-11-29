// Isolated desktop fixtures, with all API writes blocked.
const {chromium}=require('playwright');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui'),out=path.join(root,'artifacts/logic-fixes-20261024');
const fixture=JSON.parse(execFileSync(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-c','import sys,json;sys.path.insert(0,"tests");from test_startup_snapshots import ui_fixture;print(json.dumps(ui_fixture(),ensure_ascii=False))'],{cwd:root,encoding:'utf8'}));
const now=fixture.dashboard.generated_at;
fixture.dashboard.news=[];fixture.dashboard.alerts=[];
const base={market:'US',detected_at:now,price:10,relative_volume:4,intensity_score:85,exchange:'NASDAQ',reason_category:'unconfirmed',currency:'USD',confidence:.9};
const target={...base,symbol:'AVTX',name:'Avalo Therapeutics, Inc.',change_pct:-39.23,reason_category:'analyst',evidence_source:'合成测试媒体',evidence_published_at:now,
  evidence_url:'https://example.com/report',evidence_title:'Adjusts Price Target to $22 From $34, Maintains Outperform Rating',evidence_title_zh:'目标价从34下调至22，维持原评级',
  reason_details:{version:2,status:'linked',relation:'aligned',fact_summary:'机构目标价由 $34 调整为 $22（-35.29%，目标价变动，非股价涨跌）。同时维持原评级，不代表评级上调。',
    facts:[],summary:'目标价下调反映该机构估值判断转弱，可能影响市场预期。',relation_text:'该线索与当前时段涨跌方向相同，但尚未验证因果。',limitation:'仅为测试报道，不证明因果。'}};
fixture.dashboard.movements=[{...base,symbol:'XLAB',name:'Exascale Labs Holdings Inc.',change_pct:73.16,reason_summary:'未发现近72小时内明确催化，更可能是资金和技术面共同作用'},target,
  {...base,symbol:'TROO',name:'TROOPS, Inc.',change_pct:38.92,reason_summary:'当前更可能由板块联动、资金面、技术性交易或低流动性放大造成'},
  {...base,symbol:'NVEC',name:'NVE Corporation',change_pct:-33.68,reason_summary:'最可能由财报业绩驱动：NVE Corp plunges 21% after the bell'}];
(async()=>{
 fs.mkdirSync(out,{recursive:true});const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[],layouts=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>{
  const url=new URL(route.request().url());
  if(url.pathname.startsWith('/api/')){
   if(route.request().method()!=='GET'){writes.push(url.pathname);return route.abort();}
   let data={items:[],total:0};
   if(url.pathname==='/api/dashboard')data=fixture.dashboard;
   else if(url.pathname==='/api/news')data={news:[],runtime:fixture.dashboard.runtime};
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
  await page.goto('http://stock-movement-evidence.test');await page.waitForFunction(()=>startupMemory.ready&&state.dashboard&&state.assets);
  await page.evaluate(()=>setView('signals',{refresh:false}));
  const timeline=page.locator('#event-timeline'),rows=timeline.locator('.event-row');
  assert.equal(await rows.count(),4);assert.equal(await timeline.locator('.movement-fact').count(),1);
  assert.doesNotMatch(await timeline.innerText(),/最可能由|共同作用|低流动性放大|plunges|Maintains/);
  assert.match(await timeline.innerText(),/-35\.29%/);assert.match(await timeline.innerText(),/-39\.23%/);
  assert.match(await timeline.innerText(),/维持原评级，不代表评级上调/);
  const avtx=rows.filter({hasText:'Avalo'});assert.equal(await avtx.locator('a').getAttribute('href'),target.evidence_url);
  assert.equal(await rows.filter({hasText:'TROOPS'}).locator('p').count(),0);
  for(const width of [1920,1440,1024,768,390,320]){
   await page.setViewportSize({width,height:1000});
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
   layouts.push(await timeline.evaluate(n=>({width:innerWidth,overflow:n.scrollWidth>n.clientWidth+1,
     clipped:[...n.querySelectorAll('.event-title,p,span,a')].some(e=>e.scrollWidth>e.clientWidth+1)})));
   if(!process.env.NO_SCREENSHOTS&&[1440,390].includes(width))await page.screenshot({path:path.join(out,'events-'+width+'.png')});
  }
  await avtx.locator('button').focus();await page.keyboard.press('Enter');
  await page.locator('#movement-dialog').waitFor({state:'visible'});
  assert.match(await page.locator('#movement-detail-reason').innerText(),/-35\.29%/);
  assert.doesNotMatch(await page.locator('#movement-detail-confidence').innerText(),/\d+%/);
  assert.match(await page.locator('#movement-detail-evidence').innerText(),/中文译文/);
  await page.keyboard.press('Escape');
  await page.evaluate(()=>{state.dashboard.movements[1].reason_details.relation='opposed';state.dashboard.movements[1].reason_details.relation_text='方向相反，不能作为充分解释。';renderEventCenter();});
  assert.match(await avtx.innerText(),/反向证据/);
  await page.evaluate(()=>{
   const detail=state.dashboard.movements[1].reason_details;
   detail.relation='mixed';detail.summary='报道包含相反线索，净影响尚不明确。';detail.relation_text='需分别核对正反证据。';
   detail.facts=[{text:'Price target cut',text_zh:'机构下调目标价'},{text:'Company raises guidance'}];
   renderEventCenter();
  });
  assert.equal(await avtx.locator('.movement-fact').count(),0,'do not show just the translated half of mixed evidence');
  await page.evaluate(()=>{state.dashboard.movements[1].reason_details.facts[1].text_zh='公司上调业绩指引';renderEventCenter();});
  assert.match(await avtx.innerText(),/正反证据并存/);
  assert.match(await avtx.innerText(),/机构下调目标价.*公司上调业绩指引/);
  for(const width of [1920,1440,1024,768,390,320]){
   await page.setViewportSize({width,height:1000});
   layouts.push(await timeline.evaluate(n=>({width:innerWidth,scenario:'mixed',overflow:n.scrollWidth>n.clientWidth+1,
     clipped:[...n.querySelectorAll('.event-title,p,span,a')].some(e=>e.scrollWidth>e.clientWidth+1)})));
  }
  await page.evaluate(()=>setView('movements',{refresh:false}));
  assert.doesNotMatch(await page.locator('[data-view="movements"]').innerText(),/最可能由|共同作用|置信度.*90%/);
  assert.deepEqual(layouts.filter(row=>row.overflow||row.clipped),[]);assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  const report={layouts,errors,writes,checks:['no-speculative-prose','price-vs-target-change','retained-rating','safe-source','keyboard-detail','translated-evidence','no-causal-probability','opposed-evidence','legacy-rows','mixed-evidence','all-facts-translated']};
  fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
