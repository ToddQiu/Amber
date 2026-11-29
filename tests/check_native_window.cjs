// Exercises the actual native shell; the QA profile is separate from the owner's window.
const { _electron: electron } = require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {once}=require('node:events');
const root=path.resolve(__dirname,'..'),output=path.join(root,'docs/native-window-20261014');
(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const env={...process.env};delete env.ELECTRON_RUN_AS_NODE;
  const app=await electron.launch({executablePath:path.join(root,'desktop/node_modules/electron/dist/electron.exe'),
    args:[path.join(root,'desktop'),'--smoke-test'],cwd:root,env,timeout:60000});
  const processHandle=app.process(),errors=[],policyErrors=[];
  try{
    const page=await app.firstWindow();page.on('pageerror',e=>errors.push(e.message));
    page.on('console',message=>{if(/violates.*Content Security Policy|Refused to.*Content Security Policy/i.test(message.text()))policyErrors.push(message.text());});
    await page.waitForFunction(()=>document.documentElement.classList.contains('desktop-shell'),undefined,{timeout:60000});
    assert.equal(await page.locator('#window-controls').isVisible(),true);
    assert.equal(await page.evaluate(()=>typeof require),'undefined');
    assert.equal(await page.evaluate(()=>typeof process),'undefined');
    const prefs=await app.evaluate(({BrowserWindow})=>{const w=BrowserWindow.getAllWindows()[0],p=w.webContents.getLastWebPreferences();return {sandbox:p.sandbox,nodeIntegration:p.nodeIntegration,contextIsolation:p.contextIsolation,bounds:w.getBounds(),content:w.getContentBounds()};});
    assert.equal(prefs.sandbox,true);assert.equal(prefs.nodeIntegration,false);assert.equal(prefs.contextIsolation,true);
    assert.ok(prefs.bounds.height-prefs.content.height<=16,'Windows caption must not occupy a native title row');
    assert.equal(await page.locator('.topbar').evaluate(node=>getComputedStyle(node).getPropertyValue('-webkit-app-region')),'drag');
    assert.equal(await page.locator('#window-controls').evaluate(node=>getComputedStyle(node).getPropertyValue('-webkit-app-region')),'no-drag');
    await page.waitForFunction(()=>startupMemory.ready && Boolean(state.dashboard),undefined,{timeout:120000});
    await app.evaluate(({BrowserWindow})=>{BrowserWindow.getAllWindows()[0].showInactive();});
    await page.getByRole('button',{name:'最大化窗口',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('[data-window-action="toggleMaximize"]').title==='还原窗口');
    assert.equal(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].isMaximized()),true);
    await page.getByRole('button',{name:'还原窗口',exact:true}).focus();await page.keyboard.press('Space');
    await page.waitForFunction(()=>document.querySelector('[data-window-action="toggleMaximize"]').title==='最大化窗口');
    assert.equal(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].isMaximized()),false);
    await page.getByRole('button',{name:'最小化窗口',exact:true}).click();
    assert.equal(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].isMinimized()),true);
    await app.evaluate(({BrowserWindow})=>{const w=BrowserWindow.getAllWindows()[0];w.restore();w.show();});
    await page.getByRole('button',{name:'添加消息',exact:true}).click();
    assert.equal(await page.locator('#manual-dialog').evaluate(node=>node.open),true);await page.keyboard.press('Escape');
    await app.evaluate(({shell})=>{global.qaLinks=[];shell.openExternal=async url=>{global.qaLinks.push(url);};});
    await page.evaluate(()=>window.open('https://www.sec.gov/edgar/','_blank'));
    assert.deepEqual(await app.evaluate(()=>global.qaLinks),['https://www.sec.gov/edgar/']);
    await page.evaluate(()=>window.open('file:///C:/Windows/notepad.exe','_blank'));
    assert.equal(await app.evaluate(()=>global.qaLinks.length),1);
    assert.equal(app.windows().length,1);
    await page.screenshot({path:path.join(output,'desktop.png')});
    await page.screenshot({path:path.join(output,'titlebar.png'),clip:{x:0,y:0,width:1280,height:110}});
    assert.deepEqual(errors,[]);
    assert.deepEqual(policyErrors,[]);
    const exit=once(processHandle,'exit');
    await page.getByRole('button',{name:'关闭窗口',exact:true}).click({noWaitAfter:true});
    const [code]=await exit;assert.equal(code,0);
    const result={checkedAt:new Date().toISOString(),engine:prefs,tests:['native caption removed','real data loaded','real maximize and keyboard restore','real minimize','real close exits native process','existing dialog remains usable','drag/no-drag regions','context isolation and sandbox','external articles without local privileges'],pageErrors:errors,policyErrors};
    fs.writeFileSync(path.join(output,'verification.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify(result,null,2));
  } finally { if(processHandle.exitCode===null)await app.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
