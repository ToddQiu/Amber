const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/movement_investigation.js'),'utf8');
function setup(responses=[],useObserver=false) {
  const roots=[],requests=[],timers=[],observations=new Set();let intersect;
  class Element {
    constructor(tag,cls='',text=''){this.tag=tag;this.className=cls;this.text=text;this.children=[];this.dataset={};this.handlers={};this.classList={toggle(){}};}
    append(...nodes){this.children.push(...nodes);}
    replaceChildren(...nodes){this.children=nodes;}
    setAttribute(k,v){this[k]=v;}
    addEventListener(k,fn){this.handlers[k]=fn;}
    querySelector(selector){return this.querySelectorAll(selector)[0];}
    querySelectorAll(selector){return this.children.flatMap(child=>child instanceof Element?[...(child.className.split(' ').includes(selector.slice(1))?[child]:[]),...child.querySelectorAll(selector)]:[]);}
  }
  const window={setTimeout:fn=>timers.push(fn)};
  if(useObserver)window.IntersectionObserver=class {constructor(fn){intersect=fn;}observe(node){observations.add(node);}unobserve(node){observations.delete(node);}};
  const context=vm.createContext({window,
    el:(tag,cls,text)=>new Element(tag,cls,text),formatDate:x=>x,
    document:{createTextNode:text=>text,querySelectorAll:s=>roots.flatMap(r=>r.querySelectorAll(s))},
    api:async(url,options)=>{requests.push({url,options});const r=responses.shift();if(r instanceof Error)throw r;return r;}});
  vm.runInContext(source,context);
  const module=context.window.MovementInvestigation;
  return {module,requests,timers,observations,intersect:node=>intersect([{target:node,isIntersecting:true}]),append:item=>{const root=new Element('div');roots.push(root);module.append(root,item);return root;}};
}
const item={market:'US',symbol:'XLAB',name:'Exasale Labs Holdings Inc.',price:2.13,change_pct:104.47,relative_volume:26.9,detected_at:'2026-11-12T19:20:00+00:00'};
const result=(status,extra={})=>({market:item.market,symbol:item.symbol,movement:{...item},status,...extra});
const flush=()=>new Promise(resolve=>setImmediate(resolve));
test('unconfirmed outsized move receives measurable reasoning, not a fabricated catalyst',()=>{
  const {module}=setup();const r=module.assessment(item);
  assert.match(r.fact,/104.47%/);assert.match(r.fact,/26.9/);
  const hk=module.assessment({...item,market:'HK',symbol:'2687',price:187.9,change_pct:160.43,relative_volume:18.8});
  assert.match(hk.reverse,/72.1499/);assert.match(hk.reverse,/-61.60%/);
  assert.match(hk.checks[0][1],/1780.00%/);
  assert.match(hk.checks[0][1],/不能.*净流入/);
  assert.ok(hk.checks.every(row=>!row[1].includes('市盈率')));
  const fund=module.assessment({...item,name:'半导体ETF',change_pct:4});
  assert.match(fund.checks[0][1],/底层指数/);assert.doesNotMatch(fund.checks[0][1],/所需的盈利变化/);
  assert.match(module.assessment({...item,change_pct:null}).fact,/涨跌幅缺失/);
  assert.doesNotMatch(module.assessment({...item,live_extended:true}).fact,/26.9/);
  assert.doesNotMatch(module.assessment({...item,change_pct:-100}).reverse,/Infinity|NaN/);
});
test('snapshot matching refuses stale numbers and times and normalizes market suffixes',()=>{
  const {module}=setup();assert.ok(module.sameSnapshot(item,result('ready')));
  assert.equal(module.sameSnapshot(item,result('ready',{movement:{...item,price:9}})),false);
  assert.equal(module.sameSnapshot(item,result('ready',{movement:{...item,detected_at:'later'}})),false);
  assert.equal(module.sameSnapshot(item,result('ready',{symbol:'OTHER'})),false);
  assert.equal(module.sameSnapshot(item,null),false);
  assert.ok(module.sameSnapshot({...item,market:'HK',symbol:'002885.HK'},{market:'HK',symbol:'2885',movement:{...item}}));
});
test('automatically computes on render and polls without a model request',async()=>{
  const analysis={method:'automatic',facts:[],calculations:[{label:'比较基准',text:'1.0417'}],checks:[{label:'事件',text:'没有早于行情的实质消息'}],conclusion:'尚无已证实催化',sources:[{id:'N1',title:'来源',url:'https://example.com/news',source:'新闻',published_at:'now'},{id:'N2',title:'坏链接',url:'javascript:alert(1)'}],as_of:'now'};
  const ctx=setup([result('running',{analysis,movement_signature:'abc'}),result('ready',{analysis})]);const root=ctx.append(item);await flush();
  assert.equal(ctx.requests.length,1);assert.ok(root.querySelector('.mi-run').disabled);
  assert.match(ctx.requests[0].url,/automatic=1/);assert.equal(ctx.requests[0].options,undefined);
  assert.equal(root.querySelector('.mi-local').hidden,true);
  root.querySelector('.mi-run').handlers.click();await flush();assert.equal(ctx.requests.length,1);
  ctx.timers.shift()();await flush();assert.equal(ctx.requests.length,2);
  assert.match(ctx.requests[1].url,/movement_signature=abc/);
  assert.equal(root.querySelector('.mi-run').disabled,false);
  assert.equal(root.querySelector('.mi-local').hidden,true);
  assert.equal(root.querySelector('.mi-sources').children.length,1);
  assert.equal(root.querySelector('.mi-deep-details').open,true);
  ctx.append(item);await flush();assert.equal(ctx.requests.length,2);
});
test('stale result is rejected and API failure leaves local inference with retry',async()=>{
  const ctx=setup([result('ready',{movement:{...item,price:9}}),new Error('网络暂不可用')]);const root=ctx.append(item);await flush();
  assert.match(root.querySelector('.mi-status').textContent,/快照已变化/);
  assert.equal(root.querySelector('.mi-local').hidden,false);
  root.querySelector('.mi-run').handlers.click();await flush();
  assert.match(root.querySelector('.mi-status').textContent,/网络暂不可用/);
  assert.match(ctx.requests[1].url,/force=1/);
  assert.equal(root.querySelector('.mi-run').disabled,false);
});
test('quote refresh retains running and completed analysis with explicit older snapshot label',async()=>{
  const ctx=setup([result('running',{movement_signature:'abc'}),result('ready',{analysis:{facts:[],conclusion:'待核实',hypotheses:[],sources:[],as_of:'now'}}),new Error('正在同步新快照')]);
  ctx.append(item);await flush();
  const updated=ctx.append({...item,price:2.5});
  assert.ok(updated.querySelector('.mi-run').disabled);
  assert.match(updated.querySelector('.mi-status').textContent,/当前行情已变化/);
  ctx.timers.shift()();await flush();
  assert.match(ctx.requests[1].url,/movement_signature=abc/);
  assert.match(ctx.requests[2].url,/automatic=1/);
  assert.equal(updated.querySelector('.mi-local').hidden,false);
});
test('automatic network work is bounded to two concurrent targets',async()=>{
  const responses=[result('running'),{...result('running'),symbol:'SECOND',movement:{...item,symbol:'SECOND'}},result('ready'),{...result('ready'),symbol:'THIRD',movement:{...item,symbol:'THIRD'}}];
  const ctx=setup(responses);ctx.append(item);ctx.append({...item,symbol:'SECOND'});ctx.append({...item,symbol:'THIRD'});await flush();
  assert.equal(ctx.requests.length,2);ctx.timers.shift()();await flush();
  assert.equal(ctx.requests.length,4);assert.match(ctx.requests[3].url,/symbol=THIRD/);
});
test('batched detached rows remain observed after their fragment is attached',async()=>{
  const ctx=setup([result('ready',{analysis:{method:'automatic',conclusion:'核对完成',calculations:[],checks:[],sources:[]}})],true);
  const first=ctx.append(item), second=ctx.append({...item,symbol:'SECOND'});
  // The table attaches its DocumentFragment only after building every row.
  for(const root of [first,second])for(const node of root.querySelectorAll('.movement-investigation'))node.isConnected=true;
  await flush();assert.equal(ctx.observations.size,2);assert.equal(ctx.requests.length,0);
  ctx.intersect(first.querySelector('.movement-investigation'));await flush();
  assert.equal(ctx.requests.length,1);assert.match(ctx.requests[0].url,/automatic=1/);
  assert.equal(first.querySelector('.mi-local').hidden,true);
});
