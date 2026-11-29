// Pass the URL printed by research_ui_fixture.py; never use the production profile.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

(async () => {
  const url = new URL(process.argv[2]);
  assert.equal(url.hostname, '127.0.0.1');
  assert.notEqual(url.port, '8765');
  const output = path.resolve('.qa-runtime/holdings-actions-20261029');
  fs.mkdirSync(output, {recursive:true});
  const browser = await chromium.launch({channel:'msedge', headless:true});
  const errors = [], report = [];
  try {
    const page = await browser.newPage({viewport:{width:1440, height:900}});
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(url.href);
    await page.waitForFunction(() => typeof state !== 'undefined' && Boolean(state.dashboard));
    await page.evaluate(async () => {
      for (const [symbol, name] of [['515000','科技ETF华宝'], ['512480','半导体ETF国联安'], ['515230','软件ETF国泰']]) {
        await api('/api/portfolio/positions', {method:'POST', body:{market:'CN', symbol, name, quantity:10, average_cost:1, currency:'CNY'}});
      }
      await refreshDashboard();
    });
    await page.locator('.nav-item[data-view-target="portfolio"]').click();
    await page.locator('.portfolio-book-open').click();
    const first = page.locator('.portfolio-position-row').first();
    await first.waitFor({state:'visible'});
    for (const [width, height] of [[1440,900], [390,844], [320,740]]) {
      await page.setViewportSize({width, height});
      await first.evaluate(row => row.scrollIntoView({block:'center'}));
      const rows = await page.locator('.portfolio-position-row').evaluateAll(nodes => nodes.map(row => {
        const buttons = [...row.querySelectorAll('.portfolio-actions button')];
        const counts = {};
        for (const button of buttons) {
          const box = button.getBoundingClientRect();
          counts[box.top] = (counts[box.top] || 0) + 1;
        }
        return {rows:Object.values(counts), text:row.querySelector('.instrument-brief').innerText,
          overflow:row.scrollWidth > row.clientWidth + 1,
          accessible:buttons.every(button => button.title && button.getAttribute('aria-label')),
          withinViewport:buttons.every(button => { const box=button.getBoundingClientRect(); return box.left>=0 && box.right<=innerWidth; })};
      }));
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      for (const row of rows) {
        assert.deepEqual(row.rows, [3,2]);
        assert.equal(row.overflow, false);
        assert.ok(row.accessible && row.withinViewport);
        assert.match(row.text, /^侧重：/);
        assert.doesNotMatch(row.text, /待核实/);
      }
      await page.screenshot({path:path.join(output, `edge-${width}.png`)});
      report.push({width, rows, screenshot:`edge-${width}.png`});
    }
    await page.setViewportSize({width:390, height:844});
    await first.locator('.portfolio-risk-control').click();
    await page.waitForFunction(() => document.getElementById('position-risk-dialog').open);
    assert.equal(await page.locator('#position-risk-form [name="symbol"]').inputValue(), '515000.SS');
    await page.getByRole('button', {name:'关闭警戒线设置', exact:true}).click();
    await first.locator('.portfolio-research-control').click();
    await page.locator('#strategy-editor').waitFor({state:'visible'});
    assert.equal(await page.locator('#strategy-editor [name="target"]').inputValue(), 'CN:515000.SS');
    assert.deepEqual(errors, []);
    fs.writeFileSync(path.join(output, 'edge-verification.json'), JSON.stringify({passed:true, report, riskEditor:true, researchEditor:true, errors}, null, 2));
    console.log('PASS: 1440/390/320 layouts, ETF briefs, five accessible icons, risk and research editors; no page errors');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode=1; });
