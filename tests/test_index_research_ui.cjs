const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

class Element {
  constructor(tag, cls, text) { this.tag=tag; this.className=cls||''; this.text=text||''; this.children=[]; this.dataset={}; }
  append(...nodes) { this.children.push(...nodes); }
  setAttribute(key,value) { this[key]=value; }
  get textContent() { return this.text+this.children.map(n=>n.textContent).join(''); }
}
const walk=node=>[node,...node.children.flatMap(walk)];
function setup(){
  const context=vm.createContext({URL,URLSearchParams,Intl,Date,el:(...args)=>new Element(...args)});
  vm.runInContext(fs.readFileSync(path.resolve(__dirname,'../src/quant_news_monitor/ui/indices.js'),'utf8'),context);
  context.original={research:{symbol:'^SOX',generated_at:'2026-11-30T00:00:00+00:00',
    market_data_time:'2026-11-27T18:00:00+00:00',quote_time:'2026-11-27T19:15:59+00:00',closed_reference:true,
    probabilities:['15m','1h','24h'].map(horizon=>({horizon,available:true,up_probability:61.2,down_probability:38.8,signal:'偏多',basis_note:'休市收盘研究',drivers:['趋势向上']})),
    news_summary:{text:'过去24小时收录1条消息',tone:'偏多',key_events:[{title:'PHLX Semiconductor Index rises',url:'https://example.com/news',source:'Source',published_at:'2026-11-29T19:00:00+00:00'}]},
    forecast:{signal:'偏多',available:true,text:'未来24小时方向研究偏多'},method:'研究分不是上涨概率'}};
  return {context,render:()=>vm.runInContext('indexResearch(indicesDefinitions[3],original)',context)};
}

test('all three periods, timed closing reference, news and next-day forecast render',()=>{
  const {render}=setup(), section=render(), nodes=walk(section);
  assert.equal(nodes.filter(n=>n.className==='index-research-row').length,3);
  assert.match(section.textContent,/15分钟.*1小时.*24小时/);
  assert.match(section.textContent,/61\.2 点.*38\.8 点/);
  assert.match(section.textContent,/2026\/11\/28 02:00:00 北京时间/);
  assert.match(section.textContent,/过去24小时新闻总结.*未来24小时预测/);
  assert.match(section.textContent,/不是上涨概率/);
  assert.equal(nodes.find(n=>n.tag==='a').href,'https://example.com/news');
});

test('ETF reference cannot supply index scores and placeholders are not zero',()=>{
  const {context,render}=setup();context.original.research.symbol='SOXX';
  const section=render();
  assert.doesNotMatch(section.textContent,/61\.2|0\.0 点/);
  assert.equal(walk(section).filter(n=>n.className==='index-research-row').length,3);
  assert.match(section.textContent,/待确认/);
});

test('cached pages are explicit and unsafe news links are omitted',()=>{
  const {context,render}=setup();
  vm.runInContext('indicesState.error="连接中断"',context);
  context.original.research.news_summary.key_events[0].url='javascript:alert(1)';
  const section=render();
  assert.match(section.textContent,/上次快照/);
  assert.equal(walk(section).filter(n=>n.tag==='a').length,0);
});
