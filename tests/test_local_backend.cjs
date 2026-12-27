const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {ensureConfig, startBackend, workspaceFor} = require('../desktop/portable-backend.cjs');
const resources = path.resolve(__dirname, '../desktop');

function temporary(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'STock-desktop-test-'));
  t.after(() => fs.rmSync(dir, {recursive:true, force:true}));
  return dir;
}

test('first launch creates empty local settings and subsequent launches preserve edits', t => {
  const dir = temporary(t);
  const file = ensureConfig(resources, dir);
  const initial = JSON.parse(fs.readFileSync(file,'utf8'));
  assert.deepEqual(initial.portfolio, {positions:[],principal_cny:0});
  for (const name of Object.values(initial.storage)) assert.equal(path.isAbsolute(name),false);
  assert.doesNotMatch(JSON.stringify(initial),/stockfortodd|api.?key|bearer|secret|password/i);
  fs.writeFileSync(file, '{"personal":true}');
  ensureConfig(resources,dir);
  assert.equal(fs.readFileSync(file,'utf8'),'{"personal":true}');
});

test('development reuses the project and smoke mode always uses its own profile', t => {
  const profile = temporary(t);
  const project = temporary(t);
  assert.equal(workspaceFor(profile, null, false),profile);
  assert.equal(workspaceFor(profile, project, false),project);
  fs.writeFileSync(path.join(profile,'workspace.json'), JSON.stringify({directory:project}));
  assert.equal(workspaceFor(profile, project, true),profile);
  assert.equal(workspaceFor(profile, null, true),profile);
  assert.throws(() => workspaceFor(profile, null, false),/workspace.json/);
  if (process.platform === 'win32') {
    ensureConfig(resources, project);
    assert.equal(workspaceFor(profile, null, false),project);
  }
});

test('missing backend fails without a remote fallback', async t => {
  const profile = temporary(t);
  const empty = temporary(t);
  fs.copyFileSync(path.join(resources,'default-config.json'),path.join(empty,'default-config.json'));
  await assert.rejects(startBackend(empty,profile),/ENOENT/);
  assert.equal(fs.existsSync(path.join(profile,'service-port.json')),false);
});
