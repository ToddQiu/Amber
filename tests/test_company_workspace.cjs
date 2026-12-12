const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {fixture,loadPage}=require('./mini_harness.cjs');
const event=key=>({currentTarget:{dataset:{key}}});

function desktop(){
  const elements=new Map();
  const node=(id='')=>({id,hidden:false,value:'',textContent:'',dataset:{},attrs:{},type:'text',tabIndex:0,
    classList:{toggle(){}},setAttribute(key,value){this.attrs[key]=value;},removeAttribute(key){delete this.attrs[key];},focus(){this.focused=true;}});
  const get=id=>{if(!elements.has(id))elements.set(id,node(id));return elements.get(id);};
  const sections=['cards','etf','earnings','forecasts','inputs','stats'].map(tab=>Object.assign(node(),{dataset:{tab},textContent:tab==='cards'?'公司与策略':tab}));
  const modes=['cards','landscape','peers','allocation'].map(tab=>Object.assign(node(),{dataset:{tab}}));
  const context=vm.createContext({URLSearchParams,window:{},document:{addEventListener(){},getElementById:get,querySelector:get,
    querySelectorAll(selector){return selector==='#research-tabs button, #market-nav [data-tab], #backtest-tabs [data-tab]'?sections:selector==='#company-research-views button'?modes:selector==='#research-tabs button, #market-nav [data-tab], #backtest-tabs [data-tab], #company-research-views button, #research-evidence-views button'?[...sections,...modes]:[];}},
    setView(){vm.runInContext('renderResearch()',context);}});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/research.js','utf8'),context);
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/startup_memory.js','utf8'),context);
  vm.runInContext('var state={currentView:"research"}',context);
  return {get,sections,modes,run:code=>vm.runInContext(code,context)};
}

test('desktop company library uses one top-level section and accessible internal views',()=>{
  const h=desktop();h.run('selectCompanyResearch("landscape")');
  assert.equal(h.sections[0].attrs['aria-current'],'page');
  assert.equal(h.get('research-current-title').textContent,'公司与策略');
  assert.equal(h.get('research-landscape-panel').hidden,false);
  assert.equal(h.get('research-cards-panel').hidden,true);
  assert.equal(h.modes[1].attrs['aria-selected'],'true');assert.equal(h.modes[1].tabIndex,0);
  h.run('researchState.tab="etf";renderResearch()');assert.equal(h.get('company-research-views').hidden,true);
  assert.equal(h.get('research-current-title').textContent,'ETF 自选对比');
  assert.equal(h.get('research-notice').hidden,true);
  assert.equal(h.get('etf-coverage').hidden,false);
  h.run('selectCompanyResearch("cards")');assert.equal(h.get('etf-coverage').hidden,true);
  assert.equal(h.get('research-current-title').textContent,'公司与策略');
  const html=fs.readFileSync('src/quant_news_monitor/ui/index.html','utf8');
  const nav=html.split('id="research-tabs"')[1].split('</div>')[0];assert.doesNotMatch(nav,/data-tab="landscape"/);
  assert.match(html,/id="company-library-tab"[^>]*aria-controls="research-landscape-panel"/);
});

test('desktop old library memory still restores; late memory cannot overwrite current company or search',()=>{
  const h=desktop();
  h.run('applyStartupPreferences({version:1,presentationVersion:2,research:{tab:"landscape",companyId:"microsoft",cardOffset:50},controls:{"company-search":"微软"}})');
  assert.equal(h.run('researchState.tab'),'landscape');assert.equal(h.get('company-search').value,'微软');
  h.run('openCompanyStrategies({id:"microsoft",ticker:"MSFT"})');
  assert.equal(h.get('strategy-search').value,'US:MSFT');assert.equal(h.get('strategy-stance').value,'all');
  assert.equal(h.run('researchState.cardOffset'),0);
  h.run('applyStartupPreferences({version:1,presentationVersion:2,research:{tab:"landscape",companyId:"ain",cardOffset:50},controls:{"strategy-search":"old"}})');
  assert.equal(h.run('researchState.tab'),'cards');assert.equal(h.run('researchState.companyId'),'microsoft');
  assert.equal(h.get('strategy-search').value,'US:MSFT');assert.equal(h.run('researchState.cardOffset'),0);
  h.run('openCompanyStrategies({id:"linuxfoundation"})');assert.equal(h.get('strategy-search').value,'COMPANY:linuxfoundation');
});

test('company modules isolate panels and retain their own refresh/export controls',async()=>{
  const h=desktop();
  h.get('strategy-search').value='MSFT';
  h.get('pr-target').value='US:NVDA';
  for(const tab of ['cards','landscape','peers','allocation']){
    h.run(`selectCompanyResearch('${tab}')`);
    assert.equal(h.sections[0].attrs['aria-current'],'page');
    assert.equal(h.get('company-research-tools').hidden,false);
    for(const other of ['cards','landscape','peers','allocation','etf','earnings','forecasts','inputs','stats'])
      assert.equal(h.get(`research-${other}-panel`).hidden,other!==tab);
    assert.deepEqual(h.modes.filter(n=>n.tabIndex===0).map(n=>n.dataset.tab),[tab]);
    const local=['peers','allocation'].includes(tab);
    assert.equal(h.get('research-export').hidden,local);
    assert.equal(h.get('research-refresh').hidden,local);
    assert.equal(h.get('strategy-new').hidden,local);
    if(local){
      h.run('globalThis.api=()=>{throw Error("must use module loader")};researchState.request=5');
      await h.run('refreshResearch()');
      assert.equal(h.run('researchState.request'),6);
      assert.equal(h.get('research-pagination').hidden,true);
      assert.equal(h.get('research-request-status').hidden,true);
    }
  }
  assert.equal(h.get('strategy-search').value,'MSFT');
  assert.equal(h.get('pr-target').value,'US:NVDA');
  h.run('selectCompanyResearch("invalid")');assert.equal(h.run('researchState.tab'),'allocation');
  const investment=fs.readFileSync('src/quant_news_monitor/ui/investment.js','utf8');
  const peers=fs.readFileSync('src/quant_news_monitor/ui/portfolio_research.js','utf8');
  assert.match(investment,/getElementById\('research-allocation-panel'\)\.append\(research\)/);
  assert.match(investment,/selectCompanyResearch\('allocation'\)/);
  assert.match(peers,/getElementById\('research-peers-panel'\)\.append\(research\)/);
  assert.match(peers,/selectCompanyResearch\('peers'\)/);
  assert.doesNotMatch(investment+peers,/getElementById\('research-cards-panel'\)/);
  assert.doesNotMatch(investment+peers,/selectCompanyResearch\('cards'\)/);
});

test('new company module routes restore through existing startup memory',()=>{
  for(const tab of ['peers','allocation']){
    const h=desktop();
    h.run(`applyStartupPreferences({version:1,presentationVersion:2,research:{tab:'${tab}',companyId:'microsoft'},controls:{'company-search':'微软'}});renderResearch()`);
    assert.equal(h.run('researchState.tab'),tab);
    assert.equal(h.get(`research-${tab}-panel`).hidden,false);
    assert.equal(h.get('company-search').value,'微软');
    assert.equal(h.sections[0].attrs['aria-current'],'page');
  }
});

test('mini old library preference migrates without losing either search or creating research records',()=>{
  const {storage}=fixture();storage.set('signal.research.preferences',{tab:'landscape',queries:{cards:'MSFT',landscape:'IBM'},entityIndex:1});
  const page=loadPage('research');page.visible=true;page.render();
  assert.equal(page.data.tabs.length,3);assert.equal(page.data.tabs[page.data.tabIndex].key,'cards');
  assert.equal(page.data.query,'IBM');assert.equal(page.data.entityIndex,1);assert.equal(page.data.total,1);
  page.tabChange(event('cards'));assert.equal(page.data.query,'MSFT');
  page.tabChange(event('landscape'));assert.equal(page.data.query,'IBM');
  const reopened=loadPage('research');assert.equal(reopened.data.tab,'landscape');assert.equal(reopened.data.query,'IBM');
  assert.equal(require('../legacy/miniprogram/services/workspace').cards().length,0);page.onHide();
});

test('mini company detail jumps to related strategies, resets stance and preserves the library filter',()=>{
  const {calls}=fixture(),w=require('../legacy/miniprogram/services/workspace');
  w.saveCard({name:'Microsoft',target:'US:MSFT',kind:'stock',stance:'neutral',facts:'Test only',scenarios:{},evidence:[]});
  const page=loadPage('research');page.setData({tab:'landscape',query:'微软',stanceIndex:3});page.remember();
  const detail=loadPage('detail',{kind:'company',id:'microsoft'});detail.onShow();detail.relatedResearch();
  assert.equal(calls.at(-1)[1].url,'/pages/research/index');page.onShow();
  assert.equal(page.data.tab,'cards');assert.equal(page.data.query,'US:MSFT');assert.equal(page.data.stanceIndex,0);
  assert.equal(page.data.rows[0].name,'Microsoft');page.tabChange(event('landscape'));assert.equal(page.data.query,'微软');
  page.onHide();page.onShow();assert.equal(page.data.tab,'landscape');page.onHide();
});
