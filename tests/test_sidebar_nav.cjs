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
  // Wire the icon-rail behaviour (expand toggle, flyout close-on-outside)
  // the same way bindControls does in the real app.
  await page.evaluate(() => bindNavRail());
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
    nodes => nodes.map(n => n.querySelector(':scope > span:nth-child(2)').textContent.trim()));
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
  // Icons render as 20px SVGs with the heavier 2.2 stroke inside a 32px
  // transparent container — no inner tile behind the glyph.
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
  assert.equal(await active.evaluate(el => el.querySelector(':scope > span:nth-child(2)').textContent.trim()), '总览');
  assert.equal(await active.getAttribute('aria-current'), 'page');
  const style = await active.evaluate(el => {
    const cs = getComputedStyle(el);
    return {background: cs.backgroundColor, color: cs.color, fontWeight: cs.fontWeight, fontSize: cs.fontSize, boxShadow: cs.boxShadow, backdropFilter: cs.backdropFilter};
  });
  assert.equal(style.background, 'rgba(109, 40, 217, 0.16)'); // --nav-glass-active (purple glass)
  assert.equal(style.color, 'rgb(91, 33, 182)'); // --nav-accent-strong
  assert.equal(style.fontWeight, '600'); // font restored to pre-PR #13: no bold to mark active
  assert.equal(style.fontSize, '13px'); // font restored to pre-PR #13 (was 14px in PR #13)
  assert.ok(style.backdropFilter.includes('blur(14px)'), 'active button is frosted glass');
  assert.ok(style.boxShadow.includes('109, 40, 217'), 'active has the purple left indicator bar');
  // No inner tile behind the icon: the glyph sits directly on the button,
  // so the .nav-icon container itself stays transparent even when active.
  const iconBg = await active.evaluate(el => getComputedStyle(el.querySelector('.nav-icon')).backgroundColor);
  assert.equal(iconBg, 'rgba(0, 0, 0, 0)');
  // Hover state brightens the glass, not the old grey surface.
  const other = page.locator('.nav-list > .nav-item[data-view-target="portfolio"]');
  await other.hover();
  const hoverBg = await other.evaluate(el => getComputedStyle(el).backgroundColor);
  assert.equal(hoverBg, 'rgba(255, 255, 255, 0.68)'); // --nav-glass-hover
  // Hovering also leaves no inner tile behind the icon.
  const hoverIconBg = await other.evaluate(el => getComputedStyle(el.querySelector('.nav-icon')).backgroundColor);
  assert.equal(hoverIconBg, 'rgba(0, 0, 0, 0)');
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
    return {background: cs.backgroundColor, color: cs.color, fontWeight: cs.fontWeight, boxShadow: cs.boxShadow};
  });
  assert.equal(style.background, 'rgba(109, 40, 217, 0.16)'); // --nav-glass-active
  assert.equal(style.fontWeight, '600'); // no bold for the current group either
  assert.ok(style.boxShadow.includes('109, 40, 217'));
});

test('nav fonts are Kaiti at pre-PR #13 sizes', async (t) => {
  const page = await fixture(t);
  const top = await page.locator('.nav-list > .nav-item').first().evaluate(el => {
    const cs = getComputedStyle(el);
    return {fontSize: cs.fontSize, fontWeight: cs.fontWeight, fontFamily: cs.fontFamily};
  });
  assert.equal(top.fontSize, '13px');
  assert.equal(top.fontWeight, '600');
  // Sidebar nav only: Kaiti first (macOS Kaiti SC, Windows KaiTi), serif fallback.
  assert.equal(top.fontFamily, '"Kaiti SC", KaiTi, STKaiti, serif'); // Chromium drops quotes on single-word names
  const sub = await page.locator('.nav-sublist .nav-item').first().evaluate(el => {
    const cs = getComputedStyle(el);
    return {fontSize: cs.fontSize, fontFamily: cs.fontFamily};
  });
  assert.equal(sub.fontSize, '12px');
  assert.equal(sub.fontFamily, '"Kaiti SC", KaiTi, STKaiti, serif');
  // The rest of the app keeps the old font: body still inherits --font-ui.
  const bodyFamily = await page.evaluate(() => getComputedStyle(document.body).fontFamily);
  assert.ok(bodyFamily.startsWith('"Times New Roman"'), `body keeps --font-ui, got ${bodyFamily}`);
  assert.notEqual(bodyFamily, top.fontFamily);
  // Fallback exists for environments without backdrop-filter: the base rule
  // (outside @supports) is near-opaque, and the glass override is gated.
  const css = fs.readFileSync(path.join(ui, 'styles.css'), 'utf8');
  assert.ok(css.includes('@supports ((backdrop-filter: blur(12px))'));
  assert.ok(css.includes('background: rgba(255, 255, 255, .88)'), 'fallback base is near-opaque');
  const navCss = css.slice(css.indexOf('.nav-item {'), css.indexOf('.status-dot {'));
  assert.ok(!navCss.includes('font-weight: 700'), 'no bold weight in nav rules');
  // The Kaiti stack is defined once as --font-nav and used only by nav rules:
  // .nav-item labels and the rail tooltip (.nav-tip) — nowhere else in the app.
  assert.ok(css.includes('--font-nav: "Kaiti SC", "KaiTi", "STKaiti", serif;'));
  assert.equal((css.match(/var\(--font-nav\)/g) || []).length, 2, '--font-nav is used by .nav-item and .nav-tip only');
});

test('rail is 72px wide with icons only by default', async (t) => {
  const page = await fixture(t);
  const shell = await page.locator('.app-shell').evaluate(el => getComputedStyle(el).gridTemplateColumns);
  assert.ok(shell.startsWith('72px '), `rail column is 72px, got ${shell}`); // narrow icon rail, not the 224px labelled sidebar
  const item = page.locator('.nav-list > .nav-item').first();
  const box = await item.boundingBox();
  assert.equal(Math.round(box.width), 48);
  assert.equal(Math.round(box.height), 48);
  // Labels are hidden in the rail; the tooltip carries the name instead.
  const labelDisplay = await item.evaluate(el => getComputedStyle(el.querySelector(':scope > span:nth-child(2)')).display);
  assert.equal(labelDisplay, 'none');
  const tipDisplay = await item.evaluate(el => getComputedStyle(el.querySelector('.nav-tip')).display);
  assert.equal(tipDisplay, 'none');
  // The CNN gauge is hidden in the rail (it returns with the expanded sidebar).
  assert.equal(await page.locator('#cnn-gauge').evaluate(el => getComputedStyle(el).display), 'none');
});

test('hovering a rail icon shows its Kaiti tooltip', async (t) => {
  const page = await fixture(t);
  const item = page.locator('.nav-list > .nav-item[data-view-target="portfolio"]');
  await item.hover();
  const tip = item.locator('.nav-tip');
  await page.waitForFunction(() => getComputedStyle(document.querySelector('.nav-list > .nav-item[data-view-target="portfolio"] .nav-tip')).display === 'block');
  assert.equal(await tip.textContent(), '组合列表');
  const style = await tip.evaluate(el => {
    const cs = getComputedStyle(el);
    return {fontFamily: cs.fontFamily, fontSize: cs.fontSize, fontWeight: cs.fontWeight, opacity: cs.opacity};
  });
  assert.equal(style.fontFamily, '"Kaiti SC", KaiTi, STKaiti, serif');
  assert.equal(style.fontSize, '13px');
  assert.equal(style.fontWeight, '600');
  assert.equal(style.opacity, '1');
});

test('group opens as a 208px flyout and closes on outside click', async (t) => {
  const page = await fixture(t);
  const summary = page.locator('#nav-market > summary');
  await summary.click();
  const group = page.locator('#nav-market');
  assert.equal(await group.evaluate(el => el.open), true);
  const flyout = page.locator('#nav-market > .nav-sublist');
  const box = await flyout.boundingBox();
  assert.equal(Math.round(box.width), 208);
  const rail = await page.locator('.sidebar').boundingBox();
  assert.ok(box.x >= rail.x + rail.width - 2, 'flyout sits to the right of the rail');
  assert.equal(await flyout.locator('.nav-item').count(), 6);
  const subStyle = await flyout.locator('.nav-item').first().evaluate(el => {
    const cs = getComputedStyle(el);
    return {fontSize: cs.fontSize, fontFamily: cs.fontFamily};
  });
  assert.equal(subStyle.fontSize, '12px'); // pre-PR #13 sub-item size, Kaiti
  assert.equal(subStyle.fontFamily, '"Kaiti SC", KaiTi, STKaiti, serif');
  // Clicking outside the sidebar closes the flyout (Escape does too).
  await page.mouse.click(700, 500);
  assert.equal(await group.evaluate(el => el.open), false);
  await summary.click();
  assert.equal(await group.evaluate(el => el.open), true);
  await page.keyboard.press('Escape');
  assert.equal(await group.evaluate(el => el.open), false);
});

test('selecting a flyout item marks the group and closes the flyout', async (t) => {
  const page = await fixture(t);
  await page.locator('#nav-market > summary').click();
  assert.equal(await page.locator('#nav-market').evaluate(el => el.open), true);
  await page.evaluate(() => setView('signals'));
  assert.equal(await page.locator('#nav-market').evaluate(el => el.open), false);
  assert.ok(await page.locator('#nav-market > summary').evaluate(el => el.classList.contains('has-current')));
});

test('hamburger expands to the labelled 224px sidebar and back', async (t) => {
  const page = await fixture(t);
  const toggle = page.locator('#nav-expand-toggle');
  assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
  await toggle.click();
  assert.equal(await toggle.getAttribute('aria-expanded'), 'true');
  const shell = await page.locator('.app-shell').evaluate(el => getComputedStyle(el).gridTemplateColumns);
  assert.ok(shell.startsWith('224px '), `expanded column is 224px, got ${shell}`);
  const item = page.locator('.nav-list > .nav-item').first();
  const labelDisplay = await item.evaluate(el => getComputedStyle(el.querySelector(':scope > span:nth-child(2)')).display);
  assert.notEqual(labelDisplay, 'none'); // flex items blockify, so only visibility matters
  const box = await item.boundingBox();
  assert.ok(box.width > 150, 'expanded item spans the wide sidebar');
  assert.equal(await page.evaluate(() => localStorage.getItem('quantify.nav.expanded')), '1');
  assert.notEqual(await page.locator('#cnn-gauge').evaluate(el => getComputedStyle(el).display), 'none');
  await toggle.click();
  assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
  const shell2 = await page.locator('.app-shell').evaluate(el => getComputedStyle(el).gridTemplateColumns);
  assert.ok(shell2.startsWith('72px '), `collapsed back to 72px, got ${shell2}`);
});
