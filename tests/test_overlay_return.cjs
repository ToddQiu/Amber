const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const tick=()=>new Promise(resolve=>setImmediate(resolve));
const chart=days=>({candles:Array.from({length:days},(_,i)=>({
  date:'2026-12-'+String(i+1).padStart(2,'0'),open:10,close:10+i,high:10+i,low:10
}))});

function setup(){
  let now=0, calls=0, response=chart(22);
  function node(){
    const fields=new Map();
    return {
      children:[],style:{},setAttribute(){},focus(){},
      append(child){this.children.push(child);},
      get childElementCount(){return this.children.length;},
      replaceChildren(...items){this.children=items;},
      querySelector(key){
        if(key==='form'&&!this.innerHTML)return null;
        if(!fields.has(key))fields.set(key,node());
        return fields.get(key);
      },
      querySelectorAll(key){return key==='.ov-slot'?get('.ov-slots').children:[];}
    };
  }
  const root=node(),get=key=>root.querySelector(key);
  get('.ov-result').hidden=true;
  get('#ov-ma').value='20';
  get('#ov-signal').value='off';
  Object.assign(get('svg'),{clientWidth:800,clientHeight:300});
  Object.defineProperty(get('.ov-legend'),'innerHTML',{
    set(html){this.html=html;this.children=Array.from(html.matchAll(/data-series=/g),node);},
    get(){return this.html;}
  });
  const ctx={window:{},state:{},URLSearchParams,ResizeObserver:class{observe(){}},
    document:{getElementById:()=>root,createElement:node},api:()=>{calls++;return response;}};
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(require.resolve('../src/quant_news_monitor/ui/market_overlay.js'),'utf8'),ctx);
  ctx.now=()=>now;
  vm.runInContext('Date.now=now',ctx);
  const open=ctx.window.MarketOverlay.open;
  const submit=()=>get('form').onsubmit({preventDefault(){}});
  function defer(){
    let resolve,reject;
    response=new Promise((ok,fail)=>{resolve=ok;reject=fail;});
    return {resolve,reject};
  }
  return {get,open,submit,defer,advance:ms=>now+=ms,calls:()=>calls};
}

test('走势对比久停后保留原图、聚焦标的和页码，后台更新只发起一次',async()=>{
  const {get,open,submit,defer,advance,calls}=setup();
  open();
  assert.equal(get('.ov-result').hidden,true);
  await tick();
  assert.equal(get('.ov-result').hidden,false);
  for(let i=0;i<20;i++){
    get('#ov-add').onclick();
    get('.ov-slots').children.at(-1).querySelector('input').value='S'+i;
  }
  submit();
  await tick();
  get('.ov-legend').onclick({target:{closest:()=>({dataset:{series:'1'}})}});
  get('#ov-next').onclick();
  get('svg').onkeydown({key:'ArrowLeft',preventDefault(){}});
  const plot=get('svg').innerHTML;
  assert.match(plot,/ov-path/);
  assert.match(get('.ov-stamp').textContent,/2026-12-21/);
  const count=get('.ov-count').textContent;
  assert.match(count,/QQQ · 21–21/);
  const before=calls();
  advance(299999);
  open();
  assert.equal(calls(),before);
  advance(2);
  const request=defer();
  open();
  open();
  assert.equal(calls(),before+4);
  assert.equal(get('.ov-result').hidden,false);
  assert.match(get('.ov-status').textContent,/后台更新/);
  assert.match(get('.ov-period').textContent,/2026-12-22/);
  assert.equal(get('svg').innerHTML,plot);
  request.resolve(chart(24));
  await tick();
  assert.equal(calls(),before+22);
  assert.equal(get('.ov-count').textContent,count);
  assert.match(get('.ov-period').textContent,/2026-12-24/);
  assert.notEqual(get('svg').innerHTML,plot);
  assert.match(get('.ov-stamp').textContent,/2026-12-21/);
  assert.equal(get('.ov-status').textContent,'');
});

test('刷新失败或新行情样本过少保留旧图，换标的不沿用旧图',async()=>{
  const {get,open,submit,defer,advance}=setup();
  open();
  await tick();
  advance(300001);
  const failed=defer();
  open();
  failed.reject(Error('读取超时'));
  await tick();
  assert.equal(get('.ov-result').hidden,false);
  assert.match(get('.ov-status').textContent,/保留.*读取超时/);
  const partial=defer();
  open();
  partial.resolve(chart(3));
  await tick();
  assert.equal(get('.ov-graph').hidden,false);
  assert.match(get('.ov-status').textContent,/保留.*样本不足/);
  get('.ov-slots').children[0].querySelector('input').value='MSFT';
  get('form').oninput();
  const next=defer();
  submit();
  assert.equal(get('.ov-result').hidden,true);
  next.resolve(chart(23));
  await tick();
  assert.equal(get('.ov-result').hidden,false);
  assert.match(get('.ov-legend').innerHTML,/MSFT/);
  assert.doesNotMatch(get('.ov-legend').innerHTML,/SPY/);
});
