const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const zlib = require('node:zlib');
const { restore } = require('../desktop/restore-private-profile.cjs');

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'STock-private-test-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const bundle = path.join(root, 'bundle');
  const profile = path.join(root, 'profile');
  fs.mkdirSync(bundle);
  const data = [Buffer.from('{"portfolios":[{"name":"test","positions":[{}]}]}'), crypto.randomBytes(4096)];
  const files = ['config.json', 'data/research.db'].map((name, i) => {
    const archive = `${i}.gz`;
    fs.writeFileSync(path.join(bundle, archive), zlib.gzipSync(data[i]));
    return { path: name, archive, bytes: data[i].length, sha256: crypto.createHash('sha256').update(data[i]).digest('hex') };
  });
  const manifest = path.join(bundle, 'private-manifest.json');
  fs.writeFileSync(manifest, JSON.stringify({ files }));
  return { root, bundle, profile, data, files, manifest };
}

test('restores a complete profile with byte-identical configuration and research', async t => {
  const f = fixture(t);
  assert.equal(await restore(f.bundle, f.profile), 2);
  f.files.forEach((file, i) => assert.deepEqual(fs.readFileSync(path.join(f.profile, file.path)), f.data[i]));
  assert.deepEqual(fs.readdirSync(f.root).sort(), ['bundle', 'profile']);
});

test('restores the seed into an empty profile left by an older installation', async t => {
  const f = fixture(t);
  fs.mkdirSync(f.profile);
  assert.equal(await restore(f.bundle, f.profile), 2);
  f.files.forEach((file, i) => assert.deepEqual(fs.readFileSync(path.join(f.profile, file.path)), f.data[i]));
});

test('preserves an existing user profile in both manual restore and installer mode', async t => {
  const f = fixture(t);
  fs.mkdirSync(f.profile);
  fs.writeFileSync(path.join(f.profile, 'config.json'), 'existing data');
  await assert.rejects(restore(f.bundle, f.profile), /Existing STock profile was preserved/);
  assert.equal(await restore(f.bundle, f.profile, { preserveExisting: true }), 0);
  assert.equal(fs.readFileSync(path.join(f.profile, 'config.json'), 'utf8'), 'existing data');
  assert.deepEqual(fs.readdirSync(f.profile), ['config.json']);
});

test('preserves an existing profile link even when its target is empty', async t => {
  const f = fixture(t);
  const target = path.join(f.root, 'user-data');
  fs.mkdirSync(target);
  fs.symlinkSync(target, f.profile, process.platform === 'win32' ? 'junction' : 'dir');
  assert.equal(await restore(f.bundle, f.profile, { preserveExisting: true }), 0);
  assert.equal(fs.lstatSync(f.profile).isSymbolicLink(), true);
  assert.deepEqual(fs.readdirSync(target), []);
});

test('a corrupt archive does not publish a partial profile', async t => {
  const f = fixture(t);
  fs.writeFileSync(path.join(f.bundle, '1.gz'), zlib.gzipSync(Buffer.from('changed')));
  await assert.rejects(restore(f.bundle, f.profile), /integrity check failed/);
  assert.equal(fs.existsSync(f.profile), false);
  assert.deepEqual(fs.readdirSync(f.root), ['bundle']);
});

test('a corrupt seed preserves an existing empty profile', async t => {
  const f = fixture(t);
  fs.mkdirSync(f.profile);
  fs.writeFileSync(path.join(f.bundle, '1.gz'), zlib.gzipSync(Buffer.from('changed')));
  await assert.rejects(restore(f.bundle, f.profile), /integrity check failed/);
  assert.deepEqual(fs.readdirSync(f.profile), []);
  assert.deepEqual(fs.readdirSync(f.root).sort(), ['bundle', 'profile']);
});

test('rejects archive paths outside the imported profile', async t => {
  const f = fixture(t);
  f.files[1].path = '../outside.db';
  fs.writeFileSync(f.manifest, JSON.stringify({ files: f.files }));
  await assert.rejects(restore(f.bundle, f.profile), /Invalid archive path/);
  assert.deepEqual(fs.readdirSync(f.root), ['bundle']);
});
