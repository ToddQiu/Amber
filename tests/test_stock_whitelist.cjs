const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');

function setup(){
  class Node {
    constructor(tag='div',className='',textContent='') { Object.assign(this,{tag,className,textContent,children:[],dataset:{},events:{},value:'',hidden:false,disabled:false});
      this.classList={toggle:(name,value)=>{this[name]=value;}}; }
    append(...nodes){this.children.push(...nodes);} replaceChildren(...nodes){this.children=nodes;}
    setAttribute(name,value){this[name]=String(value);} addEventListener(name,fn){this.events[name]=fn;}
    contains(){return false;} focus(){this.focused=true;}
    showModal(){this.open=true;} close(){this.open=false;this.events.close?.();}
    querySelectorAll(selector){return this.elements ? [...Object.values(this.elements),...this.children] : this.children.filter(n=>n.dataset.watchAction);}
  }
  const nodes=new Map(),node=id=>{if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id);};
  const form=node('stock-form');
  form.elements=Object.fromEntries(['market','symbol','name','analysis','reason'].map(key=>[key,new Node(key==='market'?'select':key==='analysis'||key==='reason'?'textarea':'input')]));
  form.reset=()=>{for(const item of Object.values(form.elements))item.value='';form.elements.market.value='CN';};
  form.reset();
  const tabs=['monitor','whitelist'].map(value=>{const n=new Node('button');n.dataset.stockPart=value;return n;});
  const calls=[],toasts=[];
  const context=vm.createContext({URLSearchParams,encodeURIComponent,
    document:{getElementById:node,activeElement:null,querySelectorAll:()=>tabs},
    window:{confirm:()=>true},
    portfolioContext:{id:'default',switching:false,writes:0},
    state:{dashboard:{watchlist:[],stock_whitelist:[]}},
    el:(...args)=>new Node(...args),emptyState:(title,detail='')=>new Node('p','',title+detail),
    marketLabels:{US:'美股'},instrumentName:item=>item.name,instrumentLabel:item=>item.symbol,
    formatDate:value=>value?.slice(0,10)||'',formatPortfolioUnitPrice:(value,currency)=>`${value} ${currency}`,openPortfolioChart(){},
    openPositionDialog:item=>calls.push({newPosition:item}),openPositionAdjust:(item,action)=>calls.push({adjustPosition:item,action}),
    api:async(path,options)=>{calls.push({path,options});return path.startsWith('/api/securities/resolve')
      ? {market:'US',symbol:'AAPL',name:'Apple',currency:'USD'} : options ? {item:{}} : {items:[]};},
    showToast:(...args)=>toasts.push(args),refreshDashboard:async()=>calls.push({refresh:true})
  });
  const run=code=>vm.runInContext(code,context);
  run(fs.readFileSync('src/quant_news_monitor/ui/watchlist.js','utf8'));
  run('window.StockWatchlist.bind()');
  const submit=()=>form.events.submit({preventDefault(){}});
  return {context,run,node,form,tabs,calls,toasts,submit};
}
const item={market:'US',symbol:'AAPL',name:'Apple',analysis:'长期盈利分析',reason:'等待合理估值',created_at:'2026-11-08T00:00:00Z'};

test('whitelist distinguishes quoted prices, cached quotes and manually entered reference prices',()=>{
  const h=setup(), data=h.context.state.dashboard;
  const entry={...item,profile:{reference_price:170},quote:{price:180,currency:'USD',quote_status:'delayed',quote_time:'2026-11-09T00:00:00Z'}};
  data.stock_whitelist=[entry];
  h.run("window.StockWatchlist.setPart('whitelist')");
  const quote=()=>h.node('stock-whitelist-list').children[0].children[0].children.at(-1).children.map(n=>n.textContent);
  assert.deepEqual(quote(),['现价 180 USD','延迟报价 · 2026-11-09']);
  data._startup_cache='old'; h.run('window.StockWatchlist.render(state.dashboard)');
  assert.match(quote()[1],/上次报价/);
  data.stock_whitelist=[{...entry,quote:{}}]; h.run('window.StockWatchlist.render(state.dashboard)');
  assert.deepEqual(quote(),['参考价 170 USD','非实时']);
});

test('whitelist stays in the stock-pool section, switches parts and shows notes as plain text',()=>{
  const h=setup();h.context.state.dashboard.stock_whitelist=[{...item,analysis:'<script>unsafe()</script>'}];
  h.run("window.StockWatchlist.setPart('whitelist')");
  assert.equal(h.node('stock-monitor-part').hidden,true);
  assert.equal(h.node('stock-whitelist-part').hidden,false);
  assert.equal(h.node('stock-whitelist-count').textContent,1);
  assert.equal(h.tabs[1]['aria-pressed'],'true');
  const row=h.node('stock-whitelist-list').children[0];
  assert.equal(row.children[1].children[1].textContent,'<script>unsafe()</script>');
  assert.equal(row.children[2].children[1].textContent,item.reason);
  h.run("window.StockWatchlist.setPart('monitor')");
  assert.equal(h.node('stock-whitelist-part').hidden,true);
});

test('new whitelist form requires both notes and monitor form does not inherit them',()=>{
  const h=setup();h.run("window.StockWatchlist.setPart('whitelist');window.StockWatchlist.open()");
  for(const field of ['analysis','reason']) {assert.equal(h.form.elements[field].required,true);assert.equal(h.form.elements[field].disabled,false);}
  assert.equal(h.node('stock-form-title').textContent,'加入白名单');
  assert.equal(h.node('stock-save').textContent,'加入白名单');
  h.run("window.StockWatchlist.setPart('monitor');window.StockWatchlist.open()");
  assert.equal(h.node('stock-whitelist-fields').hidden,true);
  for(const field of ['analysis','reason']) {assert.equal(h.form.elements[field].required,false);assert.equal(h.form.elements[field].disabled,true);}
});

test('add resolves the stock then submits trimmed notes and refreshes monitoring',async()=>{
  const h=setup();h.run("window.StockWatchlist.setPart('whitelist');window.StockWatchlist.open()");
  for(const [key,value] of Object.entries({...item,analysis:'  估值分析\n和风险  ',reason:'  认可的原因  '}))if(h.form.elements[key])h.form.elements[key].value=value;
  await h.submit();
  const post=h.calls.find(c=>c.options?.method==='POST');
  assert.equal(post.path,'/api/watchlist/whitelist');
  assert.deepEqual(JSON.parse(JSON.stringify(post.options.body)),{market:'US',symbol:'AAPL',action:'add',analysis:'估值分析\n和风险',reason:'认可的原因',profile:{}});
  assert.equal(h.node('stock-dialog').open,false);
  assert.ok(h.calls.some(c=>c.refresh));
  assert.ok(h.toasts.some(t=>t[0].includes('新闻监测')));
});

test('blank or oversized notes do not submit or discard the draft',async()=>{
  for(const field of ['analysis','reason'])for(const value of ['  ','x'.repeat(2001)]){
    const h=setup();h.context.item=item;h.run('window.StockWatchlist.open(item,{whitelist:true})');
    h.form.elements[field].value=value;await h.submit();
    assert.equal(h.calls.length,0);assert.equal(h.node('stock-dialog').open,true);
    assert.equal(h.form.elements[field].value,value);assert.ok(h.node('stock-form-status').textContent);
  }
});

test('editing notes keeps stock identity and can save without an identity request',async()=>{
  const h=setup();h.context.item=item;h.run("window.StockWatchlist.setPart('whitelist');window.StockWatchlist.open(item)");
  assert.equal(h.form.elements.market.disabled,true);assert.equal(h.form.elements.symbol.readOnly,true);
  h.form.elements.analysis.value='新的分析';await h.submit();
  assert.equal(h.calls[0].path,'/api/watchlist/whitelist');
  assert.equal(h.calls[0].options.body.action,'update');
  assert.equal(h.calls[0].options.body.analysis,'新的分析');
});

test('failed save keeps the editor and a removal cancellation sends no mutation',async()=>{
  const h=setup();h.context.item=item;h.run('window.StockWatchlist.open(item,{whitelist:true})');
  h.context.api=async()=>{throw Error('保存暂不可用');};await h.submit();
  assert.equal(h.node('stock-dialog').open,true);assert.equal(h.form.elements.reason.value,item.reason);
  assert.match(h.node('stock-form-status').textContent,/保存暂不可用/);
  h.context.window.confirm=()=>false;await h.node('stock-delete').events.click();
  assert.equal(h.calls.length,0);assert.equal(h.node('stock-dialog').open,true);
});

test('confirmed whitelist removal calls only its own endpoint',async()=>{
  const h=setup();h.context.item=item;h.run('window.StockWatchlist.open(item,{whitelist:true})');
  await h.node('stock-delete').events.click();
  assert.equal(h.calls[0].path,'/api/watchlist/whitelist/US/AAPL');
  assert.equal(h.calls[0].options.method,'DELETE');
  assert.equal(h.node('stock-dialog').open,false);
});

test('whitelist buy action creates or adds to the currently selected portfolio without writing immediately',()=>{
  const h=setup();h.context.state.dashboard.stock_whitelist=[item];
  h.context.state.dashboard.portfolio={id:'default',name:'默认组合',positions:[]};
  h.run("window.StockWatchlist.setPart('whitelist')");
  let button=h.node('stock-whitelist-list').children[0].children[3].children[0];
  assert.equal(button.textContent,'建仓');button.events.click();
  assert.equal(h.calls[0].newPosition,item);assert.ok(!h.calls[0].options);
  const held={...item,quantity:10,average_cost:100};h.context.state.dashboard.portfolio.positions=[held];
  h.run('window.StockWatchlist.render(state.dashboard)');
  button=h.node('stock-whitelist-list').children[0].children[3].children[0];
  assert.equal(button.textContent,'加仓');button.events.click();
  assert.equal(h.calls[1].adjustPosition,held);assert.equal(h.calls[1].action,'buy');
  h.context.portfolioContext.id='other';button.events.click();
  assert.equal(h.calls.length,2);assert.match(h.toasts.at(-1)[0],/组合正在更新/);
});
