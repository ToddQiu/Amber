const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('src/quant_news_monitor/ui/portfolio_books.js', 'utf8');
const method = source.match(/async recoverMissing\(\) \{([\s\S]*?)\n  \}\};/)[1];

test('deleted default selection recovers to the remaining account without retry loops', async () => {
  const context = {id: 'default'}, selected = [], rendered = [];
  let refreshes = 0;
  const data = {portfolios: [{id: 'remaining', name: 'Remaining portfolio'}]};
  const recover = vm.runInNewContext(`(async () => {${method}})`, {
    api: async path => { assert.equal(path, '/api/portfolios'); return data; },
    portfolioContext: context,
    sharedBookId: '',
    select: id => { selected.push(id); context.id = id; },
    render: value => rendered.push(value),
    show: detail => assert.equal(detail, false),
    status: {},
    refreshDashboard: async () => { refreshes += 1; return 'loaded'; },
  });
  assert.equal(await recover(), 'loaded');
  assert.deepEqual(selected, ['remaining']);
  assert.deepEqual(rendered, [data]);
  await recover();
  data.portfolios = [];
  await recover();
  assert.equal(refreshes, 1);
});
