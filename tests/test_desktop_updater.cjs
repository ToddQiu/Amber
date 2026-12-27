const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { isDesktopInstallerUrl } = require('../desktop/window-policy.cjs');
const {
  compareVersions,
  checkForUpdate,
  downloadAndVerifyUpdate,
  launchVerifiedInstaller,
} = require('../desktop/updater.cjs');

test('compareVersions orders numeric semvers cleanly', () => {
  assert.equal(compareVersions('1.2.0', '1.1.0'), 1);
  assert.equal(compareVersions('1.2.0', '1.2.0'), 0);
  assert.equal(compareVersions('1.1.9', '1.2.0'), -1);
  assert.equal(compareVersions('v1.10.0', '1.2.9'), 1);
  assert.throws(() => compareVersions('invalid', '1.0.0'), /版本号格式无效/);
});

test('isDesktopInstallerUrl allows only same-origin official installer executables', () => {
  assert.equal(isDesktopInstallerUrl('https://stock.example.com/downloads/STock-Setup-1.2.0-x64.exe','https://stock.example.com'), true);
  assert.equal(isDesktopInstallerUrl('http://127.0.0.1:8080/downloads/STock-Setup-1.2.0-x64.exe', 'http://127.0.0.1:8080/'), true);
  for (const bad of [
    'https://evil.example/downloads/STock-Setup-1.2.0-x64.exe',
    'http://stockfortodd.kdns.fr/downloads/STock-Setup-1.2.0-x64.exe',
    'https://u:p@stockfortodd.kdns.fr/downloads/STock-Setup-1.2.0-x64.exe',
    'https://stockfortodd.kdns.fr/downloads/other.exe',
    'https://stockfortodd.kdns.fr/api/desktop/release',
  ]) {
    assert.equal(isDesktopInstallerUrl(bad, 'https://stockfortodd.kdns.fr'), false, bad);
  }
});

test('checkForUpdate compares latest cloud version against current client version', async () => {
  const fetchImpl = async url => {
    assert.equal(url, 'https://stock.example.com/api/desktop/release');
    return {
      ok: true,
      json: async () => ({
        version: '1.2.0',
        filename: 'STock-Setup-1.2.0-x64.exe',
        download_path: '/downloads/STock-Setup-1.2.0-x64.exe',
        sha256: 'a'.repeat(64),
        signed: false,
      }),
    };
  };
  const outdated = await checkForUpdate('https://stock.example.com', '1.1.0', { fetchImpl });
  assert.equal(outdated.updateAvailable, true);
  assert.equal(outdated.signed, false);

  const current = await checkForUpdate('https://stock.example.com', '1.2.0', { fetchImpl });
  assert.equal(current.updateAvailable, false);
});

test('downloadAndVerifyUpdate validates SHA-256, rejects mismatches without keeping .part, and enforces size cap', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'stock-updater-'));
  try {
    const bodyBytes = Buffer.from('MZ-synthetic-installer-payload');
    const validSha = crypto.createHash('sha256').update(bodyBytes).digest('hex');

    // Valid download succeeds and writes verified file
    const okResult = await downloadAndVerifyUpdate(
      { version: '1.2.0', download_path: '/downloads/STock-Setup-1.2.0-x64.exe', sha256: validSha },
      {
        serverOrigin: 'https://stock.example.com',
        downloadDir: tmp,
        fetchImpl: async () => ({
          ok: true,
          headers: { get: () => String(bodyBytes.length) },
          body: (async function* () { yield bodyBytes; })(),
        }),
      },
    );
    assert.equal(okResult.sha256, validSha);
    assert.equal(fs.existsSync(okResult.installerPath), true);
    assert.equal(fs.existsSync(`${okResult.installerPath}.part`), false);

    // Web ReadableStream (getReader without Symbol.asyncIterator, e.g. electron.net.fetch) also streams cleanly
    const readerDir = path.join(tmp, 'reader');
    const readerRes = await downloadAndVerifyUpdate(
      { version: '1.2.0', download_path: '/downloads/STock-Setup-1.2.0-x64.exe', sha256: validSha },
      {
        serverOrigin: 'https://stock.example.com',
        downloadDir: readerDir,
        fetchImpl: async () => ({
          ok: true,
          headers: { get: () => String(bodyBytes.length) },
          body: {
            getReader() {
              const chunks = [bodyBytes.subarray(0, 10), bodyBytes.subarray(10)];
              let i = 0;
              return {
                async read() {
                  if (i < chunks.length) return { done: false, value: chunks[i++] };
                  return { done: true, value: undefined };
                },
                releaseLock() {},
              };
            },
          },
        }),
      },
    );
    assert.equal(readerRes.sha256, validSha);
    assert.equal(readerRes.bytes, bodyBytes.length);

    // Tampered payload fails SHA-256 check and deletes .part
    const badDir = path.join(tmp, 'bad');
    await assert.rejects(
      downloadAndVerifyUpdate(
        { version: '1.2.0', download_path: '/downloads/STock-Setup-1.2.0-x64.exe', sha256: 'b'.repeat(64) },
        {
          serverOrigin: 'https://stock.example.com',
          downloadDir: badDir,
          fetchImpl: async () => ({
            ok: true,
            headers: { get: () => String(bodyBytes.length) },
            body: (async function* () { yield bodyBytes; })(),
          }),
        },
      ),
      /SHA-256 校验失败/,
    );
    assert.equal(fs.existsSync(path.join(badDir, 'STock-Setup-1.2.0-x64.exe')), false);
    assert.equal(fs.existsSync(path.join(badDir, 'STock-Setup-1.2.0-x64.exe.part')), false);

    // Oversized stream rejected and .part removed
    const bigDir = path.join(tmp, 'big');
    await assert.rejects(
      downloadAndVerifyUpdate(
        { version: '1.2.0', download_path: '/downloads/STock-Setup-1.2.0-x64.exe', sha256: validSha },
        {
          serverOrigin: 'https://stock.example.com',
          downloadDir: bigDir,
          maxBytes: 10,
          fetchImpl: async () => ({
            ok: true,
            headers: { get: () => '5' },
            body: (async function* () { yield bodyBytes; })(),
          }),
        },
      ),
      /超出允许上限/,
    );
    assert.equal(fs.existsSync(path.join(bigDir, 'STock-Setup-1.2.0-x64.exe.part')), false);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test('launchVerifiedInstaller re-verifies SHA-256 on disk before spawning interactive installer', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'stock-launch-'));
  try {
    const exe = path.join(tmp, 'STock-Setup-1.2.0-x64.exe');
    fs.writeFileSync(exe, 'installer-bytes');
    const sha = crypto.createHash('sha256').update('installer-bytes').digest('hex');

    await assert.rejects(launchVerifiedInstaller(exe, 'c'.repeat(64)), /完整性校验失败/);

    const badName = path.join(tmp, 'evil.exe');
    fs.writeFileSync(badName, 'installer-bytes');
    await assert.rejects(launchVerifiedInstaller(badName, sha, { allowedDir: tmp }), /受限目录之外/);
    await assert.rejects(launchVerifiedInstaller(exe, sha, { allowedDir: path.join(tmp, 'other') }), /受限目录之外/);

    const spawned = [];
    const result = await launchVerifiedInstaller(exe, sha, {
      allowedDir: tmp,
      spawnImpl: (file, args, opts) => {
        spawned.push({ file, args, opts });
        return { unref() {} };
      },
    });
    assert.equal(result.launched, true);
    assert.equal(spawned.length, 1);
    assert.deepEqual(spawned[0].args, []);
    assert.equal(spawned[0].opts.detached, true);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});
