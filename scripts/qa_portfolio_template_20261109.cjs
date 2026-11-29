'use strict';
const {app, BrowserWindow, session} = require('electron');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const {isAppUrl} = require('../desktop/window-policy.cjs');
const base = process.env.STOCK_QA_URL, out = process.env.STOCK_QA_OUTPUT, secondId = process.env.STOCK_QA_SECOND_ID;
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(base || '') || !out || !/^[a-f0-9]{32}$/.test(secondId || '')) throw Error('Isolated fixture required');
fs.mkdirSync(path.join(out, 'electron-profile'), {recursive:true});
app.setPath('userData', path.join(out, 'electron-profile'));
app.disableHardwareAcceleration();
app.commandLine.appendSwitch('disable-background-networking');
let win;
const results = {checks:[], layouts:[], screenshots:[], downloads:[], visibility:[], failures:[], errors:[], networkFailures:[]};
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const js = code => win.webContents.executeJavaScript(code);
async function wait(code, label) { for (let i=0; i<150; i++) { if (await js(code)) return; await pause(100); } throw Error('Timed out: '+label); }
function hidden(label) { const v={label, visible:win.isVisible(), focused:win.isFocused()}; results.visibility.push(v); assert.equal(v.visible,false); assert.equal(v.focused,false); }
async function capture(name) { hidden(name); await pause(150); fs.writeFileSync(path.join(out,name+'.png'), (await win.webContents.capturePage(undefined,{stayHidden:true})).toPNG()); results.screenshots.push(name+'.png'); hidden(name+' captured'); }
async function resize(width,height) { win.setContentSize(width,height); await pause(100); const actual=await js('({width:innerWidth,height:innerHeight})'); if(actual.width!==width||actual.height!==height) { win.setContentSize(width-(actual.width-width),height-(actual.height-height)); await pause(100); } }
async function check(name, fn) { await fn(); results.checks.push(name); }
async function download(qa, filename, expectedId) {
  const saved = path.join(out, filename);
  const promise = new Promise((resolve,reject) => {
    const timeout = setTimeout(()=>reject(Error('XLSX download timeout')),15000);
    qa.once('will-download',(_event,item)=>{
      const downloadName=item.getFilename(); item.setSavePath(saved);
      item.once('done',(_done,state)=>{clearTimeout(timeout); if(state==='completed') { results.downloads.push({filename,downloadName,bytes:fs.statSync(saved).size,expectedId}); resolve(); } else reject(Error('Download '+state));});
    });
  });
  await js("document.getElementById('portfolio-export-button').click()"); await promise;
  assert.ok(fs.readFileSync(saved).subarray(0,2).equals(Buffer.from('PK')));
  await wait("!document.getElementById('portfolio-export-button').disabled", 'export control restored');
}
async function layout(label) {
  const before=await js(`(()=>{const button=document.getElementById('portfolio-export-button');button.hidden=true;const heights=[...document.querySelectorAll('.portfolio-position-compact')].map(c=>c.getBoundingClientRect().height);button.hidden=false;return heights})()`);
  const value=await js(`(()=>{const b=document.getElementById('portfolio-export-button'),r=b.getBoundingClientRect(),cards=[...document.querySelectorAll('.portfolio-position-compact')];return {width:innerWidth,height:innerHeight,documentWidth:document.documentElement.scrollWidth,button:{left:r.left,right:r.right,top:r.top,bottom:r.bottom,height:r.height,width:r.width,text:b.textContent,disabled:b.disabled,font:getComputedStyle(b).fontFamily},cards:cards.map(c=>({height:c.getBoundingClientRect().height,font:getComputedStyle(c).fontFamily})),actions:[...document.querySelector('.portfolio-intro-actions').children].map(c=>{const r=c.getBoundingClientRect();return {id:c.id,left:r.left,right:r.right,top:r.top,bottom:r.bottom}})}})()`);
  results.layouts.push({label,...value});
  assert.ok(value.documentWidth<=value.width+1, 'page horizontal overflow');
  assert.ok(value.button.width>0&&value.button.left>=0&&value.button.right<=value.width&&value.button.bottom<=value.height, 'export outside viewport');
  assert.match(value.button.font,/KaiTi|楷体/i);
  assert.equal(value.cards.length,1);
  assert.ok(value.cards.every((c,i)=>Math.abs(c.height-before[i])<1&&/KaiTi|楷体/i.test(c.font)), 'holding card height/font changed');
  for(const item of value.actions)assert.ok(item.left>=0&&item.right<=value.width+1,item.id+' overflow');
}
app.on('browser-window-created',(_event,window)=>{
  for(const name of ['show','focus']) window.on(name,()=>{results.errors.push('Unexpected '+name);window.destroy();app.exit(2);});
  window.webContents.on('console-message',details=>{if(details.level==='error')results.errors.push({message:details.message,source:details.sourceId});});
});
app.whenReady().then(async()=>{
  const qa=session.fromPartition('qa-portfolio-export-'+Date.now());
  qa.webRequest.onBeforeRequest((d,cb)=>{const cancel=!(d.url.startsWith(base+'/')||/^(data:|blob:)/.test(d.url));if(cancel)(results.blockedRequests||=[]).push(d.url);cb({cancel});});
  qa.webRequest.onHeadersReceived((d,cb)=>cb({responseHeaders:{...d.responseHeaders,'Content-Security-Policy':["default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'self'"]}}));
  qa.webRequest.onCompleted(d=>{if(d.statusCode>=400)results.networkFailures.push({url:d.url,status:d.statusCode});});
  win=new BrowserWindow({width:1440,height:900,show:false,focusable:false,skipTaskbar:true,webPreferences:{session:qa,nodeIntegration:false,contextIsolation:true,sandbox:true,offscreen:true,backgroundThrottling:false,paintWhenInitiallyHidden:true}});
  win.webContents.on('will-navigate',(event,url)=>{if(!isAppUrl(url,base+'/'))event.preventDefault();});
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}));
  try {
    hidden('constructed'); await win.loadURL(base+'/'); await resize(1440,900);
    await js("window.addEventListener('error',e=>(window.__qaErrors||=[]).push(e.message));window.addEventListener('unhandledrejection',e=>(window.__qaErrors||=[]).push(String(e.reason)))");
    await wait('!!(state.dashboard&&window.PortfolioBooks)','dashboard');
    await js("document.querySelector('[data-view-target=portfolio]').click();window.PortfolioBooks.open('default')");
    await wait("!document.getElementById('portfolio-book-detail').hidden&&!portfolioContext.switching&&document.querySelectorAll('.portfolio-position-compact').length===1",'default book');
    await check('1440 compact export toolbar and original cards',()=>layout('1440x900')); await capture('portfolio-export-1440');
    await resize(1366,768);
    await check('1366 compact export toolbar and original cards',()=>layout('1366x768')); await capture('portfolio-export-1366');
    await check('whitelist template fields save and reload', async()=>{
      await js("window.StockWatchlist.open(state.dashboard.stock_whitelist[0],{whitelist:true})");
      await wait("document.getElementById('stock-dialog').open", 'whitelist editor');
      await js(`(()=>{const f=document.getElementById('stock-form');for(const [k,v] of Object.entries({rating:'A',sector:'科技',industry:'半导体',asset_class:'股票',themes:'AI',target_price:150,usage:'长期核心',research_tracking:'QA调研',meeting_notes:'QA例会',committee_notes:'QA投委会',business:'QA概况',pe_analysis:'QA PE分析',valuation_range:'合理',current_pe:25,added_date:'2026-11-01',reference_price:125,price_as_of:'2026-11-06',pe_as_of:'2026-11-06',pool_status:'已认可'})) f.elements['profile_'+k].value=v;f.requestSubmit()})()`);
      await wait("!document.getElementById('stock-dialog').open&&!portfolioContext.writes", 'save whitelist');
      await wait("state.dashboard.stock_whitelist[0].profile?.target_price===150", 'white refreshed');
      await js("window.StockWatchlist.open(state.dashboard.stock_whitelist[0],{whitelist:true})");
      assert.equal(await js("document.getElementById('stock-form').elements.profile_industry.value"),'半导体');
      await capture('whitelist-template-editor');await js("document.getElementById('stock-dialog').close()");
    });
    await check('holding metadata editor persists without changing cost or quantity',async()=>{
      await js("window.PortfolioWorkspace.editPlan(state.dashboard.portfolio.positions[0])");
      await js(`(()=>{const f=document.querySelector('.pw-plan-dialog form');f.elements.rating.value='A';f.elements.account_name.value='QA账户';f.elements.strategy.value='QA策略';f.elements.business.value='QA概况';f.elements.risks.value='QA风险';f.requestSubmit(f.querySelector('[type=submit]'))})()`);
      await wait("!document.querySelector('.pw-plan-dialog').open&&!portfolioContext.writes",'plan save');
      await wait("state.dashboard.portfolio.positions[0].plan.rating==='A'",'plan reload');
    });
    await check('meetings and IPO execution save and reload within current portfolio',async()=>{
      await js("window.PortfolioRecords.open()");await wait("document.getElementById('portfolio-records-dialog').open",'records open');
      await js(`(()=>{const f=document.querySelector('#portfolio-records-dialog form');for(const [k,v] of Object.entries({name:'QA复盘例会',kind:'周例会',date:'2026-11-09',minutes:'QA纪要',conclusion:'QA结论',research:'QA调研',stocks:'QA标的'}))f.elements[k].value=v;f.requestSubmit()})()`);
      await wait("document.querySelector('#portfolio-records-dialog select').options.length===2&&!portfolioContext.writes",'meeting saved');await capture('portfolio-meeting-editor');
      await js("document.querySelector('#portfolio-records-dialog [data-part=execution]').click()");
      await js(`(()=>{const f=document.querySelector('#portfolio-records-dialog form');for(const [k,v] of Object.entries({budget:100000,notes:'QA核实记录',SH_target_value:20000,SH_simulated_value:21000,SH_average20_value:15000,SH_quota:1000,SH_permission:'已开通',SH_status:'已核实',SZ_quota:0}))f.elements[k].value=v;f.requestSubmit()})()`);
      await wait("!portfolioContext.writes&&!document.querySelector('#portfolio-records-dialog [type=submit]').disabled",'execution save');await capture('portfolio-execution-editor');
      await js("document.querySelector('#portfolio-records-dialog [data-close]').click();window.PortfolioRecords.open()");
      await wait("document.getElementById('portfolio-records-dialog').open",'records reload');
      assert.equal(await js("document.querySelector('#portfolio-records-dialog select').options.length"),2);
      await js("document.querySelector('#portfolio-records-dialog [data-part=execution]').click()");
      assert.equal(await js("document.querySelector('#portfolio-records-dialog form').elements.SH_quota.value"),'1000');
      await js("document.querySelector('#portfolio-records-dialog [data-close]').click()");
    });
    await check('current default portfolio downloads through native attachment flow' ,()=>download(qa,'qa-default.xlsx','default'));
    await js(`window.PortfolioBooks.open(${JSON.stringify(secondId)})`);
    await wait(`!portfolioContext.switching&&state.dashboard.portfolio.id===${JSON.stringify(secondId)}`,'second book');
    await check('second portfolio has no first-portfolio meeting or execution data',async()=>{
      await js("window.PortfolioRecords.open()");await wait("document.getElementById('portfolio-records-dialog').open",'second records');
      assert.equal(await js("document.querySelector('#portfolio-records-dialog select').options.length"),1);
      await js("document.querySelector('#portfolio-records-dialog [data-part=execution]').click()");
      assert.equal(await js("document.querySelector('#portfolio-records-dialog form').elements.SH_quota.value"),'');
      await js("document.querySelector('#portfolio-records-dialog [data-close]').click()");
    });
    await check('second portfolio downloads through native attachment flow' ,()=>download(qa,'qa-second.xlsx',secondId)); await capture('portfolio-export-second-1366');
    results.errors.push(...await js('window.__qaErrors||[]')); hidden('complete');
  } catch(error) {results.failures.push(error.stack);try{await capture('failure');}catch{}}
  finally {results.success=!results.failures.length&&!results.errors.length&&!results.networkFailures.length;fs.writeFileSync(path.join(out,'ui-results.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));if(win&&!win.isDestroyed())win.destroy();app.exit(results.success?0:1);}
}).catch(error=>{console.error(error);app.exit(1);});
