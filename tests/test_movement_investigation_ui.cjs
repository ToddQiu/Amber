const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/movement_investigation.js'),'utf8');
function setup(responses=[]) {
  const roots=[],requests=[],timers=[];
  class Element {
    constructor(tag,cls='',text=''){this.tag=tag;this.className=cls;this.text=text;this.children=[];this.dataset={};this.handlers={};this.classList={toggle(){}};}
    append(...nodes){this.children.push(...nodes);}
    replaceChildren(...nodes){this.children=nodes;}
    setAttribute(k,v){this[k]=v;}
    addEventListener(k,fn){this.handlers[k]=fn;}
    querySelector(selector){return this.querySelectorAll(selector)[0];}
    querySelectorAll(selector){return this.children.flatMap(child=>child instanceof Element?[...(child.className.split(' ').includes(selector.slice(1))?[child]:[]),...child.querySelectorAll(selector)]:[]);}
  }
  const context=vm.createContext({window:{setTimeout:fn=>timers.push(fn)},
    el:(tag,cls,text)=>new Element(tag,cls,text),formatDate:x=>x,
    document:{createTextNode:text=>text,querySelectorAll:s=>roots.flatMap(r=>r.querySelectorAll(s))},
    api:async(url,options)=>{requests.push({url,options});const r=responses.shift();if(r instanceof Error)throw r;return r;}});
  vm.runInContext(source,context);
  const module=context.window.MovementInvestigation;
  return {module,requests,timers,append:item=>{const root=new Element('div');roots.push(root);module.append(root,item);return root;}};
}
const item={market:'US',symbol:'XLAB',name:'Exasale Labs Holdings Inc.',price:2.13,change_pct:104.47,relative_volume:26.9,detected_at:'2026-11-12T19:20:00+00:00'};
const result=(status,extra={})=>({market:item.market,symbol:item.symbol,movement:{...item},status,...extra});
const flush=()=>new Promise(resolve=>setImmediate(resolve));
test('unconfirmed outsized move receives measurable reasoning, not a fabricated catalyst',()=>{
  const {module}=setup();const r=module.assessment(item);
  assert.match(r.fact,/104.47%/);assert.match(r.fact,/26.9/);
  assert.match(r.reverse,/先排查拆并股/);assert.match(r.reverse,/不能.*净流入/);
  assert.match(r.checks[3][1],/一周/);
  assert.match(module.assessment({...item,name:'半导体ETF',change_pct:4}).reverse,/底层指数/);
  assert.doesNotMatch(module.assessment({...item,name:'纳指三倍反向ETF',change_pct:4}).reverse,/底层指数上涨/);
  assert.match(module.assessment({...item,change_pct:null}).fact,/涨跌幅缺失/);
  assert.doesNotMatch(module.assessment({...item,live_extended:true}).fact,/26.9/);
});
test('snapshot matching refuses stale numbers and times and normalizes market suffixes',()=>{
  const {module}=setup();assert.ok(module.sameSnapshot(item,result('ready')));
  assert.equal(module.sameSnapshot(item,result('ready',{movement:{...item,price:9}})),false);
  assert.equal(module.sameSnapshot(item,result('ready',{movement:{...item,detected_at:'later'}})),false);
  assert.equal(module.sameSnapshot(item,result('ready',{symbol:'OTHER'})),false);
  assert.equal(module.sameSnapshot(item,null),false);
  assert.ok(module.sameSnapshot({...item,market:'HK',symbol:'002885.HK'},{market:'HK',symbol:'2885',movement:{...item}}));
});
test('does not call API on render; explicit analysis polls and updates inline safely',async()=>{
  const analysis={facts:['量价事实'],conclusion:'尚待验证',hypotheses:[{cause:'假设',mechanism:'条件传导',evidence:['消息[N1]'],against:'缺对照',verify:'核对公告',invalidate:'未兑现'}],sources:[{id:'N1',title:'来源',url:'https://example.com/news',source:'新闻',published_at:'now'},{id:'N2',title:'坏链接',url:'javascript:alert(1)'}],as_of:'now'};
  const ctx=setup([result('running'),result('ready',{analysis})]);const root=ctx.append(item);
  assert.equal(ctx.requests.length,0);assert.ok(root.querySelector('.mi-local'));
  root.querySelector('.mi-run').handlers.click();await flush();
  assert.equal(ctx.requests.length,1);assert.ok(root.querySelector('.mi-run').disabled);
  root.querySelector('.mi-run').handlers.click();await flush();assert.equal(ctx.requests.length,1);
  await ctx.timers.shift()();assert.equal(ctx.requests.length,2);
  assert.equal(root.querySelector('.mi-run').disabled,false);
  assert.equal(root.querySelector('.mi-local').hidden,true);
  assert.equal(root.querySelector('.mi-sources').children.length,1);
  assert.equal(root.querySelector('.mi-hypothesis').children.length,6);
});
test('stale result is rejected and API failure leaves local inference with retry',async()=>{
  const ctx=setup([result('ready',{movement:{...item,price:9}}),new Error('请在设置填写 API Key')]);const root=ctx.append(item);
  root.querySelector('.mi-run').handlers.click();await flush();
  assert.match(root.querySelector('.mi-status').textContent,/快照已变化/);
  assert.equal(root.querySelector('.mi-local').hidden,false);
  root.querySelector('.mi-run').handlers.click();await flush();
  assert.match(root.querySelector('.mi-status').textContent,/API Key/);
  assert.equal(root.querySelector('.mi-run').disabled,false);
});
test('quote refresh retains running and completed analysis with explicit older snapshot label',async()=>{
  const ctx=setup([result('running',{movement_signature:'abc'}),result('ready',{analysis:{facts:[],conclusion:'待核实',hypotheses:[],sources:[],as_of:'now'}})]);
  const first=ctx.append(item);first.querySelector('.mi-run').handlers.click();await flush();
  const updated=ctx.append({...item,price:2.5});
  assert.ok(updated.querySelector('.mi-run').disabled);
  assert.match(updated.querySelector('.mi-status').textContent,/当前行情已变化/);
  await ctx.timers.shift()();
  assert.match(ctx.requests[1].url,/movement_signature=abc/);
  assert.ok(updated.querySelector('.mi-ai-content').children.length>1);
  assert.match(updated.querySelector('.mi-ai-content').children[0].children[1],/2.13/);
});
