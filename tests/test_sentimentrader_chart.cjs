// SentimenTrader 日频图悬停查看：最近一期定位与提示内容（纯逻辑单测，无需 DOM）。
// 用法：node tests/test_sentimentrader_chart.cjs
'use strict';
const assert = require('node:assert');
const path = require('node:path');

global.window = {};
global.document = {
  addEventListener() {},
  querySelectorAll: () => [],
  getElementById: () => null,
  createElement: () => { throw new Error('no DOM in this test'); },
  createElementNS: () => { throw new Error('no DOM in this test'); },
};
require(path.join(__dirname, '..', 'src', 'quant_news_monitor', 'ui', 'sentimentrader.js'));
const ST = global.window.SentimenTrader;
assert.ok(ST, 'window.SentimenTrader 应已导出');
assert.equal(typeof ST.nearestDailyRow, 'function');
assert.equal(typeof ST.dailyTipLines, 'function');
assert.equal(typeof ST.cnnTipLines, 'function');

const rows = ['2026-12-24', '2026-12-25', '2026-12-26', '2026-12-27', '2026-12-28']
  .map(date => ({date, smart: 45, dumb: 61, spread: -16, spx: 7418.97}));

assert.equal(ST.nearestDailyRow(rows, Date.parse('2026-12-25T12:00:00')), 1, '两期中间偏前');
assert.equal(ST.nearestDailyRow(rows, Date.parse('2026-12-27T00:00:00')), 3, '精确命中');
assert.equal(ST.nearestDailyRow(rows, Date.parse('2026-12-20T00:00:00')), 0, '早于首期取首期');
assert.equal(ST.nearestDailyRow(rows, Date.parse('2027-01-05T00:00:00')), 4, '晚于末期取末期');
assert.equal(ST.nearestDailyRow([rows[0]], Date.parse('2026-12-28T00:00:00')), 0, '单期');

const tip = ST.dailyTipLines({date: '2026-12-28', smart: 45, dumb: 61, spread: -16, spx: 7418.97});
assert.deepEqual(tip.map(([label]) => label), ['日期', 'Smart Money', 'Dumb Money', 'Smart − Dumb', '标普 500']);
assert.equal(tip[0][1], '2026-12-28');
assert.equal(tip[1][1], '45%');
assert.equal(tip[2][1], '61%');
assert.equal(tip[3][1], '-16 个百分点');
assert.ok(tip[4][1].includes('7,418.97'), `标普点数应含千分位：${tip[4][1]}`);

const missing = ST.dailyTipLines({date: '2026-12-28', smart: 45, dumb: undefined, spread: undefined, spx: undefined});
assert.equal(missing[2][1], '—', '缺 Dumb 显示 —');
assert.equal(missing[3][1], '—', '缺价差显示 —');
assert.equal(missing[4][1], '—', '缺标普显示 —');

assert.deepEqual(ST.cnnTipLines({date: '2026-12-28', score: 52}), [['日期', '2026-12-28'], ['CNN 恐惧与贪婪', '52 / 100']]);
assert.equal(ST.cnnTipLines({date: '2026-12-28', score: undefined})[1][1], '—');

console.log('test_sentimentrader_chart: all assertions passed');
