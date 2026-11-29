// Cloud-client startup smoke check. Uses an isolated profile and never logs into a real account.
const { _electron: electron } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const folder = path.resolve(process.argv[2]);
const profile = fs.mkdtempSync(path.join(os.tmpdir(),'STock-cloud-package-'));
(async () => {
  assert.equal(JSON.parse(fs.readFileSync(path.join(folder,'build-info.json'),'utf8')).mode,'cloud');
  assert.equal(fs.existsSync(path.join(folder,'resources/app/backend')),false);
  const env = {...process.env, STOCK_QA_PROFILE:profile};
  delete env.ELECTRON_RUN_AS_NODE;
  const app = await electron.launch({executablePath:path.join(folder,'STock.exe'),args:['--smoke-test'],env,timeout:60000});
  try {
    const page = await app.firstWindow();
    await page.waitForFunction(()=>!!document.querySelector('input[name="password"]') || location.pathname.endsWith('/offline.html'),null,{timeout:90000});
    const windows = await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().map(w=>{
      const p=w.webContents.getLastWebPreferences();
      return {visible:w.isVisible(),focused:w.isFocused(),sandbox:p.sandbox,nodeIntegration:p.nodeIntegration,contextIsolation:p.contextIsolation};
    }));
    assert.deepEqual(windows,[{visible:false,focused:false,sandbox:true,nodeIntegration:false,contextIsolation:true}]);
    assert.equal(await page.evaluate(()=>typeof require),'undefined');
    assert.equal(fs.existsSync(path.join(profile,'config.json')),false);
    assert.equal(fs.existsSync(path.join(profile,'service-port.json')),false);
    console.log(JSON.stringify({profile,mode:'cloud',url:page.url(),checks:['isolated profile','hidden sandboxed window','cloud login or offline recovery','no local backend']}));
  } finally {await app.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
