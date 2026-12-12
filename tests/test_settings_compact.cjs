const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const app=fs.readFileSync('src/quant_news_monitor/ui/app.js','utf8');
const workbench=fs.readFileSync('src/quant_news_monitor/ui/workbench.js','utf8');
const html=fs.readFileSync('src/quant_news_monitor/ui/index.html','utf8');

function harness(){
  const nodes=new Map();let document;
  class Node{
    constructor(tag='div'){this.tag=tag;this.children=[];this.dataset={};this.value='';this.listeners={};this.classList={toggle(){}};this.textContent='';}
    append(...rows){this.children.push(...rows);}
    replaceChildren(...rows){this.children=rows;}
    contains(node){return this.children.includes(node);}
    addEventListener(type,callback){this.listeners[type]=callback;}
    click(){this.clicked=true;return this.listeners.click?.({currentTarget:this});}
    setAttribute(key,value){this[key]=value;}
    getAttribute(key){return this[key];}
    focus(){document.activeElement=this;}
    showModal(){this.open=true;}
    scrollIntoView(){}
    querySelectorAll(){return [];}
  }
  const get=id=>{if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id);};
  const actions=['backtest','valuation','social','forward','indices'].map(target=>{const n=new Node('button');n.dataset.settingsTarget=target;return n;});
  const modes=['auto','rules','openai'].map(value=>{const n=new Node('button');n.dataset.value=value;return n;});
  document={activeElement:null,addEventListener(){},getElementById:get,createElement:tag=>new Node(tag),createElementNS:(_,tag)=>new Node(tag),
    querySelector:get,querySelectorAll:s=>s==='[data-settings-target]'?actions:s==='#analysis-mode-control button'?modes:[]};
  const context=vm.createContext({document,window:{},Date,URLSearchParams,console});
  const run=code=>vm.runInContext(code,context);
  run(app);run(fs.readFileSync('src/quant_news_monitor/ui/settings_view.js','utf8'));run(workbench);
  run('globalThis.setView=value=>globalThis.selectedView=value;globalThis.openSocialWebSettings=()=>globalThis.socialOpened=true');
  return {get,actions,context,run,document};
}

test('compact page preserves all editable settings and removes the restore action',()=>{
  for(const id of ['setting-interval','setting-lookback','setting-candidates','setting-asset-news-interval','setting-threshold','setting-rss','setting-yahoo-rss','setting-bing-rss','setting-translation','setting-fundamentals','setting-movement-scope','x-token-input','x-token-save-button','x-token-clear-button','settings-save','data-diagnostics'])
    assert.equal(html.split(`id="${id}"`).length-1,1,id);
  assert.doesNotMatch(html+app,/恢复免费功能|restore-features|\/api\/features\/restore/);
  assert.match(html,/<dialog id="settings-diagnostics-dialog"/);
  assert.match(html,/id="settings-save"[^>]+type="submit"/);
});
test('refresh preserves unsaved parameters and exposes concise, truthful engine status',()=>{
  const h=harness();
  h.context.sample={settings:{poll_interval_seconds:60,lookback_hours:72,max_items_per_asset:30,asset_news_interval_seconds:15,alert_threshold:.35,google_news_rss:true,yahoo_finance_rss:true,bing_news_rss:false,news_translation_enabled:true,fundamentals_enabled:true,movement_scope:'all',analysis_mode:'rules'},translation:{error:'A long translation error'},trump:{runtime:{configured:false}}};
  h.run('renderSettings(sample)');
  assert.equal(h.get('setting-interval').value,60);
  assert.equal(h.get('setting-movement-scope').value,'all');
  assert.equal(h.get('translation-status').textContent,'部分译文待检查');
  assert.equal(h.get('translation-status').title,'A long translation error');
  assert.match(h.get('analysis-engine-caption').title,/未配置远程模型.*本地规则可用/);
  h.get('setting-interval').value=90;
  h.run('state.settingsDirty=true;renderSettings(sample)');
  assert.equal(h.get('setting-interval').value,90);
});
test('status rows retain complete detail, Chinese waiting labels and keyboard focus',()=>{
  const h=harness();
  h.context.sample={features:[{id:'trump',name:'Trump public policy',state:'waiting',detail:'Full diagnostic details'},{id:'model',name:'Model',state:'blocked',detail:'No credentials'}],blocked:['model'],checked_at:'2026-10-26T00:00:00Z'};
  h.run('renderFeatureHealth(sample)');
  const row=h.get('feature-health').children[0];
  assert.equal(row.children[1].textContent,'待更新');
  row.click();assert.equal(h.get('settings-feature-dialog').open,true);
  assert.equal(h.get('settings-feature-detail').textContent,'Full diagnostic details');
  row.focus();h.run('renderFeatureHealth(sample)');
  assert.equal(h.document.activeElement,row);
  h.run('sample.features[0].state="running";renderFeatureHealth(sample)');
  assert.equal(h.document.activeElement,h.get('settings-health-refresh'));
  assert.equal(h.get('feature-health').children.length,1);
  assert.equal(h.get('feature-health').children[0].children[0].textContent,'远程新闻模型');
});

test('healthy states are omitted without suppressing warnings or changing feature data',()=>{
  const h=harness();
  const states=['running','ready','blocked','error','waiting','disabled','empty','unknown'];
  h.context.sample={features:states.map(state=>({id:state,name:state,state,detail:state})),checked_at:'2026-10-26T00:00:00Z'};
  const original=JSON.stringify(h.context.sample);
  h.run('renderFeatureHealth(sample)');
  assert.deepEqual(h.get('feature-health').children.map(n=>n.dataset.state),states.slice(2));
  assert.match(h.get('feature-health-status').textContent,/6 项状态提醒/);
  assert.equal(JSON.stringify(h.context.sample),original);
  h.run('sample.features=sample.features.slice(0,2);renderFeatureHealth(sample)');
  assert.equal(h.get('feature-health').children.length,0);
  assert.match(h.get('feature-health-status').textContent,/暂无待处理状态/);
  h.run('sample.features[0].state="error";renderFeatureHealth(sample)');
  assert.equal(h.get('feature-health').children.length,1);
  assert.equal(h.get('feature-health').children[0].children[1].textContent,'需检查');
});
test('diagnostic links now open the detail dialog and focus the requested group',()=>{
  const h=harness();h.run('openSettingsDiagnostics("portfolio")');
  assert.equal(h.get('settings-diagnostics-dialog').open,true);
  assert.equal(h.document.activeElement,h.get('data-status-portfolio'));
});
test('new workspace shortcuts invoke existing routes, not new collectors',()=>{
  const h=harness();
  const start=app.indexOf('function bindControls() {');
  const end=app.indexOf('  document.querySelectorAll("[data-ui-icon]")',start);
  h.run(app.slice(start,end)+'} bindControls();');
  for(const target of ['backtest','valuation','forward'])h.actions.find(n=>n.dataset.settingsTarget===target).click();
  for(const selector of ['#research-backtest-nav','#research-tabs [data-tab="valuation"]','#backtest-tabs [data-tab="forecasts"]'])assert.equal(h.get(selector).clicked,true,selector);
  h.actions.find(n=>n.dataset.settingsTarget==='social').click();assert.equal(h.run('socialOpened'),true);
  h.actions.find(n=>n.dataset.settingsTarget==='indices').click();assert.equal(h.run('selectedView'),'indices');assert.equal(h.get('indices-manage').clicked,true);
});
