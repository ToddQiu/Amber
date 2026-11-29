const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const config = require('../miniprogram/config');
const {present, numeric, dateTime, brief, catalog, favoriteKey} = require('../miniprogram/services/presentation');

function fixture() {
  const requests = [], storage = new Map();
  config.dataMode = 'gateway';
  config.apiBase = 'https://api.testing.invalid';
  global.wx = {request: options => requests.push(options),
    getStorageSync: key => storage.get(key), setStorageSync: (key, value) => storage.set(key, value),
    removeStorageSync: key => storage.delete(key), showToast() {}, stopPullDownRefresh() {}};
  for (const file of ['api', 'page']) delete require.cache[require.resolve('../miniprogram/services/' + file)];
  const api = require('../miniprogram/services/api');
  return {api, requests, storage};
}
function snapshot(view, data = {}) {
  return {schema_version: 1, audience: 'public', read_only: true, view, data_as_of: '2026-10-08T03:00:00Z', data};
}

test('unconfigured service and owner routes never issue a network request', async () => {
  const {api, requests} = fixture();
  config.apiBase = '';
  await assert.rejects(api.snapshot('overview'), /尚未配置/);
  config.apiBase = 'http://127.0.0.1:8766';
  assert.equal(api.configured(), false);
  config.apiBase = 'https://api.testing.invalid';
  for (const route of ['portfolio', 'settings', '../mini/v1/portfolio']) await assert.rejects(api.snapshot(route), /不提供公开/);
  assert.equal(requests.length, 0);
});

test('public reads require no wx login, tokens or visitor identifiers', async () => {
  const {api, requests, storage} = fixture();
  const task = api.snapshot('overview');
  const request = requests.shift();
  assert.equal(request.header.Authorization, undefined);
  assert.equal(request.data, undefined);
  assert.equal(request.method, 'GET');
  assert.equal(request.url, config.apiBase + '/public/v1/overview');
  const value = snapshot('overview', {news: []});
  request.success({statusCode: 200, data: value});
  assert.deepEqual(await task, value);
  assert.deepEqual(api.cached('overview'), value);
  assert.deepEqual(storage.get('signal.public.overview').snapshot, value);
});

test('public cache survives reopening but not origin change or explicit deletion', async () => {
  const context = fixture();
  const task = context.api.snapshot('market');
  const value = snapshot('market', {assets: []});
  context.requests.shift().success({statusCode: 200, data: value});
  await task;
  delete require.cache[require.resolve('../miniprogram/services/api')];
  const reopened = require('../miniprogram/services/api');
  assert.deepEqual(reopened.cached('market'), value);
  config.apiBase = 'https://different.testing.invalid';
  assert.equal(reopened.cached('market'), null);
  config.apiBase = 'https://api.testing.invalid';
  reopened.clearMemory();
  assert.equal(reopened.cached('market'), null);
});

test('background invalidates pending responses without erasing a prior public snapshot', async () => {
  const context = fixture();
  const first = context.api.snapshot('overview');
  const value = snapshot('overview');
  context.requests.shift().success({statusCode: 200, data: value});
  await first;
  const task = context.api.snapshot('overview');
  const assertion = assert.rejects(task, /页面已暂停/);
  context.api.suspend();
  context.requests.shift().success({statusCode: 200, data: snapshot('overview', {news: [{title: 'late'}]})});
  await assertion;
  assert.deepEqual(context.api.cached('overview'), value);
});

test('private schema, non-200 and network failure never become successful updates', async () => {
  const {api, requests} = fixture();
  const task = api.snapshot('research');
  const assertion = assert.rejects(task, /不兼容/);
  requests.shift().success({statusCode: 200, data: {...snapshot('research'), audience: 'owner'}});
  await assertion;
  const failed = api.snapshot('research');
  const networkAssertion = assert.rejects(failed, /网络连接失败/);
  requests.shift().fail({errMsg: 'internal-secret-details'});
  await networkAssertion;
  const blocked = api.snapshot('research');
  const blockedAssertion = assert.rejects(blocked, /公开数据暂时不可用/);
  requests.shift().success({statusCode: 503, data: {error: 'private-path-test'}});
  await blockedAssertion;
  assert.equal(api.cached('research'), null);
});

test('malformed arrays and private top-level fields are rejected before rendering or caching', async () => {
  const {api, requests} = fixture();
  for (const data of [{news: {}}, {news: [null]}, {positions: [{symbol: 'PRIVATE'}]}]) {
    const task = api.snapshot('overview');
    const assertion = assert.rejects(task, /不兼容/);
    requests.shift().success({statusCode: 200, data: snapshot('overview', data)});
    await assertion;
    assert.equal(api.cached('overview'), null);
  }
});

test('zero, missing values, China dates and exact-company briefs', () => {
  assert.equal(numeric(0), '0.00');
  assert.equal(numeric(null), '--');
  assert.equal(numeric(NaN), '--');
  assert.equal(dateTime('2026-10-07T23:00:00Z'), '2026-10-08 07:00');
  assert.equal(dateTime('bad'), '时间未知');
  assert.match(brief({market: 'US', symbol: 'MS'}), /投资银行/);
  assert.doesNotMatch(brief({market: 'US', symbol: 'MSFT'}), /投资银行/);
  assert.match(brief({key: 'US5Y'}), /收益率/);
});

test('company directory has 25 entities, preserves roles, and deduplicates listed tickers', () => {
  const list = catalog();
  const companies = list.filter(row => row.company);
  assert.equal(companies.length, 25);
  assert.equal(companies.filter(row => row.entity === '投资机构').length, 3);
  const microsoft = companies.find(row => row.symbol === 'MSFT');
  assert.ok(microsoft);
  assert.equal(list.some(row => row.key === 'US:MSFT'), false);
  assert.equal(favoriteKey({market: 'US', symbol: 'MSFT'}), microsoft.key);
  assert.equal(favoriteKey({market: 'US', symbol: 'MS'}), 'US:MS');
  assert.equal(favoriteKey({market: 'US', symbol: 'UNKNOWN'}), '');
});

test('favorites are validated, local only, removable and sortable', () => {
  const {requests, storage} = fixture();
  const favorites = require('../miniprogram/services/favorites');
  storage.set('signal.favorites.v1', ['US:MS', 'unknown', 'US:MS', '__proto__']);
  assert.deepEqual(favorites.read(), ['US:MS']);
  const microsoft = favoriteKey({market: 'US', symbol: 'MSFT'});
  favorites.toggle(microsoft);
  const keys = favorites.read();
  assert.deepEqual(present('portfolio', null, {favorites: keys}).favorites.map(row => row.key), [microsoft, 'US:MS']);
  assert.equal(present('portfolio', null, {favorites: keys, query: '投资银行'}).favorites.length, 1);
  favorites.toggle('US:MS');
  assert.deepEqual(favorites.read(), [microsoft]);
  assert.throws(() => favorites.toggle('unknown'));
  favorites.clear();
  assert.deepEqual(favorites.read(), []);
  assert.equal(requests.length, 0);
});

test('missing quotes show all four topics without fabricated prices; treasury uses bp', () => {
  const empty = present('market', null);
  assert.equal(empty.assets.length, 4);
  assert.ok(empty.assets.every(row => row.priceText === '--' && row.status === '等待报价'));
  assert.ok(empty.assets.every(row => row.change === '--'));
  assert.equal(present('market', null, {query: 'US5Y'}).assets.length, 1);
  const model = present('market', snapshot('market', {assets: [
    {key: 'GOLD', quote_status: 'live', price_time: '2020-01-01T00:00:00Z', price: 100, change_24h: 1},
    {key: 'US5Y', quote_status: 'delayed', price: 3.5, change_bps: 2.0, change_24h: 90} ]}));
  assert.equal(model.assets[0].status, '已过期');
  assert.equal(model.assets[3].change, '2.00 bp');
});

test('a hidden page ignores late display, filters persist without snapshots, shares no private data', async () => {
  const context = fixture();
  const page = require('../miniprogram/services/page')('overview', '总览');
  page.setData = values => Object.assign(page.data, values);
  page.onLoad();
  page.visible = true;
  const task = page.read();
  const request = context.requests.shift();
  page.suspend();
  request.success({statusCode: 200, data: snapshot('overview', {news: [{title: 'late'}]})});
  await task;
  assert.deepEqual(page.data.model, {});
  page.filter({detail: {query: 'MS', model: {secret: 'not-allowed'}, stanceIndex: 999}});
  assert.equal(page.data.stanceIndex, 0);
  assert.deepEqual(Object.keys(context.storage.get('signal.filters.overview')).sort(), ['query', 'sortIndex', 'stanceIndex']);
  assert.equal(page.onShareAppMessage().path, '/pages/overview/index');
});

test('unconfigured pages are usable offline and local favorites never call owner API', async () => {
  const context = fixture();
  config.apiBase = '';
  const page = require('../miniprogram/services/page')('research', '研究');
  page.setData = values => Object.assign(page.data, values);
  page.onLoad();
  page.onShow();
  assert.equal(page.data.connected, false);
  assert.equal(page.data.model.companies.length, 25);
  page.favorite({detail: {key: 'US:MS'}});
  assert.equal(page.data.model.favoriteCount, 1);
  assert.equal(context.requests.length, 0);
  page.suspend();
});

test('native JSON, declared routes, icons and WXML bindings are valid; no login gate remains', () => {
  const fs = require('node:fs');
  const root = path.resolve(__dirname, '../miniprogram');
  const walk = dir => fs.readdirSync(dir, {withFileTypes: true}).flatMap(item => item.isDirectory() ? walk(path.join(dir, item.name)) : [path.join(dir, item.name)]);
  walk(root).filter(file => file.endsWith('.json')).forEach(file => JSON.parse(fs.readFileSync(file, 'utf8')));
  const app = require('../miniprogram/app.json');
  assert.equal(app.pages.length, 12);
  assert.ok(app.pages.includes('pages/backtest/index'));
  assert.equal(app.tabBar.list.length, 5);
  app.pages.forEach(page => ['.js', '.json', '.wxml'].forEach(extension => assert.ok(fs.existsSync(path.join(root, page + extension)))));
  app.tabBar.list.forEach(tab => [tab.iconPath, tab.selectedIconPath].forEach(icon => assert.ok(fs.existsSync(path.join(root, icon)))));
  walk(root).filter(file => file.endsWith('.wxml')).forEach(file => {
    const source = fs.readFileSync(file, 'utf8');
    for (const match of source.matchAll(/wx:(if|for)="([^"]*)"/g)) assert.ok(match[2].startsWith('{{') && match[2].endsWith('}}'));
  });
  const client = walk(root).filter(file => file.endsWith('.js')).map(file => fs.readFileSync(file, 'utf8')).join('\n');
  assert.doesNotMatch(client, /wx\.login\(|\/mini\/v1\/|\/api\/dashboard/);
});
