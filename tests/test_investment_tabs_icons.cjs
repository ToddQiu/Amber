// Investment tabs are icon-only acceptance (static checks).
// Run with: node --test tests/test_investment_tabs_icons.cjs
// These checks read the UI files as text and assert on their contents only;
// they never load or execute the app code, so they run without a browser.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const ui = path.resolve(__dirname, '../src/quant_news_monitor/ui');
const iconsSvg = fs.readFileSync(path.join(ui, 'icons.svg'), 'utf8');
const investmentJs = fs.readFileSync(path.join(ui, 'investment.js'), 'utf8');
const investmentCss = fs.readFileSync(path.join(ui, 'investment.css'), 'utf8');

const TABS = [
  ['holdings', '我的资产', 'investment-holdings'],
  ['analysis', '组合分析', 'investment-analysis'],
  ['exposure', 'ETF穿透', 'investment-exposure'],
  ['trades', '交易记录', 'investment-trades'],
];

function symbolBody(svg, id) {
  const match = svg.match(new RegExp(`<symbol id="${id}"[^>]*>([\\s\\S]*?)</symbol>`));
  assert.ok(match, `icons.svg defines ${id}`);
  return match[1];
}

test('icons.svg defines the four investment tab symbols at 32x32', () => {
  for (const [, , icon] of TABS) {
    assert.ok(
      iconsSvg.includes(`<symbol id="${icon}" viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2.4"`),
      `${icon} is a 32x32 symbol with the demo 2.4 stroke`,
    );
  }
  // The four symbols are distinct: their inner markup differs.
  const bodies = TABS.map(([, , icon]) => symbolBody(iconsSvg, icon));
  assert.equal(new Set(bodies).size, 4, 'four distinct symbols');
});

test('each symbol keeps the approved demo shapes', () => {
  const holdings = symbolBody(iconsSvg, 'investment-holdings');
  assert.ok(holdings.includes('<rect x="4" y="10.5"'), 'wallet body');
  assert.ok(holdings.includes('<circle cx="24" cy="22.25" r="1.4"'), 'wallet clasp dot');
  const analysis = symbolBody(iconsSvg, 'investment-analysis');
  assert.ok(analysis.includes('<circle cx="14" cy="18" r="10"'), 'pie circle');
  assert.ok(analysis.includes('fill-opacity=".55"'), 'pie filled sectors');
  const exposure = symbolBody(iconsSvg, 'investment-exposure');
  for (const opacity of ['.25', '.45', '.65']) {
    assert.ok(exposure.includes(`fill-opacity="${opacity}"`), `layer ${opacity}`);
  }
  assert.ok(exposure.includes('M8.5 4v19'), 'penetrating arrow shaft');
  const trades = symbolBody(iconsSvg, 'investment-trades');
  assert.equal((trades.match(/<circle cx="8" cy="\d+" r="2.3"/g) || []).length, 3, 'three timeline nodes');
  assert.ok(trades.includes('M8 6v20'), 'timeline spine');
});

test('investment.js maps the four tabs to icons, with no visible label text', () => {
  for (const [id, label, icon] of TABS) {
    assert.ok(investmentJs.includes(`['${id}','${label}'`), `${id} keeps its label`);
    assert.ok(investmentJs.includes(`'${icon}'`), `${id} maps to ${icon}`);
  }
  // Buttons carry the icon via <use>, the name via aria-label + data-name.
  assert.ok(investmentJs.includes('<svg class="ui-icon" aria-hidden="true"><use href="/icons.svg#${icon}"></use></svg>'));
  assert.ok(investmentJs.includes('aria-label="${label}" data-name="${label}"'));
  // The label text only survives as the fallback for tabs without an icon
  // (the hidden whitelist tab); the four icon tabs render the svg instead.
  const template = investmentJs.match(/tabs\.innerHTML = sections\.map\([\s\S]*?\.join\(''\);/);
  assert.ok(template, 'tab template found');
  assert.equal((template[0].match(/\$\{label\}/g) || []).length, 2, 'label appears only in aria-label/data-name');
  // Tab ids, panels, selection state and keyboard behaviour are untouched.
  assert.ok(investmentJs.includes('id="investment-tab-${id}"'), 'button ids keep the investment-tab- prefix');
  assert.ok(investmentJs.includes("original.hidden=M.tab!=='holdings'"), 'holdings stays the default tab');
});

test('investment.css renders the tabs as 56px glass capsules with a tooltip', () => {
  const block = investmentCss.slice(investmentCss.indexOf('.investment-tabs {'));
  assert.ok(block.includes('width:56px; height:56px;'), 'tabs are 56px circles');
  assert.ok(block.includes('border-radius:999px;'), 'tabs are capsules, not tiles');
  assert.ok(block.includes('background:rgba(37,99,235,.88);'), 'selected tab is blue glass (fallback)');
  assert.ok(block.includes('background:rgba(255,255,255,.92);'), 'unselected tab is near-opaque white (fallback)');
  assert.ok(block.includes('@supports ((backdrop-filter: blur(12px))'), 'glass is gated on backdrop-filter support');
  assert.ok(block.includes('backdrop-filter:blur(14px) saturate(1.6);'), 'glass blur matches the demo');
  assert.ok(block.includes('background:rgba(37,99,235,.6);'), 'selected tab is blue glass when supported');
  assert.ok(block.includes('.investment-tabs button::after { content:attr(data-name);'), 'hover tooltip shows the tab name');
  assert.ok(block.includes('.investment-tabs button .ui-icon { width:28px; height:28px;'), 'icons are 28px, pasted straight on the capsule');
  // No inner tile behind the glyph: no background on the icon itself.
  assert.ok(!block.includes('.investment-tabs button .ui-icon { width:28px; height:28px; flex:0 0 28px; background'), 'no tile behind the icon');
  // Fonts are untouched: the tab rules set no font at all.
  const tabRules = block.slice(0, block.indexOf('@supports'));
  assert.ok(!tabRules.includes('font-'), 'tab rules declare no font properties');
  assert.ok(!investmentCss.includes('button[aria-pressed="true"] { color:#245eb2;'), 'old bold blue selected style is gone');
});
