const {catalog} = require('./presentation');
const newsEngine = require('./news');

const URLS = {
  news: 'https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2516&num=50&page=1',
  gold: 'https://api.gold-api.com/price/XAU',
  btc: 'https://api.exchange.coinbase.com/products/BTC-USD/ticker',
  btcStats: 'https://api.exchange.coinbase.com/products/BTC-USD/stats',
  oil: 'https://stock.finance.sina.com.cn/futures/api/json_v2.php/GlobalFuturesService.getGlobalFuturesMinLine?symbol=CL',
  treasury: 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS5'
};
const DOMAINS = [...new Set(Object.values(URLS).map(url => url.match(/^https:\/\/[^/]+/)[0])),
  'https://query1.finance.yahoo.com','https://query2.finance.yahoo.com',
  'https://fundsuggest.eastmoney.com','https://api.fund.eastmoney.com','https://scanner.tradingview.com','https://web.ifzq.gtimg.cn','https://api.nasdaq.com'];

function numeric(value) {
  if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) return null;
  const result = Number(value);
  return Number.isFinite(result) ? result : null;
}
function iso(value) {
  const explicitZone = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(value);
  const normalized = explicitZone ? value.replace(/(\.\d{3})\d+(?=Z|[+-])/, '$1') : '';
  const time = explicitZone ? new Date(normalized).getTime() : NaN;
  if (!Number.isFinite(time) || time <= 0 || time > Date.now() + 60000) throw new Error('来源时间无效');
  if (new Date(value.slice(0, 10) + 'T00:00:00Z').toISOString().slice(0, 10) !== value.slice(0, 10)) throw new Error('来源日期无效');
  return new Date(time).toISOString();
}
function price(value) {
  const result = numeric(value);
  if (result === null || result <= 0) throw new Error('来源报价无效');
  return result;
}
function status(at, delayed = false) {
  const age = Date.now() - new Date(at).getTime();
  return age > (delayed ? 7 * 86400000 : 180000) ? 'stale' : delayed ? 'delayed' : 'live';
}
function clean(value, limit = 500) {
  return typeof value === 'string' ? value.replace(/<[^>]*>/g, '').replace(/&amp;/g, '&').trim().slice(0, limit) : '';
}
function articleUrl(value) {
  return typeof value === 'string' && /^https:\/\/finance\.sina\.(?:com\.cn|cn)\/[^\s]*$/i.test(value) ? value : '';
}

const TOPICS = newsEngine.TOPICS;
function parseNews(payload, collectedAt) {
  if (!payload || !payload.result || !payload.result.status || payload.result.status.code !== 0 ||
    !Array.isArray(payload.result.data)) throw new Error('中文资讯格式发生变化');
  const seen = new Set();
  const news = [];
  const directory = catalog({includeCustom:false});
  for (const row of payload.result.data.slice(0, 100)) {
    if (!row || typeof row !== 'object') continue;
    const title = clean(row.title), summary = clean(row.intro,3000), url = articleUrl(row.url), stamp = numeric(row.ctime);
    if (!title || !url || stamp === null || stamp <= 0) continue;
    const at = stamp * 1000;
    if (at > Date.now() + 60000 || at < Date.now() - 7 * 86400000) continue;
    const key = title.toLowerCase().replace(/\s+/g, '');
    if (seen.has('title:' + key) || seen.has('url:' + url)) continue;
    seen.add('title:' + key);
    seen.add('url:' + url);
    const topics = Object.keys(TOPICS).filter(key => TOPICS[key].test(title+' '+summary));
    const item = newsEngine.analyze({title, summary, url, source: clean(row.media_name) || '新浪财经', published_at: new Date(at).toISOString(),
      collected_at: collectedAt, topics, asset: topics.length === 1 ? topics[0] : '',
      stance:'unknown'},directory);
    const companies = item.assessments.filter(item=>!item.target.startsWith('ASSET:'));
    const one = companies.length === 1 ? companies[0] : null;
    news.push({...item,target:one?one.target:'',market:one?one.target.split(':')[0]:'',symbol:one?one.target.split(':')[1]:'',
      business:companies.length?companies.map(item=>item.name+'：'+item.business).join('\n'):topics.length?'':'公开财经事件；影响公司及产业链仍需核对原文。'});
  }
  return news.sort((a, b) => b.published_at.localeCompare(a.published_at)).slice(0, 100);
}

function parseGold(payload) {
  if (!payload || payload.symbol !== 'XAU' || payload.currency !== 'USD') throw new Error('黄金标的或币种不符');
  const at = iso(payload.updatedAt);
  return {key: 'GOLD', name: '黄金', symbol: 'XAU-USD', price: price(payload.price), price_time: at,
    unit: 'USD / 盎司', currency: 'USD', source: 'Gold API · XAU 现货', quote_status: status(at), delayed: false,
    change_label: '变动', change_24h: null, quote_note: '公开现货参考报价；此接口未提供同口径 24h 基准，不用期货涨幅替代。'};
}
function parseBtc(payload, stats) {
  const at = iso(payload && payload.time), current = price(payload && payload.price);
  const open = stats && numeric(stats.open);
  return {key: 'BTC', name: 'Bitcoin', symbol: 'BTC-USD', price: current, price_time: at, unit: 'USD', currency: 'USD',
    source: 'Coinbase Exchange · BTC/USD', quote_status: status(at), delayed: false,
    change_24h: open > 0 ? (current / open - 1) * 100 : null, change_label: '24h',
    quote_note: open > 0 ? 'Coinbase 单一交易场所参考价，非全市场统一价格。' : '24h 基准暂不可用；不影响当前报价。'};
}
function parseOil(payload) {
  const lines = payload && payload.minLine_1d;
  if (!Array.isArray(lines)) throw new Error('WTI 参考序列格式发生变化');
  const valid = lines.filter(row => Array.isArray(row) && row.length === 6 &&
    /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(row[5]) && numeric(row[1]) > 0);
  if (!valid.length) throw new Error('WTI 参考序列没有有效数据');
  valid.sort((a, b) => a[5].localeCompare(b[5]));
  const row = valid[valid.length - 1], at = iso(row[5].replace(' ', 'T') + '+08:00');
  return {key: 'OIL', name: 'WTI 原油', symbol: 'CL', price: price(row[1]), price_time: at, unit: 'USD / 桶', currency: 'USD',
    source: '新浪财经 · CL 参考序列', quote_status: status(at, true), delayed: true, change_24h: null, change_label: '变动',
    business: '市场指标：WTI 原油 CL 参考序列。当前接口未注明具体交割月份；不等于 SCO 所跟踪的多期限期货指数。',
    quote_note: '来源未标明具体合约及延迟长度，按参考序列展示；原始时间未带时区，按北京时间解释，非即时近月合约报价。'};
}
function parseTreasury(csv) {
  if (typeof csv !== 'string' || csv.length > 20000) throw new Error('五年期美债数据格式异常');
  const lines = csv.trim().split(/\r?\n/);
  if (lines.shift() !== 'observation_date,DGS5') throw new Error('美债期限或指标不符');
  const observations = lines.flatMap(line => {
    // FRED's two-column export contains dates and numeric values only; reject any other CSV shape.
    const match = /^(\d{4}-\d{2}-\d{2}),(-?\d+(?:\.\d+)?)$/.exec(line);
    if (!match || numeric(match[2]) < 0) return [];
    iso(match[1] + 'T00:00:00Z');
    return [{date: match[1], value: Number(match[2])}];
  }).sort((a, b) => a.date.localeCompare(b.date));
  if (!observations.length) throw new Error('五年期美债没有有效观测值');
  const latest = observations[observations.length - 1], previous = observations[observations.length - 2];
  return {key: 'US5Y', name: '五年期美债收益率', symbol: 'DGS5', price: latest.value, price_time: latest.date,
    unit: '年化 %', currency: '%', source: 'FRED / 美国财政部 · DGS5 日频', quote_status: status(latest.date, true), delayed: true,
    change_bps: previous ? Number(((latest.value - previous.value) * 100).toFixed(4)) : null,
    change_label: '较上一公布日', business: '市场指标：美国财政部五年期固定期限国债收益率（日频），不是债券价格，也不是盘中 Cboe 指数。',
    quote_note: '日频观测，不是实时行情；显示的是数据观测日期，通常晚于交易日发布。收益率上行不等于债券价格上涨。'};
}

const SCENARIOS = {
  GOLD: ['实际利率下降、美元走弱的情景', '实际利率与美元资料同时支持，且现货价格确认', '实际利率回升或美元转强', '通胀与利率信号互相抵消', '实际利率上升、美元走强的情景', '实际利率和美元走向逆转'],
  BTC: ['资金流入与风险偏好改善的情景', '核对 ETF 净流入、流动性和价格确认，不能只看交易所报价', '资金转为持续净流出或监管冲击', '资金流、监管及价格信号混合', '资金流出或风险偏好恶化的情景', '资金流与流动性持续改善'],
  OIL: ['供应收缩、需求保持的情景', '库存、产量和需求数据支持，并核对当前期货合约', '需求下滑或供应恢复', '供应与需求变化相互抵消', '需求转弱或供应增加的情景', '库存下降或供应重新收缩'],
  US5Y: ['五年期收益率上行的情景，不等于债券看多', '通胀、就业和政策预期指向更高利率', '通胀降温或政策转松', '经济与政策信号分化，收益率区间波动', '五年期收益率下行的情景，债券价格可能反向', '通胀回升或政策收紧']
};
function researchCards(assets, news) {
  return assets.map(row => {
    const related = news.filter(item => item.topics.includes(row.key)).slice(0, 5), scenario = SCENARIOS[row.key];
    const recent = newsEngine.summary(news,'ASSET:'+row.key);
    return {id: 'public-direct-' + row.key, target: 'ASSET:' + row.key, name: row.name + ' · 资料跟踪', business: row.business || '',
      stance: 'unknown', assessment_status: 'insufficient', data_as_of: row.price_time || (related[0] || {}).published_at || '',
      facts: (typeof row.price === 'number' ? row.source + ' 返回 ' + row.price + ' ' + row.unit + '，来源时间 ' + row.price_time + '。' : '报价尚未取得。') +
        '\n'+recent.text+'\n'+recent.coverage+'\n标题和摘录不是已核验事实。',
      fundamentals: '尚未同步完整基本面、资金流或宏观数据，不能据单一报价得出投资结论。',
      valuation: '未取得同口径估值或预期基准，不称超预期，不生成上涨概率。', macro: '以下为待验证的传导情景，不代表当前条件已经成立。',
      scenarios: {bullish: {thesis: scenario[0], conditions: scenario[1], invalidation: scenario[2]},
        neutral: {thesis: scenario[3], conditions: '数据未充分指向单一方向', invalidation: '获得相互验证的新资料'},
        bearish: {thesis: scenario[4], conditions: '用原始数据验证对应假设', invalidation: scenario[5]}},
      risks: row.quote_note || '来源暂不可用；缺失数据不应被当作中性或低风险。', review: '暂未复盘，未产生自动交易指令。',
      evidence: related.map(item => ({url: item.url, excerpt: item.title, role: 'lead', as_of: item.published_at}))};
  });
}

async function snapshot(view, request, {history = [], onNews = () => {}} = {}) {
  if (!['overview', 'market', 'research'].includes(view)) throw new Error('此页面不提供公开数据接口');
  const errors = [];
  async function load(label, url, parser, ttl) {
    try { const result = await request(url, ttl); return parser(result.data, result.fetchedAt); }
    catch (error) { errors.push(label + '：' + error.message); return null; }
  }
  let newsFetchedAt;
  const newsTask = load('中文资讯', URLS.news, (payload,at)=>{const rows=parseNews(payload,at);newsFetchedAt=at;return rows;}, 60000);
  let assets = [];
  if (view !== 'overview') {
    const since = new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10);
    const quotes = await Promise.all([
      load('黄金', URLS.gold, parseGold, 30000),
      load('BTC', URLS.btc, payload => parseBtc(payload), 30000),
      load('原油', URLS.oil, parseOil, 300000),
      load('美债', URLS.treasury + '&cosd=' + since, parseTreasury, 3600000)
    ]);
    if (quotes[1]) {
      try { const stats = await request(URLS.btcStats, 60000); quotes[1] = parseBtc({time: quotes[1].price_time, price: quotes[1].price}, stats.data); }
      catch (_) { /* A missing 24h baseline must not discard a valid ticker. */ }
    }
    assets = ['GOLD', 'BTC', 'OIL', 'US5Y'].map((key, index) => quotes[index] || {key,
      name: ['黄金', 'Bitcoin', 'WTI 原油', '五年期美债收益率'][index], quote_status: 'error', price: null,
      quote_note: errors.find(error => error.startsWith(['黄金', 'BTC', '原油', '美债'][index] + '：')) || '来源暂不可用'});
  }
  const news = await newsTask;
  if (news === null && !assets.some(row => typeof row.price === 'number')) throw new Error(errors.join('；') || '公开来源暂不可用');
  const directory = catalog({includeCustom:false});
  const actualNews = newsEngine.merge([...(news || []),...history]).map(row=>newsEngine.analyze(row,directory));
  onNews(actualNews);
  let data;
  if (view === 'overview') data = {news: actualNews, movements: [], freshness: {news_collected_at: newsFetchedAt || actualNews[0] && actualNews[0].collected_at},
    stats: {news_count: actualNews.length,...Object.fromEntries(['bullish','bearish','neutral','unknown'].map(stance=>[stance,actualNews.filter(row=>row.stance===stance).length]))}};
  if (view === 'market') data = {assets, news: actualNews.filter(row => row.topics.length)};
  if (view === 'research') { const items = researchCards(assets, actualNews); data = {items, total: items.length, offset: 0}; }
  const times = actualNews.map(row => row.published_at).concat(assets.map(row => row.price_time).filter(Boolean)).sort();
  return {schema_version: 1, audience: 'public', read_only: true, view, data_as_of: times[times.length - 1] || '',
    served_at: new Date().toISOString(), warning: errors.join('；'), data};
}

module.exports = {URLS, DOMAINS, snapshot, parseNews, parseGold, parseBtc, parseOil, parseTreasury, researchCards};
