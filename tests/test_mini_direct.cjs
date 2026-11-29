const test = require('node:test');
const assert = require('node:assert/strict');
const direct = require('../miniprogram/services/direct');
const config = require('../miniprogram/config');
const now = () => new Date().toISOString();
const epoch = () => String(Math.floor(Date.now() / 1000));
function news(rows = []) { return {result: {status: {code: 0}, data: rows}}; }
function row(title = '微软与英伟达公布合作资料', extra = {}) {
  return {title, url: 'https://finance.sina.com.cn/test-public.shtml', ctime: epoch(), ...extra};
}
function fixture() {
  const requests = [], storage = new Map();
  config.dataMode = 'direct';
  config.apiBase = '';
  global.wx = {request: options => requests.push(options), getStorageSync: key => storage.get(key),
    setStorageSync: (key, value) => storage.set(key, value), removeStorageSync: key => storage.delete(key)};
  delete require.cache[require.resolve('../miniprogram/services/api')];
  return {api: require('../miniprogram/services/api'), requests, storage};
}

test('public news preserves original publication time, drops malformed/unsafe rows and deduplicates', () => {
  const publication = epoch();
  const items = direct.parseNews(news([row('微软与英伟达公布合作资料', {ctime: publication, intime: '1', token: 'must-not-export'}),
    row(), row('坏链接', {url: 'https://finance.sina.com.cn@evil.invalid/a'}), row('坏时间', {ctime: ''}),
    row('未来新闻', {ctime: '9999999999'}), row('旧新闻', {ctime: '1000000000'})]), now());
  assert.equal(items.length, 1);
  assert.equal(items[0].published_at, new Date(Number(publication) * 1000).toISOString());
  assert.equal(items[0].stance, 'unknown');
  assert.equal(items[0].symbol, '');
  assert.doesNotMatch(JSON.stringify(items), /must-not-export/);
  assert.throws(() => direct.parseNews('<html/>', now()));
});

test('negation and multi-company headlines are not blindly assigned bullishness', () => {
  const titles = ['微软否认上调业绩指引', '苹果利好而微软利空', '微软预计明年改善但本季仍有风险'];
  const items = direct.parseNews(news(titles.map((title, index) => row(title, {url: 'https://finance.sina.com.cn/' + index}))), now());
  assert.ok(items.every(item => item.stance === 'unknown'));
  assert.equal(items.find(item => item.title.startsWith('微软否认')).symbol, 'MSFT');
  assert.match(items.find(item => item.title.startsWith('微软否认')).business, /微软|Microsoft/);
  assert.ok(items.every(item => !('probability' in item) && !('score' in item)));
});

test('company attribution uses entity names, never broad directory search categories', () => {
  const catalog=require('../miniprogram/static/instruments');
  assert.ok(Object.keys(require('../miniprogram/static/company_names')).every(key=>catalog[key]),'Every entity alias must have a real catalog key');
  const items = direct.parseNews(news([row('网络安全与企业内容管理行业最新动态')]), now());
  assert.equal(items[0].target, '');
  assert.equal(items[0].symbol, '');
});

test('gold spot and BTC venue-specific prices use provider time, not collection time', () => {
  const gold = direct.parseGold({symbol: 'XAU', currency: 'USD', price: '1234.50', updatedAt: now()});
  assert.equal(gold.price, 1234.5);
  assert.equal(gold.change_24h, null);
  const btc = direct.parseBtc({price: '110', time: now()}, {open: '100'});
  assert.ok(Math.abs(btc.change_24h - 10) < 0.00001);
  assert.equal(direct.parseBtc({price: '110', time: now()}).change_24h, null);
  assert.throws(() => direct.parseGold({symbol: 'BTC', currency: 'USD', price: 1, updatedAt: now()}));
  assert.throws(() => direct.parseBtc({price: 'NaN', time: now()}));
  assert.throws(() => direct.parseBtc({price: 100, time: '2026-10-10T12:00:00'}));
  assert.throws(() => direct.parseBtc({price: 100, time: '2026-02-30T12:00:00Z'}));
  assert.throws(() => direct.parseBtc({price: 100, time: '2999-01-01T00:00:00Z'}));
  assert.equal(direct.parseGold({symbol: 'XAU', currency: 'USD', price: 1, updatedAt: '2020-01-01T00:00:00Z'}).quote_status, 'stale');
});

test('oil reference does not pretend to be a specified month or compute an invented 24h change', () => {
  const rowDate = new Date(Date.now() - 3600000).toISOString().slice(0, 19).replace('T', ' ');
  const oil = direct.parseOil({minLine_1d: [['header'], ['10:00', '90.5', 0, 0, '90', rowDate]]});
  assert.equal(oil.price, 90.5);
  assert.equal(oil.change_24h, null);
  assert.equal(oil.delayed, true);
  assert.match(oil.quote_note, /未标明具体合约/);
  assert.equal(oil.price_time, new Date(rowDate.replace(' ', 'T') + '+08:00').toISOString());
  assert.throws(() => direct.parseOil({minLine_1d: []}));
});

test('treasury is daily DGS5 yield, exact observation date, bp relative to prior nonmissing release', () => {
  const end = new Date(Date.now() - 86400000).toISOString().slice(0, 10);
  const earlier = new Date(Date.now() - 3 * 86400000).toISOString().slice(0, 10);
  const missing = new Date(Date.now() - 2 * 86400000).toISOString().slice(0, 10);
  const bond = direct.parseTreasury('observation_date,DGS5\n' + earlier + ',5.03\n' + missing + ',\n' + end + ',4.99\n');
  assert.equal(bond.price_time, end);
  assert.equal(bond.price, 4.99);
  assert.equal(bond.change_bps, -4);
  assert.equal(bond.delayed, true);
  assert.match(bond.change_label, /公布日/);
  assert.throws(() => direct.parseTreasury('observation_date,DGS10\n' + end + ',4.99'));
});

test('direct network reads need no owner server or credentials and share parser validation', async () => {
  const {api, requests, storage} = fixture();
  assert.equal(api.configured(), true);
  const task = api.snapshot('overview');
  const request = requests.shift();
  assert.equal(request.url, direct.URLS.news);
  assert.equal(request.header, undefined);
  assert.equal(request.data, undefined);
  request.success({statusCode: 200, data: news([row()])});
  const result = await task;
  assert.equal(result.data.news.length, 1);
  assert.equal(storage.get('signal.public.overview').origin, 'direct-v1');
  const second = await api.snapshot('overview');
  assert.equal(second.data.news.length, 1);
  assert.equal(requests.length, 0);
  await assert.rejects(api.snapshot('portfolio'), /不提供公开/);
});

test('rate limits back off, old cache survives, domain-denied errors are actionable', async () => {
  const {api, requests} = fixture();
  const task = api.snapshot('overview');
  const rejection = assert.rejects(task, /限流/);
  requests.shift().success({statusCode: 429});
  await rejection;
  await assert.rejects(api.snapshot('overview'), /限流/);
  assert.equal(requests.length, 0);
  api.clearMemory();
  const denied = api.snapshot('overview');
  const deniedAssertion = assert.rejects(denied, /request 域名/);
  requests.shift().fail({errMsg: 'request:fail url not in domain list'});
  await deniedAssertion;
});

test('background invalidates all direct results and bootstrap is not falsely marked new', async () => {
  const {api, requests, storage} = fixture();
  const before = api.cached('overview');
  const task = api.snapshot('overview');
  const rejection = assert.rejects(task, /页面已暂停/);
  api.suspend();
  requests.shift().success({statusCode: 200, data: news([row()])});
  await rejection;
  assert.equal(storage.has('signal.public.overview'), false);
  assert.deepEqual(api.cached('overview'), before);
});

test('partial provider failures are visible, no fake prices or calibrated probability claims', async () => {
  const request = async url => {
    if (url === direct.URLS.news) return {data: news([row('黄金走势线索')]), fetchedAt: now()};
    if (url === direct.URLS.gold) return {data: {symbol: 'XAU', currency: 'USD', price: 1234, updatedAt: now()}, fetchedAt: now()};
    throw new Error('网络连接失败');
  };
  const market = await direct.snapshot('market', request);
  assert.equal(market.data.assets[0].price, 1234);
  assert.ok(market.data.assets.slice(1).every(row => row.price === null && row.quote_status === 'error'));
  assert.match(market.warning, /原油/);
  const research = await direct.snapshot('research', request);
  assert.equal(research.data.total, 4);
  assert.ok(research.data.items.every(row => row.stance === 'unknown' && row.assessment_status === 'insufficient'));
  assert.equal(research.data.items[0].evidence[0].role, 'lead');
  assert.doesNotMatch(JSON.stringify(research.data), /"probability"|"score"/);
});
