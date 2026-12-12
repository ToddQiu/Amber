const config = require('../config');
const direct = require('./direct');
const bootstrap = require('../static/bootstrap');
const newsEngine = require('./news');
const VIEWS = ['overview', 'market', 'research'];
let generation = 0;
const memory = new Map();
const resources = new Map();

function configured() {
  if (config.dataMode === 'direct') return true;
  return /^https:\/\/(?!localhost(?=[:/]|$))(?!\d+(?:\.\d+){3}(?=[:/]|$))[a-z0-9.-]+(?::443)?$/i.test(config.apiBase);
}

function valid(result, view) {
  if (!result || result.schema_version !== 1 || result.view !== view || result.read_only !== true ||
    result.audience !== 'public' || !result.data || typeof result.data !== 'object' || Array.isArray(result.data)) return false;
  const fields = {overview: ['freshness', 'stats', 'news', 'movements'], market: ['assets', 'news'], research: ['items', 'total', 'offset']};
  if (Object.keys(result.data).some(key => !fields[view].includes(key))) return false;
  return ['news', 'movements', 'assets', 'items'].every(key => result.data[key] === undefined ||
    (Array.isArray(result.data[key]) && result.data[key].every(row => row && typeof row === 'object' && !Array.isArray(row))));
}

function cacheKey(view) { return 'signal.public.' + view; }
function origin() { return config.dataMode === 'direct' ? 'direct-v1' : config.apiBase; }
function suspend() {
  generation += 1;
  for (const [key, state] of resources) if (state.pending) resources.delete(key);
}
function clearMemory() {
  suspend();
  memory.clear();
  resources.clear();
  VIEWS.forEach(view => wx.removeStorageSync(cacheKey(view)));
  wx.removeStorageSync(newsEngine.KEY);
}

function cached(view) {
  if (!VIEWS.includes(view)) return null;
  let stored = memory.get(view);
  if (!stored) try { stored = wx.getStorageSync(cacheKey(view)); } catch (_) { /* Public cache is optional. */ }
  if (stored && stored.origin === origin() && valid(stored.snapshot, view)) return stored.snapshot;
  return config.dataMode === 'direct' && valid(bootstrap[view], view) ? bootstrap[view] : null;
}

async function readSource(url, ttl, {recheck = false, body = null} = {}) {
  const host = (url.match(/^https:\/\/[^/]+/) || [])[0];
  if (!direct.DOMAINS.includes(host)) throw new Error('数据来源不在允许范围');
  if(body&&!/^https:\/\/scanner\.tradingview\.com\/(america|china|hongkong|korea)\/scan$/.test(url))throw new Error('来源不支持POST查询');
  const resourceKey=body?url+'#'+JSON.stringify(body):url;
  const entry = resources.get(resourceKey);
  if (entry && entry.pending) return entry.pending;
  if (!recheck && entry && entry.expires > Date.now()) return entry.result;
  // A manual check may follow a repaired domain configuration, but never bypasses rate limits.
  if (entry && entry.retryAt > Date.now() && !(recheck && entry.failureKind === 'domain')) throw new Error(entry.error || '来源限流，稍后重试');
  const startGeneration = generation;
  const state = {pending: null};
  resources.set(resourceKey, state);
  state.pending = new Promise((resolve, reject) => wx.request({url, method: body?'POST':'GET',...(body?{data:body,header:{'Content-Type':'application/json'}}:{}),timeout: 12000,
    dataType: url.includes('fredgraph.csv')||url.includes('/jsonp_v2.php/') ? 'text' : 'json', responseType: 'text',
    success(response) {
      if (startGeneration !== generation) return reject(new Error('页面已暂停，请重新刷新'));
      if (response.statusCode !== 200) {
        const retry = response.header && (response.header['Retry-After'] || response.header['retry-after']);
        const retryMs = Number.isFinite(Number(retry)) ? Number(retry) * 1000 : new Date(retry).getTime() - Date.now();
        state.retryAt = Date.now() + (response.statusCode === 429 ? Math.max(300000, Number.isFinite(retryMs) ? retryMs : 0) : 60000);
        state.failureKind = 'http';
        state.error = response.statusCode === 429 ? '来源限流，稍后重试（HTTP 429）' : '来源拒绝或未完成请求（HTTP '+response.statusCode+'）';
        state.failedAt = new Date().toISOString();
        return reject(new Error(state.error));
      }
      const size = typeof response.data === 'string' ? response.data.length : JSON.stringify(response.data || {}).length;
      if (size > 600000) {
        state.error = '来源响应过大';state.failureKind = 'size';state.failedAt = new Date().toISOString();state.retryAt = Date.now()+60000;
        return reject(new Error(state.error));
      }
      const result = {data: response.data, fetchedAt: new Date().toISOString()};
      state.result = result;
      state.expires = Date.now() + ttl;
      resolve(result);
    },
    fail(error) {
      const domainBlocked = /not in domain|不在.*域名/.test(error && error.errMsg || '');
      state.failureKind = domainBlocked ? 'domain' : 'network';
      state.error = domainBlocked ? '微信尚未允许该来源的 request 域名：'+host.replace('https://','') : '网络连接失败，请检查网络后重试';
      state.retryAt = Date.now() + (domainBlocked ? 900000 : 60000);
      state.failedAt = new Date().toISOString();
      reject(new Error(state.error));
    }
  }));
  try { return await state.pending; } finally { state.pending = null; }
}

async function snapshot(view) {
  if (!VIEWS.includes(view)) throw new Error('此页面不提供公开数据接口');
  if (!configured()) throw new Error('公开数据服务尚未配置');
  const startGeneration = generation;
  let receivedNews;
  const result = config.dataMode === 'direct' ? await direct.snapshot(view, readSource,{history:newsEngine.readArchive(),onNews:rows=>{receivedNews=rows;}}) : await new Promise((resolve, reject) => wx.request({
    url: config.apiBase + '/public/v1/' + view, method: 'GET', timeout: 12000,
    header: {'content-type': 'application/json'},
    success(response) {
      if (startGeneration !== generation) return reject(new Error('页面已暂停，请重新刷新'));
      if (response.statusCode !== 200) return reject(new Error('公开数据暂时不可用，请稍后重试'));
      resolve(response.data);
    },
    fail() { reject(new Error('网络连接失败，请检查网络后重试')); }
  }));
  if (startGeneration !== generation) throw new Error('页面已暂停，请重新刷新');
  if (!valid(result, view)) throw new Error('公开数据版本不兼容，请更新小程序');
  if (receivedNews) {
    try { newsEngine.remember(receivedNews); }
    catch (_) { result.warning = [result.warning,'新闻历史缓存未保存；当前结果仍可查看'].filter(Boolean).join('；'); }
  }
  if (config.dataMode === 'direct' && view === 'market') {
    const previous = cached(view);
    result.data.assets = result.data.assets.map(row => {
      const old = previous && previous.data.assets.find(item => item.key === row.key && typeof item.price === 'number');
      return row.price === null && old ? {...old, quote_status: 'stale', quote_note: row.quote_note + '；保留上次参考报价。'} : row;
    });
  }
  const stored = {origin: origin(), snapshot: result};
  memory.set(view, stored);
  try { wx.setStorageSync(cacheKey(view), stored); } catch (_) { /* Storage failure must not discard a successful public read. */ }
  if (config.dataMode === 'direct' && ['overview','market'].includes(view)) {
    const market = view === 'market' ? result : cached('market');
    if (market) {
      const items = direct.researchCards(market.data.assets,result.data.news);
      const research = {...result,view:'research',data:{items,total:items.length,offset:0}};
      const updated = {origin:origin(),snapshot:research};
      memory.set('research',updated);
      try { wx.setStorageSync(cacheKey('research'),updated); } catch (_) { /* Current research remains available in memory. */ }
    }
  }
  return result;
}

function news() {
  const rows = [...newsEngine.readArchive(),...VIEWS.flatMap(view=>((cached(view)||{}).data||{}).news||[])];
  const directory = require('./presentation').catalog({includeCustom:false});
  return newsEngine.merge(rows).map(row=>newsEngine.analyze(row,directory));
}
function sourceStatus() {
  const labels={'https://feed.mix.sina.com.cn':'中文新闻','https://api.exchange.coinbase.com':'BTC / 历史','https://api.gold-api.com':'黄金现货',
    'https://stock.finance.sina.com.cn':'原油 / 美股分钟备用','https://fred.stlouisfed.org':'五年期美债','https://query1.finance.yahoo.com':'股票 / 韩股图表',
    'https://query2.finance.yahoo.com':'备用股票图表','https://fundsuggest.eastmoney.com':'基金检索','https://api.fund.eastmoney.com':'基金净值历史',
    'https://web.ifzq.gtimg.cn':'备用证券报价','https://scanner.tradingview.com':'同行财务指标'};
  return direct.DOMAINS.map(host=>{
    const entries=[...resources.entries()].filter(([url])=>url.startsWith(host+'/')).map(([,state])=>state);
    const latest=entries.sort((a,b)=>(b.failedAt||b.result&&b.result.fetchedAt||'').localeCompare(a.failedAt||a.result&&a.result.fetchedAt||''))[0];
    return {host,label:labels[host],status:!latest?'尚未请求':latest.pending?'请求中':latest.error?latest.error:'已收到响应（非实时授权）',
      time:latest?(latest.failedAt||latest.result&&latest.result.fetchedAt||''):''};
  });
}
module.exports = {configured, snapshot, cached, suspend, clearMemory, readSource,news,sourceStatus};
