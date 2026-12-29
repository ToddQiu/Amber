// Run with node --test tests/test_annotations_ui.cjs (Playwright available via NODE_PATH).
const {test, before, after} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const http = require('node:http');
const {chromium} = require('playwright');

const ui = path.resolve(__dirname, '../src/quant_news_monitor/ui');
const artifacts = fs.mkdtempSync(path.join(os.tmpdir(), 'stock-annotations-qa-'));
let server, browser, base;

before(async () => {
  server = http.createServer((request, response) => {
    const name = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
    const file = path.resolve(ui, `.${name === '/' ? '/index.html' : name}`);
    if (!file.startsWith(ui + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      response.writeHead(404).end(); return;
    }
    const types = {'.html':'text/html; charset=utf-8', '.js':'text/javascript; charset=utf-8', '.css':'text/css; charset=utf-8', '.svg':'image/svg+xml', '.png':'image/png'};
    response.setHeader('Content-Type', types[path.extname(file)] || 'application/octet-stream');
    // Exercise the real markup/CSS and renderer without starting polling or requesting private APIs.
    response.end(path.extname(file) === '.html' ? fs.readFileSync(file, 'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '') : fs.readFileSync(file));
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  base = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch({channel:'msedge', headless:true});
});

after(async () => {
  await browser?.close();
  if (server) await new Promise(resolve => server.close(resolve));
  console.log(`Annotation screenshots: ${artifacts}`);
});

async function fixture(t, viewport = {width:1440, height:1000}, mobile = false) {
  const context = await browser.newContext({viewport, isMobile:mobile, hasTouch:mobile});
  const page = await context.newPage();
  const external = [], errors = [];
  await context.route('**/*', route => {
    if (route.request().url().startsWith(base + '/')) return route.continue();
    external.push(route.request().url()); return route.abort();
  });
  page.on('pageerror', error => errors.push(error.message));
  t.after(async () => {
    await context.close();
    assert.deepEqual(external, [], 'Opening annotations must not send external requests');
    assert.deepEqual(errors, [], 'No browser errors');
  });
  await page.goto(base);
  await page.addScriptTag({path:path.join(ui, 'app.js')});
  await page.addScriptTag({path:path.join(ui, 'portfolio_chart.js')});
  await page.addScriptTag({path:path.join(ui, 'korea_stocks.js')});
  await page.addScriptTag({path:path.join(ui, 'assets_view.js')});
  await page.addScriptTag({path:path.join(ui, 'settings_view.js')});
  await page.addStyleTag({path:path.join(ui, 'annotations.css')});
  await page.addScriptTag({path:path.join(ui, 'annotations.js')});
  await page.evaluate(() => {
    state.portfolioChartItem = {market:'US', symbol:'TEST', currency:'USD'};
    window.annotationTestTechnical = {
      headline:'[测试数据] 指标评注验收', stance:'中性', indicators:[
        {label:'MA5', value:100, format:'price'}, {label:'MA20', value:99, format:'price'},
        {label:'RSI14', value:72, format:'number'}, {label:'MACD 柱', value:-0.125, format:'signed'},
        {label:'VWAP', value:101, format:'price'}, {label:'相对量', value:1.2, format:'ratio'},
      ], signals:[{label:'[测试数据] 趋势', text:'仅供界面验收'}],
    };
    renderPortfolioTechnicalAnalysis(window.annotationTestTechnical);
    for (const [id, text] of Object.entries({
      'portfolio-chart-title':'[测试数据] Test Instrument', 'portfolio-chart-symbol':'TEST',
      'portfolio-chart-latest':'$102.00', 'portfolio-chart-interval':'1 分钟',
      'portfolio-chart-note':'[测试数据] 数据截至 2026/10/14 10:00；保留上一份图表',
    })) document.getElementById(id).textContent = text;
    document.getElementById('portfolio-chart-dialog').showModal();
  });
  await page.waitForFunction(() => document.querySelectorAll('.stock-annotation-trigger').length === 5);
  return page;
}

const trigger = (page, name) => page.locator('.stock-annotation-trigger').filter({has:page.locator('span', {hasText:new RegExp(`^${name}$`)})});

test('delegated hover, focus, keyboard and Escape do not steal focus or close the chart', async t => {
  const page = await fixture(t);
  await page.evaluate(() => { window.initialAnnotationFocus = document.activeElement; });
  await trigger(page, 'MA5').hover();
  assert.equal(await page.locator('#stock-indicator-annotation').isVisible(), true);
  assert.equal(await page.evaluate(() => document.activeElement === window.initialAnnotationFocus), true);
  assert.match(await page.locator('#stock-annotation-interpretation').textContent(), /\$102.00 高于 MA5/);
  assert.match(await page.locator('#stock-annotation-context').textContent(), /保留上一份图表/);
  await trigger(page, 'RSI14').focus();
  await page.keyboard.press('Enter');
  assert.match(await page.locator('#stock-annotation-title').textContent(), /RSI14/);
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#stock-indicator-annotation').isHidden(), true);
  assert.equal(await page.locator('#portfolio-chart-dialog').evaluate(node => node.open), true);
  assert.equal(await trigger(page, 'RSI14').evaluate(node => node === document.activeElement), true);
  await page.keyboard.press('Space');
  assert.equal(await page.locator('#stock-indicator-annotation').isVisible(), true);
  await page.locator('.stock-annotation-close').click();
  assert.equal(await page.locator('#stock-indicator-annotation').isHidden(), true);
  assert.equal(await trigger(page, 'RSI14').evaluate(node => node === document.activeElement), true);
});

test('real renderer replacements and label changes refresh the open annotation only', async t => {
  const page = await fixture(t);
  await trigger(page, 'MA20').focus();
  await page.evaluate(() => {
    annotationTestTechnical.indicators[1].value = 150;
    renderPortfolioTechnicalAnalysis(annotationTestTechnical);
    document.getElementById('portfolio-chart-interval').textContent = '周线';
  });
  await page.waitForFunction(() => document.getElementById('stock-annotation-value').textContent.includes('150.00'));
  assert.match(await page.locator('#stock-annotation-interpretation').textContent(), /低于 MA20/);
  assert.match(await page.locator('#stock-annotation-context').textContent(), /周线/);
  await page.evaluate(() => {document.getElementById('portfolio-chart-latest').textContent = '$151.00';});
  await page.waitForFunction(() => document.getElementById('stock-annotation-interpretation').textContent.includes('高于 MA20'));
  await page.evaluate(() => renderPortfolioTechnicalAnalysis(null));
  await page.waitForFunction(() => document.getElementById('stock-indicator-annotation').hidden);
  await page.evaluate(() => renderPortfolioTechnicalAnalysis(annotationTestTechnical));
  await trigger(page, 'VWAP').focus();
  assert.match(await page.locator('#stock-annotation-definition').textContent(), /按行情日期重置/);
  assert.match(await page.locator('#stock-annotation-limitation').textContent(), /不是逐笔成交均价/);
  await page.evaluate(() => document.getElementById('portfolio-chart-dialog').close());
  await page.waitForFunction(() => document.getElementById('stock-indicator-annotation').hidden);
});

test('missing, invalid, negative and currency-formatted values never fabricate a probability', async t => {
  const page = await fixture(t);
  for (const [name, value, expected] of [
    ['MA5','--',/缺失/], ['RSI14','101',/超出/], ['RSI14','0.0',/低位区/],
    ['RSI14','50.0',/30 至 70/], ['RSI14','70.0',/高位区/],
    ['MACD 柱','+0.0000',/差为 0/], ['MACD 柱','-0.1250',/柱值为负/],
    ['MACD 柱','+0.1250',/柱值为正/], ['MA5','-$5.00',/高于/],
    ['MA5','HK$1,200.00',/低于/], ['MA5','₩1,200',/低于/],
    ['MA5','¥1.2345',/高于/], ['MA5','1e999',/缺失/],
  ]) {
    await trigger(page, name).locator('strong').evaluate((node, text) => {node.textContent = text;}, value);
    await trigger(page, name).focus();
    await page.waitForFunction(expectedText => document.getElementById('stock-annotation-value').textContent.endsWith(expectedText), value);
    assert.match(await page.locator('#stock-annotation-interpretation').textContent(), expected);
  }
  assert.match(await page.locator('.stock-annotation-disclaimer').textContent(), /不是上涨概率/);
  await page.evaluate(() => {document.getElementById('portfolio-chart-latest').textContent = '--';});
  await trigger(page, 'MA20').focus();
  assert.match(await page.locator('#stock-annotation-interpretation').textContent(), /最新值缺失/);
});

test('article links keep paths, disclose actual hosts, reject unsafe URLs, and decode only explicit Bing targets', async t => {
  const page = await fixture(t);
  await page.evaluate(() => {
    const body = document.getElementById('research-detail-body');
    const entries = [
      ['direct','https://www.reuters.com/technology/test-article?x=1#section'],
      ['google','https://news.google.com/rss/articles/test'],
      ['bing','https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fwww.sec.gov%2FArchives%2Ftest.htm'],
      ['unsafe','javascript:alert(1)'], ['credentials','https://user:secret@example.com/news'],
      ['relative','/api/settings'], ['hostile','https://sec.gov.example.com/story'],
    ];
    for (const [id, href] of entries) {
      const link = document.createElement('a'); link.id = `test-${id}`;
      link.className = 'research-evidence-link'; link.textContent = '<img src=x onerror=alert(1)>';
      link.href = href; link.setAttribute('ping', 'https://tracker.example/ping'); body.append(link);
    }
  });
  await page.waitForFunction(() => document.querySelector('#test-direct .stock-source-domain'));
  assert.equal(await page.locator('#test-direct').getAttribute('href'), 'https://www.reuters.com/technology/test-article?x=1#section');
  assert.equal(await page.locator('#test-direct .stock-source-domain').textContent(), 'reuters.com');
  assert.match(await page.locator('#test-direct').getAttribute('title'), /二手媒体/);
  assert.equal(await page.locator('#test-google .stock-source-domain').textContent(), 'news.google.com');
  assert.match(await page.locator('#test-google').getAttribute('title'), /聚合入口，发布方原文未解析/);
  assert.equal(await page.locator('#test-bing').getAttribute('href'), 'https://www.sec.gov/Archives/test.htm');
  assert.match(await page.locator('#test-bing').getAttribute('title'), /官方披露/);
  assert.match(await page.locator('#test-hostile').getAttribute('title'), /类型待核验/);
  for (const id of ['unsafe','credentials','relative']) assert.equal(await page.locator(`#test-${id}`).getAttribute('href'), null);
  assert.equal(await page.locator('#test-direct').getAttribute('ping'), null);
  assert.equal(await page.locator('#test-direct').getAttribute('referrerpolicy'), 'no-referrer');
  assert.equal(await page.locator('#research-detail-body img').count(), 0);
  await page.evaluate(() => {
    const link = document.getElementById('test-direct');
    link.textContent = '新原文'; link.href = 'https://finance.yahoo.com/news/actual-story.html';
    StockAnnotations.init(); StockAnnotations.init();
  });
  await page.waitForFunction(() => document.querySelector('#test-direct .stock-source-domain')?.textContent.includes('finance.yahoo.com'));
  assert.equal(await page.locator('#test-direct .stock-source-domain').count(), 1);
});

test('central directory separates record articles from manual official and media resources', async t => {
  const page = await fixture(t);
  const items = [
    {source:'Reuters',title:'[测试数据] Article A',url:'https://www.reuters.com/technology/article-a'},
    {source:'Reuters',title:'[测试数据] Article B',url:'https://www.reuters.com/technology/article-b'},
    {source:'SEC',title:'[测试数据] Filing',url:'https://www.sec.gov/Archives/filing.htm'},
    {source:'Untrusted',title:'<img src=x onerror=alert(1)>',url:'https://example.com/article'},
    {source:'Unsafe',title:'Bad link',url:'data:text/html,hello'},
  ];
  await page.evaluate(items => StockAnnotations.renderSources([...items, items[0]]), items);
  assert.equal(await page.locator('#research-inputs-panel > #annotation-source-sites').count(), 1);
  assert.equal(await page.locator('.stock-source-group').count(), 3);
  assert.equal(await page.locator('.stock-source-group[open]').count(), 0);
  assert.equal(await page.locator('.stock-source-group a').count(), 0);
  await page.evaluate(() => document.querySelectorAll('.stock-source-group').forEach(group => {group.open = true;}));
  await page.waitForFunction(() => document.querySelectorAll('.stock-source-group a').length === 4);
  assert.equal(await page.locator('.stock-source-group a').count(), 4);
  assert.equal(await page.locator('.stock-reference-sites a').count(), 9);
  assert.match(await page.locator('#annotation-source-sites').textContent(), /当前记录中的来源.*参考网站 · 手动打开/s);
  assert.match(await page.locator('#annotation-source-sites').textContent(), /不代表已开启采集或连接成功/);
  assert.equal(await page.locator('#annotation-source-sites img').count(), 0);
  await page.evaluate(() => {
    document.getElementById('portfolio-chart-dialog').close();
    document.querySelectorAll('.view').forEach(node => node.classList.toggle('active', node.dataset.view === 'research'));
    document.querySelectorAll('.research-tab-panel').forEach(node => {node.hidden = node.id !== 'research-inputs-panel';});
  });
  const first = page.locator('.stock-source-group a').first();
  await first.focus();
  await page.evaluate(items => StockAnnotations.renderSources([...items, items[0]]), items);
  assert.equal(await first.evaluate(node => node === document.activeElement), true, 'Unchanged records preserve keyboard focus');
  // Navigation is intercepted locally: clicking follows the article path, not a synthesized homepage.
  await page.context().route('https://www.reuters.com/technology/article-a', route => route.fulfill({body:'TEST ARTICLE', contentType:'text/plain'}));
  const popupReady = page.waitForEvent('popup');
  await first.click();
  const popup = await popupReady;
  await popup.waitForLoadState();
  assert.equal(popup.url(), items[0].url);
  await popup.close();
  await page.screenshot({path:path.join(artifacts, 'sources-desktop.png')});
});

test('desktop and mobile layouts stay in flow, close affordance remains reachable, with no whole-page polling', async t => {
  for (const [width, height, mobile] of [[1440,1000,false],[390,844,true],[320,640,true]]) {
    const page = await fixture(t, {width,height}, mobile);
    if (mobile) await trigger(page, 'MA5').tap(); else await trigger(page, 'MA5').focus();
    const geometry = await page.evaluate(() => {
      const panel = document.getElementById('stock-indicator-annotation');
      const trigger = document.querySelector('.stock-annotation-trigger');
      const a = panel.getBoundingClientRect(), b = trigger.getBoundingClientRect();
      const close = panel.querySelector('button').getBoundingClientRect();
      return {panel:{x:a.x,y:a.y,right:a.right,width:a.width}, trigger:{right:b.right,bottom:b.bottom},close:{width:close.width,height:close.height},
        position:getComputedStyle(panel).position, overflow:panel.scrollWidth > panel.clientWidth + 1};
    });
    assert.equal(geometry.position, 'static');
    assert.equal(geometry.overflow, false);
    assert.ok(geometry.close.width >= 44 && geometry.close.height >= 44);
    if (mobile) assert.ok(geometry.panel.y >= geometry.trigger.bottom);
    else assert.ok(geometry.panel.x > geometry.trigger.right);
    await page.locator('#stock-indicator-annotation').scrollIntoViewIfNeeded();
    await page.screenshot({path:path.join(artifacts, `annotation-${width}.png`)});
    if (mobile) await page.locator('.stock-annotation-close').tap(); else await page.locator('.stock-annotation-close').click();
    assert.equal(await page.locator('#stock-indicator-annotation').isHidden(), true);
    await page.evaluate(() => {
      document.getElementById('portfolio-chart-dialog').close();
      document.querySelectorAll('.view').forEach(node => node.classList.toggle('active', node.dataset.view === 'research'));
      document.querySelectorAll('.research-tab-panel').forEach(node => {node.hidden = node.id !== 'research-inputs-panel';});
    });
    assert.equal(await page.locator('#annotation-source-sites').evaluate(node => node.scrollWidth > node.clientWidth + 1), false);
    if (width === 390) await page.screenshot({path:path.join(artifacts, 'sources-mobile.png')});
  }
  const source = fs.readFileSync(path.join(ui, 'annotations.js'), 'utf8');
  assert.doesNotMatch(source, /setInterval|setTimeout|fetch\(|XMLHttpRequest|sendBeacon|innerHTML|insertAdjacentHTML|localStorage/);
});

async function showSources(page) {
  await page.evaluate(() => {
    document.getElementById('portfolio-chart-dialog').close();
    document.querySelectorAll('.view').forEach(node => node.classList.toggle('active', node.dataset.view === 'research'));
    document.querySelectorAll('.research-tab-panel').forEach(node => {node.hidden = node.id !== 'research-inputs-panel';});
  });
}

test('2000 sources mount lazily in 10/20 batches and preserve loaded counts, expansion and visible focus', async t => {
  const page = await fixture(t);
  await showSources(page);
  const initial = await page.evaluate(() => {
    window.stressSources = Array.from({length:2000}, (_, index) => ({
      source:index < 1000 ? 'BBC News' : 'CNBC', title:`[测试数据] Article ${index}`,
      url:`https://www.${index < 1000 ? 'bbc.com' : 'cnbc.com'}/news/article-${index}`,
    }));
    const start = performance.now();
    StockAnnotations.renderSources(stressSources);
    return {milliseconds:performance.now() - start, nodes:document.getElementById('annotation-source-sites').querySelectorAll('*').length};
  });
  t.diagnostic(`2000 records: initial grouping ${initial.milliseconds.toFixed(1)} ms; ${initial.nodes} directory nodes`);
  assert.ok(initial.nodes < 100, 'Collapsed data must not create thousands of links or large DOM attributes');
  assert.equal(await page.locator('.stock-source-group a').count(), 0);
  assert.equal(await page.locator('.stock-source-group[open]').count(), 0);
  const bbc = page.locator('.stock-source-group[data-source-domain="bbc.com"]');
  const cnbc = page.locator('.stock-source-group[data-source-domain="cnbc.com"]');
  await bbc.locator('summary').click();
  await page.waitForFunction(() => document.querySelector('[data-source-domain="bbc.com"] ul').children.length === 10);
  await bbc.locator('.stock-source-more').focus();
  await page.keyboard.press('Enter');
  assert.equal(await bbc.locator('a').count(), 30);
  assert.equal(await bbc.locator('.stock-source-more').evaluate(node => node === document.activeElement), true);
  await page.keyboard.press('Enter');
  assert.equal(await bbc.locator('a').count(), 50);
  assert.equal(await cnbc.locator('a').count(), 0);
  await bbc.locator('a').nth(4).focus();
  const refreshed = await page.evaluate(() => {
    window.savedSourceFocus = document.activeElement;
    window.savedSourceGroup = savedSourceFocus.closest('details');
    const start = performance.now();
    for (let index = 0; index < 5; index++) {
      StockAnnotations.renderSources([...stressSources].reverse().map(item => ({...item, title:`${item.title} update ${index}`})));
    }
    return {milliseconds:performance.now() - start, sameFocus:document.activeElement === savedSourceFocus,
      sameGroup:savedSourceFocus.closest('details') === savedSourceGroup,
      focusVisible:savedSourceFocus.getClientRects().length > 0,
      nodes:document.getElementById('annotation-source-sites').querySelectorAll('*').length};
  });
  t.diagnostic(`Five changed 2000-record snapshots: ${refreshed.milliseconds.toFixed(1)} ms; ${refreshed.nodes} nodes`);
  assert.equal(refreshed.sameFocus, true);
  assert.equal(refreshed.sameGroup, true);
  assert.equal(refreshed.focusVisible, true);
  assert.equal(await bbc.evaluate(node => node.open), true);
  assert.equal(await cnbc.evaluate(node => node.open), false);
  assert.equal(await bbc.locator('a').count(), 51, 'Pin the focused article without mounting the preceding 950 records');
  assert.ok(refreshed.nodes < 260);
  await bbc.locator('summary').click();
  await page.waitForFunction(() => document.querySelector('[data-source-domain="bbc.com"] ul').children.length === 0);
  await page.evaluate(() => StockAnnotations.renderSources(stressSources));
  assert.equal(await bbc.evaluate(node => node.open), false);
  assert.equal(await bbc.locator('summary').evaluate(node => node === document.activeElement), true);
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelector('[data-source-domain="bbc.com"] ul').children.length === 50);
  await bbc.locator('a').nth(3).focus();
  await page.evaluate(() => {
    const removed = document.activeElement.href;
    StockAnnotations.renderSources(stressSources.filter(item => item.url !== removed));
  });
  assert.equal(await bbc.locator('summary').evaluate(node => node === document.activeElement), true, 'Removed links fall back to their visible summary');
  await page.evaluate(() => StockAnnotations.renderSources(stressSources.filter(item => item.source === 'CNBC')));
  assert.equal(await cnbc.locator('summary').evaluate(node => node === document.activeElement), true, 'Removed groups fall back to a surviving summary');
  await page.evaluate(() => StockAnnotations.renderSources([]));
  assert.equal(await page.locator('#annotation-source-sites h4').evaluate(node => node === document.activeElement), true);
});

test('directory updates preserve outside/reference focus and hide exhausted pagination safely', async t => {
  const page = await fixture(t);
  await showSources(page);
  await page.evaluate(() => {
    window.smallSources = Array.from({length:35}, (_, index) => ({source:'BBC News',title:`[测试数据] ${index}`,url:`https://www.bbc.com/news/test-${index}`}));
    StockAnnotations.renderSources(smallSources);
  });
  const group = page.locator('.stock-source-group');
  await group.locator('summary').click();
  // The <details> toggle event is dispatched as a queued task, so the first
  // 10-link batch (and the "load more" button) only mount after it runs.
  // Wait for that render before focusing the button: Playwright's focus()
  // performs no visibility wait, so focusing the still-hidden button is a
  // silent no-op, focus stays on the summary, and Enter then closes the
  // group instead of loading more. The 2000-source test already waits this way.
  await page.waitForFunction(() => document.querySelector('.stock-source-group ul').children.length === 10);
  const more = group.locator('.stock-source-more');
  // The details toggle event mounts the first page after the summary click.
  await more.waitFor({state:'visible'});
  assert.equal(await group.locator('a').count(), 10);
  await more.focus();
  assert.equal(await more.evaluate(node => node === document.activeElement), true);
  await page.keyboard.press('Enter');
  assert.equal(await group.locator('a').count(), 30);
  await page.keyboard.press('Enter');
  assert.equal(await group.locator('a').count(), 35);
  assert.equal(await more.isHidden(), true);
  assert.equal(await group.locator('summary').evaluate(node => node === document.activeElement), true);
  const reference = page.locator('.stock-reference-sites a').filter({hasText:'CNBC'});
  await reference.focus();
  await page.evaluate(() => StockAnnotations.renderSources([...smallSources].reverse()));
  assert.equal(await reference.evaluate(node => node === document.activeElement), true);
  const outside = page.locator('#research-kind');
  await outside.focus();
  await page.evaluate(() => StockAnnotations.renderSources(smallSources.slice(0, 4)));
  assert.equal(await outside.evaluate(node => node === document.activeElement), true);
  await page.evaluate(() => StockAnnotations.renderSources(smallSources));
  assert.equal(await group.locator('a').count(), 35, 'Keep the requested page capacity after a temporarily smaller snapshot');
  await page.screenshot({path:path.join(artifacts, 'sources-paginated-desktop.png')});
  await page.setViewportSize({width:390,height:844});
  await page.evaluate(() => StockAnnotations.renderSources(Array.from({length:1000}, (_, index) => ({
    source:'BBC News',title:`[测试数据] ${'LongArticle'.repeat(12)} ${index}`,url:`https://www.bbc.com/news/stress-${index}`,
  }))));
  assert.equal(await group.locator('a').count(), 50);
  assert.equal(await page.locator('#annotation-source-sites').evaluate(node => node.scrollWidth > node.clientWidth + 1), false);
  await group.locator('.stock-source-more').scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(artifacts, 'sources-paginated-mobile.png')});
});

test('policy references match backend publishers and Trump article links receive the same URL safeguards', async t => {
  const page = await fixture(t);
  const feeds = fs.readFileSync(path.join(ui, '../sources.py'), 'utf8');
  assert.match(feeds, /"BBC News", "https:\/\/feeds\.bbci\.co\.uk\//);
  assert.match(feeds, /"CNBC", "https:\/\/www\.cnbc\.com\//);
  assert.equal(await page.locator('.stock-reference-sites a').filter({hasText:'BBC News'}).getAttribute('href'), 'https://www.bbc.com/news');
  assert.equal(await page.locator('.stock-reference-sites a').filter({hasText:'CNBC'}).getAttribute('href'), 'https://www.cnbc.com/');
  assert.match(await page.locator('.stock-reference-sites li').filter({hasText:'白宫'}).textContent(), /手动核验.*不代表已接通自动采集/);
  await page.evaluate(() => renderTrumpPosts([
    {text:'[测试数据] BBC article',publisher:'BBC News',source_kind:'media_report',url:'https://www.bbc.co.uk/news/test-story'},
    {text:'[测试数据] CNBC article',publisher:'CNBC',source_kind:'media_report',url:'https://www.cnbc.com/test-story'},
    {text:'[测试数据] Credentials',source_kind:'media_report',url:'https://user:secret@www.whitehouse.gov/test'},
    {text:'[测试数据] Invalid',source_kind:'media_report',url:'javascript:alert(1)'},
  ], {source_mode:'public_rss'}));
  await page.waitForFunction(() => document.querySelectorAll('#trump-posts .stock-source-domain').length === 2);
  const links = page.locator('#trump-posts .trump-post-score a');
  assert.equal(await links.nth(0).locator('.stock-source-domain').textContent(), 'bbc.co.uk');
  assert.equal(await links.nth(1).locator('.stock-source-domain').textContent(), 'cnbc.com');
  assert.match(await links.nth(0).getAttribute('title'), /二手媒体/);
  assert.match(await links.nth(1).getAttribute('title'), /二手媒体/);
  assert.equal(await links.nth(2).getAttribute('href'), null);
  assert.equal(await links.nth(3).getAttribute('href'), null);
  await links.nth(0).evaluate(node => {node.href = 'https://www.whitehouse.gov/presidential-actions/test';});
  await page.waitForFunction(() => document.querySelector('#trump-posts .trump-post-score a').title.includes('官方政策 / 一手来源'));
  assert.equal(await links.nth(0).getAttribute('referrerpolicy'), 'no-referrer');
  await links.nth(0).evaluate(node => {node.href = 'javascript:alert(1)';});
  await page.waitForFunction(() => !document.querySelector('#trump-posts .trump-post-score a').hasAttribute('href'));
});

test('narrow Trump source actions keep domain captions to one line on desktop and mobile', async t => {
  const page = await fixture(t);
  const urls = ['https://www.cnbc.com/test-story', 'https://news.google.com/rss/articles/test', 'https://very-long-publisher-subdomain.example.com/test-story'];
  await page.evaluate(urls => {
    document.getElementById('portfolio-chart-dialog').close();
    document.querySelectorAll('.view').forEach(node => node.classList.toggle('active', node.dataset.view === 'social'));
    document.getElementById('social-trump-panel').hidden = false;
    renderTrumpPosts(urls.map((url, index) => ({text:`[测试数据] Policy article ${index}`,publisher:'测试来源',source_kind:'media_report',url})), {source_mode:'public_rss'});
  }, urls);
  await page.waitForFunction(() => document.querySelectorAll('#trump-posts .stock-source-domain').length === 3);
  for (const width of [1440,390]) {
    await page.setViewportSize({width,height:844});
    await page.locator('#trump-posts').scrollIntoViewIfNeeded();
    const metrics = await page.locator('#trump-posts .trump-post-score a').evaluateAll(links => links.map(link => {
      const caption = link.querySelector('.stock-source-domain');
      const a = link.getBoundingClientRect(), c = caption.getBoundingClientRect(), parent = link.parentElement.getBoundingClientRect();
      return {caption:caption.textContent, title:link.title, action:link.firstChild.textContent,
        width:a.width, parentWidth:parent.width, captionHeight:c.height, lineHeight:parseFloat(getComputedStyle(caption).lineHeight),
        within:c.left >= parent.left - 1 && c.right <= parent.right + 1, ellipsis:getComputedStyle(caption).textOverflow};
    }));
    assert.deepEqual(metrics.map(row => row.caption), ['cnbc.com','news.google.com','very-long-publisher-subdomain.example.com']);
    for (const row of metrics) {
      assert.equal(row.action, '查看媒体原文');
      assert.ok(row.width <= row.parentWidth + 1);
      assert.ok(row.captionHeight <= row.lineHeight + 1);
      assert.equal(row.within, true);
      assert.equal(row.ellipsis, 'ellipsis');
    }
    assert.match(metrics[0].title, /二手媒体/);
    assert.match(metrics[1].title, /聚合入口，发布方原文未解析/);
    await page.locator('#trump-posts').screenshot({path:path.join(artifacts, `source-actions-${width}.png`)});
  }
});

test('asset news judgments and times stay whole beside long publisher domains', async t => {
  const page = await fixture(t);
  const urls = ['https://www.proactiveinvestors.com/test-story', 'https://very-long-publisher-subdomain.example.com/test-story', 'https://www.reuters.com/test-story'];
  await page.evaluate(urls => {
    document.getElementById('portfolio-chart-dialog').close();
    document.querySelectorAll('.view').forEach(node => node.classList.toggle('active', node.dataset.view === 'assets'));
    renderAssetNewsColumns(['GOLD', 'BTC', 'OIL', 'US5Y'].flatMap(asset => urls.map((url, index) => ({
      asset, url, title:'[测试数据] 宏观政策变化与市场观察', summary:'关联证据尚不充分，方向需要进一步确认。',
      source:'测试媒体来源', channels:['公开新闻'], published_at:'2026-10-22T14:00:00Z',
      probability_eligible:index !== 0, direction:['neutral', 'bullish', 'bearish'][index], impact_score:[0, 0.45, -0.45][index],
    }))));
  }, urls);
  await page.waitForFunction(() => document.querySelectorAll('.asset-monitor-four .stock-source-domain').length === 12);
  for (const width of [1920, 1440, 1024, 900, 768, 600, 390, 320]) {
    await page.setViewportSize({width, height:1000});
    const rows = await page.locator('.asset-monitor-four .asset-news-row').evaluateAll(nodes => nodes.map(row => {
      const impact = row.querySelector('.asset-news-impact');
      const link = row.querySelector('.asset-news-link');
      const bounds = row.getBoundingClientRect(), action = link.getBoundingClientRect(), signal = impact.getBoundingClientRect();
      const whole = [...impact.children].every(node => {
        const range = document.createRange(); range.selectNodeContents(node);
        const rects = [...range.getClientRects()];
        return rects.length > 0 && rects.every(rect => Math.abs(rect.top - rects[0].top) < 2);
      });
      return {text:impact.textContent, whole, href:link.getAttribute('href'), title:link.title,
        within:action.left >= bounds.left && action.right <= bounds.right + 1 && signal.right <= bounds.right + 1,
        separate:action.top >= signal.bottom - 1 || action.left >= signal.right - 1,
        overflow:row.scrollWidth > row.clientWidth + 1,
        domain:link.querySelector('.stock-source-domain').textContent};
    }));
    assert.equal(rows.length, 12);
    assert.match(rows[0].text, /观察 · 方向待确认/);
    for (const [index, row] of rows.entries()) {
      assert.ok(row.whole, `Signal or time wrapped character-by-character at ${width}px: ${row.text}`);
      assert.ok(row.within && row.separate && !row.overflow, `Footer overflow or collision at ${width}px: ${JSON.stringify(row)}`);
      assert.equal(row.href, urls[index % urls.length]);
      assert.ok(row.title.includes(row.href), 'Full source URL remains available');
      assert.equal(row.domain, new URL(row.href).hostname.replace(/^www\./, ''));
    }
    const columns = await page.locator('.asset-monitor-four').evaluate(node => getComputedStyle(node).gridTemplateColumns.split(' ').length);
    assert.equal(columns, width > 1100 ? 4 : width > 540 ? 2 : 1, `Asset columns at ${width}px`);
    if ([1440, 1024, 390].includes(width)) {
      await page.locator('#asset-news-gold').scrollIntoViewIfNeeded();
      await page.locator('#asset-news-gold').screenshot({path:path.join(artifacts, `asset-news-${width}.png`)});
    }
  }
});

test('source group headings identify aggregate platforms or domains, never the first publisher', async t => {
  const page = await fixture(t);
  await showSources(page);
  await page.evaluate(() => {
    window.mixedPublisherSources = [
      ...Array.from({length:160}, (_, index) => ({source:index % 2 ? '另一媒体' : 'DoNews',title:`[测试数据] Google ${index}`,url:`https://news.google.com/rss/articles/${index}`})),
      {source:'DoNews',title:'[测试数据] Bing 1',url:'https://www.bing.com/news/search?q=one'},
      {source:'另一媒体',title:'[测试数据] Bing 2',url:'https://www.bing.com/news/search?q=two'},
      {source:'发布方甲',title:'[测试数据] Yahoo 1',url:'https://finance.yahoo.com/news/one'},
      {source:'发布方乙',title:'[测试数据] Yahoo 2',url:'https://finance.yahoo.com/news/two'},
    ];
    StockAnnotations.renderSources(mixedPublisherSources);
  });
  const summary = domain => page.locator(`.stock-source-group[data-source-domain="${domain}"] > summary`);
  assert.equal(await summary('news.google.com').textContent(), 'Google 新闻聚合 · news.google.com · 160 条');
  assert.equal(await summary('bing.com').textContent(), 'Bing 新闻聚合 · bing.com · 2 条');
  assert.equal(await summary('finance.yahoo.com').textContent(), 'finance.yahoo.com · 2 条');
  await summary('news.google.com').click();
  await page.waitForFunction(() => document.querySelector('[data-source-domain="news.google.com"] small'));
  assert.match(await page.locator('[data-source-domain="news.google.com"] small').first().textContent(), /^DoNews/);
  await page.evaluate(() => StockAnnotations.renderSources([...mixedPublisherSources].reverse()));
  assert.equal(await summary('news.google.com').textContent(), 'Google 新闻聚合 · news.google.com · 160 条');
  assert.equal(await summary('bing.com').textContent(), 'Bing 新闻聚合 · bing.com · 2 条');
  assert.equal(await summary('finance.yahoo.com').textContent(), 'finance.yahoo.com · 2 条');
});
