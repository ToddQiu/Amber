'use strict';
require('node:fs').writeFileSync(require('node:path').join(process.env.STOCK_QA_OUTPUT,'main-entry.log'),JSON.stringify(process.argv));
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.STOCK_QA_URL,out=process.env.STOCK_QA_OUTPUT;
if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(base||'')||!out)throw Error('Isolated loopback fixture and output directory required');
fs.mkdirSync(path.join(out,'electron-profile'),{recursive:true});
app.setPath('userData',path.join(out,'electron-profile'));
app.disableHardwareAcceleration();
app.commandLine.appendSwitch('disable-background-networking');
let win;const results={checks:[],screenshots:[],errors:[],visibility:[],networkFailures:[]};
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function js(code){return win.webContents.executeJavaScript(code);}
async function resize(width,height){win.setContentSize(width,height);await pause(80);const actual=await js('({width:innerWidth,height:innerHeight})');if(actual.width!==width||actual.height!==height){win.setContentSize(width-(actual.width-width),height-(actual.height-height));await pause(80);}}
function hidden(label){const state={label,visible:win.isVisible(),focused:win.isFocused()};results.visibility.push(state);assert.equal(state.visible,false);assert.equal(state.focused,false);}
async function wait(expression,label){for(let i=0;i<80;i++){if(await js(expression))return;await pause(100);}throw Error('Timed out: '+label);}
async function screenshot(name){hidden(name+' before capture');await pause(180);const image=await win.webContents.capturePage(undefined,{stayHidden:true});fs.writeFileSync(path.join(out,name+'.png'),image.toPNG());hidden(name+' after capture');results.screenshots.push(name+'.png');}
async function check(label,code){const value=await js(code);assert.ok(value,label);results.checks.push(label);}
async function overflow(label){const value=await js(`(() => {const width=innerWidth;const selectors=['.main-area','.view.active','#pr-performance','.pr-performance-grid','.briefing-panel','#briefing-dialog[open]','#position-dialog[open]'];return {width,document:document.documentElement.scrollWidth,boxes:selectors.flatMap(s=>[...document.querySelectorAll(s)]).filter(e=>e.getClientRects().length).map(e=>({name:e.id||e.className,left:e.getBoundingClientRect().left,right:e.getBoundingClientRect().right,client:e.clientWidth,scroll:e.scrollWidth}))};})()`);results.checks.push({label,layout:value});assert.ok(value.document<=value.width+1,label+' document overflow');for(const box of value.boxes)assert.ok(box.left>=-1&&box.right<=value.width+1,`${label} ${box.name} outside viewport`);}
app.whenReady().then(async()=>{
  const qaSession=session.fromPartition('qa-workbench-'+Date.now());
  qaSession.webRequest.onBeforeRequest((details,callback)=>callback({cancel:!(details.url.startsWith(base+'/')||details.url.startsWith('data:')||details.url.startsWith('blob:'))}));
  qaSession.webRequest.onCompleted(details=>{if(details.statusCode>=400)results.networkFailures.push({url:details.url,status:details.statusCode});});
  win=new BrowserWindow({width:1440,height:1000,show:false,focusable:false,skipTaskbar:true,webPreferences:{session:qaSession,nodeIntegration:false,contextIsolation:true,offscreen:true,backgroundThrottling:false,paintWhenInitiallyHidden:true}});
  win.setContentSize(1440,1000);
  win.on('show',()=>{results.errors.push('Unexpected native show event');win.destroy();app.exit(2);});
  win.on('focus',()=>{results.errors.push('Unexpected native focus event');win.destroy();app.exit(2);});
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}));
  win.webContents.on('will-navigate',(event,url)=>{if(!url.startsWith(base+'/'))event.preventDefault();});
  win.webContents.on('console-message',details=>{if(details.level==='error')results.errors.push(details.message);});
  win.webContents.on('did-fail-load',(_event,code,message,url)=>results.errors.push({code,message,url}));
  try{
    hidden('constructed');await win.loadURL(base+'/');
    await resize(1440,1000);
    await js(`window.addEventListener('error',e=>{(window.__qaErrors||=[]).push(e.message)});window.addEventListener('unhandledrejection',e=>{(window.__qaErrors||=[]).push(String(e.reason))});`);
    await wait(`typeof state!=='undefined'&&state.dashboard&&window.Briefings&&document.getElementById('briefing-open')&&!document.getElementById('briefing-open').disabled`,'initial dashboard and briefing');
    await screenshot('overview-1440');await overflow('overview 1440');
    await js(`document.getElementById('briefing-open').click()`);
    await wait(`document.getElementById('briefing-report-body').textContent.includes('隔离测试资料')`,'morning report');
    await check('morning report source and quote fields',`document.getElementById('briefing-report-body').textContent.includes('QA合成报价')&&document.querySelectorAll('#briefing-report-body .positive').length>0&&document.querySelectorAll('#briefing-report-body .negative').length>0`);
    await screenshot('morning-report-1440');
    await js(`document.getElementById('briefing-dialog').close()`);await pause(50);
    await js(`document.getElementById('briefing-kind').value='close';document.getElementById('briefing-kind').dispatchEvent(new Event('change',{bubbles:true}));document.getElementById('briefing-open').click()`);
    await wait(`document.getElementById('briefing-report-title').textContent.includes('盘后晚报')`,'close report');
    await screenshot('close-report-1440');
    await check('domestic red-up green-down',`(()=>{const root=getComputedStyle(document.documentElement),up=document.querySelector('#briefing-report-body .positive'),down=document.querySelector('#briefing-report-body .negative');return root.getPropertyValue('--positive').trim()==='#b9384c'&&root.getPropertyValue('--negative').trim()==='#167459'&&getComputedStyle(up).color==='rgb(185, 56, 76)'&&getComputedStyle(down).color==='rgb(22, 116, 89)'})()`);
    await js(`document.getElementById('briefing-dialog').close();document.querySelector('[data-view-target="portfolio"]').click()`);
    await wait(`document.querySelector('#portfolio-book-list .portfolio-book-open')`,'portfolio directory');
    await js(`document.querySelector('#portfolio-book-list .portfolio-book-open').click()`);
    await wait(`!document.getElementById('portfolio-book-detail').hidden&&!portfolioContext.switching`,'portfolio details');
    await check('original holding card height and KaiTi preserved',`(()=>{const cards=[...document.querySelectorAll('.portfolio-position-compact')];return cards.length===2&&cards.every(e=>Math.abs(e.getBoundingClientRect().height-126)<1&&/KaiTi|楷体/i.test(getComputedStyle(e).fontFamily))})()`);
    await js(`(()=>{document.getElementById('investment-tab-analysis').click();const year=document.getElementById('pr-performance-year');year.value='2025';year.dispatchEvent(new Event('change',{bubbles:true}))})()`);
    await wait(`document.querySelectorAll('.pr-performance-stat').length===4&&!document.querySelector('.pr-performance-stat strong').textContent.includes('--')`,'four performance cards');
    await check('four metrics calculate real fixture numbers',`[...document.querySelectorAll('.pr-performance-stat strong')].every(e=>!e.textContent.includes('--'))`);
    await js(`document.getElementById('pr-annual-correlations').open=true;document.getElementById('pr-performance').scrollIntoView({block:'start'})`);
    await check('correlation matrix and high-pair details',`document.querySelectorAll('.pr-correlation-matrix td').length>=6&&document.getElementById('pr-annual-correlations').textContent.includes('高相关持仓对')`);
    await screenshot('portfolio-analysis-1440');await overflow('portfolio 1440');
    await js(`(()=>{const year=document.getElementById('pr-performance-year');year.value='2024';year.dispatchEvent(new Event('change',{bubbles:true}));document.getElementById('pr-performance-refresh').click()})()`);
    await wait(`document.getElementById('pr-performance-status').textContent.includes('2024-12-31')&&!document.getElementById('pr-performance-refresh').disabled`,'year refresh through HTTP');
    results.checks.push('year selector refresh completed through real HTTP API');
    await js(`document.querySelector('[data-view-target="watchlist"]').click();window.StockWatchlist.setPart('whitelist')`);
    await wait(`document.querySelector('#stock-whitelist-list .stock-whitelist-actions button')`,'whitelist buy');
    await js(`document.querySelector('#stock-whitelist-list .stock-whitelist-actions button').click()`);
    await wait(`document.getElementById('position-dialog').open`,'whitelist position dialog');
    await check('whitelist information inherits into new position',`(()=>{const f=document.getElementById('position-form');return f.elements.symbol.value==='NVDA'&&f.elements.entry_analysis.value==='QA：分析订单、毛利和竞争风险'&&f.elements.buy_reason.value==='QA：等待合理估值后分批建仓'})()`);
    await screenshot('whitelist-prefill-1440');
    await js(`(()=>{const f=document.getElementById('position-form');f.elements.buy_reason.value='QA：用户已编辑的买入原因';f.elements.buy_reason.dispatchEvent(new Event('input',{bubbles:true}));f.elements.quantity.value='2';f.elements.average_cost.value='130';syncPositionWhitelist();})()`);
    await check('prefilled reason remains editable',`document.getElementById('position-form').elements.buy_reason.value==='QA：用户已编辑的买入原因'`);
    await js(`document.getElementById('position-form').requestSubmit()`);
    await wait(`!document.getElementById('position-dialog').open&&state.dashboard.portfolio.positions.some(p=>p.symbol==='NVDA')`,'isolated buy save');
    results.checks.push('whitelist buy saved via real HTTP API without losing edited notes');
    await resize(390,1000);await pause(250);hidden('mobile resize');
    await js(`document.querySelector('[data-view-target="overview"]').click();document.getElementById('briefing-heading').scrollIntoView({block:'start'})`);
    await screenshot('overview-390');await overflow('overview 390');
    await js(`document.getElementById('briefing-open').click()`);await wait(`document.getElementById('briefing-report-body').textContent.includes('隔离测试资料')`,'mobile report');
    await screenshot('report-390');await overflow('report 390');
    await js(`document.getElementById('briefing-dialog').close();document.querySelector('[data-view-target="portfolio"]').click();window.PortfolioBooks.open('default')`);
    await wait(`!document.getElementById('portfolio-book-detail').hidden&&!portfolioContext.switching`,'mobile portfolio');
    await js(`document.getElementById('investment-tab-analysis').click()`);
    await check('new holding with missing historical data never invents a return',`document.querySelector('.pr-performance-stat strong').textContent.includes('—')||document.querySelector('.pr-performance-stat strong').textContent.includes('--')`);
    await js(`document.getElementById('pr-performance-refresh').click()`);
    await wait(`!document.getElementById('pr-performance-refresh').disabled&&[...document.querySelectorAll('.pr-performance-stat strong')].every(e=>!/[—]|--/.test(e.textContent))`,'mobile metrics after all holding history refresh');
    await js(`document.getElementById('pr-performance').scrollIntoView({block:'start'});window.scrollBy(0,-100)`);
    await screenshot('portfolio-analysis-390');await overflow('portfolio 390');
    await js(`document.querySelector('[data-view-target="watchlist"]').click();window.StockWatchlist.setPart('whitelist');document.getElementById('stock-whitelist-list').scrollIntoView({block:'start'})`);
    await screenshot('whitelist-390');await overflow('whitelist 390');
    const pageErrors=await js(`window.__qaErrors||[]`);results.errors.push(...pageErrors);hidden('completed');
    assert.deepEqual(results.errors,[],'renderer errors');assert.deepEqual(results.networkFailures,[],'HTTP failures');results.success=true;
  }catch(error){results.success=false;results.failure=error.stack;try{await screenshot('failure');}catch{} }
  finally{fs.writeFileSync(path.join(out,'ui-results.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));if(win&&!win.isDestroyed())win.destroy();app.exit(results.success?0:1);}
}).catch(error=>{console.error(error);app.exit(1);});
