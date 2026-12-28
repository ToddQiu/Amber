const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const vm = require('node:vm');

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.style = {}; this.textContent = ''; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(name, value) { this[name] = value; }
  addEventListener(name, listener) { this[name] = listener; }
}

function setup() {
  const nodes = new Map();
  const html = readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/index.html'), 'utf8');
  for (const match of html.matchAll(/id="([^"]+)"/g)) nodes.set(match[1], new Element('div'));
  const context = vm.createContext({
    document: {
      addEventListener() {}, getElementById: id => nodes.get(id),
      createElement: tag => new Element(tag), createDocumentFragment: () => new Element('fragment'),
      createElementNS: (_, tag) => new Element(tag),
    },
    window: {requestAnimationFrame() {}},
  });
  vm.runInContext(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/app.js'), 'utf8'), context);
  vm.runInContext(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/korea_stocks.js'), 'utf8'), context);
  vm.runInContext(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/assets_view.js'), 'utf8'), context);
  return {nodes, run: code => vm.runInContext(code, context)};
}

const text = node => [node.textContent, ...node.children.map(text)].join(' ');

test('asset and Korean outlook summaries preserve identical markup, translations and sources', () => {
  const {nodes, run} = setup();
  run(`var summary = {tone:'偏空',text:'两条相关新闻',story_count:2,bullish_count:0,bearish_count:2,channel_count:2,
    key_events:[{title:'Earnings fall',title_zh:'盈利下降',url:'https://example.com/earnings',source:'公告'},
      {title:'需求下降',url:'https://example.com/demand'}]};
    renderAssetOutlooks([{asset:'BTC',news_summary:summary,forecast:{available:false}}]);
    renderKoreaStockOutlook({id:'samsung'},{summary,forecast:{available:false}});`);
  const asset = nodes.get('asset-outlook-btc').children[0];
  const korea = nodes.get('kr-stock-outlook-samsung').children[0];
  assert.deepEqual(asset, korea);
  assert.equal(asset.className, 'asset-outlook-section');
  assert.equal(asset.children[0].children[1].className, 'asset-outlook-state negative');
  assert.match(text(asset), /2 条消息.*利多 0.*利空 2.*2 渠道/);
  const links = asset.children[3].children;
  assert.equal(links.length, 2);
  assert.equal(links[0].href, 'https://example.com/earnings');
  assert.equal(links[0].title, '打开 公告 原文');
  assert.match(text(links[0]), /Earnings fall.*盈利下降/);
  assert.equal(links[1].title, '打开 新闻来源 原文');
  for (const link of links) {
    assert.equal(link.target, '_blank');
    assert.equal(link.rel, 'noopener noreferrer');
  }
});

test('shared summary rendering retains each page\'s event selection and forecast units', () => {
  const {nodes, run} = setup();
  run(`var events = [1,2,3].map(id=>({title:'事件'+id,url:'https://example.com/'+id}));
    var summary = {key_events:events};
    renderAssetOutlooks([{asset:'US5Y',news_summary:summary,forecast:{available:true,signal:'上行',
      up_probability:60,down_probability:40,expected_move_bps:5,expected_low:4,expected_high:5,currency:'%'}}]);
    renderKoreaStockOutlook({id:'hynix'},{summary:{key_events:[{title:'无链接'},...events]},
      forecast:{available:true,tone:'偏多',up_probability:60,down_probability:40,
        expected_move_pct:2,expected_low:100,expected_high:120,currency:'KRW'}});`);
  const asset = nodes.get('asset-outlook-us5y');
  const korea = nodes.get('kr-stock-outlook-hynix');
  assert.equal(asset.children[0].children[3].children.length, 2);
  assert.equal(korea.children[0].children[3].children.length, 3);
  assert.match(text(asset), /收益率上行 60\.0 点.*波动 ±5\.00 bp/);
  assert.match(text(korea), /多向 60\.0 点.*波动 ±2\.00%/);
  assert.match(text(korea), /KRW/);
  assert.doesNotMatch(text(korea), /无链接|收益率上行| bp/);
  assert.equal(run('events.length'), 3);
  assert.equal(run('summary.key_events === events'), true);
});

test('oil has its own price, news, units, provenance and no system alert', () => {
  const {nodes, run} = setup();
  run(`renderAssetPriceCards([{key:'OIL',name:'WTI 原油',symbol:'CL=F',subtitle:'WTI 近月期货',
    price:75,currency:'USD',unit:'USD / 桶',delayed:true,price_time:'2026-09-10T07:00:00Z',
    age_seconds:600,quote_status:'delayed',change_24h:1,high_24h:76,low_24h:74,
    source_url:'https://finance.yahoo.com/quote/CL%3DF/',quote_note:'公开源延迟报价'}]);
    renderAssetNewsColumns([{asset:'OIL',title:'Crude oil inventories fall',source:'EIA',
    url:'https://www.eia.gov/todayinenergy/detail.php?id=1',published_at:'2026-09-10T07:00:00Z',
    direction:'bullish',impact_score:.55,summary:'利多油价'}]);`);
  assert.match(text(nodes.get('asset-price-oil')), /WTI 原油/);
  assert.match(text(nodes.get('asset-price-oil')), /USD \/ 桶/);
  assert.match(text(nodes.get('asset-price-oil')), /报价时间 · 实时源缺失/);
  assert.doesNotMatch(text(nodes.get('asset-price-oil')), /75\.00/);
  assert.doesNotMatch(text(nodes.get('asset-price-btc')), /75\.00|WTI/);
  assert.match(text(nodes.get('asset-news-oil')), /EIA|Crude oil/);
  assert.doesNotMatch(text(nodes.get('asset-news-btc')), /Crude oil/);
  const row = nodes.get('asset-news-oil').children[0].children[0];
  assert.equal(row.children.at(-1).href, 'https://www.eia.gov/todayinenergy/detail.php?id=1');
  assert.equal(run('typeof processAssetAlerts'), 'undefined');
});

test('unavailable oil analysis never renders synthetic 0 or 50 percent', () => {
  const {nodes, run} = setup();
  run(`renderProbabilityTable([{asset:'OIL',horizon:'15m',horizon_label:'15分钟',available:false,
    up_probability:null,down_probability:null,drivers:['延迟行情不支持15分钟预测']}]);
    renderAssetOutlooks([{asset:'OIL',news_summary:{text:'过去24小时1条消息',story_count:1},
    forecast:{available:false,signal:'待确认',text:'等待新行情',basis_note:'延迟期货行情'}}]);`);
  assert.match(text(nodes.get('probability-oil')), /--/);
  assert.match(text(nodes.get('probability-oil')), /延迟行情/);
  assert.doesNotMatch(text(nodes.get('probability-oil')), /(?:50|0)\.0%/);
  assert.match(text(nodes.get('asset-outlook-oil')), /过去24小时1条消息/);
  assert.match(text(nodes.get('asset-outlook-oil')), /等待新行情/);
  assert.doesNotMatch(text(nodes.get('asset-outlook-oil')), /上涨 50|下跌 50|基准区间/);
});

test('five year treasury renders yield and basis points, not dollars', () => {
  const {nodes, run} = setup();
  run(`renderAssetPriceCards([{key:'US5Y',name:'美债（五年期）',symbol:'^FVX',subtitle:'5年期收益率',
    price:4.614,currency:'%',unit:'年化收益率 %',change_bps:4.1,change_24h:.9,
    delayed:true,quote_status:'closed',high_24h:4.62,low_24h:4.57,age_seconds:10000,
    price_time:'2026-09-10T07:00:00Z',source_url:'https://finance.yahoo.com/quote/%5EFVX/'}],{},
    {US5Y:{key:'US5Y',price:4.614,change_bps:4.1,price_time:new Date().toISOString(),
    source:'CNBC / Tradeweb',source_url:'https://www.cnbc.com/quotes/US5Y'}});`);
  const output = text(nodes.get('asset-price-us5y'));
  assert.match(output, /4\.614/);
  assert.match(output, /\+4\.10 bp/);
  assert.match(output, /年化收益率 %/);
  assert.match(output, /实时/);
  assert.doesNotMatch(output, /USD|近24小时/);
  assert.equal(run('typeof showNativeAssetNotification'), 'undefined');
});

test('the treasury headline identifies its tick source and separates out-of-date FVX history', () => {
  const {nodes,run} = setup();
  run(`var oldYield={key:'US5Y',name:'美债（五年期）',symbol:'^FVX',price:4.862,currency:'%',
      price_time:new Date(Date.now()-87*3600000).toISOString(),quote_status:'stale',
      high_24h:4.873,low_24h:4.857,chart:[[1,4.87],[2,4.86]]};
    var tick={key:'US5Y',name:oldYield.name,price:4.846,change_bps:-2,quote_status:'live',
      price_time:new Date().toISOString(),source:'CNBC / Tradeweb',unit:'年化收益率 %'};
    renderAssetPriceCards([oldYield],{},{US5Y:tick});`);
  const card=()=>text(nodes.get('asset-price-us5y'));
  assert.match(card(),/Tradeweb/);
  run('oldYield.chart[1][0]=Date.now()-89*3600000;renderAssetPriceCards([oldYield],{},{US5Y:tick})');
  assert.ok(card().includes(run('formatDate(oldYield.chart[1][0],true)')));
  assert.match(card(),/4\.846/);
  assert.doesNotMatch(card(),/4\.873|4\.857|24h 高点/);
  assert.match(card(),/历史|待更新/);
  for(const status of ['closed','delayed','stale','reference','last']){
    assert.equal(run(`recentAssetQuote({...tick,quote_status:'${status}'})`),null);
  }
  run(`renderAssetPriceCards([oldYield],{},{},null,{...tick,source:'东方财富',quote_status:'reference'})`);
  assert.match(card(),/东方财富/);
  assert.match(card(),/4\.846/);
  assert.match(card(),/参考/);
  assert.doesNotMatch(card(),/实时/);
  run(`renderAssetPriceCards([oldYield],{},{},null,{...tick,source:'TradingView',quote_status:'streaming_reference'})`);
  assert.match(card(),/实时参考/);
  assert.match(card(),/TradingView/);
  run(`renderAssetPriceCards([oldYield],{},{},null,{...tick,quote_status:'last',price_time:new Date(Date.now()-2100000).toISOString()})`);
  assert.match(card(),/上次报价/);
  run(`renderAssetPriceCards([oldYield],{},{},null,{...tick,quote_status:'last',price_time:new Date(Date.now()-125000).toISOString()})`);
  assert.match(card(),/上次报价/);
  assert.doesNotMatch(card(),/实时/);
});

test('failed manual polling releases the regular timer and stops stale forecasts until recovery', async () => {
  const {run} = setup();
  run(`window.clearInterval=()=>{};window.setInterval=fn=>{window.poll=fn;return 1};
    api=async()=>{throw Error('offline')};
    renderAssets=data=>{state.assets=data};
    state.assets={runtime:{refresh_in_progress:true}, current_quotes:{US5Y:{
      key:'US5Y',price:4.82,quote_status:'live',source:'CNBC / Tradeweb',
      price_time:new Date(Date.now()-121000).toISOString()}},
      probabilities:[{asset:'US5Y',available:true,up_probability:68}],
      outlooks:[{asset:'US5Y',forecast:{available:true}}]};
    pollAssetStatus()`);
  await run('window.poll()');
  assert.equal(run('state.assetPoller'), null);
  assert.equal(run('state.assets.runtime.refresh_in_progress'),false);
  assert.equal(run('state.assets.probabilities[0].available'),false);
  assert.equal(run('state.assets.outlooks[0].forecast.available'),false);
  assert.equal(run('displayAssetQuote("US5Y",null,state.assets.current_quotes,null,state.assets.treasury_reference).status'),'上次报价');
  await run('api=async()=>({runtime:{},current_quotes:{US5Y:{price:4.85,price_time:new Date().toISOString()}}});refreshAssets()');
  assert.equal(run('displayAssetQuote("US5Y",null,state.assets.current_quotes).status'),'实时');
});

test('stale bitcoin is labelled old and its unavailable outlook has no invented probability', () => {
  const {nodes, run} = setup();
  run(`renderAssetPriceCards([{key:'BTC',name:'Bitcoin',symbol:'BTC-USD',price:100,currency:'USD',
    price_time:'2026-09-10T07:00:00Z',age_seconds:181,quote_status:'stale',source:'Coinbase'}]);
    renderAssetOutlooks([{asset:'BTC',news_summary:{text:'新闻继续收集',story_count:1},
    forecast:{available:false,signal:'待确认',text:'报价超过2分钟未更新，暂停预测'}}]);`);
  assert.match(text(nodes.get('asset-price-btc')), /报价时间 · 实时源缺失/);
  assert.doesNotMatch(text(nodes.get('asset-price-btc')), /undefined|24h 高点 0|24h 低点 0/);
  assert.doesNotMatch(text(nodes.get('asset-price-btc')), /实时成交/);
  assert.match(text(nodes.get('asset-outlook-btc')), /暂停预测/);
  assert.doesNotMatch(text(nodes.get('asset-outlook-btc')), /上涨 50|下跌 50|基准区间/);
});

test('valid treasury closure reference remains visible with its original timestamp', () => {
  const {nodes, run} = setup();
  run(`var treasuryReference={key:'US5Y',name:'美债（五年期）',symbol:'^FVX',price:4.753,
    currency:'%',unit:'年化收益率 %',change_bps:2.1,quote_status:'closed',
    price_time:new Date(Date.now()-48*3600000).toISOString(),source:'Yahoo Finance'};
    renderAssetPriceCards([treasuryReference]);`);
  assert.match(text(nodes.get('asset-price-us5y')), /4\.753/);
  assert.match(text(nodes.get('asset-price-us5y')), /休市参考/);
  assert.match(text(nodes.get('asset-price-us5y')), /\+2\.10 bp/);
  assert.doesNotMatch(text(nodes.get('asset-price-us5y')), /实时源缺失/);
  assert.equal(run('assetReferenceQuote(treasuryReference).price_time'),run('treasuryReference.price_time'));
  for (const override of ["{quote_status:'stale'}", "{restored_from_cache:true}",
    "{price_time:new Date(Date.now()-8*86400000).toISOString()}", "{price_time:new Date(Date.now()+60000).toISOString()}",
    "{quote_status:'delayed'}", "{price:NaN}"]) {
    assert.equal(run(`assetReferenceQuote({...treasuryReference,...${override}})`),null);
  }
  assert.equal(run("assetReferenceQuote({...treasuryReference,quote_status:'delayed',price_time:new Date(Date.now()-600000).toISOString()}).price"),4.753);
});

test('missing and non-finite quotes are unavailable, but a real zero remains numeric', () => {
  const {run} = setup();
  for (const value of ['null','undefined','NaN','Infinity','""','"  "','true','"invalid"']) {
    assert.equal(run(`formatAssetPrice({key:'BTC',price:${value}})`), '--', value);
    assert.equal(run(`signedPercent(${value})`), '--', value);
  }
  assert.equal(run("formatAssetPrice({key:'US5Y',price:0})"), '0.000');
  assert.equal(run('signedPercent(0)'), '+0.00%');
});

test('compact news preview follows evidence status and does not rewrite detailed evidence', () => {
  const {run} = setup();
  run("var news={evidence_status:'insufficient',analysis_summary:'完整分析与证据',impact_reason:'原始影响说明'}");
  assert.equal(run('newsAnalysisPreview(news)'), '证据不足，暂不判断方向。');
  assert.equal(run('news.analysis_summary'), '完整分析与证据');
  assert.equal(run("newsAnalysisPreview({...news,evidence_status:'supported'})"), '原始影响说明');
  assert.match(run("newsAnalysisPreview({analysis_metadata:{evidence_status:'mixed'}})"), /正反证据并存/);
  assert.match(run("newsAnalysisPreview({evidence_status:'legacy'})"), /待复核/);
  assert.match(run("newsAnalysisPreview({analysis_summary:'旧缓存利空'})"), /证据不足/);
  assert.equal(run("newsJudgment({evidence_status:'supported',score:-.2}).polarity"), 'bearish');
});


test('news judgments keep unverified, mixed and historical price observations out of directional labels', () => {
  const {nodes, run} = setup();
  for (const [status, label] of [['insufficient','待核实'], ['legacy','待核实'], ['price_only','行情事实'], ['mixed','多空并存'], ['neutral','中性']]) {
    run(`renderNewsDetailText({title:'1元购？',score:-0.8,horizon:'1-5d',evidence_status:${JSON.stringify(status)},analysis_summary:'旧版强利空'})`);
    assert.equal(nodes.get('detail-score').textContent, label);
    assert.equal(nodes.get('detail-score').className, 'neutral');
    if (status !== 'neutral') assert.doesNotMatch(text(nodes.get('detail-analysis')), /旧版强利空/);
  }
  run(`renderNewsDetailText({title:'公司公告',score:-0.2,evidence_status:'supported',horizon:'1-5d',analysis_summary:'公告显示经营承压'})`);
  assert.equal(nodes.get('detail-score').textContent, '利空 -0.20');
  assert.equal(nodes.get('detail-score').className, 'negative');
  run(`renderNewsDetailText({title:'公司公告',score:0.2,evidence_status:'supported',analysis_summary:'公告显示利润改善'})`);
  assert.equal(nodes.get('detail-score').textContent, '利多 +0.20');
});

test('news detail displays source excerpts and competing explanations without treating missing evidence as bearish', () => {
  const {nodes, run} = setup();
  run(`renderNewsDetailText({title:'1元收购平台',score:0,evidence_status:'insufficient',analysis_summary:'对价本身不足以判断方向。',analysis_metadata:{
    judgment_version:'evidence-v1',facts:[{field:'title',quote:'1元收购平台'},{field:'summary',quote:'未来分期实缴10.2亿元'}],
    positive_case:'取得平台控制权',negative_case:'资金使用效率待评估',transmission:'资本投入到项目回报',missing_information:['项目回报率','实缴节奏']}})`);
  const copy=text(nodes.get('detail-analysis'));
  for(const expected of ['对价本身不足以判断方向','标题摘录：1元收购平台','来源摘录：未来分期实缴10.2亿元',
    '有利因素：取得平台控制权','不利因素：资金使用效率待评估','影响传导：资本投入到项目回报','待核实信息：项目回报率；实缴节奏']) assert.ok(copy.includes(expected),expected);
  assert.equal(nodes.get('detail-score').textContent,'待核实');
});
