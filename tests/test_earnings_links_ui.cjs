const {test}=require('node:test'), assert=require('node:assert/strict');
const fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');

class Element {
  constructor(tag='div'){this.tagName=tag.toUpperCase();this.children=[];this.attrs={};this.style={};this.dataset={};this._text='';this.classList={toggle(){},add(){},remove(){}};}
  set textContent(value){this._text=String(value);this.children.forEach(n=>{n.parent=null;});this.children=[];}
  get textContent(){return this._text+this.children.map(n=>n.textContent).join(' ');}
  append(...nodes){nodes.forEach(n=>{n.parent=this;this.children.push(n);});}
  prepend(...nodes){nodes.forEach(n=>{n.parent=this;});this.children.unshift(...nodes);}
  replaceChildren(...nodes){this.textContent='';this.append(...nodes);}
  setAttribute(key,value){this.attrs[key]=value;}
  getAttribute(key){return this.attrs[key];}
  addEventListener(){}
  contains(node){return walk(this).includes(node);}
  querySelectorAll(selector){return selector==='[data-instrument-brief]'?walk(this).filter(n=>n.attrs['data-instrument-brief']!==undefined):[];}
  remove(){if(this.parent)this.parent.children=this.parent.children.filter(n=>n!==this);this.parent=null;}
  after(node){const index=this.parent.children.indexOf(this);node.parent=this.parent;this.parent.children.splice(index+1,0,node);}
}
const walk=node=>[node,...node.children.flatMap(walk)];
function setup(api=async()=>fixture()) {
  class Clock extends Date {static current=Date.parse('2026-10-07T16:00:00Z');constructor(...args){super(...(args.length?args:[Clock.current]));}static now(){return Clock.current;}}
  const root=new Element('main'), ids=new Map();
  for(const match of fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/index.html'),'utf8').matchAll(/id="([^"]+)"/g)){
    const node=new Element();node.id=match[1];ids.set(node.id,node);root.append(node);
  }
  const context=vm.createContext({Date:Clock,Intl,URLSearchParams,URL,console,stubApi:api,
    document:{activeElement:new Element('body'),addEventListener(){},createElement:tag=>new Element(tag),createElementNS:(_,tag)=>new Element(tag),createDocumentFragment:()=>new Element(),
      createTextNode(text){const node=new Element('#text');node.textContent=text;return node;},
      getElementById:id=>ids.get(id)||walk(root).find(n=>n.id===id),
      querySelectorAll:selector=>walk(root).filter(n=>selector==='[data-instrument-brief]'?n.attrs['data-instrument-brief']!==undefined:selector==='[data-compare-id]'?n.dataset.compareId!==undefined:false)},
    window:{requestAnimationFrame(){}}});
  const run=code=>vm.runInContext(code,context);
  for(const file of ['app','social','research','watchlist'])run(fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/'+file+'.js'),'utf8'));
  run('api=stubApi');
  return {run,context,root,ids,Clock};
}
function fixture(){return {items:[
  {market:'US',symbol:'MS',earnings_date:'2026-10-14',session:'before_open',date_status:'estimated',sources:[{name:'Nasdaq',date:'2026-10-14'}]},
  {market:'US',symbol:'MSFT',earnings_date:'2026-10-27',session:'unknown',date_status:'estimated',sources:[{name:'TradingView',date:'2026-10-27'}]},
  {market:'US',symbol:'BRK.B',earnings_date:null,session:'unknown',date_status:'unknown',sources:[]}],
  runtime:{collected_at:'2026-10-07T15:59:00Z',interval_seconds:21600,stale:false}};}
function seed(env,data=fixture()){env.context.fixture=data;env.run('registerInstrumentEarnings(fixture)');}

test('MS and MSFT use exact identity, not editable names, substrings or other markets',()=>{
  const env=setup();seed(env);
  assert.match(env.run('instrumentEarningsInfo({market:"US",symbol:"MS",name:"Microsoft"}).text'),/2026\/10\/14.*7天后.*盘前/);
  assert.match(env.run('instrumentEarningsInfo("US:MSFT").text'),/2026\/10\/27.*20天后.*时段未公布/);
  for(const key of ['CN:MS','FUND:MS','ASSET:GOLD','US:PALU','US:M'])assert.equal(env.run('instrumentEarningsInfo("'+key+'")'),null);
  assert.match(env.run('instrumentEarningsInfo("US:BRK-B").text'),/待公布/);
});

test('news, alerts, sentiment, holdings, pool, social and research share the same date',()=>{
  const env=setup();seed(env);const {run,ids}=env;
  run([
    "var target={market:'US',symbol:'MS',name:'Morgan Stanley',score:.6,polarity:'bullish',title:'Headline',quantity:2,currency:'USD'}",
    "renderNews(document.getElementById('overview-news'),[target])",
    "renderAlerts(document.getElementById('overview-alerts'),[target])",
    "renderPulse({watchlist:[target]})", "renderWatchlist({watchlist:[target]})",
    "document.getElementById('portfolio-position-list').append(renderPortfolioPosition(target))",
    "document.getElementById('social-hot-list').append(socialStockRow({...target,signal:{},platform_counts:{}},1))",
    "briefAfterTitle('portfolio-chart-title',target)",
    "renderStrategyCards({total:1,items:[{id:'a',name:'Research',target:'US:MS',stance:'neutral',version:1,scenarios:{bullish:{},neutral:{},bearish:{}},evidence:[]}]})"
  ].join(';'));
  for(const id of ['overview-news','overview-alerts','sentiment-pulse','watchlist-table','portfolio-position-list','social-hot-list','strategy-cards']) {
    assert.match(ids.get(id).textContent,/预计财报.*2026\/10\/14.*7天后/,id);
    assert.equal(walk(ids.get(id)).filter(node=>node.attrs['data-instrument-earnings']==='US:MS').length,1,id);
  }
  assert.match(walk(env.root).find(node=>node.id==='portfolio-chart-title-brief').textContent,/2026\/10\/14/);
});

test('late updates keep rows and badge nodes stable, without duplicate notes',()=>{
  const env=setup(), node=env.run('instrumentBriefNode("US:MS")');env.root.append(node);assert.equal(node.children.length,0);
  seed(env);const note=node.earningsNote;assert.match(node.textContent,/7天后/);
  const newer=fixture();newer.items[0].earnings_date='2026-10-15';newer.items[0].sources[0].date='2026-10-15';seed(env,newer);
  assert.equal(node.earningsNote,note);assert.match(node.textContent,/8天后/);
  env.context.node=node;env.run('updateInstrumentBrief(node,"US:MS");updateInstrumentBrief(node,"US:MS")');assert.equal(node.children.length,1);
  seed(env,{items:[],runtime:fixture().runtime});assert.equal(node.children.length,0);assert.match(node.textContent,/财富管理/);
});

test('listed company profiles map to tickers; private institutions do not',()=>{
  const env=setup();seed(env);
  env.run('registerCompanyBriefs({companies:[{id:"microsoft",entity:"listed",ticker:"MSFT",business:"提供企业软件。"},{id:"private",entity:"private",business:"研发模型。"}]})');
  assert.match(env.run('instrumentEarningsInfo("COMPANY:microsoft").text'),/2026\/10\/27/);
  assert.equal(env.run('instrumentEarningsInfo("COMPANY:private")'),null);
});

test('unknown, malformed and expired dates do not invent future countdowns',()=>{
  for(const date of [null,'2026-02-30','not-a-date']) {
    const env=setup(), data=fixture();data.items[0].earnings_date=date;data.items[0].sources=[];seed(env,data);
    assert.match(env.run('instrumentEarningsInfo("US:MS").text'),/日期待公布/);
    assert.equal(env.run('instrumentEarningsInfo("US:MS").until'),null);
  }
  const env=setup(), data=fixture();data.items[0].earnings_date='2026-10-06';data.items[0].sources=[];seed(env,data);
  assert.match(env.run('instrumentEarningsInfo("US:MS").text'),/上次财报预告.*待更新/);
  assert.doesNotMatch(env.run('instrumentEarningsInfo("US:MS").text'),/-1天后/);
});

test('source disagreement retains evidence, not a definitive countdown',()=>{
  const env=setup(), data=fixture();data.items[0].sources.push({name:'TradingView',date:'2026-10-15'});seed(env,data);
  assert.match(env.run('instrumentEarningsInfo("US:MS").text'),/日期有分歧/);
  assert.doesNotMatch(env.run('instrumentEarningsInfo("US:MS").text'),/7天后/);
  assert.equal(env.run('instrumentEarningsInfo("US:MS").until'),null);
  assert.match(env.run('instrumentEarningsInfo("US:MS").title'),/2026-10-14/);
  assert.match(env.run('instrumentEarningsInfo("US:MS").title'),/2026-10-15/);
});

test('New York date countdown handles midnight and DST, and declares natural days',()=>{
  const env=setup();seed(env);
  env.Clock.current=Date.parse('2026-10-08T00:30:00Z');assert.equal(env.run('earningsToday()'),'2026-10-07');
  env.Clock.current=Date.parse('2026-10-08T04:01:00Z');assert.equal(env.run('earningsToday()'),'2026-10-08');
  assert.equal(env.run('instrumentEarningsInfo("US:MS").until'),6);
  const data=fixture();data.items[0].earnings_date='2026-11-02';data.items[0].sources=[];seed(env,data);
  assert.equal(env.run('instrumentEarningsInfo("US:MS","2026-10-31").until'),2);
  assert.match(env.run('instrumentEarningsInfo("US:MS").title'),/自然日/);
});

test('cached, old, missing and future timestamps are marked unverified',()=>{
  for(const extra of [{_startup_cache:'2026-10-07T15:59:00Z'},{runtime:{collected_at:'2026-10-07T08:00:00Z'}},
    {runtime:{collected_at:null}},{runtime:{collected_at:'2026-10-08T16:00:00Z'}}]) {
    const env=setup(), data={...fixture(),...extra};seed(env,data);
    assert.match(env.run('instrumentEarningsInfo("US:MS").text'),/旧目录待确认/);
  }
});

test('one reader serves many occurrences; failed reads retain dates and recovery clears warnings',async()=>{
  let resolve,reject,calls=0;
  const env=setup(()=>{calls++;return new Promise((a,b)=>{resolve=a;reject=b;});});seed(env);
  const node=env.run('instrumentBriefNode("US:MS")');env.root.append(node);
  for(let i=0;i<50;i++)env.root.append(env.run('instrumentBriefNode("US:MS")'));
  assert.equal(calls,0);
  const first=env.run('refreshInstrumentEarnings()');await env.run('refreshInstrumentEarnings()');assert.equal(calls,1);
  reject(Error('offline'));await first;assert.match(node.textContent,/2026\/10\/14.*同步失败/);
  const second=env.run('refreshInstrumentEarnings()');resolve(fixture());await second;
  assert.doesNotMatch(node.textContent,/同步失败/);assert.match(node.textContent,/7天后/);
});

test('untrusted metadata stays text and unchanged snapshots preserve badge nodes',()=>{
  const env=setup(), data=fixture();data.items[0].sources[0].name='<img src=x onerror=alert(1)>';seed(env,data);
  const node=env.run('instrumentBriefNode("US:MS")');env.root.append(node);const note=node.earningsNote;
  seed(env,data);assert.equal(node.earningsNote,note);assert.equal(note.children.length,0);
  assert.match(note.title,/<img/);assert.equal(note.innerHTML,undefined);
});
