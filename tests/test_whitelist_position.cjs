const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const apple = {market:'US', symbol:'AAPL', name:'Apple', analysis:'现金流与估值分析', reason:'价格进入观察区间'};
const tencent = {market:'HK', symbol:'0700.HK', name:'腾讯控股', analysis:'业务与分红分析', reason:'等待估值兑现'};

function setup() {
  const nodes = new Map();
  class Node {
    constructor() {this.value='';this.dataset={};this.textContent='';this.children=[];}
    set id(value) {this._id=value;nodes.set(value,this);} get id() {return this._id;}
    setAttribute(key,value) {this[key]=value;} before(other) {this.beforeNode=other;}
    replaceChildren(...children) {this.children=children;} showModal() {this.open=true;}
  }
  const node = id => {if(!nodes.has(id)){const n=new Node();n.id=id;}return nodes.get(id);};
  const form = node('position-form');
  form.elements = Object.fromEntries(['market','symbol','name','entry_analysis','buy_reason','quantity','average_cost'].map(name => {
    const n=new Node();n.name=name;nodes.set('position-'+name,n);return [name,n];
  }));
  form.reset=()=>{Object.values(form.elements).forEach(n=>n.value='');form.elements.market.value='CN';};
  form.reset();
  const context = vm.createContext({
    document:{getElementById:node}, Set,
    state:{dashboard:{stock_whitelist:[apple,tencent],portfolio:{id:'book-a',name:'长期组合'},portfolios:[{id:'book-a',name:'长期组合'}]}},
    portfolioContext:{id:'book-a',switching:false,writes:0},
    el:()=>new Node(),showToast:(...args)=>context.toast=args,
    updatePositionFormMarket:market=>node('position-currency').value={CN:'CNY',US:'USD',HK:'HKD',KR:'KRW',FUND:'CNY'}[market],
    positionFormBrief(){},
  });
  const source=fs.readFileSync('src/quant_news_monitor/ui/app.js','utf8');
  vm.runInContext(source.slice(source.indexOf('function positionWhitelistKey('),source.indexOf('async function searchFunds(')),context);
  const run = code=>vm.runInContext(code,context);
  const edit = (field,value) => {form.elements[field].value=value;context.event={target:form.elements[field]};run('syncPositionWhitelist(event)');};
  return {context,form,node,run,edit};
}

test('opening a whitelist target preloads identity and rationale but leaves cost and quantity for entry',()=>{
  const h=setup();h.context.item=apple;h.run('openPositionDialog(item)');
  assert.equal(h.form.elements.market.value,'US');assert.equal(h.form.elements.symbol.value,'AAPL');
  assert.equal(h.form.elements.name.value,apple.name);assert.equal(h.form.elements.entry_analysis.value,apple.analysis);
  assert.equal(h.form.elements.buy_reason.value,apple.reason);assert.equal(h.node('position-currency').value,'USD');
  assert.equal(h.form.elements.quantity.value,'');assert.equal(h.form.elements.average_cost.value,'');
  assert.equal(h.form.dataset.portfolioId,'book-a');assert.equal(h.node('position-dialog').open,true);
  assert.match(h.node('position-whitelist-source').textContent,/长期组合.*关联白名单 US:AAPL/);
});

test('ordinary code entry matches canonical market and symbol, not company name',()=>{
  const h=setup();h.run('openPositionDialog()');h.edit('market','HK');h.edit('symbol','00700');
  assert.equal(h.form.elements.name.value,tencent.name);assert.equal(h.form.elements.buy_reason.value,tencent.reason);
  h.edit('market','US');h.edit('symbol','700');
  assert.equal(h.form.elements.name.value,'');assert.equal(h.form.elements.buy_reason.value,'');
  for(const [market,symbol,expected] of [['CN','430047','CN:430047.BJ'],['KR','660','KR:000660.KS'],['US',' aapl ','US:AAPL']]) {
    h.context.args=[market,symbol];assert.equal(h.run('positionWhitelistKey(...args)'),expected);
  }
});

test('manual edits and explicit clearing survive later resolver callbacks',()=>{
  const h=setup();h.context.item=apple;h.run('openPositionDialog(item)');
  h.edit('entry_analysis','我自己的建仓分析');h.edit('buy_reason','');
  h.run('syncPositionWhitelist()');
  assert.equal(h.form.elements.entry_analysis.value,'我自己的建仓分析');assert.equal(h.form.elements.buy_reason.value,'');
  h.edit('buy_reason','手写的本次理由');h.run('syncPositionWhitelist()');
  assert.equal(h.form.elements.buy_reason.value,'手写的本次理由');
});

test('changing symbol clears inherited fields only and resets read-only identity',()=>{
  const h=setup();h.context.item=apple;h.run('openPositionDialog(item)');
  h.edit('entry_analysis','手写分析');h.form.elements.name.value='Apple official resolved name';h.edit('symbol','MSFT');
  assert.equal(h.form.elements.name.value,'');assert.equal(h.form.elements.buy_reason.value,'');
  assert.equal(h.form.elements.entry_analysis.value,'手写分析');
  h.edit('symbol','AAPL');assert.equal(h.form.elements.buy_reason.value,apple.reason);
  assert.equal(h.form.elements.entry_analysis.value,'手写分析');
});

test('opening a fresh dialog resets edits and increments the identity request session',()=>{
  const h=setup();h.context.item=apple;h.run('openPositionDialog(item)');
  const first=h.form.dataset.openSequence;h.edit('buy_reason','另一次临时想法');h.run('openPositionDialog(item)');
  assert.notEqual(h.form.dataset.openSequence,first);assert.equal(h.form.elements.buy_reason.value,apple.reason);
  h.run('openPositionDialog({type:"click"})');
  assert.equal(h.form.elements.symbol.value,'');assert.equal(h.form.elements.buy_reason.value,'');
});

test('a portfolio switch in progress cannot open a buy form against stale context',()=>{
  const h=setup();h.context.portfolioContext.switching=true;h.context.item=apple;h.run('openPositionDialog(item)');
  assert.equal(h.node('position-dialog').open,undefined);assert.match(h.context.toast[0],/组合/);
});

test('late official identity response cannot replace a newly reopened whitelist dialog',async()=>{
  const h=setup();h.context.item=apple;h.run('openPositionDialog(item)');
  let finish;h.context.api=()=>new Promise(resolve=>{finish=resolve;});
  const source=fs.readFileSync('src/quant_news_monitor/ui/portfolio_research.js','utf8');
  const start=source.indexOf('let sequence=0,timer;'),end=source.indexOf("document.getElementById('position-symbol').addEventListener",start);
  h.run(source.slice(start,end));const pending=h.run('identify()');
  h.node('position-dialog').open=false;h.run('openPositionDialog(item)');h.edit('buy_reason','本次确认后的买入理由');
  finish({name:'过期响应',currency:'USD',source:'旧来源'});await pending;
  assert.equal(h.form.elements.name.value,apple.name);assert.equal(h.form.elements.buy_reason.value,'本次确认后的买入理由');
});

test('offline identity lookup keeps the matched whitelist name and user-edited rationale while displaying the error',async()=>{
  const h=setup();h.context.item=apple;h.run('openPositionDialog(item)');h.edit('buy_reason','已核实后的买入理由');
  h.context.api=async()=>{throw Error('证券来源暂时离线');};
  const source=fs.readFileSync('src/quant_news_monitor/ui/portfolio_research.js','utf8');
  const start=source.indexOf('let sequence=0,timer;'),end=source.indexOf("document.getElementById('position-symbol').addEventListener",start);
  h.run(source.slice(start,end));await h.run('identify()');
  assert.equal(h.form.elements.name.value,apple.name);assert.equal(h.form.elements.buy_reason.value,'已核实后的买入理由');
  assert.equal(h.node('position-identity-status').textContent,'证券来源暂时离线');
});
