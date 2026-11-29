const briefs = require('../static/instruments');
const {newsId} = require('./identifiers');
const STANCES = {bullish: '看多', neutral: '中性', bearish: '看空', unknown: '待确认'};
const STATUSES = {live: '有效报价', delayed: '延迟报价', stale: '已过期', closed: '休市参考', waiting: '等待报价', error: '报价异常'};
const ENTITIES = {listed: '上市公司', private: '非上市公司', investor: '投资机构', ecosystem: '生态组织'};
const DEFAULT_ASSETS = [
  {key: 'GOLD', name: '黄金', unit: 'USD / 盎司'}, {key: 'BTC', name: 'Bitcoin', unit: 'USD'},
  {key: 'OIL', name: 'WTI 原油', unit: 'USD / 桶'}, {key: 'US5Y', name: '五年期美债收益率', unit: '年化 %'}
];

function catalog({includeCustom = true} = {}) {
  const companies = Object.entries(briefs).filter(([key]) => key.startsWith('COMPANY:'));
  const listed = new Set(companies.filter(([, item]) => item.entity === 'listed' && item.ticker).map(([, item]) => 'US:' + item.ticker));
  const standard = Object.entries(briefs).filter(([key]) => !listed.has(key)).map(([key, item]) => ({
    key, name: item.name || (DEFAULT_ASSETS.find(row => 'ASSET:' + row.key === key) || {}).name || key.split(':')[1], alias: item.alias || '', brief: item.text, url: item.source,
    reviewedAt: item.reviewedAt || '时间未知', entity: ENTITIES[item.entity] || (key.startsWith('ASSET:') ? '市场指标' : '股票 / 基金'),
    symbol: key.startsWith('COMPANY:') ? item.ticker || '未上市 / 非交易标的' : key, company: key.startsWith('COMPANY:'),
    earnings:require('./earnings').label(key.startsWith('COMPANY:')?'US:'+item.ticker:key)
  }));
  const custom = !includeCustom || typeof wx === 'undefined' ? [] : require('./workspace').read().watchlist;
  return [...standard.filter(row=>!custom.some(item=>item.key===row.key)),...custom.map(row=>({...row,symbol:row.key,entity:'自建股票池',company:false,
    earnings:require('./earnings').label(row.key)}))];
}

function favoriteKey(row) {
  const key = row.target || (row.key || row.asset ? 'ASSET:' + (row.key || row.asset) : `${row.market}:${row.symbol}`);
  const company = Object.entries(briefs).find(([id, item]) => id.startsWith('COMPANY:') && item.entity === 'listed' && 'US:' + item.ticker === key);
  return company ? company[0] : Object.prototype.hasOwnProperty.call(briefs, key) || typeof wx!=='undefined' && require('./workspace').read().watchlist.some(row=>row.key===key) ? key : '';
}

function numeric(value, digits = 2) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '--';
}

function dateTime(value) {
  if (!value) return '时间未知';
  const at = new Date(value);
  if (!Number.isFinite(at.getTime())) return '时间未知';
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const china = new Date(at.getTime() + 8 * 3600000);
  const pad = number => String(number).padStart(2, '0');
  return `${china.getUTCFullYear()}-${pad(china.getUTCMonth() + 1)}-${pad(china.getUTCDate())} ${pad(china.getUTCHours())}:${pad(china.getUTCMinutes())}`;
}

function brief(row) {
  if (row.business) return row.business;
  const market = row.key || row.asset ? 'ASSET' : row.market;
  const symbol = row.key || row.asset || row.symbol;
  const item = briefs[`${market}:${symbol}`] || briefs[row.target];
  const custom=typeof wx==='undefined'?null:require('./workspace').read().watchlist.find(row=>row.key===`${market}:${symbol}`||row.key===row.target);
  return custom ? custom.brief : item ? item.text : '主营 / 产品资料待补充';
}

function tone(value) { return typeof value !== 'number' ? '' : value > 0 ? 'positive' : value < 0 ? 'negative' : ''; }

function present(view, snapshot, {query = '', stance = 'all', sort = 0, expandedId = '', favorites = []} = {}) {
  const source = snapshot && snapshot.data || {};
  const includes = row => (!query || `${row.name || ''} ${row.target || ''} ${row.key || ''} ${row.symbol || ''} ${row.asset || ''} ${row.title || ''} ${brief(row)}`.toLowerCase().includes(query.toLowerCase())) &&
    (stance === 'all' || row.stance === stance);
  const watch = row => { const key = favoriteKey(row); return {favoriteKey: key, favorite: favorites.includes(key)}; };
  const all = catalog().map(row => ({...row, favorite: favorites.includes(row.key)}));
  const matches = row => !query || `${row.name} ${row.alias} ${row.symbol} ${row.brief} ${row.entity}`.toLowerCase().includes(query.toLowerCase());
  const model = {asOf: snapshot ? dateTime(snapshot.data_as_of) : '', hasSnapshot: Boolean(snapshot), news: [], assets: [], cards: [], movements: [],
    companyCount: all.filter(row => row.company).length,
    companies: all.filter(row => row.company && matches(row)), instruments: all.filter(row => !row.company && matches(row)),
    favorites: all.filter(row => row.favorite && matches(row)), favoriteCount: favorites.length};
  model.news = (source.news || []).filter(includes).map(row => ({...row, ...watch(row), rowId: newsId(row), brief: brief(row), stanceLabel: STANCES[row.stance] || '待确认', time: dateTime(row.published_at),earnings:require('./earnings').label(row.market+':'+row.symbol)}));
  model.movements = (source.movements || []).filter(includes).map(row => ({...row, brief: brief(row), change: numeric(row.change_pct) + '%', tone: tone(row.change_pct)}));
  if (view === 'overview') {
    const stats = source.stats || {};
    model.stats = {count: numeric(stats.news_count, 0), bullish: numeric(stats.bullish, 0), bearish: numeric(stats.bearish, 0)};
    model.newsTime = dateTime(source.freshness && source.freshness.news_collected_at);
    const news = require('./news');
    model.dailySummary = news.summary(source.news || []);
    model.sentiments = news.sentiment(source.news || []).slice(0,4).map(row=>({...row,
      latest:dateTime(row.latest),earnings:require('./earnings').label(row.id)}));
  }
  if (view === 'portfolio') {
    if (sort === 0) model.favorites.sort((a, b) => favorites.indexOf(b.key) - favorites.indexOf(a.key));
    else model.favorites.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'));
  }
  if (view === 'market') {
    model.assets = DEFAULT_ASSETS.map(base => ({...base, quote_status: 'waiting',
      ...(source.assets || []).find(row => row.key === base.key)})).filter(includes).map(row => {
      let status = row.quote_status;
      const age = Date.now() - new Date(row.price_time).getTime();
      if (status === 'live' && (!Number.isFinite(age) || age < -60000 || age > 180000)) status = 'stale';
      const change = row.key === 'US5Y' ? row.change_bps : row.change_24h;
      return {...row, ...watch(row), brief: brief(row), priceText: numeric(row.price, row.key === 'US5Y' ? 3 : 2),
        change: typeof change === 'number' && Number.isFinite(change) ? numeric(change) + (row.key === 'US5Y' ? ' bp' : '%') : '--',
        changeLabel: row.change_label || (row.key === 'US5Y' ? '较前收' : '24h'), tone: tone(change),
        status: STATUSES[status] || '状态未知', time: dateTime(row.price_time)};
    });
  }
  if (view === 'research') {
    model.total = numeric(source.total, 0);
    model.cards = (source.items || []).filter(includes).map(row => ({...row, brief: brief(row),
      stanceLabel: STANCES[row.stance] || '待确认', expanded: row.id === expandedId,
      status: row.assessment_status === 'conditional' ? '有条件判断' : '资料不足',
      scenariosList: ['bullish', 'neutral', 'bearish'].map(key => ({label: STANCES[key], ...(row.scenarios || {})[key]}))}));
  }
  return model;
}

module.exports = {present, numeric, dateTime, brief, catalog, favoriteKey};
