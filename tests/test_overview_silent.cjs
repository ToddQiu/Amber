const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

function setup(){
  let document;
  class Text {
    constructor(value){this.nodeType=3;this.nodeValue=String(value);this.parentNode=null;}
    get nodeName(){return '#text';}
    get textContent(){return this.nodeValue;} set textContent(value){this.nodeValue=String(value);}
    replaceWith(node){this.parentNode.replaceChild(node,this);}
    remove(){this.parentNode?.removeChild(this);}
  }
  class Element {
    constructor(tag='div'){this.nodeType=1;this.tagName=tag.toUpperCase();this.childNodes=[];this.parentNode=null;this.attrs={};this.dataset={};this.style={};this.listeners={};this.scrollTop=0;this.scrollLeft=0;this.hidden=false;this.classList={contains:name=>this.className.split(' ').includes(name),toggle(){},add(){},remove(){}};}
    get children(){return this.childNodes.filter(n=>n.nodeType===1);} get firstChild(){return this.childNodes[0]||null;} get lastChild(){return this.childNodes.at(-1)||null;} get lastElementChild(){return this.children.at(-1)||null;}
    get attributes(){return Object.entries(this.attrs).map(([name,value])=>({name,value}));}
    get nodeName(){return this.tagName;} hasAttribute(name){return name in this.attrs;}
    setAttribute(name,value){this.attrs[name]=String(value);if(name.startsWith('data-'))this.dataset[name.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=String(value);}
    getAttribute(name){return this.attrs[name]??null;} removeAttribute(name){delete this.attrs[name];}
    get className(){return this.attrs.class||'';} set className(value){this.setAttribute('class',value);}
    get title(){return this.attrs.title||'';} set title(value){this.setAttribute('title',value);}
    get href(){return this.attrs.href||'';} set href(value){this.setAttribute('href',value);}
    get type(){return this.attrs.type||'';} set type(value){this.setAttribute('type',value);}
    get textContent(){return this.childNodes.map(n=>n.textContent).join('');} set textContent(value){this.replaceChildren(...(String(value)?[new Text(value)]:[]));}
    append(...nodes){for(let n of nodes){if(typeof n==='string')n=new Text(n);n.parentNode?.removeChild(n);n.parentNode=this;this.childNodes.push(n);}}
    replaceChildren(...nodes){for(const node of this.childNodes)node.parentNode=null;this.childNodes=[];this.append(...nodes);}
    replaceChild(next,old){const index=this.childNodes.indexOf(old);next.parentNode?.removeChild(next);next.parentNode=this;old.parentNode=null;this.childNodes[index]=next;}
    removeChild(node){this.childNodes.splice(this.childNodes.indexOf(node),1);node.parentNode=null;}
    replaceWith(node){this.parentNode.replaceChild(node,this);} remove(){this.parentNode?.removeChild(this);}
    matches(selector){if(selector.startsWith('.'))return this.classList.contains(selector.slice(1));const m=selector.match(/^\[data-([\w-]+)(?:="([^"]+)")?\]$/);if(m){const key=m[1].replace(/-([a-z])/g,(_,c)=>c.toUpperCase());return key in this.dataset&&(m[2]===undefined||this.dataset[key]===m[2]);}return this.tagName.toLowerCase()===selector;}
    querySelectorAll(selector){return this.children.flatMap(n=>[...(n.matches(selector)?[n]:[]),...n.querySelectorAll(selector)]);}
    querySelector(selector){return this.querySelectorAll(selector)[0]||null;}
    closest(selector){return this.matches(selector)?this:this.parentNode?.closest?.(selector)||null;}
    addEventListener(name,handler){this.listeners[name]=handler;} click(){return this.listeners.click?.();} focus(){document.activeElement=this;}
  }
  const nodes=new Map();document={activeElement:null,addEventListener(){},createElement:tag=>new Element(tag),createElementNS:(_,tag)=>new Element(tag),getElementById(id){if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);},querySelectorAll:()=>[]};
  const context=vm.createContext({console,Date,URLSearchParams,document,window:{PortfolioBooks:{open:id=>{context.opened=id;}}}});
  const run=code=>vm.runInContext(code,context);
  for(const file of ['app.js','portfolio_chart.js','korea_stocks.js','assets_view.js','settings_view.js','workbench.js'])run(fs.readFileSync(path.resolve(__dirname,'../src/quant_news_monitor/ui',file),'utf8'));
  run(`uiIcon=()=>el('svg');renderDataDiagnostics=()=>{};setView=()=>{};
    state.dashboard={portfolio:{id:'wz',name:'温州实盘',positions:[],summary:{position_count:1,base_valuation_complete:true,valuation_current:true,total_pnl_pct:1,total_pnl_base:10,total_market_value_base:1010,daily_pnl_complete:true,daily_pnl_base:5,principal_base:1000,net_assets_base:1010}}};
    state.assets={current_quotes:{BTC:{price:100,change_24h:2,price_time:new Date().toISOString(),quote_status:'live'}}};`);
  return {run,nodes,context,document};
}

test('unchanged refresh and changed asset quote retain portfolio, quote button, SVG and scroll',()=>{
  const {run,nodes,document}=setup();run('globalThis.portfolioBuilds=0;const buildPortfolios=renderPortfolioOverview;renderPortfolioOverview=data=>{portfolioBuilds++;return buildPortfolios(data)};renderFreshnessStatus();renderCompass()');
  const root=nodes.get('overview-freshness'),holdings=root.children[2],list=holdings.querySelector('.overview-portfolios'),button=list.querySelector('button'),icon=button.querySelector('svg');
  const quote=root.querySelector('[data-asset="BTC"]'),quoteButton=quote.querySelector('button'),dial=nodes.get('overview-compass').firstChild;
  list.scrollTop=83;quoteButton.focus();run('renderFreshnessStatus();renderCompass();state.assets.current_quotes.BTC.change_24h=3;renderFreshnessStatus()');
  assert.equal(root.children[2],holdings);assert.equal(holdings.querySelector('button'),button);assert.equal(button.querySelector('svg'),icon);assert.equal(root.querySelector('[data-asset="BTC"]'),quote);assert.equal(quote.querySelector('button'),quoteButton);
  assert.match(quote.textContent,/3.00%/);assert.equal(document.activeElement,quoteButton);assert.equal(list.scrollTop,83);assert.equal(nodes.get('overview-compass').firstChild,dial);
  assert.equal(run('portfolioBuilds'),1,'asset polls do not even rebuild a detached portfolio section');
});

test('same portfolio updates amounts in place, identity and permission changes replace callbacks',()=>{
  const {run,nodes,context}=setup();run('renderFreshnessStatus()');
  const root=nodes.get('overview-freshness'),button=root.children[2].querySelector('button');
  run('state.dashboard.portfolio.summary.total_pnl_base=25;state.dashboard.portfolio.summary.total_pnl_pct=2.5;renderFreshnessStatus()');
  assert.equal(root.children[2].querySelector('button'),button);assert.match(root.children[2].textContent,/25.00/);button.click();assert.equal(context.opened,'wz');
  run("state.dashboard.portfolio.id='cd';state.dashboard.portfolio.name='成都';renderFreshnessStatus()");
  const replacement=root.children[2].querySelector('button');assert.notEqual(replacement,button);replacement.click();assert.equal(context.opened,'cd');
  run("state.dashboard.portfolio.role='read';state.dashboard.portfolio.owner_workspace='mh';renderFreshnessStatus()");
  const link=root.children[2].querySelector('a');assert.ok(link);assert.match(link.href,/book=cd&workspace=mh/);assert.match(root.children[2].textContent,/管理员可编辑/);
  run("state.dashboard.portfolio.owner_workspace='member:guest';renderFreshnessStatus()");
  const guestLink=root.children[2].querySelector('a');assert.notEqual(guestLink,link);assert.match(guestLink.href,/workspace=member%3Aguest/);
  run("state.dashboard.portfolio.role='edit';renderFreshnessStatus()");assert.notEqual(root.children[2].querySelector('a'),guestLink);
});

test('unchanged value with stale timestamp still becomes missing and recovers on fresh timestamp',()=>{
  const {run,nodes}=setup();run('renderFreshnessStatus()');const quote=nodes.get('overview-freshness').querySelector('[data-asset="BTC"]');
  run('state.assets.current_quotes.BTC.price_time=new Date(Date.now()-121000).toISOString();renderFreshnessStatus()');
  assert.equal(nodes.get('overview-freshness').querySelector('[data-asset="BTC"]'),quote);assert.match(quote.textContent,/实时源缺失/);assert.doesNotMatch(quote.textContent,/2.00%/);
  run('state.assets.current_quotes.BTC.price_time=new Date().toISOString();renderFreshnessStatus()');assert.match(quote.textContent,/2.00%/);assert.doesNotMatch(quote.textContent,/实时源缺失/);
});

test('US5Y overview follows the same fallback, expiry and recovery as the asset card',()=>{
  const {run,nodes}=setup();
  run(`state.assets.treasury_reference={key:'US5Y',price:4.846,change_bps:-2,
    price_time:new Date().toISOString(),source:'东方财富',quote_status:'reference'};renderFreshnessStatus()`);
  const row=nodes.get('overview-freshness').querySelector('[data-asset="US5Y"]');
  assert.match(row.textContent,/-2\.00 bp/);assert.match(row.textContent,/参考/);
  assert.doesNotMatch(row.textContent,/实时/);
  run('state.assets.treasury_reference.price_time=new Date(Date.now()-1801000).toISOString();renderFreshnessStatus()');
  assert.match(row.textContent,/实时源缺失/);
  run("state.assets.current_quotes.US5Y={price:4.87,price_time:new Date().toISOString(),quote_status:'live',change_bps:1};renderFreshnessStatus()");
  assert.match(row.textContent,/\+1\.00 bp/);assert.match(row.textContent,/实时/);
});

test('WTI overview links the reference quote but only displays its percentage change',()=>{
  const {run,nodes}=setup();
  run(`state.assets.oil_reference={symbol:'xyz:CL',name:'xyz:CL 原油永续',price:83.76,
    price_time:new Date().toISOString(),unit:'USD/桶',quote_status:'live'};renderFreshnessStatus()`);
  const row=nodes.get('overview-freshness').querySelector('[data-asset="OIL"]');
  assert.match(row.textContent,/实时参考/);
  const change=row.querySelector('.freshness-change');
  assert.equal(change.textContent,'--');
  assert.equal(change.title,'涨跌幅暂无数据');
  run('state.assets.oil_reference.change_24h=-1.25;renderFreshnessStatus()');
  assert.equal(change.textContent,'-1.25%');
  assert.equal(change.title,'近24小时报价涨跌幅');
  assert.ok(change.classList.contains('negative'));
  assert.doesNotMatch(row.textContent,/83\.76|USD/);
});

test('holding focus ignores hidden event changes but updates visible facts and brief with scroll retained',()=>{
  const {run,nodes,context}=setup();
  run(`instrumentBriefNode=item=>el('small','',instrumentBrief(item).text);globalThis.items=Array.from({length:4},(_,i)=>({market:'CN',symbol:'000001',title:'事件'+i,source:'公告',published_at:'2026-11-29T00:00:00Z'}));state.dashboard.portfolio.positions=[{market:'CN',symbol:'000001',name:'平安银行',quantity:100}];renderHoldingFocus(items)`);
  const root=nodes.get('holdings-events'),first=root.firstChild;root.scrollTop=71;
  run("items[3].title='隐藏事件修改';state.dashboard.generated_at='later';renderHoldingFocus(items)");assert.equal(root.firstChild,first);
  run("items[0].title='已披露新事实';renderHoldingFocus(items)");assert.notEqual(root.firstChild,first);assert.equal(root.scrollTop,71);assert.match(root.textContent,/已披露新事实/);
  const second=root.firstChild;run("instrumentBriefs.set(instrumentBriefKey(state.dashboard.portfolio.positions[0]),{text:'主营业务更新'});renderHoldingFocus(items)");assert.notEqual(root.firstChild,second);assert.match(root.textContent,/主营业务更新/);
});
