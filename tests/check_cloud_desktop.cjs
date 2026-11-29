// Real Rainyun acceptance check; only isolated QA accounts may be mutated.
const {chromium, _electron: electron}=require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'..'),out=path.join(root,'artifacts/desktop-cloud-20261129');
const qa=JSON.parse(fs.readFileSync(path.join(root,'.credentials/cloud-desktop-20261129.json'),'utf8'));
const origin='https://stockfortodd.kdns.fr';
const checks=[],errors=[],policyErrors=[];
const finishOnly=process.argv.includes('--finish-only');
function step(name){checks.push(name);console.log(name);}
async function login(page, who){
  await page.goto(origin+'/account/login',{waitUntil:'domcontentloaded'});
  await page.locator('[name=name]').fill(who.name);
  await page.locator('[name=password]').fill(who.password);
  await Promise.all([page.waitForURL(origin+'/',{timeout:60000}),page.locator('form button').click()]);
  await page.waitForFunction(()=>typeof startupMemory!=='undefined'&&startupMemory.ready&&!!state.dashboard,null,{timeout:120000});
  await page.evaluate(()=>{document.querySelector('#release-notice[open]')?.close();});
  assert.equal(await page.locator('html').getAttribute('data-hosted-user'),who.id);
}
async function api(page,url,body){return page.evaluate(async ({url,body})=>{
  const r=await fetch(url,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await r.json(); if(!r.ok)throw Error(url+': '+r.status+' '+JSON.stringify(d)); return d;
},{url,body});}
(async()=>{
  const env={...process.env,STOCK_QA_PROFILE:path.join(root,'.qa-runtime/cloud-desktop-acceptance')}; delete env.ELECTRON_RUN_AS_NODE;
  const folder=process.argv[2];
  const app=await electron.launch({executablePath:folder?path.join(folder,'STock.exe'):path.join(root,'desktop/node_modules/electron/dist/electron.exe'),
    args:[...(folder?[]:[path.join(root,'desktop')]),'--smoke-test','--proxy-server=http://127.0.0.1:7897'],env,cwd:root,timeout:60000});
  let browser;
  try{
    const desktop=await app.firstWindow();
    desktop.on('pageerror',e=>errors.push(e.message));
    desktop.on('console',m=>{if(/violates.*Content Security Policy|Refused to.*Content Security Policy/i.test(m.text()))policyErrors.push(m.text());});
    await desktop.waitForURL(origin+'/**',{timeout:60000});
    await desktop.goto(origin+'/account/login',{waitUntil:'domcontentloaded'});
    await desktop.locator('.stock-account-caption').waitFor();
    assert.equal(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().some(w=>w.isVisible()||w.isFocused())),false);
    await login(desktop,qa.accounts[0]);
    assert.equal(await desktop.locator('#window-controls').isVisible(),true);
    const prefs=await app.evaluate(({BrowserWindow})=>{const p=BrowserWindow.getAllWindows()[0].webContents.getLastWebPreferences();return {sandbox:p.sandbox,nodeIntegration:p.nodeIntegration,contextIsolation:p.contextIsolation};});
    assert.deepEqual(prefs,{sandbox:true,nodeIntegration:false,contextIsolation:true});
    assert.equal(await desktop.evaluate(()=>typeof require),'undefined');
    step('隐藏桌面登录后直接进入云端工作台，隔离与窗口控制正常');

    let book,views=[];
    if (!finishOnly) {
    browser=await chromium.launch({headless:true,executablePath:'C:/Users/X1/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe',proxy:{server:'http://127.0.0.1:7897'}});
    const web=await browser.newPage({viewport:{width:1440,height:940}});
    await login(web,qa.accounts[0]);
    const fixtureName='云端双端验证 '+Date.now();
    const created=await api(desktop,'/api/portfolios',{name:fixtureName});
    book=created.id;
    assert.ok(book);
    const directory=await api(web,'/api/portfolios');
    assert.ok(directory.portfolios.some(b=>b.id===book&&b.name===fixtureName));
    await api(web,'/api/portfolio/principal',{portfolio_id:book,principal_cny:123456});
    assert.equal((await api(desktop,'/api/portfolio/snapshot?portfolio_id='+book)).portfolio.summary.principal_base,123456);
    const position={portfolio_id:book,market:'US',symbol:'MSFT',quantity:10,average_cost:100,
      plan:{buy_reason:'独立验证建仓'},opening_trade:{trade_date:'2026-11-29',fee:0}};
    await api(desktop,'/api/portfolio/positions',position);
    assert.equal((await api(web,'/api/portfolio/snapshot?portfolio_id='+book)).portfolio.positions[0].quantity,10);
    await api(web,'/api/portfolio/adjust',{portfolio_id:book,market:'US',symbol:'MSFT',action:'buy',quantity:2,execution_price:110,fee:0,trade_date:'2026-11-29',buy_reason:'双端加仓验证',cost_fees_confirmed:true});
    assert.equal((await api(desktop,'/api/portfolio/snapshot?portfolio_id='+book)).portfolio.positions[0].quantity,12);
    await api(desktop,'/api/portfolio/adjust',{portfolio_id:book,market:'US',symbol:'MSFT',action:'sell',quantity:1,execution_price:120,fee:0,trade_date:'2026-11-29',sell_reason:'双端减仓验证',cost_fees_confirmed:true});
    const snap=await api(web,'/api/portfolio/snapshot?portfolio_id='+book);
    assert.equal(snap.portfolio.positions[0].quantity,11);
    const records=await api(web,'/api/portfolio/details?portfolio_id='+book);
    assert.equal(records.trades.records.length,3);
    fs.writeFileSync(path.join(out,'qa-records.json'),JSON.stringify(records,null,2));
    step('桌面新建组合与建仓 → 网页读取；网页加仓 → 桌面读取；减仓与流水共用');

    const exercise={version:1,capital:23456,case:'standard',actions:[]};
    const current=await api(desktop,'/api/options/workspace');
    await api(desktop,'/api/options/workspace',{exercise,revision:current.revision});
    await api(web,'/api/options/workspace',{lesson:'pricing'});
    assert.deepEqual((await api(web,'/api/options/workspace')).exercise,exercise);
    assert.ok((await api(desktop,'/api/options/workspace')).completed.includes('pricing'));
    await desktop.evaluate(()=>setView('options'));
    await desktop.locator('[data-opt-action=tab][data-tab=simulate]').click();
    await desktop.locator('[data-opt-action=restore]').click();
    await desktop.waitForFunction(()=>document.getElementById('opt-status').textContent.includes('恢复'));
    assert.match(await desktop.locator('#opt-equity').innerText(),/23,456/);
    step('个人期权练习与课程进度双端同步，云端恢复可用');

    views=await desktop.locator('.sidebar [data-view-target]').evaluateAll(nodes=>nodes.map(n=>n.dataset.viewTarget));
    for(const view of [...new Set(views)]) {
      await desktop.evaluate(v=>setView(v),view);
      assert.equal(await desktop.evaluate(()=>state.currentView),view);
    }
    for(const nav of ['nav-research','nav-backtest']){
      await desktop.locator('#'+nav).evaluate(el=>{el.open=true;});
      const tabs=desktop.locator('#'+nav+' [data-tab]');
      for(let i=0;i<await tabs.count();i++) await tabs.nth(i).click();
    }
    await desktop.evaluate(()=>setView('backtest'));
    await desktop.locator('[data-bt-demo]').first().click();
    await desktop.locator('#bt-output').waitFor({state:'visible'});
    await desktop.locator('#bt-name').fill(fixtureName);
    await desktop.locator('#bt-save').click();
    await desktop.waitForFunction(()=>document.getElementById('bt-status').textContent.includes('已保存'),null,{timeout:60000});
    await web.evaluate(()=>setView('backtest'));
    await web.locator('#bt-archives option').filter({hasText:fixtureName}).waitFor({state:'attached',timeout:60000});
    step('工作台全部导航与研究/回测子页可打开；教学回测与历史记录跨端读取');

    await app.evaluate(({BrowserWindow},dest)=>{
      global.cloudQaDownloads=[];
      BrowserWindow.getAllWindows()[0].webContents.session.on('will-download',(_event,item)=>{
        item.setSavePath(dest);
        item.once('done',(_e,state)=>global.cloudQaDownloads.push(state));
      });
    },path.join(out,'qa-portfolio.xlsx'));
    await desktop.evaluate(b=>{const a=document.createElement('a');a.href='/api/portfolio/export.xlsx?portfolio_id='+b;document.body.append(a);a.click();a.remove();},book);
    for(let i=0;i<90 && !(await app.evaluate(()=>global.cloudQaDownloads.length));i++) await new Promise(r=>setTimeout(r,500));
    assert.deepEqual(await app.evaluate(()=>global.cloudQaDownloads),['completed']);
    assert.ok(fs.statSync(path.join(out,'qa-portfolio.xlsx')).size>1000);
    step('桌面 Excel 导出保留登录会话，文件成功下载');

    const pdfOpen=app.waitForEvent('window',{timeout:45000});
    await desktop.evaluate(()=>window.open('/api/briefings/pdf?id=cloud-desktop-qa','_blank'));
    await pdfOpen;
    const pdfWindow=app.windows().find(p=>p!==desktop);
    await pdfWindow.waitForLoadState('domcontentloaded');
    assert.ok((await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().map(w=>({url:w.webContents.getURL(),visible:w.isVisible(),preload:w.webContents.getLastWebPreferences().preload}))))
      .some(w=>w.url.includes('/api/briefings/pdf?id=cloud-desktop-qa')&&!w.visible&&!w.preload));
    await pdfWindow.close();
    step('PDF 在独立沙箱查看窗口内打开，共用认证且保持后台');
    fs.writeFileSync(path.join(out,'sync-acceptance.json'),JSON.stringify({at:new Date().toISOString(),checks,errors,policyErrors,prefs,views,hidden:true},null,2));
    } else {
      book=JSON.parse(fs.readFileSync(path.join(out,'qa-records.json'),'utf8')).portfolio_id;
    }
    await desktop.evaluate(()=>setView('overview'));
    await desktop.evaluate(()=>document.querySelector('a[href="/account"]').click());
    await desktop.waitForURL(origin+'/account');
    await desktop.locator('.stock-account-caption').waitFor();
    assert.equal(await desktop.locator('form[action="/account/password"]').count(),1);
    await desktop.locator('form[action="/account/logout"] button').click();
    await desktop.waitForURL(origin+'/account/login');
    await login(desktop,qa.accounts[1]);
    assert.ok(!(await api(desktop,'/api/portfolios')).portfolios.some(b=>b.id===book));
    assert.equal((await api(desktop,'/api/options/workspace')).exercise,null);
    const isolation=await desktop.evaluate(async b=>{const r=await fetch('/api/portfolio/snapshot?portfolio_id='+b);return r.status;},book);
    assert.ok(isolation>=400);
    step('账号管理、修改密码入口、退出与切换账号保留；另一账号看不到验证数据');
    await app.evaluate(async ({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.session.setProxy({proxyRules:'http=127.0.0.1:9;https=127.0.0.1:9'}));
    await desktop.evaluate(()=>window.stockWindow.reconnect());
    for(let i=0;i<60;i++){
      if(await app.evaluate(({BrowserWindow})=>{const c=BrowserWindow.getAllWindows()[0].webContents;return c.getURL().endsWith('/offline.html')&&!c.isLoading();}))break;
      await new Promise(r=>setTimeout(r,500));
    }
    assert.ok(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.getURL().endsWith('/offline.html')));
    assert.equal(await desktop.locator('#cloud-reconnect').isVisible(),true);
    await app.evaluate(async ({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.session.setProxy({proxyRules:'http=127.0.0.1:7897;https=127.0.0.1:7897'}));
    await desktop.locator('#cloud-reconnect').click();
    await desktop.waitForURL(origin+'/',{timeout:60000});
    await desktop.waitForFunction(()=>typeof startupMemory!=='undefined'&&startupMemory.ready,null,{timeout:60000});
    step('断网进入重连页，恢复网络后回到原云端账号，未启动本地服务');
    assert.equal(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().some(w=>w.isVisible()||w.isFocused())),false);
    assert.deepEqual(errors,[]);assert.deepEqual(policyErrors,[]);
    fs.writeFileSync(path.join(out,finishOnly?'account-acceptance.json':'acceptance.json'),JSON.stringify({at:new Date().toISOString(),checks,errors,policyErrors,prefs,views,hidden:true},null,2));
    await desktop.screenshot({path:path.join(out,'cloud-desktop.png')});
  } catch(e) {
    console.log(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().map(w=>({url:w.webContents.getURL(),loading:w.webContents.isLoading(),visible:w.isVisible()}))));
    fs.writeFileSync(path.join(out,'acceptance-failure.json'),JSON.stringify({checks,errors,policyErrors,error:e.message},null,2));
    throw e;
  } finally {await browser?.close();await app.close();}
})().catch(e=>{console.error(e.message);process.exitCode=1;});
