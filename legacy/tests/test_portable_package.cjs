const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const {ensureConfig,startBackend} = require('../desktop/portable-backend.cjs');
const {isAppUrl} = require('../../desktop/window-policy.cjs');

test('portable defaults have no holdings, principal, secrets or absolute storage paths',()=>{
  const config=JSON.parse(fs.readFileSync(path.join(__dirname,'../../desktop/default-config.json'),'utf8'));
  assert.deepEqual(config.portfolio,{positions:[],principal_cny:0});
  assert.equal(config.analysis.mode,'rules');assert.equal(config.news_translation_enabled,true);
  assert.ok(config.watchlist.length);
  for(const p of [...Object.values(config.storage),config.sources.inbox])assert.equal(path.isAbsolute(p),false);
  assert.doesNotMatch(JSON.stringify(config),/api.?key|bearer|secret|password|C:\\|E:\\/i);
});

test('first launch copies defaults; subsequent launches never replace personal configuration',()=>{
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),'STock-config-test-'));
  const resources=path.join(__dirname,'../../desktop');
  const file=ensureConfig(resources,profile);
  assert.deepEqual(JSON.parse(fs.readFileSync(file)),JSON.parse(fs.readFileSync(path.join(resources,'default-config.json'))));
  const personal={watchlist:[],portfolio:{principal_cny:123}};
  fs.writeFileSync(file,JSON.stringify(personal));
  ensureConfig(resources,profile);
  assert.deepEqual(JSON.parse(fs.readFileSync(file)),personal);
});

test('dynamic service port does not widen the trusted window origin',()=>{
  const url='http://127.0.0.1:54321/';
  assert.equal(isAppUrl(url,url),true);
  for(const bad of ['http://127.0.0.1:8765/','https://127.0.0.1:54321/','http://localhost:54321/','http://127.0.0.1:54321/api/health'])assert.equal(isAppUrl(bad,url),false);
});

test('missing packaged executable fails cleanly rather than hanging the launcher',async()=>{
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),'STock-launch-test-'));
  await assert.rejects(startBackend(path.join(__dirname,'../desktop'),profile),/ENOENT/);
});
