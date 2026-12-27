// Serve the actual sign-in form on loopback. Never depend on the production workspace.
const { _electron: electron } = require('playwright');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {once} = require('node:events');
const http = require('node:http');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const folder = path.resolve(process.argv[2]);
const profile = fs.mkdtempSync(path.join(os.tmpdir(),'STock-cloud-package-'));
(async () => {
  assert.equal(JSON.parse(fs.readFileSync(path.join(folder,'build-info.json'),'utf8')).mode,'cloud');
  assert.equal(fs.existsSync(path.join(folder,'resources/app/backend')),false);
  const offline = process.argv.includes('--offline');
  const form = !offline && execFileSync('python', ['-X','utf8','-c',
    'from quant_news_monitor.hosted_views import signin; print(signin())'],
    {cwd:path.resolve(__dirname,'../src')});
  const server = http.createServer((req,res) => {
    if (offline) return req.destroy();
    if (req.url === '/') return res.writeHead(302,{Location:'/account/login'}).end();
    if (req.url === '/account/login' && req.method === 'GET') {
      return res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'}).end(form);
    }
    res.writeHead(404).end();
  });
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  let app;
  try {
    const origin = 'http://127.0.0.1:' + server.address().port;
    const env = {...process.env, STOCK_QA_PROFILE:profile, STOCK_SMOKE_APP_URL:origin+'/'};
    delete env.ELECTRON_RUN_AS_NODE;
    app = await electron.launch({executablePath:path.join(folder,'STock.exe'),args:['--smoke-test'],env,timeout:60000});
    const page = await app.firstWindow();
    await page.waitForSelector(offline ? '#cloud-reconnect' : 'form[action="/account/login"] input[name="password"]',{timeout:90000});
    if (offline) assert.ok(page.url().endsWith('/offline.html'));
    else assert.equal(page.url(),origin+'/account/login');
    const windows = await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().map(w=>{
      const p=w.webContents.getLastWebPreferences();
      return {visible:w.isVisible(),focused:w.isFocused(),sandbox:p.sandbox,nodeIntegration:p.nodeIntegration,contextIsolation:p.contextIsolation};
    }));
    assert.deepEqual(windows,[{visible:false,focused:false,sandbox:true,nodeIntegration:false,contextIsolation:true}]);
    assert.equal(await page.evaluate(()=>typeof require),'undefined');
    assert.equal(fs.existsSync(path.join(profile,'config.json')),false);
    assert.equal(fs.existsSync(path.join(profile,'service-port.json')),false);
    console.log(JSON.stringify({profile,mode:'cloud',url:page.url(),checks:['isolated profile','hidden sandboxed window',offline?'offline recovery':'loopback login','no local backend']}));
  } finally {
    server.close();
    await app?.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
