// Sidebar navigation redesign acceptance.
// Run with: NODE_PATH=<testbed>/node_modules node --test tests/test_sidebar_nav.cjs
// Serves the real ui/ directory (scripts stripped from the HTML, app.js added
// back so data-ui-icon spans resolve to SVG), then asserts the 7 top-level
// nav items, the new icons, the purple active state and a rendered screenshot.
const {test, before, after} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const http = require('node:http');
const {chromium} = require('playwright-core');

const ui = path.resolve(__dirname, '../src/quant_news_monitor/ui');
const artifacts = fs.mkdtempSync(path.join(os.tmpdir(), 'stock-sidebar-nav-qa-'));
let server, browser, base;

const executablePath = fs.existsSync(path.join(os.homedir(), '.cache/ms-playwright/chromium-1187/chrome-linux/chrome'))
  ? path.join(os.homedir(), '.cache/ms-playwright/chromium-1187/chrome-linux/chrome')
  : undefined;

before(async () => {
  server = http.createServer((request, response) => {
    const name = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
    const file = path.resolve(ui, `.${name === '/' ? '/index.html' : name}`);
    if (!file.startsWith(ui + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      response.writeHead(404).end(); return;
    }
    const types = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png'};
    response.setHeader('Content-Type', types[path.extname(file)] || 'application/octet-stream');
    // Exercise the real markup/CSS without starting polling or requesting private APIs.
    response.end(path.extname(file) === '.html' ? fs.readFileSync(file, 'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '') : fs.readFileSync(file));
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  base = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch({executablePath, headless: true, args: ['--no-sandbox']});
});

after(async () => {
  await browser?.close();
  if (server) await new Promise(resolve => server.close(resolve));
  console.log(`Sidebar screenshots: ${artifacts}`);
});

async function fixture(t, viewport = {width: 1440, height: 1000}) {
  const context = await browser.newContext({viewport});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  t.after(async () => {
    await context.close();
    assert.deepEqual(errors, [], 'No browser errors');
  });
  await page.goto(base);
  await page.addScriptTag({path: path.join(ui, 'app.js')});
  // app.js wires its icon replacement inside bindControls (DOMContentLoaded),
  // which has already fired by the time the script is added here, so run the
  // same replacement directly — exactly the line bindControls uses.
  await page.evaluate(() => {
    document.querySelectorAll('[data-ui-icon]').forEach(node => node.replaceChildren(uiIcon(node.dataset.uiIcon)));
  });
  // Freeze transitions so computed colours are the settled values, not
  // mid-transition blends.
  await page.addStyleTag({content: '*{transition: none !important}'});
  await page.waitForFunction(() => document.querySelectorAll('.nav-icon svg.ui-icon').length >= 7);
  return page;
}

const TOP_LEVEL = ['总览', '组合列表', '市场监测', '研究复盘', '回测系统', '期权学习', '设置'];

test('top-level nav keeps order, labels and dropdown structure', async (t) => {
  const page = await fixture(t);
  const labels = await page.$$eval('.nav-list > .nav-item, .nav-list > .nav-market > summary.nav-item',
    nodes => nodes.map(n => n.textContent.trim()));
  assert.deepEqual(labels, TOP_LEVEL);
  // The three groups keep their sublists and disclosure chevrons.
  for (const id of ['nav-market', 'nav-research', 'nav-backtest']) {
    const group = page.locator(`#${id}`);
    assert.equal(await group.locator('.nav-sublist .nav-item').count() > 0, true, `${id} keeps sub-items`);
    assert.equal(await group.locator('summary .nav-disclosure svg.ui-icon').count(), 1, `${id} has a chevron`);
    const href = await group.locator('summary .nav-disclosure svg use').getAttribute('href');
    assert.equal(href, '/icons.svg#chevron-down');
  }
});

test('nav icons are distinct, modern weight, and resolve to symbols', async (t) => {
  const page = await fixture(t);
  const icons = await page.$$eval('.nav-list > .nav-item .nav-icon, .nav-list > .nav-market > summary .nav-icon',
    nodes => nodes.map(n => n.dataset.uiIcon));
  assert.deepEqual(icons, ['house', 'wallet', 'chart-no-axes-combined', 'notebook-pen', 'activity', 'graduation-cap', 'settings']);
  // 研究复盘 and 期权学习 no longer share the same icon.
  assert.notEqual(icons[3], icons[5]);
  // Every referenced symbol exists in icons.svg.
  const svg = fs.readFileSync(path.join(ui, 'icons.svg'), 'utf8');
  for (const name of icons.concat(['chevron-down'])) {
    assert.ok(svg.includes(`id="${name}"`), `icons.svg defines ${name}`);
  }
  // Icons render as 20px SVGs with the heavier 2.2 stroke inside a 32px tile.
  const box = await page.locator('.nav-list > .nav-item .nav-icon').first().boundingBox();
  assert.equal(Math.round(box.width), 32);
  const stroke = await page.$eval('.nav-list > .nav-item .nav-icon svg.ui-icon',
    el => getComputedStyle(el).strokeWidth);
  assert.equal(stroke, '2.2px');
});

test('active nav uses the purple accent, not only colour', async (t) => {
  const page = await fixture(t);
  // aria-current is set by setView at runtime, not in the static markup.
  await page.evaluate(() => setView('overview'));
  const active = page.locator('.nav-list > .nav-item.active').first();
  assert.equal(await active.textContent().then(s => s.trim()), '总览');
  assert.equal(await active.getAttribute('aria-current'), 'page');
  const style = await active.evaluate(el => {
    const cs = getComputedStyle(el);
    return {background: cs.backgroundColor, color: cs.color, fontWeight: cs.fontWeight, boxShadow: cs.boxShadow};
  });
  assert.equal(style.background, 'rgb(239, 233, 253)'); // --nav-accent-soft
  assert.equal(style.color, 'rgb(91, 33, 182)'); // --nav-accent-strong
  assert.equal(style.fontWeight, '700');
  assert.ok(style.boxShadow.includes('109, 40, 217'), 'active has the purple left indicator bar');
  // Hover state is a purple tint, not the old grey surface.
  const other = page.locator('.nav-list > .nav-item[data-view-target="portfolio"]');
  await other.hover();
  const hoverBg = await other.evaluate(el => getComputedStyle(el).backgroundColor);
  assert.equal(hoverBg, 'rgb(246, 242, 254)'); // --nav-accent-hover
  // Screenshot the sidebar for visual review.
  await page.locator('.sidebar').screenshot({path: path.join(artifacts, 'sidebar-after.png')});
});

test('group with the current view is marked, not only coloured', async (t) => {
  const page = await fixture(t);
  await page.evaluate(() => setView('indices'));
  const summary = page.locator('#nav-market > summary');
  assert.ok(await summary.evaluate(el => el.classList.contains('has-current')));
  const style = await summary.evaluate(el => {
    const cs = getComputedStyle(el);
    return {background: cs.backgroundColor, color: cs.color, boxShadow: cs.boxShadow};
  });
  assert.equal(style.background, 'rgb(239, 233, 253)');
  assert.ok(style.boxShadow.includes('109, 40, 217'));
});
