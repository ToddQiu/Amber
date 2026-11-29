const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {fixture, loadPage} = require('./mini_harness.cjs');

test('desktop shared records belong to backtest, including old startup routes and statistics', () => {
  const nodes = new Map();
  const node = (dataset = {}) => {
    const n = {dataset, attrs:{}, classes:new Set(), type:'text', value:'',
      setAttribute(k,v){this.attrs[k]=v;}, removeAttribute(k){delete this.attrs[k];}};
    n.classList={toggle(k,on){on?n.classes.add(k):n.classes.delete(k);}};
    return n;
  };
  const get = id => {if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);};
  const views = ['overview','research','backtest'].map(view=>node({view}));
  const links = ['cards','etf','earnings','forecasts','inputs'].map(tab=>node({tab}));
  const native = ['workbench','tutorial','rules'].map(backtestTab=>node({backtestTab}));
  for(const id of ['nav-market','nav-research','nav-backtest'])get(id).querySelector=selector=>selector==='summary'?get(id+'-summary'):null;
  get('event-center-tabs').querySelectorAll=()=>[];
  const context=vm.createContext({URLSearchParams,window:{innerWidth:1200,BacktestWorkspace:{tab:'workbench',select(tab){this.tab=tab;}}},document:{
    addEventListener(){},getElementById:get,
    querySelector(s){return s.startsWith('.view[')?views.find(v=>s.includes(`"${v.dataset.view}"`)):get(s);},
    querySelectorAll(s){return s==='.view'?views:s==='.nav-item'?[...links,...native]:s.includes('#research-tabs')?[...links,node({tab:'stats'})]:[];}
  }});
  const run=code=>vm.runInContext(code,context);
  run(fs.readFileSync('src/quant_news_monitor/ui/app.js','utf8'));
  run(fs.readFileSync('src/quant_news_monitor/ui/startup_memory.js','utf8'));
  run('var researchState={tab:"cards"};globalThis.loads=0;refreshResearch=()=>loads++;saveStartupPreferences=()=>{}');
  for(const tab of ['forecasts','inputs','stats']){
    run(`applyStartupPreferences({version:1,presentationVersion:2,research:{tab:'${tab}'},controls:{'research-asset':'BTC'}});setView('research',{refresh:false})`);
    assert.equal(run('researchState.tab'),tab);
    assert.equal(get('research-asset').value,'BTC');
    assert.equal(get('page-title').textContent,'回测系统');
    assert.equal(get('nav-backtest').open,true);
    assert.equal(get('nav-research').open,false);
    assert.deepEqual(links.filter(n=>n.classes.has('active')).map(n=>n.dataset.tab),[tab==='stats'?'inputs':tab]);
    assert.equal(run('loads'),0);
  }
  run('setView("research")');assert.equal(run('loads'),1);
  run('applyStartupPreferences({version:1,presentationVersion:2,research:{tab:"etf"}});setView("research",{refresh:false})');
  assert.equal(run('researchState.tab'),'etf');
  assert.equal(get('page-title').textContent,'ETF 对比');
  assert.equal(get('nav-market').open,true);
  assert.equal(get('nav-research').open,false);
  run('researchState.tab="cards";setView("research",{refresh:false})');
  assert.equal(get('page-title').textContent,'研究复盘');assert.equal(get('nav-backtest').open,false);
  assert.equal(get('nav-research').open,true);
  for(const tab of ['landscape','peers','allocation']){
    run(`researchState.tab='${tab}';setView('research',{refresh:false})`);
    assert.deepEqual(links.filter(n=>n.classes.has('active')).map(n=>n.dataset.tab),['cards']);
    assert.equal(get('nav-backtest').open,false);
  }
  run('setView("backtest",{refresh:false})');assert.equal(get('page-title').textContent,'回测系统');
  assert.equal(links.filter(n=>n.classes.has('active')).length,0);
});

test('mini backtest opens forward records and sources without losing searches or saved records', () => {
  const {storage,calls}=fixture();
  storage.set('signal.research.preferences',{tab:'cards',queries:{cards:'MSFT',forecasts:'BTC',inputs:'source'}});
  const page=loadPage('research'),backtest=loadPage('backtest');
  page.refresh=()=>{};
  backtest.validation({currentTarget:{dataset:{tab:'forecasts'}}});
  assert.equal(calls.at(-1)[1].url,'/pages/research/index');
  page.onShow();assert.equal(page.data.title,'回测系统');assert.equal(page.data.query,'BTC');
  assert.deepEqual(page.data.tabs.map(t=>t.key),['forecasts','inputs']);
  page.chooseTab({detail:{value:1}});assert.equal(page.data.tab,'inputs');assert.equal(page.data.query,'source');
  page.tabChange({currentTarget:{dataset:{key:'stats'}}});assert.equal(page.data.tabIndex,1);
  assert.equal(page.data.title,'回测系统');
  const reopened=loadPage('research');reopened.render();
  assert.equal(reopened.data.tab,'stats');assert.equal(reopened.data.title,'回测系统');
  page.tabChange({currentTarget:{dataset:{key:'cards'}}});assert.equal(page.data.title,'研究复盘');
  assert.equal(page.data.query,'MSFT');assert.deepEqual(page.data.tabs.map(t=>t.key),['cards','etf','earnings']);
  backtest.validation({currentTarget:{dataset:{tab:'inputs'}}});page.onShow();assert.equal(page.data.tab,'inputs');
  assert.equal(page.data.query,'source');assert.equal(backtest.onShareAppMessage().path,'/pages/backtest/index');
  page.onHide();reopened.onHide();
});
