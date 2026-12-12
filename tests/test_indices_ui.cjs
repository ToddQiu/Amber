const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync, mkdirSync} = require('node:fs');
const {resolve} = require('node:path');
const http = require('node:http');
const {chromium} = require('playwright');

const root = resolve(__dirname, '..');
const ui = resolve(root, 'src/quant_news_monitor/ui');
const definitions = [
  ['kospi', '^KS11', '"KOSPI" index'], ['star50', '000688.SS', '"科创50" 指数'],
  ['sox', '^SOX', '"PHLX Semiconductor" index'], ['nasdaq', '^IXIC', '"Nasdaq Composite" index'],
];
const fixture = () => ({schema_version: 1, updated_at: '2026-09-04T02:00:00+00:00', status: 'partial',
  selected_ids: definitions.map(([id]) => id),
  quotes: definitions.map(([id, symbol, query], index) => ({id, symbol, instrument_type: 'INDEX',
    price: 12345.67 + index, previous_close: 12000, change_pct: index % 2 ? -1.25 : 2.8,
    day_high: 12400, day_low: 11900, quote_time: '2026-09-04T02:00:00+00:00', fetched_at: '2026-09-04T02:01:00+00:00',
    status: index > 1 ? 'closed' : index ? 'stale' : 'delayed', session_state: index > 1 ? 'closed' : 'open',
    session_basis: index > 1 ? 'regular_hours_not_holiday_calendar' : 'provider_session',
    delay_status: index ? 'unknown' : 'delayed', delay_seconds: index ? null : 1200,
    error: index === 1 ? 'Test source unavailable' : null,
    source_url: `https://finance.yahoo.com/quote/${encodeURIComponent(symbol)}/`, news_kind: 'external_search',
    news_url: `https://www.bing.com/news/search?${new URLSearchParams({q: query})}`}))});

const researchFixture = () => {
  const result = fixture();
  result.quotes.forEach(row => {
    Object.assign(row, {status:'closed',session_state:'closed',error:null});
    row.research = {symbol:row.symbol, generated_at:'2026-09-04T02:01:00+00:00',
      quote_time:row.quote_time, market_data_time:row.quote_time, closed_reference:true,
      probabilities:['15m','1h','24h'].map(horizon => ({horizon, available:true, up_probability:61.2,
        down_probability:38.8, signal:'偏多', basis_note:'休市收盘研究', drivers:['趋势向上'], data_time:row.quote_time})),
      news_summary:{tone:'偏多',text:'过去24小时收录1条与本指数相关的消息',key_events:[{
        title:'Index-related headline for testing only',url:'https://example.com/news',source:'Test source',published_at:row.quote_time}]},
      forecast:{signal:'偏多',available:true,text:'未来24小时方向研究偏多，休市期间依据最近收盘行情'},
      method:'本指数方向研究分，不是上涨概率。'};
  });
  return result;
};

test('indices UI contract, responsive layout and error recovery', async t => {
  let response = fixture(), requests = 0, fail = false;
  const server = http.createServer((req, res) => {
    if (req.url === '/api/indices') {
      requests += 1;
      res.writeHead(fail ? 503 : 200, {'Content-Type': 'application/json'});
      res.end(JSON.stringify(fail ? {error: 'Test network unavailable'} : response));
      return;
    }
    const files = {'/styles.css': 'styles.css', '/indices.css': 'indices.css', '/indices.js': 'indices.js', '/icons.svg': 'icons.svg'};
    if (files[req.url]) {
      res.setHeader('Content-Type', req.url.endsWith('.css') ? 'text/css' : req.url.endsWith('.svg') ? 'image/svg+xml' : 'text/javascript');
      res.end(readFileSync(resolve(ui, files[req.url])));
      return;
    }
    res.setHeader('Content-Type', 'text/html; charset=utf-8');
    res.end(`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
      <link rel="stylesheet" href="/styles.css"><link rel="stylesheet" href="/indices.css">
      <style>body{overflow:auto}main{margin-left:224px;padding:28px}h1{font-size:22px;margin:0 0 18px}@media(max-width:900px){main{margin-left:0;padding:16px}}</style>
      <header><span id="indices-caption" class="indices-caption"></span></header>
      <main><h1>四指数 [测试快照，不代表市场行情]</h1><div id="overview-index-quotes"></div><section data-view="indices"><div id="index-monitor"></div></section></main>
      <script>
      function el(tag, cls, text) {const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;}
      function uiIcon(name) {const ns='http://www.w3.org/2000/svg',s=document.createElementNS(ns,'svg'),u=document.createElementNS(ns,'use');s.setAttribute('class','ui-icon');s.setAttribute('viewBox','0 0 24 24');u.setAttribute('href','/icons.svg#'+name);s.append(u);return s;}
      const state={currentView:'overview'};
      function setView(view){state.currentView=view;}
      function openPortfolioChart(item,mode){window.openedChart={item,mode};}
      ${readFileSync(resolve(ui,'assets_view.js'),'utf8').split('function minuteChartButton(')[1].split('function assetMetric(')[0].replace(/^/, 'function minuteChartButton(')}
      async function api(path) {const r=await fetch(path),d=await r.json();if(!r.ok)throw Error(d.error);return d;}
      </script><script src="/indices.js"></script>`);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await chromium.launch(process.env.STOCK_QA_CHROMIUM ? {executablePath:process.env.STOCK_QA_CHROMIUM,headless:true} : {channel:'msedge',headless:true});
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}}), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    await t.test('explicit initialization is idempotent, no automatic request', async () => {
      assert.equal(await page.locator('#index-monitor').evaluate(el => el.children.length), 0);
      await page.evaluate(() => {initIndexMonitor(); initIndexMonitor();});
      assert.equal(await page.locator('#indices-refresh').count(), 1);
      assert.equal(await page.locator('.index-card').count(), 5);
      assert.equal(await page.locator('.index-card').first().getAttribute('data-index'), 'shanghai');
      assert.equal(requests, 0);
      assert.match(await page.locator('.index-value').first().getAttribute('title'), /等待报价/);
      assert.doesNotMatch(await page.locator('#index-monitor').innerText(), /0\.00/);
    });
    await t.test('top slider moves the cards and follows buttons, keyboard and refresh', async () => {
      const slider = page.getByRole('slider', {name:'横向滚动指数卡片'});
      const grid = page.locator('#indices-grid');
      assert.ok(await slider.isEnabled());
      assert.ok((await slider.boundingBox()).y < (await grid.boundingBox()).y);
      const bounds = await slider.boundingBox();
      await page.mouse.move(bounds.x + 14, bounds.y + bounds.height / 2);
      await page.mouse.down();
      await page.mouse.move(bounds.x + bounds.width - 8, bounds.y + bounds.height / 2,{steps:8});
      await page.mouse.up();
      await page.waitForFunction(() => {
        const grid = document.getElementById('indices-grid');
        return grid.scrollWidth - grid.clientWidth - grid.scrollLeft < 2;
      });
      await page.locator('#indices-left').click();
      await page.waitForFunction(() => document.getElementById('indices-scroll').value === '0');
      await slider.press('End');
      await page.waitForFunction(() => document.getElementById('indices-right').disabled);
      await page.evaluate(() => renderIndices());
      assert.equal(await slider.inputValue(), '100');
      await slider.press('Home');
      assert.equal(await grid.evaluate(el => el.scrollLeft), 0);
      await page.evaluate(() => renderIndices({selected_ids:['shanghai'],quotes:[]}));
      assert.ok(await slider.isDisabled());
      await page.evaluate(() => renderIndices(null));
    });
    await t.test('GET requests coalesce and render actual times, sources and units', async () => {
      await page.evaluate(() => Promise.all([refreshIndices(), refreshIndices(), refreshIndices()]));
      assert.equal(requests, 1);
      assert.equal((await page.locator('.index-value').first().innerText()).replace(/\s/g,''), '--点');
      assert.match(await page.locator('[data-index="kospi"] .index-value').getAttribute('title'), /延迟行情/);
      assert.match(await page.locator('[data-index="kospi"] .index-status').innerText(), /暂无可用报价/);
      assert.equal((await page.locator('[data-index="sox"] .index-value').innerText()).replace(/\s/g,''), '12,347.67点');
      assert.equal(await page.locator('.index-link').count(), 8);
      assert.match(await page.locator('[data-index="star50"]').innerText(), /科创50|000688/);
      assert.match(await page.locator('[data-index="kospi"] .index-value').getAttribute('title'), /11:00:00/);
      assert.match(await page.locator('[data-index="kospi"] .index-value').getAttribute('title'), /10:01:00/);
      assert.match(await page.locator('[data-index="kospi"] .index-value').getAttribute('title'), /延迟 20 分钟/);
      assert.match(await page.locator('[data-index="sox"] .index-value').getAttribute('title'), /休市/);
      assert.equal(await page.locator('#index-monitor canvas').count(), 4);
      await page.evaluate(() => refreshIndices({silent: true}));
      assert.equal(requests, 1);
    });
    await t.test('home index refresh preserves buttons, focus and unchanged text nodes', async () => {
      await page.evaluate(() => {
        window.indexButtons=[...document.querySelectorAll('[data-overview-index]')];
        window.indexValue=indexButtons[2].querySelector('.overview-index-values strong');
        window.indexValueText=indexValue.firstChild;indexButtons[2].focus();
        window.indexMutations=[];
        window.indexObserver=new MutationObserver(records=>indexMutations.push(...records));
        indexObserver.observe(document.getElementById('overview-index-quotes'),{subtree:true,childList:true,attributes:true,characterData:true});
      });
      await page.evaluate(() => refreshIndices());
      assert.deepEqual(await page.evaluate(()=>({same:indexButtons.every((button,i)=>button===document.querySelectorAll('[data-overview-index]')[i]),text:indexValue.firstChild===indexValueText,focused:document.activeElement===indexButtons[2],mutations:indexMutations.length})),{same:true,text:true,focused:true,mutations:0});
      response={...fixture(),updated_at:'2026-09-04T02:02:00+00:00'};
      response.quotes[2]={...response.quotes[2],price:13000,change_pct:3.4,quote_time:'2026-09-04T02:02:00+00:00'};
      await page.evaluate(()=>refreshIndices());
      assert.equal(await page.evaluate(()=>indexButtons.every((button,i)=>button===document.querySelectorAll('[data-overview-index]')[i])),true);
      assert.match(await page.locator('[data-overview-index="sox"]').innerText(),/13,000.00/);
      assert.match(await page.locator('[data-overview-index="sox"]').innerText(),/3.40%/);
      assert.equal(await page.evaluate(()=>document.activeElement===indexButtons[2]),true);
      await page.evaluate(()=>indexObserver.disconnect());response=fixture();
    });
    await t.test('each index restores three dated research periods, related news and next-day outlook', async () => {
      await page.evaluate(data => renderIndices(data), researchFixture());
      assert.equal(await page.locator('.index-research').count(), 4);
      assert.equal(await page.locator('.index-research-row').count(), 12);
      for (const [id] of definitions) {
        const research = page.locator(`[data-index="${id}"] .index-research`);
        assert.match(await research.innerText(), /多向.*空向.*15分钟/s);
        assert.match(await research.innerText(), /1小时.*24小时/s);
        assert.match(await research.innerText(), /61\.2 点.*38\.8 点/s);
        assert.match(await research.locator('.index-research-time').first().innerText(), /最近收盘研究.*2026\/09\/04 10:00:00 北京时间/);
        assert.match(await research.innerText(), /过去24小时新闻总结.*未来24小时预测/s);
        assert.equal(await research.locator('a').getAttribute('href'), 'https://example.com/news');
        await research.locator('summary').click();
        assert.match(await research.innerText(), /不是上涨概率/);
      }
    });
    await t.test('4/2/1 columns fit desktop, tablet, phone and long numbers', async () => {
      mkdirSync(resolve(root, '.qa-runtime/indices'), {recursive: true});
      for (const [width, columns] of [[1440, 4], [1024, 4], [768, 2], [390, 1], [320, 1]]) {
        await page.setViewportSize({width, height: 1000});
        const grid = await page.locator('.indices-grid').evaluate(el => Math.round((el.clientWidth + 12) / (el.firstElementChild.getBoundingClientRect().width + 12)));
        assert.equal(grid, columns);
        const overflowing = await page.locator('#index-monitor').evaluate(root => [root, ...root.querySelectorAll('*')]
          .filter(el => !el.classList.contains('indices-grid') && el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 1).map(el => el.className));
        assert.deepEqual(overflowing, [], `overflow at ${width}`);
        await page.screenshot({path: resolve(root, `.qa-runtime/indices/${width}.png`), fullPage: true});
      }
      const extreme = fixture(); Object.assign(extreme.quotes[0], {price:999999999999.99,status:'live'});
      await page.evaluate(data => renderIndices(data), extreme);
      assert.equal(await page.locator('.index-card').first().evaluate(el => el.scrollWidth <= el.clientWidth), true);
    });
    await t.test('failure retains prior quote/time, marks cached, and recovers', async () => {
      fail = true;
      await page.evaluate(() => refreshIndices());
      assert.match(await page.locator('#indices-message').innerText(), /读取失败/);
      assert.equal(await page.locator('.index-status-stale').count(), 3);
      assert.equal(await page.locator('.index-error').count(), 1);
      assert.deepEqual(await page.locator('.index-value .index-number').allTextContents(), ['--','--','--','--']);
      assert.match(await page.locator('.index-value').first().getAttribute('title'), /上次报价时间/);
      assert.match(await page.locator('.index-value').first().getAttribute('title'), /2026\/09\/04/);
      assert.equal(await page.locator('#indices-refresh').isEnabled(), true);
      fail = false;
      await page.locator('#indices-refresh').click();
      await page.waitForFunction(() => !indicesState.pending);
      assert.equal(await page.locator('#indices-message').innerText(), '');
      assert.match(await page.locator('.index-value').first().getAttribute('title'), /延迟行情/);
    });
    await t.test('cache replay, missing rows and foreign instruments never fabricate values', async () => {
      const cached = fixture(); cached.restored_from_cache = true;
      cached.quotes.forEach(q => {q.restored_from_cache = true; q.status = 'stale';});
      await page.evaluate(data => renderIndices(data), cached);
      assert.equal(await page.locator('.index-status-stale').count(), 3);
      assert.equal(await page.locator('.index-error').count(), 1);
      assert.deepEqual(await page.locator('.index-value .index-number').allTextContents(), ['--','--','--','--']);
      assert.equal(await page.locator('.index-times, .index-provenance').count(), 0);
      assert.match(await page.locator('.index-value').first().getAttribute('title'), /上次报价时间/);
      const unsafe = fixture();
      unsafe.quotes[0].source_url = 'javascript:alert(1)';
      unsafe.quotes[0].news_url = 'https://www.bing.com/news/search?q=unrelated';
      unsafe.quotes[0].error = '<img src=x onerror=alert(1)>';
      unsafe.quotes[1].symbol = '588000.SS'; unsafe.quotes[1].instrument_type = 'ETF';
      unsafe.quotes.pop();
      await page.evaluate(data => renderIndices(data), unsafe);
      assert.equal(await page.locator('.index-card').count(), 4);
      assert.equal((await page.locator('[data-index="star50"] .index-value').innerText()).replace(/\s/g,''), '--点');
      assert.equal((await page.locator('[data-index="nasdaq"] .index-value').innerText()).replace(/\s/g,''), '--点');
      assert.equal(await page.locator('[data-index="kospi"] a').count(), 0);
      assert.equal(await page.locator('#index-monitor img').count(), 0);
    });
    assert.deepEqual(errors, []);
  } finally {
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
});
