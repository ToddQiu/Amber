const test = require('node:test'), assert = require('node:assert/strict');
const I = require('../src/quant_news_monitor/ui/investment_core');
const R = require('../src/quant_news_monitor/ui/portfolio_research_core');
const NOW = '2026-12-21';

// One portfolio seen by both lookthroughs: direct GOOG, a fund holding
// GOOGL + GDX + GDXJ + unkeyed settlement legs, plus inventory cash.
const fund = as_of => ({as_of, holdings: [
  {key: 'US:GOOGL', name: 'Alphabet C', type: 'stock', weight: 25},
  {key: 'US:GDX', name: 'Gold Miners', type: 'fund', weight: 10},
  {key: 'US:GDXJ', name: 'Junior Gold Miners', type: 'fund', weight: 10},
  {name: 'Cash', type: 'cash', weight: 5},
  {name: 'OTHER PAYABLE & RECEIVABLES', type: 'other', weight: -1},
  {key: 'US:NVDA', name: 'NVIDIA', type: 'stock', weight: 51},
]});
const investment = as_of => I.exposure(
  [{market: 'US', symbol: 'GOOG', name: 'Alphabet A', amount: 100},
   {market: 'US', symbol: 'AIPO', name: 'AIPO', amount: 200}],
  {'US:AIPO': fund(as_of)}, null,
  {amount: 100, currency: 'USD', name: '库存现金', source: '手动录入'}, {now: NOW});
const research = as_of => R.lookthrough(
  [{market: 'US', symbol: 'GOOG', name: 'Alphabet A', value: 100},
   {market: 'US', symbol: 'AIPO', name: 'AIPO', value: 200}],
  {AIPO: fund(as_of)},
  // Receivables must not enter the lookthrough denominator any more.
  {cash_base: 100, receivable_base: 999, payable_base: 0, now: NOW});

test('both lookthroughs group Alphabet, gold miners and fund settlement identically', () => {
  const a = investment('2026-12-18'), b = research('2026-12-18');
  assert.equal(a.complete, true); assert.equal(b.complete, true);
  assert.deepEqual(b.unknown, []);
  assert.equal(a.denominator, 400); assert.equal(b.denominator, 400);
  assert.equal(a.denominator_definition, '证券市值+库存现金');
  assert.equal(b.denominator_definition, '证券市值+库存现金');
  for (const [name, total, pct] of [['Alphabet', 150, 37.5], ['金矿 ETF', 40, 10],
      ['基金内现金及结算', 8, 2], ['NVIDIA', 102, 25.5]]) {
    const rowA = a.rows.find(r => r.name === name), rowB = b.rows.find(r => r.name === name);
    assert.ok(rowA && rowB, name);
    assert.equal(rowA.total, total, name); assert.equal(rowB.value, total, name);
    assert.equal(rowA.pct, pct, name); assert.equal(rowB.weight, pct, name);
  }
  assert.equal(b.rows.some(r => r.target.startsWith('UNRESOLVED:')), false);
  const gold = b.rows.find(r => r.name === '金矿 ETF');
  assert.deepEqual(gold.parts.map(r => [r.target, r.value]), [['US:GDX', 20], ['US:GDXJ', 20]]);
  assert.equal(b.rows.find(r => r.name === '基金内现金及结算').overlap, false);
});

test('a single Alphabet class or gold fund keeps its own identity on the research page', () => {
  const b = R.lookthrough([{market: 'US', symbol: 'GOOG', value: 100},
    {market: 'US', symbol: 'GDX', value: 50}],
    {GDX: {as_of: '2026-12-18', holdings: [{key: 'US:NEM', name: 'Newmont', type: 'stock', weight: 100}]}},
    {now: NOW});
  assert.ok(b.rows.find(r => r.target === 'US:GOOG'));
  assert.equal(b.rows.some(r => r.name === 'Alphabet' || r.name === '金矿 ETF'), false);
});

test('disclosure older than 14 calendar days is expired and never complete, on both pages', () => {
  for (const core of [I, R]) {
    assert.equal(core.DISCLOSURE_STALE_DAYS, 14);
    assert.equal(core.disclosureAge('2026-12-07', NOW).stale, false);
    const stale = core.disclosureAge('2026-12-06', NOW);
    assert.deepEqual([stale.age_days, stale.stale, stale.expired, stale.label],
      [15, true, true, '披露已过期']);
    assert.equal(core.disclosureAge('2026-12-22', NOW).status, 'future');
    assert.equal(core.disclosureAge('', NOW).status, 'unknown');
  }
  const a = investment('2026-11-01'), b = research('2026-11-01');
  assert.equal(a.complete, false); assert.equal(b.complete, false);
  assert.match(a.missing.join(' '), /披露已过期（报告日 2026-11-01，已 50 个日历日/);
  assert.match(b.unknown.join(' '), /披露已过期（报告日 2026-11-01，已 50 个日历日/);
  assert.deepEqual([a.breakdown[0].age_days, a.breakdown[0].expired], [50, true]);
  assert.deepEqual([b.dates[0].age_days, b.dates[0].expired], [50, true]);
  assert.match(b.dates[0].status, /披露已过期/);
  assert.equal(a.stale_disclosures[0].key, 'US:AIPO');
  assert.equal(b.stale_disclosures[0].target, 'US:AIPO');
});

test('CSV export carries denominator definition, completeness and disclosure state', () => {
  const stale = investment('2026-11-01');
  const csv = I.exposureCsv(stale.rows, 'USD', '当前持仓', stale.denominator);
  assert.match(csv, /占比分母定义/);
  assert.match(csv, /证券市值\+库存现金/);
  assert.match(csv, /完整性说明/);
  assert.match(csv, /不完整：AIPO：披露已过期/);
  assert.match(csv, /披露状态/);
  assert.match(csv, /AIPO 披露已过期（报告日 2026-11-01，已 50 个日历日）/);
  const fresh = investment('2026-12-18');
  const freshCsv = I.exposureCsv(fresh.rows, 'USD', '当前持仓', fresh.denominator,
    {complete: fresh.complete, missing: fresh.missing, stale_disclosures: fresh.stale_disclosures,
     denominator_definition: fresh.denominator_definition});
  assert.match(freshCsv, /完整：无缺失或过期披露警告/);
  assert.match(freshCsv, /披露未过期（报告日 2026-12-18）/);
  // Rows filtered by the UI lose the attached meta; the export must not
  // claim completeness it cannot see.
  const filtered = I.exposureCsv([...fresh.rows], 'USD', '当前持仓', fresh.denominator);
  assert.match(filtered, /须与页面完整性标记一同核对/);
});

test('partial disclosures stay incomplete even at 100%, without rescaling the evidence', () => {
  const positions = ['ABC', 'DEF'].map(symbol => ({market:'US', symbol, name:symbol, amount:100, value:100}));
  const sample = (weight, flags) => ({as_of:NOW, holdings:[{key:'US:ABC1',name:'Stock',type:'stock',weight}], ...flags});
  for (const [weight, flags, warning] of [
    [100, {partial:true}, /部分持仓披露/],
    [100, {coverage:'disclosed_top_holdings'}, /部分持仓披露/],
    [9, {}, /披露权重合计 9.00%/],
    [101, {}, /披露权重合计 101.00%/],
  ]) {
    const funds = {'US:ABC':sample(weight,flags), 'US:DEF':sample(100)};
    const a = I.exposure(positions, funds, null, null, {now:NOW});
    const b = R.lookthrough(positions, funds, {now:NOW});
    assert.equal(a.complete, false); assert.equal(b.complete, false);
    assert.equal(a.rows[0].total, 100+weight); assert.equal(b.rows[0].value, 100+weight);
    assert.equal(b.pairs[0].overlap, null);
    assert.match(a.missing.join(' '), warning);
    assert.match(I.exposureCsv(a.rows,'USD','当前持仓',a.denominator), warning);
  }
});

test('fund settlement stays separate from inventory cash and invalid weights do not poison totals', () => {
  const positions = [{market:'US',symbol:'ABC',name:'ABC',amount:100,value:100}];
  const holdings = [{key:'US:XYZ',type:'stock',name:'XYZ',weight:101},
    {key:'CASH:USD',type:'cash',name:'Cash',weight:-1}];
  const funds = {'US:ABC':{as_of:NOW,holdings}};
  const read = () => I.exposure(positions,funds,null,{amount:25,currency:'USD',name:'库存现金'}, {now:NOW});
  const result = read(), research = R.lookthrough(positions,funds,{now:NOW,cash_base:25});
  assert.equal(result.complete,true);
  assert.equal(result.rows.find(r=>r.key==='CASH:USD').total,25);
  assert.equal(result.rows.find(r=>r.key==='GROUP:CASH').total,-1);
  assert.equal(research.rows.find(r=>r.target==='GROUP:CASH').value,-1);
  assert.equal(result.rows.reduce((sum,r)=>sum+r.total,0),result.denominator);
  holdings.push({key:'US:XYZ',name:'XYZ',weight:NaN});
  const invalid = read();
  assert.equal(invalid.complete,false);
  assert.match(invalid.missing.join(' '),/持仓权重无效/);
  assert.equal(invalid.rows.find(r=>r.key==='US:XYZ').total,101);
});

test('CSV distinguishes absent and future dates from expired disclosures', () => {
  for (const [date, message] of [['',/披露日期缺失或无效/],['2026-12-22',/披露日期在未来/]]) {
    const a = investment(date);
    const csv = I.exposureCsv(a.rows,'USD','当前持仓',a.denominator);
    assert.match(csv, message);
    assert.doesNotMatch(csv, /披露已过期|已 (?:null|undefined|-)\S* 个日历日/);
  }
});

test('concentration denominator stays net assets but is explicitly labelled', () => {
  const model = R.portfolio(
    [{market: 'US', symbol: 'AAPL', value: 80}, {market: 'US', symbol: 'MSFT', value: 20}],
    {cash_base: 100, receivable_base: 50, payable_base: 0});
  assert.equal(model.denominator, 250);
  assert.match(model.denominator_definition, /证券市值\+库存现金\+应收-应付（净资产口径/);
  assert.match(model.note, /与穿透占比的证券市值\+库存现金口径不同/);
});
