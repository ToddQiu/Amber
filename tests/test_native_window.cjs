const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');
const {isAppUrl,isExternalUrl,isBriefingPdfUrl,isDownloadUrl} = require('../desktop/window-policy.cjs');
const {openReportPdf} = require('../desktop/report-window.cjs');
const root = path.resolve(__dirname, '..');

const local = 'http://127.0.0.1:53123/';
test('window controls trust only the exact local service origin and workbench route', () => {
  for (const url of [local,local+'?view=research#test']) assert.equal(isAppUrl(url,local),true);
  for (const url of ['https://stockfortodd.kdns.fr/',local+'account/login',local+'api/health','https://example.com/',
    'http://localhost:53123/','http://127.0.0.1:8766/','http://user:secret@127.0.0.1:53123/',
    'file:///app.html','data:text/html,test','javascript:alert(1)','invalid']) assert.equal(isAppUrl(url,local),false,url);
  assert.equal(isAppUrl(local),false);
  assert.equal(isAppUrl('https://example.com/', 'https://example.com/'),false);
});

test('original articles may open externally but not executable or credential URLs', () => {
  for(const url of ['https://www.sec.gov/edgar/','https://www.cnbc.com/article?x=1#text']) assert.equal(isExternalUrl(url),true,url);
  for(const url of ['file:///C:/Windows/test.exe','javascript:alert(1)','data:text/html,test','https://user:password@example.com/',
    'http://127.0.0.1:8765/','http://localhost:8765/','http://[::1]/','not a URL']) assert.equal(isExternalUrl(url),false,url);
});

test('PDF viewers accept only the configured service report endpoint', () => {
  const base='http://127.0.0.1:54321/';
  for(const suffix of ['api/briefings/pdf?id=abc','api/briefings/pdf?id=abc&download=1']) assert.equal(isBriefingPdfUrl(base+suffix,base),true);
  for(const url of [base+'api/briefings/pdf',base+'api/briefings/pdf?id=',base+'api/briefings/pdf?id=a&id=b',
    base+'api/briefings/pdf?id=a&file=C:/secret',base+'api/health?id=a','http://127.0.0.1:8765/api/briefings/pdf?id=a',
    'https://example.com/api/briefings/pdf?id=a','file:///api/briefings/pdf?id=a','http://u:p@127.0.0.1:54321/api/briefings/pdf?id=a']) {
    assert.equal(isBriefingPdfUrl(url,base),false,url);
  }
});

test('exports stay on the local service', () => {
  for (const route of ['/api/portfolio/export.xlsx?portfolio_id=x', '/api/investment/export?id=x&shared_book=b&book_workspace=group:1',
    '/api/research/earnings/export?market=US', '/api/research/export?type=inputs']) {
    assert.equal(isDownloadUrl(new URL(route,local).href,local),true);
  }
  for (const url of ['https://example.com/api/portfolio/export.xlsx','https://stockfortodd.kdns.fr/api/portfolio/positions',
    'https://stockfortodd.kdns.fr/account/export','file:///api/portfolio/export.xlsx']) assert.equal(isDownloadUrl(url,local),false);
});

test('PDF viewer stays isolated and hidden in QA, and limits follow-up navigation', async () => {
  let created;const external=[];
  class Window {
    constructor(options){created=this;this.options=options;this.handlers={};this.webContents={on:(name,fn)=>this.handlers[name]=fn,setWindowOpenHandler:fn=>this.popup=fn};}
    setMenu(value){this.menu=value;} async loadURL(url){this.url=url;} isDestroyed(){return false;} destroy(){this.destroyed=true;}
  }
  const base='http://127.0.0.1:54321/',url=base+'api/briefings/pdf?id=a';
  const report=await openReportPdf({BrowserWindow:Window,appUrl:base,url,hidden:true,openExternal:url=>external.push(url)});
  assert.equal(report,created);assert.equal(report.url,url);
  assert.equal(report.options.show,false);assert.equal(report.options.focusable,false);
  assert.equal(report.options.webPreferences.sandbox,true);assert.equal(report.options.webPreferences.nodeIntegration,false);
  assert.equal(report.options.webPreferences.plugins,true);
  assert.equal(report.options.webPreferences.preload,undefined);
  let blocked=0;
  report.handlers['will-navigate']({preventDefault:()=>blocked++},base+'api/health');
  report.handlers['will-navigate']({preventDefault:()=>blocked++},'file:///C:/private.txt');
  assert.equal(blocked,2);assert.deepEqual(external,[]);
  assert.deepEqual(report.popup({url:'https://www.sec.gov/'}),{action:'deny'});
  assert.deepEqual(external,['https://www.sec.gov/']);
  await assert.rejects(openReportPdf({BrowserWindow:Window,appUrl:base,url:'https://example.com/report.pdf'}),/Untrusted/);
});

test('preload exposes window controls without cloud update actions', async () => {
  const calls=[],listeners=new Map();const bridges={};
  const ipcRenderer={invoke:async(...args)=>{calls.push(args);return {maximized:false,focused:true};},on:(channel,fn)=>listeners.set(channel,fn),removeListener:(channel,fn)=>{if(listeners.get(channel)===fn)listeners.delete(channel);}};
  vm.runInNewContext(fs.readFileSync(path.join(root,'desktop/preload.cjs'),'utf8'),{
    require:name=>{assert.equal(name,'electron');return {ipcRenderer,contextBridge:{exposeInMainWorld:(name,value)=>{bridges[name]=value;}}};},
  });
  const bridge=bridges.stockWindow;
  assert.deepEqual(Object.keys(bridge).sort(),['close','getState','minimize','onStateChanged','toggleMaximize'].sort());
  assert.equal(bridges.stockDesktop, undefined);
  await bridge.minimize();await bridge.toggleMaximize();await bridge.getState();await bridge.close();
  assert.deepEqual(calls.map(row=>row[1]),['minimize','toggle-maximize','state','close']);
  assert.ok(calls.every(row=>row[0]==='stock:window-action'));
  let state;const off=bridge.onStateChanged(value=>{state=value;});
  listeners.get('stock:window-state')({sender:'must not leak'},{maximized:true,focused:false});
  assert.equal(state.maximized,true);assert.equal(state.focused,false);assert.equal(state.sender,undefined);
  off();assert.equal(listeners.size,0);
});

test('shortcut defaults to a sandboxed frameless window with a browser escape hatch', () => {
  const main=fs.readFileSync(path.join(root,'desktop/main.cjs'),'utf8');
  assert.match(main,/frame: false/);assert.match(main,/contextIsolation: true/);
  assert.match(main,/nodeIntegration: false, sandbox: true, webSecurity: true/);
  assert.match(main,/event\.senderFrame !== window\.webContents\.mainFrame/);
  const launcher=fs.readFileSync(path.join(root,'start_desktop_app.ps1'),'utf8');
  assert.match(launcher,/if \(\$Browser\)/);assert.match(launcher,/node_modules\\electron\\dist\\electron\.exe/);
  assert.doesNotMatch(launcher,/--app=\$url/);
});

test('packaged startup waits for the local backend and stops it on quit', async () => {
  const calls = [];
  const app = Object.assign(new EventEmitter(), {
    isPackaged: true, getPath: () => 'C:/QA', whenReady: async () => {},
    setName() {}, setPath() {}, setAppUserModelId() {}, requestSingleInstanceLock: () => true,
    quit: () => calls.push('quit'),
  });
  class Window extends EventEmitter {
    constructor() {
      super();
      this.webContents = Object.assign(new EventEmitter(), {
        session: {setProxy: async options => calls.push(options.mode), setPermissionRequestHandler() {},
          webRequest: {onBeforeRequest(filter, handler) { app.filter=handler; },onHeadersReceived() {}}},
        setWindowOpenHandler() {}, stop: () => calls.push('stop'),
      });
    }
    setMenu() {}
    isDestroyed() { return false; }
    maximize() {}
    show() { calls.push('show'); }
    focus() {}
    async loadURL(url) {
      calls.push(url);
    }
  }
  const url = local;
  const modules = {
    electron: {app, BrowserWindow:Window, ipcMain:{handle() {}}, shell:{},
      dialog:{showErrorBox:() => calls.push('dialog')}},
    'node:fs': {mkdirSync() {}, appendFileSync:() => calls.push('log')},
    'node:timers/promises': {setTimeout:async () => {}},
    './portable-backend.cjs': {startBackend:async () => {calls.push('backend');return {url,done:new Promise(()=>{}),stop:async()=>calls.push('shutdown')};}},
    './window-policy.cjs': require('../desktop/window-policy.cjs'),
    './report-window.cjs': {openReportPdf},
    [path.join(root,'desktop','updater.cjs')]: require('../desktop/updater.cjs'),
  };
  vm.runInNewContext(fs.readFileSync(path.join(root,'desktop/main.cjs'),'utf8'), {
    require:name => modules[name] || require(name), __dirname:path.join(root,'desktop'),
    process:{argv:[],env:{}}, console:{error() {}}, URL, setTimeout, clearTimeout,
  });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls, ['backend','direct',url,'show']);
  app.filter({url:local+'api/health'}, res => assert.equal(res.cancel,false));
  app.filter({url:'https://stockfortodd.kdns.fr/'}, res => assert.equal(res.cancel,true));
  app.emit('before-quit',{preventDefault(){}});
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls.slice(-2), ['shutdown','quit']);
});
