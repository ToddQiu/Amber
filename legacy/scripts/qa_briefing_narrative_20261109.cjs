'use strict';
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {isAppUrl,isBriefingPdfUrl}=require('../desktop/window-policy.cjs');
const {openReportPdf}=require('../desktop/report-window.cjs');
const base=process.env.STOCK_QA_URL,out=process.env.STOCK_QA_OUTPUT;
if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(base||'')||!out)throw Error('Disposable fixture required');
fs.mkdirSync(path.join(out,'electron-profile'),{recursive:true});app.setPath('userData',path.join(out,'electron-profile'));
app.disableHardwareAcceleration();app.commandLine.appendSwitch('disable-background-networking');
let win,pdf;
const results={checks:[],screenshots:[],visibility:[],errors:[],networkFailures:[],failures:[]};
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const js=code=>win.webContents.executeJavaScript(code);
async function wait(code,label){for(let i=0;i<150;i++){if(await js(code))return;await pause(100);}throw Error('Timed out: '+label);}
function hidden(window,label){const result={label,visible:window.isVisible(),focused:window.isFocused()};results.visibility.push(result);assert.equal(result.visible,false);assert.equal(result.focused,false);}
async function capture(name,window=win){hidden(window,name);await pause(100);fs.writeFileSync(path.join(out,name+'.png'),(await window.webContents.capturePage(undefined,{stayHidden:true})).toPNG());results.screenshots.push(name+'.png');}
async function select(id,value){await js(`(()=>{const e=document.getElementById(${JSON.stringify(id)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('change',{bubbles:true}))})()`);}
async function check(name,fn){try{await fn();results.checks.push(name);}catch(error){results.failures.push({name,error:error.stack});}}
app.on('browser-window-created',(_event,window)=>{
  for(const event of ['show','focus'])window.on(event,()=>{results.errors.push('Unexpected '+event);window.destroy();app.exit(2);});
  window.webContents.on('console-message',details=>{if(details.level==='error')results.errors.push({message:details.message,source:details.sourceId});});
});
app.whenReady().then(async()=>{
  const qa=session.fromPartition('qa-briefing-narrative-'+Date.now());
  qa.webRequest.onBeforeRequest((d,cb)=>{const cancel=!(d.url.startsWith(base+'/')||d.url.startsWith('chrome://resources/')||/^(data:|blob:|chrome-extension:)/.test(d.url));if(cancel)(results.blockedRequests||=[]).push(d.url);cb({cancel});});
  qa.webRequest.onHeadersReceived((d,cb)=>{if(!d.url.startsWith(base+'/'))return cb({});cb({responseHeaders:{...d.responseHeaders,'Content-Security-Policy':["default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'self'"]}});});
  qa.webRequest.onCompleted(d=>{if(d.statusCode>=400)results.networkFailures.push({url:d.url,status:d.statusCode});});
  win=new BrowserWindow({width:1366,height:768,show:false,focusable:false,skipTaskbar:true,webPreferences:{session:qa,nodeIntegration:false,contextIsolation:true,sandbox:true,offscreen:true,backgroundThrottling:false,paintWhenInitiallyHidden:true}});
  win.webContents.on('will-navigate',(event,url)=>{if(!isAppUrl(url,base+'/'))event.preventDefault();});
  win.webContents.setWindowOpenHandler(({url})=>{if(isBriefingPdfUrl(url,base+'/'))openReportPdf({BrowserWindow,appUrl:base+'/',url,parent:win,session:qa,hidden:true}).then(value=>{pdf=value;}).catch(error=>results.errors.push(error.message));return{action:'deny'};});
  try{
    hidden(win,'constructed');await win.loadURL(base+'/');
    win.setContentSize(1366,768);await pause(150);
    const size=await js('({width:innerWidth,height:innerHeight})');
    if(size.width!==1366||size.height!==768){win.setContentSize(1366-(size.width-1366),768-(size.height-768));await pause(150);}
    await js("window.addEventListener('error',e=>(window.__qaErrors||=[]).push(e.message));window.addEventListener('unhandledrejection',e=>(window.__qaErrors||=[]).push(String(e.reason)))");
    await wait("!!(state.dashboard&&window.Briefings&&[...document.getElementById('briefing-market').options].some(o=>o.value==='KR'))",'fixture ready');
    await select('briefing-market','KR');await select('briefing-kind','close');await select('briefing-history','qa-legacy');
    await wait("document.getElementById('briefing-preview').textContent.includes('QA旧版事实摘要')",'legacy preview');
    const baseline=await js("({panel:document.getElementById('briefing-workbench').getBoundingClientRect().height,preview:document.getElementById('briefing-preview').getBoundingClientRect().height})");
    await select('briefing-history','qa-narrative');
    await wait("document.getElementById('briefing-preview').textContent.includes('订单预期改善')",'narrative preview');
    await check('1366 narrative leads inside original compact summary panel',async()=>{
      const layout=await js(`(()=>{const p=document.getElementById('briefing-workbench'),v=document.getElementById('briefing-preview'),r=p.getBoundingClientRect(),h=v.getBoundingClientRect();v.scrollTop=v.scrollHeight;const moved=v.scrollTop;v.scrollTop=0;return{width:innerWidth,height:innerHeight,documentWidth:document.documentElement.scrollWidth,panel:r.height,bottom:r.bottom,preview:h.height,overflow:getComputedStyle(v).overflowY,font:getComputedStyle(v).fontFamily,moved,text:v.textContent}})()`);
      results.layout={baseline,...layout};assert.equal(layout.width,1366);assert.ok(Math.abs(layout.height-768)<=1,'Windows DPI height rounding');assert.ok(layout.documentWidth<=1367);assert.ok(layout.bottom<=769);
      assert.ok(Math.abs(baseline.panel-layout.panel)<1&&Math.abs(baseline.preview-layout.preview)<1);assert.equal(layout.overflow,'auto');assert.ok(layout.moved>0);assert.match(layout.font,/KaiTi|楷体/i);
      assert.ok(layout.text.indexOf('订单预期改善')<layout.text.indexOf('订单改善可能'));assert.ok(!layout.text.includes('冻结报告样本：'));await capture('narrative-overview-1366');
    });
    await check('full report shows reasoning alternatives holdings and safe dated references',async()=>{
      await js("document.getElementById('briefing-open').click()");await wait("document.getElementById('briefing-report-body').textContent.includes('另一种解释')",'full report');
      const view=await js(`(()=>{const b=document.getElementById('briefing-report-body'),d=document.getElementById('briefing-dialog').getBoundingClientRect();return{text:b.textContent,links:[...b.querySelectorAll('a')].map(a=>({text:a.textContent,url:a.href})),left:d.left,right:d.right,width:innerWidth}})()`);
      for(const text of ['传导逻辑','另一种解释','反向证据','如何验证','对持仓与白名单的影响','支持主线','削弱主线','叙事引用索引'])assert.ok(view.text.includes(text),text);
      assert.ok(view.text.indexOf('订单预期改善')<view.text.indexOf('附录：行情'));assert.ok(view.links.some(a=>a.text.includes('[N1]')&&a.url.startsWith('https://example.test/')));assert.ok(!view.links.some(a=>a.url.startsWith('javascript:')));assert.ok(view.left>=0&&view.right<=view.width);await capture('narrative-fulltext');await js("document.getElementById('briefing-dialog').close()");
    });
    await check('generated narrative PDF opens in hidden native viewer and downloads',async()=>{
      await js("document.getElementById('briefing-pdf-export').click()");
      await wait("window.Briefings.refresh({force:true}).then(()=>!document.getElementById('briefing-pdf-view').hidden)",'PDF exported');
      const downloadPath=path.join(out,'narrative-download.pdf');
      const downloaded=new Promise((resolve,reject)=>{const timeout=setTimeout(()=>reject(Error('PDF download timeout')),15000);qa.once('will-download',(_event,item)=>{item.setSavePath(downloadPath);item.once('done',(_done,status)=>{clearTimeout(timeout);status==='completed'?resolve():reject(Error('Download '+status));});});});
      await js("document.getElementById('briefing-pdf-download').click()");await downloaded;assert.ok(fs.readFileSync(downloadPath).subarray(0,5).equals(Buffer.from('%PDF-')));
      await js("document.getElementById('briefing-pdf-view').click()");for(let i=0;i<100&&!pdf;i++)await pause(100);assert.ok(pdf);hidden(pdf,'PDF opened');await pause(2500);await capture('narrative-pdf-viewer',pdf);
      const bitmap=(await pdf.webContents.capturePage(undefined,{stayHidden:true})).toBitmap(),colors=new Set();for(let i=0;i<bitmap.length;i+=Math.max(4,Math.floor(bitmap.length/4000/4)*4))colors.add(bitmap.subarray(i,i+4).toString('hex'));assert.ok(colors.size>10,'PDF remained blank');pdf.destroy();pdf=null;
    });
    await check('local model credential password entry saves reads and clears without echo',async()=>{
      await js("document.querySelector('[data-view-target=settings]').click();document.getElementById('settings-analysis').scrollIntoView({block:'start'})");
      await wait("!document.getElementById('analysis-key-save').disabled",'local credentials enabled');
      const before=await js("(()=>{const e=document.getElementById('analysis-key-input'),r=e.getBoundingClientRect();return{type:e.type,value:e.value,top:r.top,bottom:r.bottom,height:innerHeight}})()");assert.equal(before.type,'password');assert.equal(before.value,'');assert.ok(before.top>=0&&before.bottom<=before.height);await capture('model-credential-entry');
      const fake='stock-qa-narrative-synthetic-secret-20261109';
      await js(`(()=>{document.getElementById('analysis-key-input').value=${JSON.stringify(fake)};document.getElementById('analysis-key-save').click()})()`);
      await wait("!document.getElementById('analysis-key-save').disabled&&document.getElementById('analysis-key-status').textContent.includes('已保存')",'credential saved');
      const status=await js(`fetch('/api/dashboard?details=0',{cache:'no-store'}).then(r=>r.json()).then(d=>({credential:d.settings.api_credential,leaked:JSON.stringify(d).includes(${JSON.stringify(fake)}),input:document.getElementById('analysis-key-input').value,visibleLeak:document.body.innerText.includes(${JSON.stringify(fake)})}))`);
      assert.equal(status.credential.configured,true);assert.equal(status.credential.source,'windows_dpapi');assert.equal(status.leaked,false);assert.equal(status.visibleLeak,false);assert.equal(status.input,'');results.credential={...status};await capture('model-credential-saved');
      await js("document.getElementById('analysis-key-clear').click()");await wait("!document.getElementById('analysis-key-clear').disabled&&document.getElementById('analysis-key-status').textContent.includes('未配置')",'credential cleared');
      assert.ok(await js("fetch('/api/dashboard?details=0',{cache:'no-store'}).then(r=>r.json()).then(d=>!d.settings.api_credential.configured&&d.settings.api_credential.source==='none')"));
    });
    results.errors.push(...await js('window.__qaErrors||[]'));hidden(win,'complete');
  }catch(error){results.failures.push(error.stack);try{await capture('failure');}catch{}}
  finally{results.success=!results.failures.length&&!results.errors.length&&!results.networkFailures.length;fs.writeFileSync(path.join(out,'ui-results.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));if(pdf&&!pdf.isDestroyed())pdf.destroy();if(win&&!win.isDestroyed())win.destroy();app.exit(results.success?0:1);}
}).catch(error=>{console.error(error);app.exit(1);});
