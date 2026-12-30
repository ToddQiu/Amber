const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const tick=()=>new Promise(resolve=>setImmediate(resolve));
const chart=days=>({candles:Array.from({length:days},(_,i)=>({
  date:'2026-12-'+String(i+1).padStart(2,'0'),open:10,close:10+i,high:10+i,low:10
}))});

function setup(dashboard={},dataset={}){
  let now=0, calls=0, response=chart(22);
  const paths=[];
  function node(){
    const fields=new Map();
    return {
      children:[],style:{},setAttribute(){},focus(){},
      append(...children){this.children.push(...children);},
      showModal(){this.open=true;},close(){this.open=false;},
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
  const ctx={window:{},state:{dashboard,currentView:'overlay'},URLSearchParams,ResizeObserver:class{observe(){}},
    Option:class{constructor(text,value){this.text=text;this.value=value;}},
    isToddPortfolio:book=>book.name==='Todd',
    document:{documentElement:{dataset},getElementById:()=>root,createElement:node},
    api:path=>{calls++;paths.push(path);return typeof response==='function'?response(path):response;}};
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
  return {get,open,submit,defer,advance:ms=>now+=ms,calls:()=>calls,paths,
    symbols:()=>get('.ov-slots').children.map(box=>box.querySelector('input').value),
    sync:d=>{ctx.state.dashboard=d;return ctx.window.MarketOverlay.sync();},respond:fn=>response=fn};
}

const held=(symbol,quantity=1)=>({symbol,market:'US',quantity});
const todd=(...positions)=>({portfolio:{id:'mine',name:'Todd',positions,pending_positions:[held('META')]},
  portfolios:[{id:'other',name:'其他',summary:{position_count:3}},{id:'mine',name:'Todd'}]});

test('本地首次打开等新持仓到达，全选有效实仓，选股窗口同源且待建仓保持未选',async()=>{
  const page=setup(null),d=todd(held('GS'),held('MS'),held('gs'),held('ZERO',0),held('GC007'));
  page.open();
  await page.sync({...d,_startup_cache:true});
  assert.equal(page.calls(),0);
  await page.sync(d);
  await tick();
  assert.deepEqual(page.symbols(),['GS','MS']);
  assert.equal(page.calls(),2);
  assert.equal(page.get('.ov-result').hidden,false);
  page.get('#ov-pick').onclick();
  assert.equal(page.get('#ov-source').value,'1');
  const checked=page.get('.ov-options').children.map(x=>x.children[0]).filter(x=>x.checked);
  assert.deepEqual(checked.map(x=>x.value),['GS','MS']);
});

test('实仓变化自动同步，重复推送和手动修改不覆盖选择',async()=>{
  const first=todd(held('GS'),held('MS')),next=todd(held('GS'),held('AAPL'));
  const p=setup(first);
  p.open();await tick();
  await p.sync(first);
  assert.equal(p.calls(),2);
  await p.sync(next);await tick();
  assert.deepEqual(p.symbols(),['GS','AAPL']);
  p.get('.ov-slots').children[0].querySelector('input').value='MSFT';
  p.get('form').oninput();
  await p.sync(first);p.open();
  assert.deepEqual(p.symbols(),['MSFT','AAPL']);
  assert.equal(p.calls(),4);
});

test('空仓和单个可比证券不发起无效对比，不混入默认指数或待建仓',async()=>{
  const p=setup(todd());
  p.open();
  assert.deepEqual(p.symbols(),['','']);
  await p.sync(todd(held('GS')));
  assert.deepEqual(p.symbols(),['GS','']);
  assert.match(p.get('.ov-status').textContent,/不足 2 个/);
  assert.equal(p.calls(),0);
});

test('读取曲线期间组合已变更，完成后自动跟进最新实仓',async()=>{
  const p=setup(todd(held('GS'),held('MS')));
  const pending=p.defer();
  p.open();
  await p.sync(todd(held('GS'),held('AAPL')));
  pending.resolve(chart(22));await tick();
  assert.deepEqual(p.symbols(),['GS','AAPL']);
  assert.equal(p.calls(),4);
  assert.match(p.get('.ov-legend').innerHTML,/GS.*AAPL/);
});

test('非当前本地组合按目录 ID 单独读取，个别日线缺失仍展示其余曲线',async()=>{
  const d=todd(held('GS'),held('MS'),held('AAPL'));
  const p=setup({...d,portfolio:{id:'other',name:'其他',positions:[held('NVDA')]}});
  p.respond(path=>path.includes('/snapshot')?d:path.includes('symbol=MS&')?{}:chart(22));
  p.open();await tick();
  assert.equal(p.paths[0],'/api/portfolio/snapshot?portfolio_id=mine');
  assert.deepEqual(p.symbols(),['GS','MS','AAPL']);
  assert.match(p.get('.ov-status').textContent,/未取得日线.*MS/);
  assert.match(p.get('.ov-legend').innerHTML,/GS.*AAPL/);
  assert.equal(p.get('.ov-result').hidden,false);
});

test('同名组合换 ID 时新请求不被旧请求阻塞，旧错误不覆盖新结果',async()=>{
  const first=todd(held('GS'),held('MS'));
  const p=setup({...first,portfolio:{id:'other'}});
  const old=p.defer();
  p.open();
  const next={id:'fresh',name:'Todd',positions:[held('NVDA'),held('AAPL')]};
  p.respond(path=>path.includes('/snapshot')?{portfolio:next}:chart(22));
  await p.sync({portfolio:{id:'other'},portfolios:[next]});
  await tick();
  assert.deepEqual(p.symbols(),['NVDA','AAPL']);
  old.reject(Error('已删除的组合'));
  await tick();
  assert.doesNotMatch(p.get('.ov-status').textContent,/已删除/);
  assert.match(p.get('.ov-legend').innerHTML,/NVDA.*AAPL/);
});

test('重访非当前组合先确认实仓，避免旧曲线请求压掉新持仓的图',async()=>{
  const first=todd(held('GS'),held('MS')), next=todd(held('GS'),held('AAPL'));
  const p=setup({...first,portfolio:{id:'other'}});
  p.respond(path=>path.includes('/snapshot')?first:chart(22));
  p.open();await tick();
  p.advance(300001);
  p.respond(path=>path.includes('/snapshot')?next:chart(22));
  p.open();await tick();
  assert.deepEqual(p.symbols(),['GS','AAPL']);
  assert.match(p.get('.ov-legend').innerHTML,/GS.*AAPL/);
  assert.equal(p.calls(),6);
});

test('异步读取期间用户已输入，返回的默认持仓不能覆盖',async()=>{
  const d=todd(held('GS'),held('MS'));
  const p=setup({...d,portfolio:{id:'other'}});
  const pending=p.defer();
  p.open();
  p.get('.ov-slots').children[0].querySelector('input').value='MSFT';
  p.get('form').oninput();
  pending.resolve(d);await tick();
  assert.deepEqual(p.symbols(),['MSFT','']);
  assert.equal(p.calls(),1);
});

test('网站及共享空间不自动读取或选入同名组合',async()=>{
  for (const scope of [{hostedUser:'test'},{sharedBook:'one'}]) {
    const p=setup(todd(held('GS'),held('MS')),scope);
    p.open();await tick();
    assert.deepEqual(p.symbols(),['SPY','QQQ']);
    assert.equal(p.calls(),2);
  }
});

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
