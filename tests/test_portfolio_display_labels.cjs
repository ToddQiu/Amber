const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const C = require('../src/quant_news_monitor/ui/portfolio_research_core');
const directory = require('../src/quant_news_monitor/security_directory.json');
const source = fs.readFileSync(require.resolve('../src/quant_news_monitor/ui/portfolio_research.js'), 'utf8');
const displayCode = source.slice(source.indexOf('  function namedRows('), source.indexOf("  exportAnalysisButton.addEventListener('click', exportAnalysis);"));
const setPortfolioCode = source.slice(source.indexOf('  function setPortfolio('), source.indexOf('  function updatePortfolio('));
const plain = value => JSON.parse(JSON.stringify(value));

function context(extra = {}) {
  const dashboard = {names:{'CN:601169.SS':'北京银行','HK:0700.HK':'腾讯控股','US:AAPL':'Apple Inc.'}};
  return vm.createContext({C, state:{dashboard}, portfolio:{}, holdingNames:new Map(), data:{peers:[],imports:[]},
    instrumentName(row, snapshot) {const target = row.target || `${row.market}:${row.symbol}`;return snapshot.names?.[target] || row.name || row.symbol || target;},
    ...extra});
}

test('known directory industries and provider sector labels display in Chinese without replacing raw keys', () => {
  for (const field of ['sector','industry']) for (const value of new Set(directory.map(row => row[field]).filter(Boolean))) {
    assert.match(C.classificationName(value), /[\u3400-\u9fff]/, `${field}: ${value}`);
  }
  assert.equal(C.classificationName('Financial Services'), '金融服务');
  assert.equal(C.classificationName('Utilities - Regulated Electric'), '受监管电力');
  assert.equal(C.classificationName('Unknown external category'), 'Unknown external category');
  const positions = [{target:'CN:601169.SS',market:'CN',symbol:'601169.SS',name:'北京银行',sector:'Finance',industry:'Regional Banks',value:80}];
  const account = {cash_base:20,sector_limit:50,base_currency:'CNY'};
  const model = C.portfolio(positions, account);
  assert.equal(model.sector[0].name, 'Finance');
  assert.ok(model.alerts.some(message => message.startsWith('金融 占比')));
  assert.match(C.portfolioReport(positions, account).sections.find(row => row.title.startsWith('行业')).fact, /最大已知行业 金融/);
  assert.equal(positions[0].sector, 'Finance');
  assert.equal(C.peers('CN:601169.SS', [...positions, {...positions[0],target:'CN:601398.SS',symbol:'601398.SS'}]).length, 1);
});

test('research holdings, peers, and ETF underlying rows use market names while preserving identifiers and quantities', () => {
  const ctx = context();
  vm.runInContext(displayCode + setPortfolioCode, ctx);
  const positions = [
    {market:'CN',symbol:'601169.SS',name:'Bank of Beijing',quantity:20,sector:'Finance'},
    {market:'HK',symbol:'0700.HK',name:'Tencent Holdings',quantity:3},
    {market:'US',symbol:'AAPL',name:'苹果',quantity:1}
  ];
  ctx.setPortfolio({positions});
  assert.deepEqual(plain(ctx.portfolio.positions.map(row => row.name)), ['北京银行','腾讯控股','Apple Inc.']);
  assert.deepEqual(plain(ctx.portfolio.positions.map(row => row.quantity)), [20,3,1]);
  assert.equal(ctx.holdingNames.get('US:AAPL'), 'Apple Inc.');
  assert.equal(positions[0].name, 'Bank of Beijing');
  ctx.data.peers = [{target:'HK:0700.HK',name:'Tencent Holdings',industry:'Internet Content & Information'}];
  assert.equal(ctx.combined('peers')[0].name, '腾讯控股');
  assert.equal(ctx.combined('peers')[0].industry, 'Internet Content & Information');
  const funds = {'CN:513010.SS':{holdings:[{key:'HK:0700.HK',name:'Tencent Holdings',weight:10},{key:'CASH:HKD',name:'现金',weight:2}]}};
  const displayed = ctx.namedFunds(funds)['CN:513010.SS'].holdings;
  assert.equal(displayed[0].name, '腾讯控股');
  assert.equal(displayed[0].key, 'HK:0700.HK');
  assert.equal(displayed[0].weight, 10);
  assert.equal(displayed[1].name, '现金');
  assert.equal(funds['CN:513010.SS'].holdings[0].name, 'Tencent Holdings');
});

test('analysis export uses the refreshed dashboard names and localized distribution without changing source data', async () => {
  const positions = [
    {market:'CN',symbol:'601169.SS',name:'Bank of Beijing',currency:'CNY',quantity:20,market_value_base:100,sector:'Finance'},
    {market:'US',symbol:'AAPL',name:'苹果',currency:'USD',quantity:1,market_value_base:50,sector:'Technology'}
  ];
  const current = {id:'book',positions,account:{},base_currency:'CNY',summary:{cash_base:50}};
  const dashboard = {portfolio:current,names:{'CN:601169.SS':'北京银行','US:AAPL':'Apple Inc.'}};
  const snapshot = {portfolio_id:'book',performance:{histories:{}},histories:{'CN:601169.SS':{currency:'CNY',points:[]},'US:AAPL':{currency:'USD',points:[]}},peers:[],funds:{}};
  let payload, exportUrl, downloadName, downloaded = false;
  const notices = [];
  const ctx = context({portfolio:current,portfolioContext:{id:'book'},performanceYear:2026,riskBasis:'total',riskWindow:60,
    state:{dashboard:{names:{'CN:601169.SS':'旧名称','US:AAPL':'Old Apple Name'}}},
    document:{getElementById:() => ({dataset:{}})},
    exportAnalysisButton:{setAttribute(){},removeAttribute(){}},
    exportExcelButton:{},
    api:async url => url.startsWith('/api/dashboard') ? dashboard : snapshot,
    fetch:async (url, options) => {exportUrl=url;payload = JSON.parse(options.body);return {ok:true};},
    downloadAttachment:async (response,name) => {downloaded = true;downloadName=name;},showToast:(message,type) => notices.push({message,type})});
  vm.runInContext(displayCode, ctx);
  await ctx.exportAnalysis();
  assert.equal(downloaded, true, JSON.stringify(notices));
  assert.equal(exportUrl, '/api/portfolio/analysis.pdf');
  assert.equal(downloadName, 'STock-组合分析.pdf');
  assert.deepEqual(payload.holdings.map(row => row.name), ['北京银行','Apple Inc.']);
  assert.deepEqual(payload.risk.largest.map(row => [row.target,row.name]), [['CN:601169.SS','北京银行'],['US:AAPL','Apple Inc.']]);
  assert.deepEqual(payload.risk.sector.map(row => row.name), ['金融','科技']);
  assert.equal(positions[0].sector, 'Finance');
  assert.equal(positions[0].market_value_base, 100);
  assert.equal(ctx.exportAnalysisButton.disabled, false);
  assert.equal(ctx.exportExcelButton.disabled, false);
  await ctx.exportAnalysis('xlsx');
  assert.equal(exportUrl, '/api/portfolio/analysis.xlsx');
  assert.equal(downloadName, 'STock-组合分析.xlsx');
});
