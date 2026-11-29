const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const vm = require('node:vm');

function setup() {
  const calls = [];
  const context = vm.createContext({
    URLSearchParams,
    document: {addEventListener() {}, getElementById() {return {dataset: {}};}},
    api: url => new Promise((resolve, reject) => calls.push({url, resolve, reject})),
    showToast() {},
    formatDate: value => value,
  });
  vm.runInContext(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/social.js'), 'utf8'), context);
  vm.runInContext('renderSocial = () => {}; renderSocialConnectionStatus = () => {};', context);
  return {calls, run: code => vm.runInContext(code, context)};
}

test('a slow request survives repeated automatic refresh ticks', async () => {
  const {calls, run} = setup();
  const first = run('refreshSocial({silent:true})');
  await run('refreshSocial({silent:true})');
  await run('refreshSocial({silent:true})');
  assert.equal(calls.length, 1);
  calls[0].resolve({marker: 'fresh'});
  assert.equal(await first, true);
  assert.equal(run('socialState.data.marker'), 'fresh');
  assert.equal(run('socialState.pending'), false);
});

test('a changed filter supersedes old results but not its own refresh', async () => {
  const {calls, run} = setup();
  const first = run('refreshSocial({silent:true})');
  const second = run('socialSampleState.query="MU"; refreshSocial({silent:true})');
  await run('refreshSocial({silent:true})');
  assert.equal(calls.length, 2);
  assert.match(calls[1].url, /sample_query=MU/);
  calls[1].resolve({marker: 'new filter'});
  await second;
  calls[0].resolve({marker: 'old filter'});
  await first;
  assert.equal(run('socialState.data.marker'), 'new filter');
  assert.equal(run('socialState.pending'), false);
});

test('a failed request releases the next automatic refresh', async () => {
  const {calls, run} = setup();
  const first = run('refreshSocial({silent:true})');
  calls[0].reject(new Error('offline'));
  assert.equal(await first, false);
  assert.equal(run('socialState.readFailed'), true);
  const second = run('refreshSocial({silent:true})');
  calls[1].resolve({marker: 'recovered'});
  assert.equal(await second, true);
  assert.equal(run('socialState.readFailed'), false);
});

test('partial collection shows remaining queries and failure time', () => {
  const {run} = setup();
  const lines = run(`socialDiagnosticLines({status: "partial", last_received_at: "2026-09-12T12:00:00Z",
    diagnostics: {query_total: 8, query_completed: 6, query_pending: 2, query_retry_at: "2026-09-12T12:05:00Z"},
    health: {failure_stage: "network", latest_error: "网络中断", latest_error_at: "2026-09-12T12:00:00Z"}})`);
  assert.match(lines.join(' '), /6\/8.*2 项待续采/);
  assert.match(lines.join(' '), /失败查询重试不早于 2026-09-12T12:05:00Z/);
  assert.match(lines.join(' '), /网络连接.*网络中断/);
  assert.doesNotMatch(lines.join(' '), /已恢复/);
});

test('recovered historical failures are not described as an active outage', () => {
  const {run} = setup();
  const lines = run(`socialDiagnosticLines({status: "connected", checked_at: "2026-09-12T12:06:00Z",
    health: {failure_stage: "network", latest_error: "网络中断", latest_error_at: "2026-09-12T12:00:00Z"}})`);
  assert.match(lines.join(' '), /上次异常（已恢复）/);
  assert.equal(run('socialDiagnosticLines({status:"not_configured"}).length'), 0);
});
