const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ui = path.resolve(__dirname, '../src/quant_news_monitor/ui');
const app = fs.readFileSync(path.join(ui, 'app.js'), 'utf8');
const clockFunction = app.slice(app.indexOf('const CLOCK_ZONE_KEY'), app.indexOf('async function init()'));

test('header clock stays in the identity group and the brand sits at the top right', () => {
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  const header = html.slice(html.indexOf('<header class="topbar">'), html.indexOf('</header>'));
  assert.match(header, /<div class="window-identity">[\s\S]*<time id="header-clock"/);
  assert.ok(header.indexOf('class="brand"') > header.indexOf('class="topbar-actions"'));
  assert.match(fs.readFileSync(path.join(ui, 'styles.css'), 'utf8'), /\.topbar > \.brand \{ grid-column: 4;/);
  assert.match(fs.readFileSync(path.join(ui, 'styles.css'), 'utf8'), /\.topbar:has\(#clock-zone-menu:not\(\[hidden\]\)\) \{ z-index: 1400; \}/);
  assert.equal([...html.matchAll(/id="header-clock"/g)].length, 1);
  assert.doesNotMatch(html, /id="local-clock"|id="runtime-strip"/);
  assert.equal([...app.matchAll(/setInterval\(updateClock, 1000\)/g)].length, 1);
});

test('clock explicitly uses UTC+8 across midnight and year changes', () => {
  const originalZone = process.env.TZ;
  process.env.TZ = 'America/Los_Angeles';
  try {
    for (const [iso, expected] of [
      ['2026-10-25T15:59:59Z', '23:59:59'],
      ['2026-10-25T16:00:00Z', '00:00:00'],
      ['2026-12-31T16:00:01Z', '00:00:01'],
    ]) {
      const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
      const nodes = Object.fromEntries([...html.matchAll(/id="(header-clock|clock-[^"]+)"/g)]
        .map(([, id]) => [id, {setAttribute(name, value) { this[name] = value; }}]));
      const context = vm.createContext({Intl, Date: class extends Date {constructor(){super(iso);}},
        document: {getElementById: id => nodes[id]}});
      vm.runInContext(`${clockFunction}\nupdateClock();`, context);
      assert.equal(nodes['clock-hm'].textContent + nodes['clock-seconds'].textContent, expected);
      assert.equal(nodes['clock-zone'].textContent, 'UTC+8');
      assert.equal(nodes['header-clock']['aria-label'], `北京时间 ${expected} UTC+8`);
      const [h,m,s] = expected.split(':').map(Number);
      assert.equal(nodes['clock-hour-hand'].transform, `rotate(${(h % 12) * 30 + m / 2 + s / 120})`);
      assert.equal(nodes['clock-minute-hand'].transform, `rotate(${m * 6 + s / 10})`);
      assert.equal(nodes['clock-second-hand'].transform, `rotate(${s * 6})`);
      assert.equal(nodes['header-clock'].dateTime, new Date(iso).toISOString());
    }
  } finally {
    if (originalZone === undefined) delete process.env.TZ;
    else process.env.TZ = originalZone;
  }
});

test('clock zone button switches the header clock and remembers the choice', () => {
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  assert.match(html, /id="clock-zone"[^>]*>UTC\+8<\/button>/);
  assert.match(html, /id="clock-zone-menu"/);
  const nodes = Object.fromEntries(['header-clock', 'clock-hm', 'clock-seconds', 'clock-hour-hand', 'clock-minute-hand', 'clock-second-hand', 'clock-zone', 'clock-zone-menu']
    .map(id => [id, {hidden: true, dataset: {}, setAttribute(name, value) { this[name] = value; }, append() {}, replaceChildren() {}, addEventListener() {}, closest() { return null; }}]));
  const stored = {};
  const context = vm.createContext({
    Intl,
    Date: class extends Date { constructor() { super('2026-12-31T16:00:00Z'); } },
    document: {
      getElementById: id => nodes[id],
      createElement: () => ({dataset: {}, setAttribute() {}, append() {}}),
      createTextNode: text => ({text}),
      addEventListener() {},
    },
    window: {localStorage: {getItem: key => stored[key] || null, setItem: (key, value) => { stored[key] = value; }}},
  });
  vm.runInContext(`${clockFunction}\nsetClockZone('America/New_York');`, context);
  assert.equal(nodes['clock-hm'].textContent + nodes['clock-seconds'].textContent, '11:00:00');
  assert.equal(nodes['clock-zone'].textContent, 'UTC-5');
  assert.equal(nodes['header-clock']['aria-label'], '美东时间 11:00:00 UTC-5');
  assert.equal(stored['stock.headerClockZone'], 'America/New_York');
});
