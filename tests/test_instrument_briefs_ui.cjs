const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const vm = require('node:vm');

class Element {
  constructor(tag) {
    this.tag = tag; this.children = []; this.attributes = {}; this.dataset = {}; this.style = {}; this.handlers = {};
    this.textContent = ''; this.classList = {toggle() {}, add() {}, remove() {}};
  }
  append(...nodes) { nodes.forEach(node => {
    if (node.tag === 'fragment') { this.append(...node.children); node.children = []; }
    else { node.parent = this; this.children.push(node); }
  }); }
  prepend(...nodes) { nodes.forEach(node => { node.parent = this; }); this.children.unshift(...nodes); }
  contains(node) { return walk(this).includes(node); }
  after(node) { const index = this.parent.children.indexOf(this); node.parent = this.parent; this.parent.children.splice(index + 1, 0, node); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name]; }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  querySelectorAll(selector) { return walk(this).filter(node => selector === '[data-instrument-brief]' && node.attributes[selector.slice(1, -1)] !== undefined); }
}
const walk = node => [node, ...node.children.flatMap(walk)];
const text = node => walk(node).map(child => child.textContent).join(' ');

function setup() {
  const root = new Element('root'), nodes = new Map();
  const html = readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/index.html'), 'utf8');
  for (const match of html.matchAll(/id="([^"]+)"/g)) {
    const node = new Element('div'); node.id = match[1]; nodes.set(node.id, node); root.append(node);
  }
  const context = vm.createContext({
    URL, URLSearchParams, Element,
    document: {
      activeElement: new Element('body'),
      addEventListener() {}, createElement: tag => new Element(tag), createElementNS: (_, tag) => new Element(tag),
      createDocumentFragment: () => new Element('fragment'),
      getElementById: id => nodes.get(id) || walk(root).find(node => node.id === id),
      querySelectorAll: selector => root.querySelectorAll(selector),
    },
    window: {requestAnimationFrame() {}},
  });
  const run = code => vm.runInContext(code, context);
  for (const file of ['app', 'social', 'research', 'watchlist']) run(readFileSync(resolve(__dirname, `../src/quant_news_monitor/ui/${file}.js`), 'utf8'));
  return {run, context, nodes, root};
}

test('market and canonical code identify a target, not its editable name', () => {
  const {run} = setup();
  assert.equal(run("instrumentBriefKey({market:'US',symbol:'brk.b'})"), 'US:BRK-B');
  assert.equal(run("instrumentBriefKey({market:'CN',symbol:'601168.SH'})"), 'CN:601168.SS');
  assert.equal(run("instrumentBriefKey({market:'KR',symbol:'005930'})"), 'KR:005930.KS');
  assert.equal(run("instrumentBriefKey({market:'HK',symbol:'00700.HK'})"), 'HK:0700.HK');
  assert.equal(run("instrumentBriefKey({market:'FUND',code:'000043'})"), 'FUND:000043');
  assert.equal(run("instrumentBriefKey('COMPANY:AIN')"), 'COMPANY:ain');
  assert.equal(run("instrumentBriefKey('JP:4704')"), 'JP:4704');
  assert.equal(run("instrumentBriefKey('GB:NCC')"), 'GB:NCC');
  assert.equal(run("instrumentBriefKey('CA:OTEX')"), 'CA:OTEX');
  assert.match(run("instrumentBrief({market:'US',symbol:'PALU',name:'PANW'}).text"), /ETF.*并非 PANW/);
  assert.match(run("instrumentBrief({market:'CN',symbol:'MU',name:'Micron'}).text"), /待核实/);
  assert.match(run("instrumentBrief({symbol:'MU'}).text"), /待核实/);
});

test('leveraged and inverse products are not misrepresented as companies or spot assets', () => {
  const {run} = setup();
  assert.match(run("instrumentBrief('US:AVGX').text"), /每日 2 倍.*ETF/);
  assert.match(run("instrumentBrief('US:CONL').text"), /非 COIN 股票或直接持币/);
  assert.match(run("instrumentBrief('US:GDXU').text"), /黄金矿企.*ETN.*信用风险/);
  assert.match(run("instrumentBrief('US:SCO').text"), /期货指数.*每日反向 2 倍.*非现货/);
  assert.match(run("instrumentBrief('US:SPCX').text"), /SpaceX.*Starlink/);
  assert.match(run("instrumentBrief({asset:'US5Y'}).text"), /收益率.*不等于债券价格/);
});

test('all 25 company profiles populate both company and listed-stock identities without copying research inferences', () => {
  const {run, context} = setup();
  const catalog = JSON.parse(readFileSync(resolve(__dirname, '../src/quant_news_monitor/company_landscape.json'), 'utf8'));
  context.catalog = catalog;
  run('registerCompanyBriefs(catalog)');
  assert.equal(catalog.companies.length, 25);
  for (const company of catalog.companies) {
    assert.doesNotMatch(run(`instrumentBrief('COMPANY:${company.id}').text`), /待核实/);
    if (company.ticker) assert.doesNotMatch(run(`instrumentBrief('US:${company.ticker}').text`), /待核实/);
  }
  assert.match(run("instrumentBrief('COMPANY:ain').text"), /行业组织.*不是模型或芯片/);
  assert.match(run("instrumentBrief('US:NVDA').basis"), /非研究推断/);
});

test('existing briefs update when the catalog arrives and unchanged catalogs do not rewrite the DOM', () => {
  const {run, context, root} = setup();
  const node = run("instrumentBriefNode('US:TEST')"); root.append(node);
  context.catalog = {reviewed_at:'2026-10-06',companies:[{id:'test',entity:'listed',ticker:'TEST',business:'生产传感器。风险：这是推断。',sources:[{url:'https://example.com/about'}]}]};
  run('registerCompanyBriefs(catalog)');
  assert.equal(node.textContent, '主营：生产传感器。');
  assert.match(node.title, /2026-10-06.*example.com/);
  node.textContent = 'unchanged sentinel';
  run('registerCompanyBriefs(catalog)');
  assert.equal(node.textContent, 'unchanged sentinel');
  run("catalog.companies[0].business='生产半导体。';registerCompanyBriefs(catalog)");
  assert.equal(node.textContent, '主营：生产半导体。');
});

test('unknown instruments remain honest and all description text is rendered without HTML injection', () => {
  const {run, root} = setup();
  assert.match(run("instrumentBrief('US:NEWCO').text"), /主营业务资料待核实/);
  assert.match(run("instrumentBrief('FUND:999999').text"), /具体投资范围资料待核实/);
  assert.match(run("instrumentBrief('FUND:018147').basis"), /产品名称分类/);
  assert.equal(run("instrumentBrief('FUND:018147').reviewedAt"), '');
  run("registerCompanyBriefs({companies:[{id:'unsafe',business:'<img src=x onerror=alert(1)>。',sources:[]}]})");
  const node = run("instrumentBriefNode('COMPANY:unsafe')"); root.append(node);
  assert.match(node.textContent, /<img/); assert.equal(node.children.length, 0);
});

test('holding briefs show ETF focus by code and omit unknown placeholder text', () => {
  const {run, root} = setup();
  for (const code of ['515000', '512480', '515230', '512890', '513310', '513010']) {
    const node = run(`instrumentBriefNode({market:'CN',symbol:'${code}',name:'Editable label'}, true)`);
    assert.match(node.textContent, /^(侧重|策略)：/);
    assert.doesNotMatch(node.textContent, /待核实/);
    assert.match(node.title, /2026-10-29/);
  }
  const node = run("instrumentBriefNode('US:UNKNOWN', true)"); root.append(node);
  assert.equal(node.textContent, '');
  run("registerCompanyBriefs({companies:[{id:'unknown',entity:'listed',ticker:'UNKNOWN',business:'生产传感器。',sources:[]}]})");
  assert.equal(node.textContent, '主营：生产传感器。');
});

test('all five holding actions stay operable in the icon toolbar and preserve risk details', () => {
  const {run, context} = setup();
  run(`var clicked = [];
    openPositionAdjust = (item, mode) => clicked.push(mode);
    removePortfolioPosition = item => clicked.push('delete');
    openStrategyEditor = item => clicked.push(item.target);
    openPositionRisk = item => clicked.push('risk');`);
  const row = run(`renderPortfolioPosition({market:'CN',symbol:'515000.SS',name:'ETF',currency:'CNY',risk_settings:{enabled:true,stop_price:0.8}})`);
  const toolbar = row.children.find(node => node.className === 'portfolio-actions');
  const signal = row.children.find(node => node.className === 'portfolio-signal');
  assert.equal(toolbar.children.length, 5);
  assert.equal(signal.children.length, 3);
  assert.equal(signal.children.some(node => node.tag === 'button'), false);
  for (const button of toolbar.children) {
    assert.equal(button.textContent, '');
    assert.ok(button.attributes['aria-label']);
    button.handlers.click();
  }
  assert.deepEqual(Array.from(run('clicked')), ['buy', 'sell', 'delete', 'CN:515000.SS', 'risk']);
  assert.match(toolbar.children[4].title, /止损价格 0.8 CNY/);
  run('state.portfolioDeletePending = true');
  context.pendingRow = run("renderPortfolioPosition({market:'US',symbol:'MU',name:'Test',currency:'USD'})");
  assert.ok(context.pendingRow.children.find(node => node.className === 'portfolio-actions').children.every(button => button.disabled));
});

test('dialog briefs reuse one node and hide when selection is cleared', () => {
  const {run, root} = setup();
  run("briefAfterTitle('portfolio-chart-title',{market:'US',symbol:'MU'});briefAfterTitle('portfolio-chart-title',{market:'US',symbol:'MP'})");
  const nodes = walk(root).filter(node => node.id === 'portfolio-chart-title-brief');
  assert.equal(nodes.length, 1); assert.match(nodes[0].textContent, /稀土/);
  run("briefAfterTitle('portfolio-chart-title','')");
  assert.equal(nodes[0].hidden, true);
});

test('risk dialog and button use the same Chinese name as the holding without changing its identity', () => {
  const {run, nodes, context} = setup();
  const form = nodes.get('position-risk-form');
  form.reset = () => {};
  form.elements = Object.fromEntries(['market','symbol','enabled','desktop_notify','take_profit_pct','take_profit_price','stop_loss_pct','stop_price','take_profit_amount','stop_loss_amount','weight_min_pct','weight_max_pct'].map(key => [key, {}]));
  let opened = false;
  nodes.get('position-risk-dialog').showModal = () => { opened = true; };
  context.holding = {market:'CN',symbol:'515000.SS',name:'Hwabao WP CSI Technology Top Exchange Traded Fund',currency:'CNY',average_cost:1,risk_settings:{enabled:true,take_profit_pct:10,stop_loss_pct:5}};
  run("state.dashboard = {watchlist:[{market:'CN',symbol:'515000.SS',name:'科技ETF华宝'}]}");
  const row = run('renderPortfolioPosition(holding)');
  const button = row.children.find(node => node.className === 'portfolio-actions').children[4];
  button.handlers.click();
  assert.ok(opened);
  assert.equal(nodes.get('position-risk-title').textContent, run('instrumentName(holding)') + ' · 警戒线');
  assert.match(nodes.get('position-risk-title').textContent, /科技ETF华宝/);
  assert.match(button.title, /科技ETF华宝/);
  assert.match(button.attributes['aria-label'], /科技ETF华宝/);
  assert.equal(form.elements.symbol.value, '515000.SS');
  assert.equal(form.elements.take_profit_pct.value, 10);
  assert.equal(form.elements.stop_loss_pct.value, 5);
  assert.equal(form.elements.stop_price.value, '');
  assert.equal(form.elements.take_profit_price.value, '');
  assert.match(nodes.get('position-risk-quote').textContent, /平均成本 ¥1.00/);
  assert.match(button.title, /止盈涨幅 10%.*止损跌幅 5%/);
  assert.equal(context.holding.name, 'Hwabao WP CSI Technology Top Exchange Traded Fund');
  context.holding.risk_settings = {enabled:true,stop_price:0.8,take_profit_price:1.2};
  run('openPositionRisk(holding)');
  assert.equal(form.elements.stop_price.value, 0.8);
  assert.equal(form.elements.stop_loss_pct.value, '');
  assert.equal(form.elements.take_profit_price.value, 1.2);
  assert.equal(form.elements.take_profit_pct.value, '');
  context.holding.average_cost = 0;
  run('openPositionRisk(holding)');
  assert.match(nodes.get('position-risk-quote').textContent, /百分比和金额提醒暂停/);
  context.holding.risk_settings = {enabled:true, take_profit_amount:10000, stop_loss_amount:10000, amount_currency:'CNY'};
  run('openPositionRisk(holding)');
  assert.equal(form.elements.take_profit_amount.value, 10000);
  assert.equal(form.elements.stop_loss_amount.value, 10000);
  assert.match(run('portfolioRiskLabel(holding)'), /止盈金额 ¥10,000\.00.*止损金额 ¥10,000\.00/);
});

test('news, alerts, sentiment, watchlist and holdings share identical code-based briefs', () => {
  const {run, nodes} = setup();
  run(`var target={market:'US',symbol:'MU',name:'User label',score:.6,polarity:'bullish',title:'Headline',quantity:2,currency:'USD'};
    renderNews(document.getElementById('overview-news'),[target]);
    renderAlerts(document.getElementById('overview-alerts'),[target]);
    renderPulse({watchlist:[target]});renderWatchlist({watchlist:[target]});
    document.getElementById('portfolio-position-list').append(renderPortfolioPosition(target));`);
  for (const id of ['overview-news','overview-alerts','sentiment-pulse','watchlist-table','portfolio-position-list']) {
    const briefs = nodes.get(id).querySelectorAll('[data-instrument-brief]');
    assert.equal(briefs.length, 1, id); assert.match(briefs[0].textContent, /DRAM/);
  }
});

test('all markets lead with company names and keep canonical codes and briefs', () => {
  const {run, nodes} = setup();
  run(`var movements=[
    {market:'HK',symbol:'700',name:'腾讯控股',change_pct:9.2},
    {market:'HK',symbol:'830',name:'China State Construction Development Holdings Limited',change_pct:-8.3},
    {market:'US',symbol:'MU',name:'Micron Technology',change_pct:8.2}];
    var original=JSON.stringify(movements);renderMovementTable(movements);`);
  const rows = walk(nodes.get('movement-table')).filter(node => node.className === 'movement-row');
  const asset = row => row.children[0];
  assert.equal(asset(rows[0]).children[0].children[0].textContent, '腾讯控股');
  assert.equal(asset(rows[0]).children[1].children[0].textContent, '700');
  assert.match(asset(rows[0]).children[0].children[0].attributes['aria-label'], /腾讯控股（700）/);
  assert.equal(asset(rows[0]).children[2].attributes['data-instrument-brief'], 'HK:0700.HK');
  assert.equal(asset(rows[1]).children[0].children[0].textContent, 'China State Construction Development Holdings Limited');
  assert.equal(asset(rows[2]).children[0].children[0].textContent, 'Micron Technology, Inc.');
  assert.equal(asset(rows[2]).children[1].children[0].textContent, 'MU');
  assert.equal(run('JSON.stringify(movements)'), run('original'));
});

test('movement names have their own line and full-name tooltips while codes and badges stay together', () => {
  const {run,nodes}=setup();
  run("renderMovementTable([{market:'HK',symbol:'2697',name:'真健康醫療 - B',change_pct:8,monitor_source_label:'持仓'}])");
  const row=walk(nodes.get('movement-table')).find(node=>node.className==='movement-row');
  const [identity,metadata,brief]=row.children[0].children;
  assert.equal(identity.children.length,1);
  assert.equal(identity.children[0].textContent,'真健康醫療 - B');
  assert.equal(identity.children[0].title,'真健康醫療 - B');
  assert.equal(metadata.className,'movement-meta');
  assert.equal(metadata.children[0].textContent,'2697');
  assert.equal(metadata.children[0].title,'2697');
  assert.equal(metadata.children[1].className,'market-badge');
  assert.equal(metadata.children[2].textContent,'持仓');
  assert.equal(brief.attributes['data-instrument-brief'],'HK:2697.HK');
});

test('missing company names are marked unknown, codes remain separate and names remain plain text', () => {
  const {run, nodes} = setup();
  run(`renderMovementTable([
    {market:'HK',symbol:'9999',change_pct:8},
    {market:'HK',symbol:'8888',name:'  ',change_pct:8},
    {market:'HK',symbol:'7777',name:'<img src=x onerror=alert(1)>',change_pct:8}]);`);
  const rows = walk(nodes.get('movement-table')).filter(node => node.className === 'movement-row');
  const titles = rows.map(row => row.children[0].children[0].children[0]);
  assert.deepEqual(titles.map(node => node.textContent), ['名称待确认', '名称待确认', '<img src=x onerror=alert(1)>']);
  assert.deepEqual(rows.map(row=>row.children[0].children[1].children[0].textContent),['9999','8888','7777']);
  assert.equal(titles[2].children.length, 0);
});

test('names reuse market-qualified watchlist and holdings without mutating data or making requests', () => {
  const {run}=setup();
  run(`state.dashboard={watchlist:[{market:'CN',symbol:'601168.SS',name:'西部矿业'},
    {market:'CN',symbol:'515000.SS',name:'科技ETF华宝'},{market:'HK',symbol:'700',name:'腾讯控股'}],
    portfolios:[{positions:[{market:'CN',symbol:'601169.SS',name:'北京银行'}]}]};
    var before=JSON.stringify(state.dashboard);api=()=>{throw Error('No per-row requests');};`);
  assert.equal(run("instrumentLabel({market:'CN',symbol:'601168.SH'})"),'西部矿业（601168.SH）');
  assert.equal(run("instrumentName({market:'CN',symbol:'515000'})"),'科技ETF华宝');
  assert.equal(run("instrumentName({market:'CN',symbol:'601169'})"),'北京银行');
  assert.equal(run("instrumentName({market:'HK',symbol:'00700.HK'})"),'腾讯控股');
  assert.equal(run("instrumentName({market:'US',symbol:'601168.SS'})"),'601168.SS');
  assert.equal(run("instrumentName({market:'US',symbol:'MU',name:'MU'})"),'Micron Technology, Inc.');
  assert.match(run("instrumentName({market:'US',symbol:'PALU',name:'PANW'})"),/2x.*ETF/);
  assert.match(run("instrumentName({market:'US',symbol:'GDXU',name:'GOLD'})"),/Gold Miners.*ETN/);
  assert.equal(run('JSON.stringify(state.dashboard)'),run('before'));
});

test('security display names follow their own market across quotes, whitelist and pending holdings', () => {
  const {run}=setup();
  run(`state.dashboard={stock_whitelist:[{market:'HK',symbol:'00700.HK',name:'腾讯控股'},
    {market:'US',symbol:'NEWCO',name:'New Company Ltd.'},{market:'CN',symbol:'510300.SS',name:'300ETF'}],
    portfolio:{pending_positions:[{market:'CN',symbol:'601169.SS',name:'北京银行'}]}};
    var before=JSON.stringify(state.dashboard);api=()=>{throw Error('No name requests');};`);
  assert.equal(run("instrumentName({market:'HK',symbol:'700',name:'Tencent Holdings'})"),'腾讯控股');
  assert.equal(run("instrumentName({market:'CN',symbol:'601169',name:'Bank of Beijing'})"),'北京银行');
  assert.equal(run("instrumentName({market:'CN',symbol:'510300.SS',name:'Huatai-PineBridge CSI 300 ETF'})"),'300ETF');
  assert.equal(run("instrumentName({market:'CN',symbol:'000543.SZ',name:'An Hui Wenergy',quote:{name:'皖能电力'}})"),'皖能电力');
  assert.equal(run("instrumentName({market:'US',symbol:'NEWCO',name:'中文旧名'})"),'New Company Ltd.');
  assert.equal(run("instrumentName({market:'US',symbol:'UNLISTED',name:'仅中文名称'})"),'UNLISTED');
  assert.equal(run("instrumentName({market:'US',symbol:'AAPL',name:'苹果'})"),'Apple Inc.');
  assert.equal(run("instrumentName({market:'HK',symbol:'9999',name:'  Verified provider name  '})"),'Verified provider name');
  assert.equal(run('JSON.stringify(state.dashboard)'),run('before'));
});

test('sentiment rows show a company and its code even without the global dashboard', () => {
  const {run,nodes}=setup();
  run(`renderPulse({watchlist:[{market:'CN',symbol:'601168.SS',name:'西部矿业'}],
    sentiment_by_symbol:[{market:'CN',symbol:'601168.SS',average_score:.4,directional_count:1,news_count:9}]})`);
  const row=nodes.get('sentiment-pulse').children[0],identity=row.children[0];
  assert.equal(identity.children[0].textContent,'西部矿业');
  assert.equal(identity.children[1].textContent,'601168.SS');
  assert.equal(identity.children[2].textContent,'1/9 条有方向');
  assert.match(text(row),/铜、铅、锌/);
});

test('social rankings and sampled opinions show briefs for their own targets', () => {
  const {run, root, nodes} = setup();
  const row = run("socialStockRow({market:'US',symbol:'CONL',name:'COINBASE',signal:{},platform_counts:{}},1)");
  root.append(row); assert.match(text(row), /ETF.*非 COIN 股票/);
  run(`renderSocialWebSamples({platform:'all',sources:[],summary:{},web_samples:[{platform:'x',id:'1',text:'sample',context:{},stock_opinions:{'US:MP':{label:'看多'},'US:MU':{label:'看空'}},analysis:{}}]})`);
  const briefs = nodes.get('social-web-samples').querySelectorAll('[data-instrument-brief]');
  assert.equal(briefs.length, 2);
  assert.match(briefs[0].textContent, /稀土/); assert.match(briefs[1].textContent, /DRAM/);
});

test('forecast and strategy list identities include briefs without changing frozen records', () => {
  const {run, nodes} = setup();
  run(`var record={id:'abc',asset:'BTC',horizon:'1h',up_probability:.6,direction:1,cohort:'test',status:'tracking'};
    var before=JSON.stringify(record);renderResearchRecords([record]);`);
  assert.equal(run('JSON.stringify(record)'), run('before'));
  assert.match(text(nodes.get('research-records')), /去中心化数字资产/);
  run(`renderStrategyCards({total:1,items:[{id:'a',name:'Research title',target:'US:MP',stance:'neutral',version:1,scenarios:{bullish:{},neutral:{},bearish:{}},evidence:[]}]})`);
  assert.match(text(nodes.get('strategy-cards')), /主营：稀土/);
});

test('raw annual statements and forecast inputs resolve through ledger identities, not snapshot object names', () => {
  const {run, nodes} = setup();
  run(`renderResearchInputs({total:2,items:[
    {id:'a',kind:'fundamentals',identity:'US:MU',version:1,payload:{symbol:'MU',company:'Micron'}},
    {id:'b',kind:'forecast_inputs',identity:'GOLD',version:1,payload:{market:{name:'黄金'}}}
  ]})`);
  const briefs = nodes.get('research-inputs').querySelectorAll('[data-instrument-brief]');
  assert.equal(briefs.length, 2); assert.match(briefs[0].textContent, /DRAM/);
  assert.match(briefs[1].textContent, /黄金.*现货/);
  assert.equal(run("instrumentBriefKey({market:{name:'黄金'}})"), '');
});

test('catalog failure does not block the asset UI or trigger per-row network requests', async () => {
  const {run} = setup();
  run("var calls=0;api=async()=>{calls++;throw Error('offline')}");
  await run('loadCompanyBriefs()');
  run("for(let i=0;i<100;i++)instrumentBriefNode('US:MU')");
  assert.equal(run('calls'), 1);
});

test('company monitor headings keep briefs without repeating asset descriptions', () => {
  const html = readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/index.html'), 'utf8');
  for (const key of ['KR:005930.KS','KR:000660.KS']) {
    assert.equal(html.split(`data-instrument-target="${key}"`).length - 1, 2, key);
  }
  for (const key of ['ASSET:GOLD','ASSET:BTC','ASSET:OIL','ASSET:US5Y']) {
    assert.equal(html.split(`data-instrument-target="${key}"`).length - 1, 0, key);
  }
});
