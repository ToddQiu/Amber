const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function setup() {
  const button = {disabled: false, attributes: {},
    setAttribute(key, value) { this.attributes[key] = value; },
    removeAttribute(key) { delete this.attributes[key]; }};
  const account = {dataset: {}}, requests = [], messages = [], downloads = [], revoked = [];
  const context = vm.createContext({console, URLSearchParams, AbortController,
    localStorage: {getItem() { return null; }},
    window: {setTimeout(fn) { fn(); }},
    URL: {createObjectURL(blob) { assert.equal(blob, 'xlsx-bytes'); return 'blob:export'; },
      revokeObjectURL(url) { revoked.push(url); }},
    document: {addEventListener() {}, body: {append() {}},
      getElementById(id) { return id === 'pr-account' ? account : button; },
      createElement(tag) { assert.equal(tag, 'a'); return {
        click() { downloads.push({url: this.href, filename: this.download}); }, remove() {},
      }; }},
  });
  const run = code => vm.runInContext(code, context);
  run(fs.readFileSync('src/quant_news_monitor/ui/app.js', 'utf8'));
  context.notify = (message, type) => messages.push({message, type});
  run("portfolioContext.id = 'book-hk'; showToast = notify;");
  const response = {ok: true, headers: {get() {
    return "attachment; filename*=UTF-8''" + encodeURIComponent('STock-港股组合-复盘.xlsx');
  }}, blob: async () => 'xlsx-bytes'};
  context.fetch = async (url, options) => { requests.push({url, options}); return response; };
  return {run, context, button, account, requests, messages, downloads, revoked, response,
    export: () => run('exportPortfolioSnapshot()')};
}

test('Excel export captures the clicked portfolio and downloads the named attachment', async () => {
  const t = setup();
  let release;
  t.context.fetch = (url, options) => {
    t.requests.push({url, options}); return new Promise(resolve => { release = resolve; });
  };
  const pending = t.export();
  assert.equal(t.button.disabled, true);
  assert.equal(t.button.attributes['aria-busy'], 'true');
  t.run("portfolioContext.id = 'other-book'");
  await t.export(); // Double click cannot start a second export.
  release(t.response);
  await pending;
  assert.equal(t.requests.length, 1);
  assert.equal(t.requests[0].url, '/api/portfolio/export.xlsx?portfolio_id=book-hk');
  assert.equal(t.requests[0].options.cache, 'no-store');
  assert.deepEqual(t.downloads, [{url: 'blob:export', filename: 'STock-港股组合-复盘.xlsx'}]);
  assert.deepEqual(t.revoked, ['blob:export']);
  assert.equal(t.button.disabled, false);
  assert.equal(t.button.attributes['aria-busy'], undefined);
});

test('switching, writes, and unsaved account values do not export misleading data', async () => {
  const t = setup();
  for (const expression of ['portfolioContext.switching', 'portfolioContext.writes',
    'state.portfolioDeletePending', 'state.portfolioPrincipalDirty']) {
    t.run(`${expression} = true`); await t.export(); t.run(`${expression} = false`);
  }
  t.account.dataset.dirty = '1'; await t.export();
  assert.equal(t.requests.length, 0);
  assert.equal(t.downloads.length, 0);
  assert.match(t.messages.at(-1).message, /先保存/);
});

test('JSON or network errors show a message and leave export available to retry', async () => {
  const t = setup();
  t.context.fetch = async () => ({ok: false, json: async () => ({error: '组合不存在'})});
  await t.export();
  assert.equal(t.messages[0].message, '组合不存在');
  assert.equal(t.downloads.length, 0);
  assert.equal(t.button.disabled, false);
  t.context.fetch = async () => { throw new Error('连接失败'); };
  await t.export();
  assert.equal(t.messages[1].message, '连接失败');
  assert.equal(t.button.disabled, false);
});
