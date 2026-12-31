// Isolated browser rendering of production desktop markup/styles. No owner data or APIs.
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const ui=path.resolve(__dirname,'../src/quant_news_monitor/ui');
const output=path.resolve(__dirname,'../docs/desktop-movement-names');
const examples=[
  {market:'HK',symbol:'2697',name:'真健康醫療 - B'},
  {market:'HK',symbol:'830',name:'China State Construction Development Holdings Limited'},
  {market:'HK',symbol:'9999',name:'用于验证超长中文公司名称不会换行挤占行情列的测试股份有限公司'},
  {market:'US',symbol:'BRK-B',name:'Berkshire Hathaway Class B'},
  {market:'HK',symbol:'8888',name:''}
].map(row=>({...row,price:100,change_pct:1.2,relative_volume:1.1,intensity_score:30,confidence:0,reason_category:'unconfirmed',reason_summary:'合成布局测试，不是真实行情。',monitor_source_label:'持仓'}));
(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const results=[];
  try{
    const page=await browser.newPage();let baseline=false;
    await page.route('http://stock-layout.test/**',route=>{
      const name=path.basename(new URL(route.request().url()).pathname)||'index.html';
      if(!['index.html','styles.css','logo.svg','logo.png','icons.svg'].includes(name))return route.abort();
      const folder=baseline&&name==='styles.css'?path.resolve(__dirname,'../.qa-runtime/movement-name-before'):ui;
      let body=fs.readFileSync(path.join(folder,name));
      if(name==='index.html')body=body.toString('utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
      const contentType=name.endsWith('.css')?'text/css':name.endsWith('.svg')?'image/svg+xml':name.endsWith('.png')?'image/png':'text/html';
      return route.fulfill({contentType,body});
    });
    async function render(width,height,zoom=1){
      await page.setViewportSize({width,height});await page.goto('http://stock-layout.test/index.html');
      await page.addScriptTag({path:path.join(baseline?path.resolve(__dirname,'../.qa-runtime/movement-name-before'):ui,'app.js')});
      await page.evaluate(({examples,zoom})=>{
        document.body.style.zoom=zoom;
        document.querySelectorAll('.view').forEach(view=>view.classList.toggle('active',view.dataset.view==='movements'));
        document.getElementById('page-title').textContent='异动';
        renderMovementTable(examples);
        window.testOpened=[];openMovementDetail=item=>window.testOpened.push(item.symbol);
      },{examples,zoom});
      const rows=await page.locator('.movement-row').evaluateAll(nodes=>nodes.map(row=>{
        const title=row.querySelector('.movement-symbol'),asset=row.querySelector('.movement-asset');
        const range=document.createRange();range.selectNodeContents(title);
        const box=title.getBoundingClientRect(),assetBox=asset.getBoundingClientRect();
        const badges=[...asset.querySelectorAll('.market-badge,.movement-source-badge')].map(node=>node.getBoundingClientRect());
        return {name:title.textContent,lines:new Set([...range.getClientRects()].map(rect=>Math.round(rect.top))).size,tooltip:title.title,
          fits:title.scrollWidth<=title.clientWidth+1,single:getComputedStyle(title).whiteSpace==='nowrap',
          contained:box.right<=assetBox.right+1,badgesBelow:badges.every(badge=>badge.top>=box.bottom-1),
          badgesContained:badges.every(badge=>badge.right<=assetBox.right+1)};
      }));
      return {width,height,zoom,rows};
    }
    if(fs.existsSync(path.resolve(__dirname,'../.qa-runtime/movement-name-before/app.js'))){
      baseline=true;const before=await render(1280,800);results.push({before:true,...before});
      await page.locator('#movement-table').screenshot({path:path.join(output,'before-1280.png')});baseline=false;
    }
    for(const [width,height,zoom]of [[1024,768,1],[1280,800,1],[1440,900,1],[1920,1080,1],[1920,1080,1.5],[2560,1440,2],[390,844,1]]){
      const result=await render(width,height,zoom);results.push(result);
      for(const row of result.rows){assert.equal(row.lines,1,row.name);assert.ok(row.single&&row.contained&&row.badgesBelow&&row.badgesContained,JSON.stringify(result));assert.equal(row.tooltip,row.name);}
      assert.ok(result.rows[0].fits,'The reported company name must fit, including - B');
      await page.locator('.movement-row').first().press('Enter');await page.locator('.movement-row').first().click();
      assert.deepEqual(await page.evaluate(()=>window.testOpened),['2697','2697']);
      await page.locator('#movement-table').screenshot({path:path.join(output,`after-${width}-${zoom}.png`)});
    }
    fs.writeFileSync(path.join(output,'report.json'),JSON.stringify({scope:'Production desktop renderer and CSS in isolated Edge; synthetic data; no private DB or API access.',results},null,2));
    console.log('Passed 7 viewport/zoom cases, 35 names and keyboard/click checks.');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
