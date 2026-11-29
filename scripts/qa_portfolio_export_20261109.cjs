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
    await check('current default portfolio downloads through native attachment flow',()=>download(qa,'qa-default.xlsx','default'));
    await js(`window.PortfolioBooks.open(${JSON.stringify(secondId)})`);
    await wait(`!portfolioContext.switching&&state.dashboard.portfolio.id===${JSON.stringify(secondId)}`,'second book');
    await check('second portfolio downloads through native attachment flow',()=>download(qa,'qa-second.xlsx',secondId)); await capture('portfolio-export-second-1366');
    results.errors.push(...await js('window.__qaErrors||[]')); hidden('complete');
  } catch(error) {results.failures.push(error.stack);try{await capture('failure');}catch{}}
  finally {results.success=!results.failures.length&&!results.errors.length&&!results.networkFailures.length;fs.writeFileSync(path.join(out,'ui-results.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));if(win&&!win.isDestroyed())win.destroy();app.exit(results.success?0:1);}
}).catch(error=>{console.error(error);app.exit(1);});
