const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const path = require('node:path');

// Run against the local application; screenshots stay in the local data folder.
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const errors = [];
    const navigate=async view=>{const button=page.locator(`.nav-item[data-view-target="${view}"]`);if(!await button.isVisible())await page.locator('#nav-market summary').click();await button.click();};
    page.on('pageerror', error => errors.push(error.message));
    await page.goto('http://127.0.0.1:8765/');
    await page.waitForFunction(() => document.querySelector('#connection-message').textContent.includes('已连接'), null, { timeout: 90000 });
    await page.locator('#overview-news .news-row').first().waitFor();
    const stable = await page.evaluate(() => {
      const container = document.querySelector('#overview-news');
      const row = container.firstElementChild;
      row.focus();
      renderOverview();
      return container.firstElementChild === row && document.activeElement === row;
    });
    assert.equal(stable, true, 'unchanged news should preserve its node and keyboard focus');
    await page.screenshot({ path: path.resolve('data/ui-after-desktop.png') });
    await navigate('feed');
    await page.selectOption('#news-sort', 'strength');
    assert.equal(await page.evaluate(() => {
      const scores = [...document.querySelectorAll('#all-news .score-value')].map(node => Math.abs(Number(node.textContent)));
      return scores.every((score, i) => i === 0 || scores[i - 1] >= score);
    }), true, 'news must sort by absolute score');
    await page.selectOption('#market-filter', 'US');
    assert.equal(await page.locator('#all-news .market-badge').evaluateAll(nodes => nodes.every(node => node.textContent.startsWith('美股'))), true);
    await page.selectOption('#market-filter', 'all');
    await page.screenshot({ path: path.resolve('data/ui-after-feed.png') });
    await page.evaluate(() => {
      const select = document.querySelector('#manual-watch-select');
      if (select.options.length > 1) select.selectedIndex = 1;
      const value = select.value;
      renderManualWatchlist(state.dashboard);
      if (select.value !== value) throw new Error('manual selection was reset');
    });
    await page.route('**/api/dashboard', route => route.fulfill({ status: 503, contentType: 'application/json', body: '{"error":"test outage"}' }));
    // A real automatic poll may already be in flight and shared by api().
    await page.waitForFunction(() => !pendingGetRequests.has('/api/dashboard'), null, { timeout: 60000 });
    await page.evaluate(() => refreshDashboard({ silent: true }));
    assert.equal(await page.locator('#connection-retry').isVisible(), true);
    assert.ok(await page.locator('#all-news .news-row').count() > 0, 'outage should retain previous news');
    await page.unroute('**/api/dashboard');
    await page.waitForFunction(() => !pendingGetRequests.has('/api/dashboard'), null, { timeout: 60000 });
    await page.locator('#connection-retry').click();
    await page.waitForFunction(() => document.querySelector('#connection-retry').hidden, null, { timeout: 60000 });
    for (const [width, height] of [[1440, 1000], [1024, 768], [390, 844]]) {
      await page.setViewportSize({ width, height });
      for (const view of ['overview', 'feed', 'portfolio', 'assets', 'social']) {
        await navigate(view);
        const overflow = await page.evaluate(() => {
          const view = document.querySelector('.view.active');
          return { document: document.documentElement.scrollWidth > innerWidth + 1, view: view.scrollWidth > view.clientWidth + 1 };
        });
        assert.deepEqual(overflow, { document: false, view: false }, `${view} should fit ${width}px`);
        if (view === 'assets') {
          await page.waitForFunction(() => state.assets?.assets?.length > 0, null, { timeout: 60000 });
          const charts = await page.evaluate(() => (state.assets.assets || []).filter(item => item.chart?.length > 1).map(item => {
            const canvas = document.querySelector(`#asset-price-${item.key.toLowerCase()} canvas`);
            return Array.from(canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data).some((value, index) => index % 4 === 3 && value > 0);
          }));
          assert.equal(charts.every(Boolean), true, 'available asset charts must draw pixels');
          if ([1440, 390].includes(width)) await page.screenshot({ path: path.resolve(`data/ui-after-assets-${width}.png`) });
        }
        if (width === 390 && view === 'feed') {
          assert.equal(await page.locator('#all-news .news-inline-time').first().isVisible(), true);
          await page.screenshot({ path: path.resolve('data/ui-after-mobile.png'), fullPage: false });
        }
      }
    }
    assert.deepEqual(errors, [], 'browser should not report JavaScript errors');
    console.log('PASS: news sorting/filtering, stable focus, manual selection, outage/recovery and 15 responsive view checks');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
