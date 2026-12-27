// Launch the development or packaged desktop twice in a disposable, offline workspace.
const { _electron: electron } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const {setTimeout: delay} = require('node:timers/promises');

const folder = path.resolve(process.argv[2]);
const dev = folder === path.resolve(__dirname, '../desktop');
const resources = dev ? folder : path.join(folder, 'resources/app');
const json = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const main = fs.readFileSync(path.join(resources, 'main.cjs'), 'utf8');
assert.match(main, /startBackend/);
assert.doesNotMatch(main, /stockfortodd|STOCK_SMOKE_APP_URL/i);
if (!dev) {
  assert.equal(json(path.join(folder, 'build-info.json')).mode, 'local');
  assert.ok(fs.existsSync(path.join(resources, 'backend/STockServer.exe')));
}
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'STock-local-qa-'));
const config = path.join(profile, 'config.json');
const env = {...process.env, STOCK_QA_PROFILE:profile, STOCK_ASSISTANT_HOME:path.join(profile,'no-model'),
  HTTP_PROXY:'http://127.0.0.1:9', HTTPS_PROXY:'http://127.0.0.1:9',
  ALL_PROXY:'http://127.0.0.1:9', NO_PROXY:'127.0.0.1,localhost'};
for (const name of Object.keys(env)) {
  if (/^(ELECTRON_RUN_AS_NODE|NODE_PATH|PYTHONPATH|PYTHONHOME|VIRTUAL_ENV|OPENAI_API_KEY|X_BEARER_TOKEN|THREADS_ACCESS_TOKEN|STOCK_SMOKE_APP_URL|STOCK_SMOKE_REPORT_FILE)$/i.test(name)) delete env[name];
  if (!dev && /^PATH$/i.test(name)) delete env[name];
}
if (!dev) env.PATH = env.SystemRoot + '\\System32;' + env.SystemRoot;

function listening(port) {
  return new Promise(resolve => {
    const socket = net.connect(port, '127.0.0.1');
    socket.once('connect', () => { socket.destroy(); resolve(true); });
    socket.once('error', error => resolve(error.code !== 'ECONNREFUSED'));
  });
}

async function checkRetainedView(page) {
  const result = await page.evaluate(async () => {
    const original = api;
    let release, reads = 0;
    const gate = new Promise(resolve => { release = resolve; });
    try {
      setView('portfolio', {refresh:false});
      await refreshDashboard({silent:true});
      const book = portfolioContext.id;
      await window.PortfolioBooks.open(book);
      // The same-book open intentionally returns before its background read.
      // Join that request before installing a delay for the next visit.
      await refreshDashboard({silent:true});
      const principal = document.getElementById('portfolio-principal-input');
      const before = principal.value;
      const visible = () => principal.getBoundingClientRect().height > 0;
      if (!visible()) throw Error('Initial portfolio did not open');
      setView('overview', {refresh:false});
      state.fullDashboardAt = Date.now() - 600000;
      api = async (path, ...rest) => {
        if (path !== '/api/portfolio/snapshot') return original(path, ...rest);
        reads++;
        await gate;
        const portfolio = state.dashboard.portfolio;
        return {portfolio:{...portfolio, account:{...portfolio.account, principal:8765}}};
      };
      window.PortfolioBooks.show(false);
      setView('portfolio');
      const opening = window.PortfolioBooks.open(book);
      const immediate = visible();
      await new Promise(resolve => setTimeout(resolve, 180));
      const retained = visible() && principal.value === before;
      release();
      await opening;
      await new Promise(resolve => setTimeout(resolve, 0));
      return {immediate, retained, delayedRead:reads > 0, updated:visible() && Number(principal.value.replaceAll(',', '')) === 8765};
    } finally {
      release();
      api = original;
      setView('overview', {refresh:false});
      await refreshDashboard({silent:true});
    }
  });
  assert.deepEqual(result, {immediate:true, retained:true, delayedRead:true, updated:true});
}

async function launch(first) {
  const app = await electron.launch({
    executablePath: path.join(folder, dev ? 'node_modules/electron/dist/electron.exe' : 'STock.exe'),
    args: [...(dev ? [folder] : []), '--smoke-test'], env, timeout:120000,
  });
  let port;
  const requests = new Set();
  try {
    app.context().on('request', request => requests.add(request.url()));
    const page = await app.firstWindow({timeout:120000});
    await page.waitForFunction(() => typeof startupMemory !== 'undefined' && startupMemory.ready &&
      typeof state !== 'undefined' && Boolean(state.dashboard), null, {timeout:90000});
    port = json(path.join(profile, 'service-port.json'));
    assert.ok(Number.isInteger(port) && port >= 1024 && port <= 65535);
    const origin = 'http://127.0.0.1:' + port;
    assert.equal(new URL(page.url()).origin, origin);
    assert.equal(await app.evaluate(({app}) => app.getPath('userData')), profile);
    const windows = await app.evaluate(({BrowserWindow}) => BrowserWindow.getAllWindows().map(w => {
      const p = w.webContents.getLastWebPreferences();
      return [w.isVisible(), w.isFocused(), p.sandbox, p.nodeIntegration, p.contextIsolation];
    }));
    assert.deepEqual(windows, [[false,false,true,false,true]]);
    assert.equal(await page.evaluate(() => typeof require), 'undefined');
    assert.ok(await page.locator('#overview-compass').isVisible());
    assert.equal(await page.evaluate(async () => (await (await fetch('/api/health')).json()).status), 'ok');
    assert.ok(fs.statSync(path.join(profile, 'data/monitor.db')).isFile());
    assert.deepEqual(json(config).portfolio.positions, []);
    if (first) {
      await checkRetainedView(page);
      assert.equal(json(config).portfolio.principal_cny, 0);
      const saved = await page.evaluate(async () => {
        const response = await fetch('/api/portfolio/principal', {method:'POST',
          headers:{'Content-Type':'application/json'}, body:JSON.stringify({principal_cny:12345})});
        if (!response.ok) throw Error('Local principal save failed: ' + response.status);
        return response.json();
      });
      assert.equal(saved.principal_cny, 12345);
    }
    assert.equal(json(config).portfolio.principal_cny, 12345);
    for (const url of await page.evaluate(() => performance.getEntriesByType('resource').map(item => item.name))) requests.add(url);
    for (const url of requests) {
      if (/^(https?|wss?):/i.test(url)) assert.equal(new URL(url).origin, origin, 'Unexpected non-local request');
    }
    return origin;
  } finally {
    await app.close();
    if (port) {
      for (let i = 0; i < 30 && await listening(port); i++) await delay(200);
      assert.equal(await listening(port), false, 'Desktop left the local backend running');
    }
  }
}

(async () => {
  const origin = await launch(true);
  assert.equal(await launch(false), origin, 'Local profile origin changed after restart');
  console.log(JSON.stringify({profile, mode:'local', origin, checks:[
    'hidden sandboxed workbench', 'retained portfolio during delayed refresh', 'loopback only',
    'principal persisted on restart', 'owned server shutdown',
  ]}));
})().catch(error => { console.error(profile, error); process.exitCode = 1; });
