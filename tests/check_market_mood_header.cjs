// Layout-only fixture: real header/CSS, no account data or network requests.
const {chromium} = require('playwright-core');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const ui = path.resolve(__dirname, '../src/quant_news_monitor/ui');
const out = path.resolve(__dirname, '../artifacts/sentiment-header-20261121');

(async () => {
  const browser = await chromium.launch({headless: true});
  const page = await browser.newPage();
  let baseline = false;
  await page.route('**/*', async route => {
    const name = path.basename(new URL(route.request().url()).pathname) || 'index.html';
    const before = path.join(out, `before-${name}`);
    const file = baseline && fs.existsSync(before) ? before : path.join(ui, name);
    if (!fs.existsSync(file)) return route.abort();
    if (name !== 'index.html') return route.fulfill({path: file, contentType: 'text/css'});
    const source = fs.readFileSync(file, 'utf8');
    const links = source.match(/<link[^>]+rel="stylesheet"[^>]*>/g).join('\n');
    const header = source.match(/<header class="topbar">[\s\S]*?<\/header>/)[0]
      .replace('<div class="topbar-actions">', '<div class="topbar-actions"><a class="secondary-button" href="/account">我的账号</a>');
    const dialog = !baseline ? source.match(/<dialog id="market-mood-dialog"[\s\S]*?<\/dialog>/)[0] : '';
    const script = !baseline ? `<script>${fs.readFileSync(path.join(ui,'market_mood.js'),'utf8')}</script>` : '';
    return route.fulfill({contentType:'text/html; charset=utf-8', body:`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">${links}</head><body><div class="app-shell">${header}</div>${dialog}${script}</body></html>`});
  });
  const results = [];
  try {
    for (const width of [1920,1280,1100,900,768,760,390,320]) {
      for (const view of ['overview','portfolio','indices']) {
        for (const error of [false,true]) {
          const measures = [];
          for (const before of [true,false]) {
            baseline = before;
            await page.setViewportSize({width,height:900});
            await page.goto('http://stock-header.test');
            await page.evaluate(({view,error}) => {
              const bar = document.querySelector('.topbar');
              bar.classList.toggle('social-header',view !== 'overview');
              bar.classList.toggle('indices-header',view === 'indices');
              document.getElementById('page-title').textContent = {overview:'监测总览',portfolio:'成都持仓',indices:'指数监测'}[view];
              document.getElementById('indices-caption').hidden = view !== 'indices';
              document.getElementById('connection-strip').hidden = !error;
              document.getElementById('connection-strip').classList.toggle('connection-error',error);
              document.getElementById('connection-message').textContent = '总览同步失败，保留上次数据 · Failed to fetch';
              document.getElementById('connection-retry').hidden = !error;
            }, {view,error});
            if (!before) await page.evaluate(() => renderMarketMood({score:100,label:'明显偏多',coverage:4,basis:'收盘参考',components:[],method:'测试公式'}));
            measures.push(await page.evaluate(() => {
              const bar = document.querySelector('.topbar'), rect = bar.getBoundingClientRect();
              const children = [...bar.children].filter(n => n.getBoundingClientRect().width && n.getBoundingClientRect().height).map(n => ({name:n.className, ...Object.fromEntries(['left','right','top','bottom','width','height'].map(k=>[k,n.getBoundingClientRect()[k]]))}));
              return {height:rect.height,children,overflow:bar.scrollWidth > bar.clientWidth + 1,mood:document.querySelector('.market-mood')?.getBoundingClientRect().height};
            }));
          }
          const [before,after] = measures;
          const label = `${width}/${view}/${error?'error':'normal'}`;
          assert.equal(after.height,before.height,`Header height changed: ${label} ${JSON.stringify(measures)}`);
          assert.equal(after.mood,42,`Mood height: ${label}`);
          assert.equal(after.overflow,false,`Header overflow: ${label}`);
          for (let a=0;a<after.children.length;a++) for (let b=a+1;b<after.children.length;b++) {
            const x=after.children[a],y=after.children[b];
            assert.ok(Math.min(x.right,y.right)-Math.max(x.left,y.left)<1 || Math.min(x.bottom,y.bottom)-Math.max(x.top,y.top)<1, `Overlap: ${label} ${x.name}/${y.name}`);
          }
          assert.equal(await page.locator('.market-mood-value').textContent(),'100.0');
          results.push({width,view,error,beforeHeight:before.height,height:after.height});
          if ([1280,390].includes(width) && !error && view==='overview') {
            await page.locator('.topbar').screenshot({path:path.join(out,`header-${width}.png`)});
          }
        }
      }
    }
    await page.evaluate(() => renderMarketMood({score:54.2,label:'中性',mode:'offhours',coverage:3,total:3,basis:'休市情绪',components:[{market_name:'重要新闻',name:'休市新闻流',symbol:'1条',score:52,weight:40,status:'初步判断'}],articles:[{title:'新闻线索',url:'javascript:alert(1)',source:'测试来源',judgment:'初步偏多',reason:'测试',published_at:'2026-11-21T12:00:00Z'}],stock_reference:{score:40,coverage:4}}));
    assert.equal(await page.locator('.market-mood-label').textContent(),'休市情绪');
    assert.equal(await page.locator('.market-mood-status').textContent(),'中性 · 3/3');
    assert.equal(await page.locator('#market-mood-components a').getAttribute('href'),null);
    await page.locator('.market-mood').press('Enter');
    assert.equal(await page.locator('#market-mood-dialog').evaluate(n=>n.open),true);
    await page.locator('#market-mood-close').click();
    await page.evaluate(() => renderMarketMood({score:null,label:'数据不足',coverage:1,components:[]}));
    assert.equal(await page.locator('.market-mood-value').textContent(),'—');
    assert.equal(await page.locator('.market-mood-pointer').isVisible(),false);
    await page.evaluate(async () => { window.api = async () => {throw new Error('offline')}; await refreshMarketMood(); });
    assert.equal(await page.locator('.market-mood-status').textContent(),'连接中断');
    fs.writeFileSync(path.join(out,'layout-results.json'),JSON.stringify(results,null,2));
    console.log(`${results.length} header layouts passed: unchanged heights, numeric score, dialog, missing-data and offline states.`);
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
