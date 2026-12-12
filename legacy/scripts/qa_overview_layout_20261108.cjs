'use strict';
const {app,BrowserWindow,session,webContents}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {openReportPdf}=require('../desktop/report-window.cjs');
const {isAppUrl,isBriefingPdfUrl}=require('../desktop/window-policy.cjs');
const base=process.env.STOCK_QA_URL,out=process.env.STOCK_QA_OUTPUT;
if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(base||'')||!out)throw Error('Isolated loopback fixture required');
fs.mkdirSync(path.join(out,'electron-profile'),{recursive:true});app.setPath('userData',path.join(out,'electron-profile'));
app.disableHardwareAcceleration();app.commandLine.appendSwitch('disable-background-networking');
let win,report;const results={checks:[],screenshots:[],failures:[],errors:[],networkFailures:[],visibility:[]};
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const js=code=>win.webContents.executeJavaScript(code);
async function wait(code,label){for(let i=0;i<200;i++){if(await js(code))return;await pause(100);}throw Error('Timed out: '+label);}
function hidden(window,label){const item={label,visible:window.isVisible(),focused:window.isFocused()};results.visibility.push(item);assert.equal(item.visible,false);assert.equal(item.focused,false);}
async function capture(name,window=win){hidden(window,name+' before');await pause(200);fs.writeFileSync(path.join(out,name+'.png'),(await window.webContents.capturePage(undefined,{stayHidden:true})).toPNG());hidden(window,name+' after');results.screenshots.push(name+'.png');}
async function resize(width,height){win.setContentSize(width,height);await pause(80);const actual=await js('({width:innerWidth,height:innerHeight})');if(actual.width!==width||actual.height!==height){win.setContentSize(width-(actual.width-width),height-(actual.height-height));await pause(100);}}
async function check(name,fn){try{await fn();results.checks.push(name);}catch(error){results.failures.push({name,error:error.stack});}}
async function select(id,value){await js(`(()=>{const select=document.getElementById(${JSON.stringify(id)});select.value=${JSON.stringify(value)};select.dispatchEvent(new Event('change',{bubbles:true}))})()`);await pause(100);}
async function layout(label,desktop){const value=await js(`(()=>{const sels=['.view.active','.overview-workspace','.overview-grid','#briefing-workbench','.overview-analysis-column','.overview-market-analysis','.overview-holdings-row','#briefing-preview','#briefing-tools','#holdings-events','#overview-news','#overview-alerts','#sentiment-pulse'];return {width:innerWidth,height:innerHeight,documentWidth:document.documentElement.scrollWidth,boxes:sels.map(selector=>{const e=document.querySelector(selector),r=e.getBoundingClientRect(),c=getComputedStyle(e);return {selector,left:r.left,right:r.right,top:r.top,bottom:r.bottom,height:r.height,client:e.clientHeight,scroll:e.scrollHeight,overflow:c.overflowY,font:c.fontFamily,fontSize:c.fontSize}})}})()`);results.checks.push({name:label,layout:value});assert.ok(value.documentWidth<=value.width+1);for(const box of value.boxes){assert.ok(box.left>=-1&&box.right<=value.width+1,box.selector+' horizontal overflow');if(desktop){assert.ok(box.top>=57&&box.bottom<=value.height+1,box.selector+' outside one screen');if(box.selector==='.view.active')assert.ok(box.scroll<=box.client+1,'overview has outer scrolling');}}if(desktop){const preview=value.boxes.find(b=>b.selector==='#briefing-preview'),tools=value.boxes.find(b=>b.selector==='#briefing-tools');assert.ok(preview.height>=110,'summary reading space too small');assert.ok(tools.height<=110,'closed tools occupy too much height');}return value;}
app.on('browser-window-created',(_event,window)=>{window.on('show',()=>{results.errors.push('Unexpected show event');window.destroy();app.exit(2);});window.on('focus',()=>{results.errors.push('Unexpected focus event');window.destroy();app.exit(2);});window.webContents.on('console-message',details=>{if(details.level==='error')results.errors.push({message:details.message,source:details.sourceId});});});
app.whenReady().then(async()=>{
 const qa=session.fromPartition('qa-overview-'+Date.now());
 qa.webRequest.onHeadersReceived((details,callback)=>{
  if(!details.url.startsWith(base+'/'))return callback({});
  if(process.env.STOCK_QA_PDF_NO_DASHBOARD_CSP==='1'&&new URL(details.url).pathname==='/api/briefings/pdf')return callback({});
  callback({responseHeaders:{...details.responseHeaders,'Content-Security-Policy':["default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'self'"]}});
 });
 qa.webRequest.onBeforeRequest((details,callback)=>{const cancel=!(details.url.startsWith(base+'/')||details.url.startsWith('chrome://resources/')||/^(data:|blob:|chrome-extension:)/.test(details.url));if(cancel)(results.blockedRequests||=[]).push(details.url);callback({cancel});});
 qa.webRequest.onCompleted(details=>{if(details.statusCode>=400)results.networkFailures.push({url:details.url,status:details.statusCode});});
 win=new BrowserWindow({width:1440,height:900,show:false,focusable:false,skipTaskbar:true,webPreferences:{session:qa,nodeIntegration:false,contextIsolation:true,sandbox:true,offscreen:true,backgroundThrottling:false,paintWhenInitiallyHidden:true}});
 win.webContents.on('will-navigate',(event,url)=>{if(!isAppUrl(url,base+'/'))event.preventDefault();});
 win.webContents.setWindowOpenHandler(({url})=>{
  if(isAppUrl(win.webContents.getURL(),base+'/')&&isBriefingPdfUrl(url,base+'/'))openReportPdf({BrowserWindow,appUrl:base+'/',url,parent:win,session:qa,hidden:true}).then(window=>{report=window;}).catch(error=>results.errors.push(error.message));
  return {action:'deny'};
 });
 try{
  hidden(win,'constructed');await win.loadURL(base+'/');await resize(1440,900);
  await js(`window.addEventListener('error',e=>(window.__qaErrors||=[]).push(e.message));window.addEventListener('unhandledrejection',e=>(window.__qaErrors||=[]).push(String(e.reason)))`);
  await wait(`state.dashboard&&window.Briefings&&[...document.getElementById('briefing-market').options].some(o=>o.value==='US')`,'fixture markets');
  await select('briefing-market','US');
  await select('briefing-history','qa-morning');
  await wait(`!document.getElementById('briefing-open').disabled&&document.getElementById('briefing-preview').textContent.includes('隔离测试资料')`,'report summary');
  if(process.env.STOCK_QA_DIAGNOSTIC==='1'){
   await js(`document.getElementById('briefing-pdf-export').click()`);
   await wait(`window.Briefings.refresh({force:true}).then(()=>!document.getElementById('briefing-pdf-view').hidden)`,'diagnostic PDF ready');
   const url=await js(`document.getElementById('briefing-pdf-view').href`);results.pdfDiagnostics=[];
   results.pdfWithoutDashboardCsp=process.env.STOCK_QA_PDF_NO_DASHBOARD_CSP==='1';
   for(const mode of ['production-hidden']){
    const Constructor=mode==='offscreen'?function(options){assert.equal(options.show,false);return new BrowserWindow({...options,webPreferences:{...options.webPreferences,offscreen:true,backgroundThrottling:false,paintWhenInitiallyHidden:true}});}:BrowserWindow;
    report=await openReportPdf({BrowserWindow:Constructor,appUrl:base+'/',url,parent:win,session:qa,hidden:true});
    if(mode==='background-active')report.webContents.setBackgroundThrottling(false);
    await pause(3000);hidden(report,mode);const dom=await report.webContents.executeJavaScript(`({url:location.href,title:document.title,visibility:document.visibilityState,html:document.documentElement.outerHTML.slice(0,12000)})`);
    const contents=webContents.getAllWebContents().map(w=>({id:w.id,type:w.getType(),url:w.getURL()}));
    const shot=await report.webContents.capturePage(undefined,{stayHidden:true}),pixels=shot.toBitmap(),colors=new Set();for(let i=0;i<pixels.length;i+=Math.max(4,Math.floor(pixels.length/4000/4)*4))colors.add(pixels.subarray(i,i+4).toString('hex'));
    results.pdfDiagnostics.push({mode,dom,contents,distinctSampleColors:colors.size});await capture('pdf-diagnostic-'+mode,report);report.destroy();report=null;
   }
   return;
  }
  await check('1440×900 report and market analysis share one screen',async()=>{await layout('1440×900',true);});await capture('overview-1440x900');
  await check('existing circle and typography preserved',async()=>assert.ok(await js(`(()=>{const e=document.querySelector('.compass-dial'),s=getComputedStyle(document.querySelector('.compass-center'));return Math.abs(e.getBoundingClientRect().width-e.getBoundingClientRect().height)<1&&s.borderRadius==='50%'&&/KaiTi|楷体/i.test(s.fontFamily)})()`)));
  await resize(1366,768);await check('1366×768 report and analysis remain in one screen',async()=>{await layout('1366×768',true);});await capture('overview-1366x768');
  await check('internal scrolling reaches complete report summary',async()=>{const v=await js(`(()=>{const e=document.getElementById('briefing-preview');e.scrollTop=e.scrollHeight;const moved=e.scrollTop;e.scrollTop=0;return {moved,extra:e.scrollHeight-e.clientHeight,overflow:getComputedStyle(e).overflowY}})()`);assert.ok(['auto','scroll'].includes(v.overflow));assert.ok(v.extra<=1||v.moved>0);});
  await check('evening selector updates summary and full report',async()=>{await select('briefing-kind','close');await wait(`document.getElementById('briefing-latest-title').textContent.includes('晚报')&&document.getElementById('briefing-preview').textContent.includes('隔离测试资料')`,'evening summary');await js(`document.getElementById('briefing-open').click()`);await wait(`document.getElementById('briefing-report-title').textContent.includes('盘后晚报')`,'evening full text');await capture('evening-full-1366');await js(`document.getElementById('briefing-dialog').close()`);await pause(80);});
  await check('history with unavailable quote remains explicit',async()=>{await select('briefing-kind','morning');await select('briefing-history','qa-partial');await wait(`document.getElementById('briefing-preview').textContent.includes('部分来源缺失')`,'partial historical preview');await js(`document.getElementById('briefing-open').click()`);await wait(`document.getElementById('briefing-report-body').textContent.includes('QA来源暂不可用')`,'missing source full text');await capture('historical-missing-data');await js(`document.getElementById('briefing-dialog').close()`);await pause(80);await select('briefing-history','qa-morning');});
  await check('evidence and settings are compact, expandable, and save through HTTP',async()=>{assert.ok(await js(`!document.getElementById('briefing-evidence').open&&!document.getElementById('briefing-settings').open`));await js(`document.getElementById('briefing-evidence').open=true;document.getElementById('briefing-settings').open=true`);await capture('expanded-evidence-settings');assert.ok(await js(`document.querySelector('#briefing-settings-form [name="auto_export_pdf"]')&&document.getElementById('briefing-evidence-body').textContent.trim().length>0`));await js(`(()=>{const f=document.getElementById('briefing-settings-form');f.elements.auto_export_pdf.checked=false;f.elements.auto_export_pdf.dispatchEvent(new Event('input',{bubbles:true}));f.requestSubmit()})()`);await wait(`fetch('/api/briefings').then(r=>r.json()).then(r=>r.settings.auto_export_pdf===false)`,'save automatic PDF setting');await js(`document.getElementById('briefing-evidence').open=false;document.getElementById('briefing-settings').open=false`);});
  await check('real PDF generation, inline viewer, and attachment response',async()=>{
   await js(`document.getElementById('briefing-pdf-export').click()`);await wait(`!document.getElementById('briefing-pdf-view').hidden&&document.getElementById('briefing-pdf-view').href.includes('/api/briefings/pdf')`,'PDF ready');
   const url=await js(`document.getElementById('briefing-pdf-view').href`),download=await js(`document.getElementById('briefing-pdf-download').href`);
   const response=await qa.fetch(download),buffer=Buffer.from(await response.arrayBuffer());assert.equal(response.status,200);assert.ok(buffer.subarray(0,5).equals(Buffer.from('%PDF-')));assert.match(response.headers.get('content-disposition')||'',/attachment/);fs.writeFileSync(path.join(out,'qa-report.pdf'),buffer);
   const downloadPath=path.join(out,'qa-native-download.pdf');
   const downloaded=new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>reject(Error('PDF download timeout')),15000);
    qa.once('will-download',(_event,item)=>{
     item.setSavePath(downloadPath);
     item.once('done',(_done,state)=>{clearTimeout(timeout);state==='completed'?resolve():reject(Error('Download '+state));});
    });
   });
   await js(`document.getElementById('briefing-pdf-download').click()`);await downloaded;assert.ok(fs.readFileSync(downloadPath).subarray(0,5).equals(Buffer.from('%PDF-')));
   await js(`document.getElementById('briefing-pdf-view').click()`);for(let i=0;i<100&&!report;i++)await pause(100);assert.ok(report,'PDF link did not open the internal report window');hidden(report,'PDF opened');await pause(3000);await capture('pdf-viewer-hidden',report);assert.ok(!report.webContents.getLastWebPreferences().nodeIntegration);
   const bitmap=(await report.webContents.capturePage(undefined,{stayHidden:true})).toBitmap(),colors=new Set();for(let i=0;i<bitmap.length;i+=Math.max(4,Math.floor(bitmap.length/4000/4)*4))colors.add(bitmap.subarray(i,i+4).toString('hex'));assert.ok(colors.size>10,'PDF viewer did not render report content');
   report.destroy();report=null;await capture('pdf-ready-1366');
  });
  await check('empty report market has honest controls',async()=>{await select('briefing-market','HK');await wait(`document.getElementById('briefing-open').disabled`,'empty market');await capture('empty-report-1366');assert.ok(await js(`document.getElementById('briefing-history').options.length===1&&document.getElementById('briefing-pdf-export').disabled`));await select('briefing-market','US');await wait(`!document.getElementById('briefing-open').disabled`,'restore market');});
  await select('briefing-history','qa-morning');await wait(`document.getElementById('briefing-preview').textContent.includes('隔离测试资料')`,'restore latest report before mobile');
  await resize(390,900);await js(`window.scrollTo(0,0)`);await check('390 stacked layout stays within viewport',async()=>{await layout('390×900',false);});await capture('overview-390-top');
  await js(`document.getElementById('briefing-workbench').scrollIntoView({block:'start'});window.scrollBy(0,-90)`);await capture('overview-390-briefing');
  await js(`document.querySelector('.overview-analysis-column').scrollIntoView({block:'start'});window.scrollBy(0,-90)`);await capture('overview-390-analysis');
  await check('mobile full text stays inside viewport',async()=>{await js(`document.getElementById('briefing-open').click()`);await wait(`document.getElementById('briefing-report-body').textContent.includes('隔离测试资料')`,'mobile report');const rect=await js(`(()=>{const r=document.getElementById('briefing-dialog').getBoundingClientRect();return {left:r.left,right:r.right,width:innerWidth}})()`);assert.ok(rect.left>=0&&rect.right<=rect.width);await capture('full-report-390');await js(`document.getElementById('briefing-dialog').close()`);});
  results.errors.push(...await js('window.__qaErrors||[]'));hidden(win,'complete');
 }catch(error){results.failures.push({name:'fatal harness step',error:error.stack});try{await capture('failure');}catch{}}
 finally{results.success=!results.failures.length&&!results.errors.length&&!results.networkFailures.length;fs.writeFileSync(path.join(out,'overview-ui-results.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));if(report&&!report.isDestroyed())report.destroy();if(win&&!win.isDestroyed())win.destroy();app.exit(results.success?0:1);}
}).catch(error=>{console.error(error);app.exit(1);});
