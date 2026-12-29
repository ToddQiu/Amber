const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function setup(){
  const decode=value=>String(value).replace(/&(?:amp|lt|gt|quot|#39);/g,token=>({'&amp;':'&','&lt;':'<','&gt;':'>','&quot;':'"','&#39;':"'"}[token]));
  const all=node=>[node,...node.children.flatMap(all)];
  const key=name=>name.slice(5).replace(/-([a-z])/g,(_,letter)=>letter.toUpperCase());
  function matchesPart(node,selector){
    const tag=selector.match(/^[\w-]+/)?.[0];if(tag&&node.tag!==tag)return false;
    const id=selector.match(/#([\w-]+)/)?.[1];if(id&&node.id!==id)return false;
    for(const [,name]of selector.matchAll(/\.([\w-]+)/g))if(!node.classList.contains(name))return false;
    for(const [,name,quote,value]of selector.matchAll(/\[([\w-]+)(?:=(['"]?)([^'"\]]*)\2)?\]/g)){
      const actual=name.startsWith('data-')?node.dataset[key(name)]:node[name];
      if(actual===undefined||(value!==undefined&&String(actual)!==value))return false;
    }
    return true;
  }
  function matches(node,selector){
    return selector.split(',').some(choice=>{
      const parts=choice.trim().split(/\s+/);if(!matchesPart(node,parts.pop()))return false;
      let parent=node.parentNode;
      while(parts.length){const part=parts.pop();while(parent&&!matchesPart(parent,part))parent=parent.parentNode;if(!parent)return false;parent=parent.parentNode;}
      return true;
    });
  }
  class Node{
    constructor(tag){Object.assign(this,{tag,children:[],dataset:{},events:{},style:{},_text:'',value:'',className:'',hidden:false,open:false,checked:false,disabled:false,selected:false,required:false,readOnly:false});
      this.classList={contains:name=>this.className.split(/\s+/).includes(name),add:(...names)=>{this.className=[...new Set([...this.className.split(/\s+/).filter(Boolean),...names])].join(' ');},
        remove:(...names)=>{this.className=this.className.split(/\s+/).filter(name=>!names.includes(name)).join(' ');},
        toggle:(name,force)=>{const enabled=force??!this.classList.contains(name);enabled?this.classList.add(name):this.classList.remove(name);return enabled;}};
    }
    append(...nodes){nodes.forEach(node=>{if(typeof node==='string'){const text=new Node('#text');text._text=node;node=text;}node.parentNode=this;this.children.push(node);});}
    prepend(...nodes){nodes.forEach(node=>node.parentNode=this);this.children.unshift(...nodes);}
    replaceChildren(...nodes){this.children.forEach(node=>node.parentNode=null);this.children=[];this._text='';this.append(...nodes);}
    set textContent(value){this._text=String(value??'');this.children=[];}
    get textContent(){return this._text+this.children.map(node=>node.textContent).join('');}
    set innerHTML(html){
      this.replaceChildren();const stack=[this];
      for(const token of String(html).match(/<!--[\s\S]*?-->|<\/?[^>]+>|[^<]+/g)||[]){
        if(token.startsWith('<!--'))continue;
        if(token.startsWith('</')){if(stack.length>1)stack.pop();continue;}
        if(token.startsWith('<')){
          const tag=token.match(/^<([\w-]+)/)?.[1];if(!tag)continue;const node=new Node(tag);
          for(const [,name,,quoted,unquoted]of token.slice(tag.length+1,-1).matchAll(/([\w-]+)(?:\s*=\s*(?:(["'])(.*?)\2|([^\s>]+)))?/g))node.setAttribute(name,decode(quoted??unquoted??''));
          stack.at(-1).append(node);
          if(!/\/$/.test(token.slice(0,-1))&&!['input','br','hr','img','meta','link','source','wbr'].includes(tag))stack.push(node);
        }else{const text=new Node('#text');text._text=decode(token);stack.at(-1).append(text);}
      }
      for(const select of this.querySelectorAll('select')){const options=select.querySelectorAll('option');select.value=(options.find(option=>option.selected)||options[0])?.value??'';}
      for(const textarea of this.querySelectorAll('textarea'))textarea.value=textarea.textContent;
    }
    setAttribute(name,value){if(name==='class')this.className=String(value);else if(name.startsWith('data-'))this.dataset[key(name)]=String(value);else this[name]=['checked','disabled','required','selected'].includes(name)?true:value;}
    getAttribute(name){return name==='class'?this.className:name.startsWith('data-')?this.dataset[key(name)]??null:this[name]??null;}
    removeAttribute(name){delete this[name];}
    addEventListener(name,fn){this.events[name]=fn;} focus(){this.focused=true;} showModal(){this.open=true;} close(){this.open=false;}
    querySelectorAll(selector){return all(this).slice(1).filter(node=>matches(node,selector));}
    querySelector(selector){return this.querySelectorAll(selector)[0]??null;}
    closest(selector){let node=this;while(node){if(matches(node,selector))return node;node=node.parentNode;}return null;}
    get elements(){return Object.fromEntries(all(this).filter(node=>node.name).map(node=>[node.name,node]));}
    get parentElement(){return this.parentNode??null;}
    reset(){for(const field of Object.values(this.elements)){field.value='';field.checked=false;}}
  }
  const body=new Node('body'),nodes=new Map(),listeners={},requests=[];
  const node=id=>{const found=all(body).find(item=>item.id===id);if(found)return found;if(!nodes.has(id)){const created=new Node(id.endsWith('open')?'button':'div');created.id=id;nodes.set(id,created);body.append(created);}return nodes.get(id);};
  class FormData{
    constructor(form){this.values=Object.values(form.elements).filter(field=>!field.disabled&&(!['checkbox','radio'].includes(field.type)||field.checked)).map(field=>[field.name,['checkbox','radio'].includes(field.type)?field.value||'on':field.value]);}
    get(name){return this.values.find(([key])=>key===name)?.[1]??null;}
    [Symbol.iterator](){return this.values[Symbol.iterator]();}
  }
  const context=vm.createContext({console,URL,URLSearchParams,AbortController,Date,setTimeout,clearTimeout,FormData,
    localStorage:{getItem(){return null;}},crypto:{randomUUID:()=> 'a'.repeat(32)},
    window:{setTimeout,clearTimeout,addEventListener(name,fn){listeners[name]=fn;}},
    document:{body,addEventListener(){},createElement:tag=>new Node(tag),createElementNS:(_,tag)=>new Node(tag),createTextNode:value=>{const text=new Node('#text');text.textContent=value;return text;},
      getElementById:node,querySelectorAll(selector){return [...new Set([body,...nodes.values()].flatMap(all))].filter(item=>matches(item,selector));},querySelector(selector){return this.querySelectorAll(selector)[0]??null;}},
    fetch:async(...args)=>{requests.push(args);throw Error('Unexpected network in a read-only UI test');}});
  const run=code=>vm.runInContext(code,context);
  run(fs.readFileSync('src/quant_news_monitor/ui/app.js','utf8'));
  run(fs.readFileSync('src/quant_news_monitor/ui/portfolio_trades.js','utf8'));
  const adjust=values=>{context.adjustForm={get:name=>Object.hasOwn(values,name)?values[name]:null};return run('buildPositionAdjustmentPayload(adjustForm)');};
  const newPosition=values=>{context.newForm={get:name=>Object.hasOwn(values,name)?values[name]:null};return run('buildNewPositionPayload(newForm)');};
  const installMarkup=id=>{const container=new Node('section');container.innerHTML=fs.readFileSync('src/quant_news_monitor/ui/index.html','utf8').match(new RegExp(`<dialog id="${id}"[\\s\\S]*?<\\/dialog>`))[0];body.append(container);return container;};
  const workspace=()=>{run(fs.readFileSync('src/quant_news_monitor/ui/research.js','utf8'));run(fs.readFileSync('src/quant_news_monitor/ui/portfolio_workspace.js','utf8'));};
  return {run,context,node,body,all,listeners,requests,adjust,newPosition,installMarkup,workspace};
}

const sellForm={market:'US',symbol:'MU',action:'sell',quantity:'2',execution_price:'110.5',fee:'1.5',extra_buy_fee:'0.5',
  trade_date:'2026-11-06',cost_fees_confirmed:'on',request_id:'b'.repeat(32),sell_reason:'达到目标价格',buy_reason:'盈利增长'};
const complete={realized_net_base:12.5,known_realized_net_base:12.5,sell_count:1,complete_count:1,incomplete_count:0,fees_base:1.5,fx_complete:true};
const portfolio=(id='book-a',records=[],summary=complete)=>({id,base_currency:'CNY',positions:[],trades:{records,summary}});

test('inline ledger displays actual trades and imported balances without requiring an investment plan',async()=>{
  const h=setup(),host=h.node('inline-ledger');
  h.context.book=portfolio('book-a',[{id:'buy-1',action:'buy',trade_type:'加仓',name:'Micron',market:'US',symbol:'MU',currency:'USD',quantity:2,execution_price:100,fee:0}]);
  h.context.details={portfolio_id:'book-a',trades:{...h.context.book.trades,initial_positions:[{id:'initial-1',action:'initial',name:'导入资产',market:'HK',symbol:'1357.HK',quantity:20000,average_cost:3,currency:'HKD',original_cost:2.9929,cost_currency:'CNY',recorded_at:'2026-11-26T14:00:00Z',source:'实际持仓截图'}]}};
  h.run("portfolioContext.id='book-a';window.PortfolioTrades.update(book);api=async()=>details");
  await h.run("window.PortfolioTrades.mount(document.getElementById('inline-ledger'))");
  assert.match(host.textContent,/交易记录/);assert.match(host.textContent,/加仓/);
  assert.match(host.textContent,/期初持仓导入/);assert.match(host.textContent,/导入资产/);
  assert.match(host.textContent,/实际成交日期和费用待补/);
  assert.equal(h.node('portfolio-trades-dialog').open,false);
  h.run('window.PortfolioTrades.unmount()');assert.equal(host.textContent,'');
});

test('inline ledger discards a delayed response after changing portfolio',async()=>{
  const h=setup(),host=h.node('inline-ledger');let resolve;
  h.context.load=()=>new Promise(done=>{resolve=done;});
  h.run("portfolioContext.id='book-a';api=load");
  const loading=h.run("window.PortfolioTrades.mount(document.getElementById('inline-ledger'))");
  h.run("portfolioContext.id='book-b'");h.listeners['portfolio-change']();
  resolve({portfolio_id:'book-a',trades:{records:[{id:'private',name:'前一组合记录',action:'sell'}]}});
  await loading;assert.doesNotMatch(host.textContent,/前一组合记录/);
});

test('ledger and template heading follow market names without changing saved trade names',()=>{
  const h=setup();
  h.context.book=portfolio('book-a',[
    {id:'cn',market:'CN',symbol:'601169.SS',name:'Bank of Beijing Co., Ltd.',currency:'CNY',action:'sell'},
    {id:'us',market:'US',symbol:'MU',name:'美光科技',currency:'USD',action:'sell'},
  ]);
  const original=JSON.stringify(h.context.book);
  h.run("state.dashboard={watchlist:[{market:'CN',symbol:'601169.SS',name:'北京银行'}]};portfolioContext.id='book-a';window.PortfolioTrades.update(book);window.PortfolioTrades.open()");
  const ledger=h.node('portfolio-trades-dialog');
  assert.match(ledger.textContent,/北京银行/);
  assert.match(ledger.textContent,/Micron Technology, Inc\./);
  assert.doesNotMatch(ledger.textContent,/Bank of Beijing|美光科技/);
  ledger.events.click({target:ledger.querySelector('[data-trade-template="cn"]')});
  assert.equal(h.node('portfolio-trade-manual-dialog').querySelector('h2').textContent,'北京银行 · 成交模板资料');
  assert.equal(JSON.stringify(h.context.book),original);
});

test('trade template fields edit the selected record without sending financial mutations',async()=>{
  const h=setup(),writes=[];
  h.context.book=portfolio('book-a',[{id:'trade-one',market:'US',symbol:'MU',name:'Micron',currency:'USD',action:'sell',trade_date:'2026-11-06',quantity:2,average_cost:100,execution_price:110,fee:0,extra_buy_fee:0,net_pnl:20,fee_complete:true}]);
  h.context.write=async(path,options)=>{writes.push({path,...options});return {};};
  h.run("portfolioContext.id='book-a';api=write;refreshDashboard=async()=>{};showToast=()=>{};window.PortfolioTrades.update(book);window.PortfolioTrades.open()");
  const ledger=h.node('portfolio-trades-dialog'),button=ledger.querySelector('[data-trade-template]');
  ledger.events.click({target:button});
  const dialog=h.node('portfolio-trade-manual-dialog'),form=dialog.querySelector('form');
  assert.equal(dialog.open,true);
  for(const [key,value] of Object.entries({account_name:'券商',trade_time:'15:00:01',opened_date:'2026-11-01',period_return_pct:'-2.5',period_return_basis:'11月1日至6日账单',quantity_calculation:'卖出两股'}))form.elements[key].value=value;
  await form.onsubmit({preventDefault(){}});
  assert.equal(writes.length,1);assert.equal(writes[0].body.action,'template_update');assert.equal(writes[0].body.portfolio_id,'book-a');assert.equal(writes[0].body.id,'trade-one');
  assert.equal(writes[0].body.quantity,undefined);assert.equal(writes[0].body.net_pnl,undefined);assert.equal(writes[0].body.trade_time,'15:00:01');assert.equal(dialog.open,false);
});

test('compact ledger loads trade detail only when opened and rejects a late response after switching books',async()=>{
  const {run,context,node,listeners}=setup();
  context.brief={...portfolio(),trades:{summary:complete,records:[],records_loaded:false}};
  const writes=[];let resolve;
  context.load=(path)=>{writes.push(path);return new Promise(done=>{resolve=done;});};
  run("portfolioContext.id='book-a';api=load;window.PortfolioTrades.update(brief)");
  assert.equal(writes.length,0);
  const pending=run('window.PortfolioTrades.open()');
  assert.deepEqual(writes,['/api/portfolio/details']);
  run("portfolioContext.id='book-b'");listeners['portfolio-change']();
  resolve({portfolio_id:'book-a',trades:{summary:complete,records:[{id:'old',name:'旧组合私有记录',action:'sell'}]}});
  await pending;
  assert.equal(node('portfolio-trades-dialog').open,false);
  assert.doesNotMatch(node('portfolio-trades-dialog').textContent,/旧组合私有记录/);
});

test('adjustment payload preserves trade identity, explicit zero fees and a stable retry request id',()=>{
  const {adjust}=setup();
  const payload=adjust(sellForm),again=adjust(sellForm);
  for(const [name,value]of Object.entries({market:'US',symbol:'MU',action:'sell',quantity:2,execution_price:110.5,fee:1.5,extra_buy_fee:0.5,trade_date:'2026-11-06',request_id:sellForm.request_id}))assert.equal(payload[name],value,name);
  assert.equal(payload.cost_fees_confirmed,true);
  assert.equal(again.request_id,payload.request_id);
  const buy=adjust({...sellForm,action:'buy',cost_fees_confirmed:null,fee:'0',extra_buy_fee:'0'});
  assert.equal(buy.action,'buy');assert.equal(buy.fee,0);assert.equal(buy.extra_buy_fee,0);
});

test('new position submits a trimmed manual entry plan alongside the existing quantity and cost',()=>{
  const {newPosition}=setup();
  const values={market:'US',symbol:'MU',name:'Micron',quantity:'5',average_cost:'88.5',currency:'USD',fund_type:'',cost_currency:'',cost_fx_rate:'',cost_fx_date:'',entry_analysis:'  盈利增长\n估值合理  ',buy_reason:'  看好存储周期  '};
  const payload=newPosition(values);
  for(const [key,value]of Object.entries({market:'US',symbol:'MU',quantity:5,average_cost:88.5,currency:'USD'}))assert.equal(payload[key],value,key);
  assert.equal(payload.plan.entry_analysis,'盈利增长\n估值合理');assert.equal(payload.plan.buy_reason,'看好存储周期');
  assert.equal(newPosition({...values,entry_analysis:''}).plan.entry_analysis,'','analysis is optional');
  for(const buy_reason of ['', ' \n ', null, '理'.repeat(2001)])assert.throws(()=>newPosition({...values,buy_reason}),undefined,'a missing or oversized reason cannot be saved');
  assert.throws(()=>newPosition({...values,entry_analysis:'析'.repeat(2001)}));
  assert.equal(newPosition({...values,buy_reason:'理'.repeat(2000)}).plan.buy_reason.length,2000);
});

test('new opening requires actual date and known fee, while recording an existing balance sends no trade',()=>{
  const {newPosition}=setup();
  const values={market:'US',symbol:'MU',quantity:'5',average_cost:'88.5',currency:'USD',buy_reason:'看好存储周期',
    registration_mode:'opening',opening_date:'2026-11-09',opening_fee:'0',request_id:'opening-1'};
  assert.deepEqual(JSON.parse(JSON.stringify(newPosition(values).opening_trade)),{trade_date:'2026-11-09',fee:0,request_id:'opening-1'});
  assert.equal(newPosition({...values,registration_mode:'balance'}).opening_trade,undefined);
  for(const changes of [{opening_fee:''},{opening_fee:'-1'},{opening_date:''}])assert.throws(()=>newPosition({...values,...changes}));
});

test('adjustment reasons follow the action, are trimmed and reject blank or oversized user text',()=>{
  const {adjust}=setup();
  for(const [action,analysis,reason,opposite]of [['buy','entry_analysis','buy_reason','sell_reason'],['sell','exit_analysis','sell_reason','buy_reason']]){
    const input={...sellForm,action,[analysis]:'  当时的分析\n风险可控  ',[reason]:'  调整仓位  '};
    const payload=adjust(input);
    assert.equal(payload[analysis],'当时的分析\n风险可控');assert.equal(payload[reason],'调整仓位');
    assert.equal(payload[opposite],undefined,'the other action draft is not submitted');
    assert.equal(adjust({...input,[analysis]:''})[analysis],'','analysis is optional');
    for(const value of ['', ' \n ', null, '理'.repeat(2001)])assert.throws(()=>adjust({...input,[reason]:value}),undefined,`${action} invalid reason`);
    assert.throws(()=>adjust({...input,[analysis]:'析'.repeat(2001)}));
  }
});

test('switching buy and sell disables the other rationale while keeping both drafts',()=>{
  const {run,context,node,installMarkup}=setup();installMarkup('position-adjust-dialog');
  const form=node('position-adjust-form'),fields=form.elements;
  for(const name of ['entry_analysis','buy_reason','exit_analysis','sell_reason'])assert.ok(fields[name],name);
  Object.assign(form.dataset,{quantity:'10'});fields.market.value='US';
  for(const [name,value]of Object.entries({quantity:'2',execution_price:'110.5',fee:'0',extra_buy_fee:'0',trade_date:'2026-11-06',entry_analysis:'买前分析',buy_reason:'买入草稿',exit_analysis:'卖前分析',sell_reason:'卖出草稿'}))fields[name].value=value;
  fields.cost_fees_confirmed.checked=true;context.formElement=form;
  for(const action of ['buy','sell','buy']){
    run(`setPositionAction('${action}')`);
    const active=action==='buy'?['entry_analysis','buy_reason']:['exit_analysis','sell_reason'];
    const inactive=action==='buy'?['exit_analysis','sell_reason']:['entry_analysis','buy_reason'];
    for(const name of active)assert.equal(fields[name].disabled,false,`${action} ${name} enabled`);
    for(const name of inactive){assert.equal(fields[name].disabled,true,`${action} ${name} disabled`);assert.equal(fields[name].required,false,`${action} inactive field cannot block submission`);}
    assert.equal(fields[active[1]].required,true);assert.equal(fields[active[0]].required,false);
    const payload=run('buildPositionAdjustmentPayload(new FormData(formElement))');
    assert.equal(payload[active[1]],action==='buy'?'买入草稿':'卖出草稿');
    assert.equal(payload[inactive[1]],undefined);
  }
  assert.equal(fields.buy_reason.value,'买入草稿');assert.equal(fields.sell_reason.value,'卖出草稿');
});

test('blank, unknown, non-finite and negative sale fees are never coerced to zero',()=>{
  const {adjust}=setup();
  for(const fee of ['', ' ', null, undefined, 'NaN', 'Infinity', '1e309', '-0.01']){
    assert.throws(()=>adjust({...sellForm,fee}),undefined,`fee ${String(fee)}`);
  }
  for(const cost_fees_confirmed of ['',null,false,'off'])assert.throws(()=>adjust({...sellForm,cost_fees_confirmed}),undefined,'unconfirmed cost/fees');
  assert.equal(adjust({...sellForm,cost_fees_confirmed:true,fee:'0'}).fee,0);
});

test('realized summary shows a complete amount, including genuine zero, only when its basis is complete',()=>{
  const {run,context,node}=setup();context.portfolio=portfolio();
  run('window.PortfolioTrades.update(portfolio)');
  assert.equal(node('portfolio-realized-pnl').textContent,'+¥12.50');
  context.portfolio=portfolio('book-a',[],{...complete,realized_net_base:0,known_realized_net_base:0});
  run('window.PortfolioTrades.update(portfolio)');
  assert.equal(node('portfolio-realized-pnl').textContent,'¥0.00');
  assert.doesNotMatch(node('portfolio-realized-pnl').textContent,/--/);
  context.portfolio=portfolio('book-a',[],{...complete,realized_net_base:null,known_realized_net_base:12.5,sell_count:2,incomplete_count:1});
  run('window.PortfolioTrades.update(portfolio)');
  assert.equal(node('portfolio-realized-pnl').textContent,'--');
  assert.match(node('portfolio-realized-status').textContent,/费用|成本|待核|不完整/);
  context.portfolio=portfolio('book-a',[],{...complete,realized_net_base:null,known_realized_net_base:12.5,fx_complete:false});
  run('window.PortfolioTrades.update(portfolio)');
  assert.equal(node('portfolio-realized-pnl').textContent,'--');
  assert.match(node('portfolio-realized-status').textContent,/汇率|换汇|折合|折算/);
});

test('trade ledger keeps original-currency net amounts and reference conversions distinct from buys and incomplete sales',()=>{
  const {run,context,node}=setup();
  const common={origin:'manual',market:'US',symbol:'MU',name:'Micron',currency:'USD',quantity:2,average_cost:100,execution_price:110,trade_date:'2026-11-06',recorded_at:'2026-11-06T01:00:00Z'};
  const records=[{...common,id:'sale-complete',action:'sell',gross_amount:220,cost_amount:200,fee:1,extra_buy_fee:1,net_pnl:18,net_pnl_base:126,fee_complete:true},
    {...common,id:'buy-only',action:'buy',symbol:'BUYONLY',name:'BuyOnly',gross_amount:220,fee:1,extra_buy_fee:0,net_pnl:null,net_pnl_base:null,fee_complete:true},
    {...common,id:'sale-incomplete',action:'sell',symbol:'UNKNOWN',name:'UnknownFees',gross_amount:220,cost_amount:200,fee:null,extra_buy_fee:null,net_pnl:null,net_pnl_base:null,fee_complete:false}];
  context.portfolio=portfolio('book-a',records,{...complete,realized_net_base:null,sell_count:2,incomplete_count:1});
  run('window.PortfolioTrades.update(portfolio);window.PortfolioTrades.open()');
  const dialog=node('portfolio-trades-dialog');assert.equal(dialog.open,true);
  const rows=dialog.querySelectorAll('tr');
  const sale=rows.find(row=>row.textContent.includes('Micron'));
  assert.ok(sale,'sale record appears');assert.match(sale.textContent,/\+\$18\.00参考折合/);assert.match(sale.textContent,/\+¥126\.00/);
  assert.match(sale.textContent,/USD|美元|\$/);assert.match(sale.textContent,/CNY|人民币|¥/);
  const buy=rows.find(row=>row.querySelector('.trade-record-id')?.textContent==='编号 buy-only');
  assert.ok(buy,'buy record appears');assert.match(buy.textContent,/买入/);assert.match(buy.textContent,/不适用|不计|--|—/);
  const unknown=rows.find(row=>row.querySelector('.trade-record-id')?.textContent==='编号 sale-incomplete');
  assert.ok(unknown,'incomplete sale record appears');assert.match(unknown.textContent,/待核|待补|缺|未知|未确认|未核对/);
});

test('ledger shows frozen buy and sell rationale as text after the holding has been closed',()=>{
  const {run,context,node}=setup();
  const rationale={entry_analysis:'当时分析：<img src=x onerror=alert(1)>',buy_reason:'盈利改善 & 合理估值',exit_analysis:'催化兑现，重新评估',sell_reason:'目标达成，全部清仓'};
  context.portfolio=portfolio('book-a',[{id:'closed-sale',action:'sell',closed:true,market:'US',symbol:'MU',name:'Micron',currency:'USD',trade_date:'2026-11-06',quantity:1,average_cost:100,execution_price:110,fee:1,extra_buy_fee:0,fee_complete:true,net_pnl:9,...rationale}]);
  run('window.PortfolioTrades.update(portfolio);window.PortfolioTrades.open()');
  const dialog=node('portfolio-trades-dialog'),details=dialog.querySelector('details');
  assert.ok(details,'the trade has a local expandable rationale');
  for(const value of Object.values(rationale))assert.ok(details.textContent.includes(value),value);
  assert.equal(dialog.querySelectorAll('img').length,0,'user analysis cannot become executable markup');
  assert.equal(context.portfolio.positions.length,0,'the record is readable with no active holding');
});

test('portfolio change closes old ledger dialogs and discards records before another account is shown',()=>{
  const {run,context,node,listeners}=setup();
  context.portfolio=portfolio('book-a',[{id:'private-a',action:'sell',trade_date:'2026-11-06',market:'US',symbol:'PRIVATE_A',name:'Private A',currency:'USD',quantity:1,average_cost:10,execution_price:20,fee:1,extra_buy_fee:0,net_pnl:9,net_pnl_base:63,fee_complete:true}]);
  run('window.PortfolioTrades.update(portfolio);window.PortfolioTrades.open()');
  assert.match(node('portfolio-trades-dialog').textContent,/PRIVATE_A|Private A/);
  assert.equal(typeof listeners['portfolio-change'],'function');listeners['portfolio-change']();
  assert.equal(node('portfolio-trades-dialog').open,false);
  context.portfolio=portfolio('book-b',[],{...complete,realized_net_base:0,known_realized_net_base:0,sell_count:0,complete_count:0});
  run('window.PortfolioTrades.update(portfolio);window.PortfolioTrades.open()');
  assert.doesNotMatch(node('portfolio-trades-dialog').textContent,/PRIVATE_A|Private A/);
});

test('manual history form asks for explicit date, original currency, costs and fees without mutating holdings on open',()=>{
  const {run,context,node,requests}=setup();context.portfolio=portfolio();
  run('window.PortfolioTrades.update(portfolio);window.PortfolioTrades.openManual()');
  assert.equal(node('portfolio-trade-manual-dialog').open,true);
  const fields=node('portfolio-trade-manual-form').elements;
  for(const name of ['trade_date','market','symbol','currency','quantity','average_cost','execution_price','fee','extra_buy_fee','cost_fees_confirmed','entry_analysis','buy_reason','exit_analysis','sell_reason'])assert.ok(fields[name],name);
  assert.equal(fields.sell_reason.required,true);assert.equal(fields.buy_reason.required,false,'unknown historical buy rationale may remain unrecorded');
  assert.equal(fields.fee.value,'','unknown sale fees are left blank for explicit entry');
  assert.equal(requests.length,0,'opening a historical record form does not adjust current positions');
});

test('completing fees locks the original trade and retries the same record rather than creating another sale',async()=>{
  const {run,context,node}=setup(),writes=[];
  context.portfolio=portfolio();context.record={id:'old-sale',market:'US',symbol:'MU',name:'Micron',currency:'USD',trade_date:'2026-10-30',quantity:2,average_cost:100,execution_price:110,fee:null,extra_buy_fee:null,closed:true,entry_analysis:'买前分析',buy_reason:'周期回升',exit_analysis:'卖前分析',sell_reason:'达到目标'};
  context.write=async(path,options)=>{writes.push({path,...options});if(writes.length===1)throw Error('temporary save error');return {};};
  run("portfolioContext.id='book-a';api=write;refreshDashboard=async()=>{};showToast=()=>{};window.PortfolioTrades.update(portfolio);window.PortfolioTrades.openManual(record)");
  const dialog=node('portfolio-trade-manual-dialog'),form=node('portfolio-trade-manual-form'),fields=form.elements;
  for(const name of ['market','currency','symbol','trade_date','quantity','average_cost','execution_price','closed'])assert.equal(fields[name].disabled,true,name);
  for(const name of ['entry_analysis','buy_reason','exit_analysis','sell_reason']){
    assert.ok(fields[name],name);assert.equal(fields[name].readOnly,true,`${name} is frozen during fees completion`);
    assert.equal(fields[name].value,context.record[name]);fields[name].value='attempted metadata rewrite';
  }
  assert.equal(fields.closed.checked,true,'fee completion preserves the frozen closed marker');
  assert.equal(fields.fee.value,'');fields.fee.value='1.5';fields.extra_buy_fee.value='0.5';fields.cost_fees_confirmed.checked=true;
  const submit=()=>form.events.submit({preventDefault(){},currentTarget:form});
  await submit();assert.equal(dialog.open,true,'failed write retains the cost/fees form');
  await submit();assert.equal(dialog.open,false);
  assert.equal(writes.length,2);
  for(const write of writes){assert.equal(write.path,'/api/portfolio/trades');assert.equal(write.body.action,'complete_fees');assert.equal(write.body.id,'old-sale');assert.equal(write.body.portfolio_id,'book-a');assert.equal(write.body.cost_fees_confirmed,true);assert.equal(write.body.symbol,undefined,'frozen trade fields are not resubmitted as a new sale');for(const name of ['entry_analysis','buy_reason','exit_analysis','sell_reason'])assert.equal(write.body[name],undefined,'fees completion never resubmits frozen rationale');}
  assert.equal(writes[0].body.request_id,writes[1].body.request_id);
});

test('new historical sale submits the backend sell contract, original currency and closed flag with a stable retry id',async()=>{
  for(const closed of [false,true]){
    const {run,context,node}=setup(),writes=[];
    const originalPositions=[{market:'US',symbol:'MU',quantity:9,average_cost:88}];
    context.portfolio={...portfolio(),positions:originalPositions};
    context.write=async(path,options)=>{writes.push({path,...options});if(writes.length===1)throw Error('temporary save error');return {};};
    run("portfolioContext.id='book-a';api=write;refreshDashboard=async()=>{};showToast=()=>{};window.PortfolioTrades.update(portfolio);window.PortfolioTrades.openManual()");
    const dialog=node('portfolio-trade-manual-dialog'),form=node('portfolio-trade-manual-form'),fields=form.elements;
    assert.equal(fields.closed.checked,false,'a new manual record is not premarked as a final closing sale');
    assert.equal(fields.currency.disabled,true,'the original currency follows market instead of arbitrary relabeling');
    assert.equal(fields.currency.value,'USD');fields.market.value='HK';fields.market.events.change();
    assert.equal(fields.currency.value,'HKD','changing the market updates its locked original currency');
    for(const [name,value]of Object.entries({symbol:'0700.HK',name:'Manual holding',trade_date:'2026-10-30',quantity:'3',average_cost:'200',execution_price:'220',fee:'1.5',extra_buy_fee:'0.5',note:'statement checked',entry_analysis:' 买入分析 ',buy_reason:' 买入理由 ',exit_analysis:' 卖出分析 ',sell_reason:' 卖出理由 '})){assert.ok(fields[name],name);fields[name].value=value;}
    fields.cost_fees_confirmed.checked=true;fields.closed.checked=closed;
    const submit=()=>form.events.submit({preventDefault(){},currentTarget:form});
    await submit();assert.equal(dialog.open,true,'failed history save keeps the entered statement details');
    assert.equal(fields.trade_date.value,'2026-10-30');await submit();assert.equal(dialog.open,false);
    assert.equal(writes.length,2);
    for(const write of writes){
      assert.equal(write.path,'/api/portfolio/trades');
      for(const [name,value]of Object.entries({action:'sell',portfolio_id:'book-a',market:'HK',symbol:'0700.HK',currency:'HKD',trade_date:'2026-10-30',quantity:'3',average_cost:'200',execution_price:'220',fee:'1.5',extra_buy_fee:'0.5',cost_fees_confirmed:true,closed}))assert.equal(write.body[name],value,name);
      assert.equal(typeof write.body.closed,'boolean');assert.ok(write.body.request_id);
      for(const [name,value]of Object.entries({entry_analysis:'买入分析',buy_reason:'买入理由',exit_analysis:'卖出分析',sell_reason:'卖出理由'}))assert.equal(write.body[name],value,name);
    }
    assert.equal(writes[0].body.request_id,writes[1].body.request_id);
    assert.deepEqual(context.portfolio.positions,[{market:'US',symbol:'MU',quantity:9,average_cost:88}]);
  }
});

test('manual sale rejects whitespace reasons but can preserve unknown historical buy rationale as absent',async()=>{
  const {run,context,node}=setup(),writes=[];
  context.portfolio=portfolio();context.write=async(path,options)=>{writes.push({path,...options});return {};};
  run("portfolioContext.id='book-a';api=write;refreshDashboard=async()=>{};showToast=()=>{};window.PortfolioTrades.update(portfolio);window.PortfolioTrades.openManual()");
  const form=node('portfolio-trade-manual-form'),fields=form.elements;
  for(const name of ['entry_analysis','buy_reason','exit_analysis','sell_reason'])assert.ok(fields[name],name);
  for(const [name,value]of Object.entries({symbol:'MU',trade_date:'2026-10-30',quantity:'1',average_cost:'100',execution_price:'110',fee:'0',extra_buy_fee:'0',sell_reason:' \n '}))fields[name].value=value;
  fields.cost_fees_confirmed.checked=true;
  const submit=()=>form.events.submit({preventDefault(){},currentTarget:form});
  await submit();assert.equal(writes.length,0,'invalid reasons do not produce an API write');assert.equal(node('portfolio-trade-manual-dialog').open,true);
  fields.sell_reason.value='清仓复盘';await submit();assert.equal(writes.length,1);
  assert.equal(writes[0].body.buy_reason,undefined,'unknown historical buy reasons are not submitted as an invalid empty explicit reason');
  assert.equal(writes[0].body.sell_reason,'清仓复盘');
});

test('holding details distinguish personal buy analysis and reason from live system action',()=>{
  const {run,context,body,workspace}=setup();workspace();
  context.holding={market:'US',symbol:'MU',name:'Micron',currency:'USD',price:110,average_cost:100,plan:{entry_analysis:'我的买前分析 <b>原文</b>',buy_reason:'我的周期判断'},workspace:{cards:[]},analysis:{action:'继续观察',reason:'系统消息变化'}};
  run('window.PortfolioWorkspace.showDetails(holding)');
  const dialog=body.querySelector('.pw-details-dialog');
  assert.ok(dialog?.open);
  for(const text of ['我的买前分析 <b>原文</b>','我的周期判断','系统消息变化'])assert.ok(dialog.textContent.includes(text),text);
  assert.equal(dialog.querySelectorAll('b').length,0,'manual holding analysis is rendered as plain text');
});

test('editing personal entry notes saves them only to the selected holding plan',async()=>{
  const {run,context,body,workspace}=setup(),writes=[];workspace();
  context.holding={market:'US',symbol:'MU',name:'Micron',currency:'USD',plan:{entry_analysis:'旧分析',buy_reason:'旧原因'},workspace:{cards:[]}};
  context.write=async(path,options)=>{writes.push({path,...options});return {};};
  run("portfolioContext.id='book-a';api=write;refreshDashboard=async()=>{};showToast=()=>{};window.PortfolioWorkspace.editPlan(holding)");
  const dialog=body.querySelector('.pw-plan-dialog'),form=dialog.querySelector('form'),fields=form.elements;
  assert.ok(fields.entry_analysis);assert.ok(fields.buy_reason);assert.equal(fields.entry_analysis.value,'旧分析');assert.equal(fields.buy_reason.value,'旧原因');
  fields.entry_analysis.value='新的人工分析';fields.buy_reason.value='新的买入原因';
  await form.onsubmit({preventDefault(){},currentTarget:form,submitter:{disabled:false}});
  assert.equal(writes.length,1);assert.equal(writes[0].path,'/api/portfolio/plan');assert.equal(writes[0].body.portfolio_id,'book-a');
  assert.equal(writes[0].body.plan.entry_analysis,'新的人工分析');assert.equal(writes[0].body.plan.buy_reason,'新的买入原因');
  assert.equal(writes[0].body.symbol,'MU');assert.equal(dialog.open,false);
});

test('editing an old holding without recorded buy rationale does not manufacture an empty explicit reason',async()=>{
  const {run,context,body,workspace}=setup(),writes=[];workspace();
  context.holding={market:'US',symbol:'MU',name:'Micron',currency:'USD',plan:{},workspace:{cards:[]}};
  context.write=async(path,options)=>{writes.push({path,...options});return {};};
  run("portfolioContext.id='book-a';api=write;refreshDashboard=async()=>{};showToast=()=>{};window.PortfolioWorkspace.editPlan(holding)");
  const dialog=body.querySelector('.pw-plan-dialog'),form=dialog.querySelector('form'),fields=form.elements;
  assert.ok(fields.buy_reason);assert.equal(fields.buy_reason.required,false);fields.usage.value='长期核心';
  await form.onsubmit({preventDefault(){},currentTarget:form,submitter:{disabled:false}});
  assert.equal(writes.length,1);assert.equal(writes[0].body.plan.buy_reason,undefined);assert.equal(writes[0].body.plan.usage,'长期核心');
});

test('trade ledger renders rolled-cost sells as excluded from realized P&L and toggles via API',async()=>{
  const {run,context,node}=setup(),writes=[];
  context.write=async(path,options)=>{writes.push({path,...options});return {};};
  run("portfolioContext.id='book-a';api=write;refreshDashboard=async()=>{};showToast=()=>{};");
  context.book={
    id:'book-a', base_currency:'CNY',
    trades:{
      summary:{realized_net_base:4586.87,fees_base:8.4,sell_count:13,excluded_sell_count:1,incomplete_count:0,fx_complete:true,realized_return_pct:4.2},
      records:[
        {id:'mp-sell',action:'sell',trade_type:'清仓',trade_date:'2026-12-23',recorded_at:'2026-12-23T10:40:00Z',market:'US',symbol:'MP',name:'MP Materials',currency:'USD',quantity:67,execution_price:42.6,average_cost:61.75,gross_amount:2854.2,cost_amount:4137.25,fee:1.2,extra_buy_fee:0,net_pnl:-1284.25,net_pnl_base:-8570,fee_complete:true,closed:true,exclude_from_realized:true},
      ],
    },
  };
  run('window.PortfolioTrades.update(book);window.PortfolioTrades.open();');
  const dialog=node('portfolio-trades-dialog');
  assert.match(dialog.textContent,/已并入持仓成本/);
  assert.match(dialog.textContent,/恢复计入已实现/);
  assert.match(dialog.textContent,/另1笔并入成本/);
  assert.match(node('portfolio-realized-status').textContent,/另 1 笔并入成本/);
  const btn=dialog.querySelector('[data-toggle-realized="mp-sell"]');
  assert.ok(btn);
  await dialog.events.click({target:btn});
  await new Promise(r=>setImmediate(r));
  assert.equal(writes.length,1);
  assert.equal(writes[0].path,'/api/portfolio/trades');
  assert.deepEqual({...writes[0].body},{action:'toggle_realized',id:'mp-sell',portfolio_id:'book-a',exclude_from_realized:false});
});
