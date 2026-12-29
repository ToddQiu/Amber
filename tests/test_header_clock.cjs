const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ui = path.resolve(__dirname, '../src/quant_news_monitor/ui');
const app = fs.readFileSync(path.join(ui, 'app.js'), 'utf8');
const clockFunction = app.slice(app.indexOf('const clockFormatter'), app.indexOf('async function init()'));

test('header clock sits beside brand and reuses the existing one-second timer', () => {
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  assert.match(html, /<svg class="brand" role="img" aria-label="STock"[^>]*>[\s\S]*?<\/svg>\s*<time id="header-clock"/);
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
        window: {matchMedia: () => ({matches: false})},
        document: {visibilityState: 'visible', getElementById: id => nodes[id]}});
      vm.runInContext(`${clockFunction}\nupdateClock();`, context);
      assert.equal(nodes['clock-hm'].textContent + nodes['clock-seconds'].textContent, expected);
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

test('clock skips hidden and compact layouts and resumes when visible', () => {
  let compact = false;
  const document = {visibilityState: 'hidden', getElementById: () => { throw Error('invisible clock updated'); }};
  const context = vm.createContext({document, window: {matchMedia: () => ({matches: compact})}});
  vm.runInContext(clockFunction, context);
  context.updateClock();
  document.visibilityState = 'visible';
  compact = true;
  context.updateClock();
  compact = false;
  const clock = {setAttribute() {}};
  document.getElementById = () => clock;
  context.updateClock();
  assert.ok(clock.dateTime);
});
