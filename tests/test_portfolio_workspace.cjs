const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
function setup(){
  const descendants=node=>node.children.flatMap(child=>[child,...descendants(child)]);
  const dataKey=name=>name.slice(5).replace(/-([a-z])/g,(_,letter)=>letter.toUpperCase());
  function matchesPart(node,selector){
    const tag=selector.match(/^[a-z][a-z0-9-]*/i)?.[0];
    if(tag&&node.tag!==tag)return false;
    const id=selector.match(/#([\w-]+)/)?.[1];
    if(id&&node.id!==id)return false;
    for(const [,name]of selector.matchAll(/\.([\w-]+)/g))if(!node.classList.contains(name))return false;
    for(const [,name,quote,value]of selector.matchAll(/\[([\w-]+)(?:=(['"]?)([^'"\]]*)\2)?\]/g)){
      const actual=name.startsWith('data-')?node.dataset[dataKey(name)]:node[name];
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
  class Node {
    constructor(tag,className='',textContent=''){
      Object.assign(this,{tag,className,textContent,children:[],dataset:{},events:{},value:'',isConnected:true});
      this.classList={contains:name=>this.className.split(/\s+/).includes(name),
        add:(...names)=>{this.className=[...new Set([...this.className.split(/\s+/).filter(Boolean),...names])].join(' ');},
        remove:(...names)=>{this.className=this.className.split(/\s+/).filter(name=>!names.includes(name)).join(' ');},
        toggle:(name,force)=>{const enabled=force??!this.classList.contains(name);enabled?this.classList.add(name):this.classList.remove(name);return enabled;}};
    }
    append(...nodes){nodes.forEach(node=>{node.parentNode=this;this.children.push(node);});}
    prepend(...nodes){nodes.forEach(node=>node.parentNode=this);this.children.unshift(...nodes);}
    replaceChildren(...nodes){this.children.forEach(node=>node.parentNode=null);this.children=[];this.append(...nodes);}
    setAttribute(name,value){this[name]=String(value);if(name.startsWith('data-'))this.dataset[dataKey(name)]=String(value);}
    getAttribute(name){return name.startsWith('data-')?this.dataset[dataKey(name)]??null:this[name]??null;}
    removeAttribute(name){delete this[name];if(name.startsWith('data-'))delete this.dataset[dataKey(name)];}
    addEventListener(name,fn){this.events[name]=fn;} focus(){this.focused=true;} showModal(){this.open=true;} close(){this.open=false;}
    get elements(){return Object.fromEntries(all(this).filter(n=>n.name).map(n=>[n.name,n]));}
    querySelectorAll(selector){return descendants(this).filter(node=>matches(node,selector));}
    querySelector(selector){return this.querySelectorAll(selector)[0]??null;}
    closest(selector){let node=this;while(node){if(matches(node,selector))return node;node=node.parentNode;}return null;}
  }
  const all=n=>[n,...n.children.flatMap(all)], nodes=new Map(), nav=[];
  const el=(...args)=>new Node(...args),body=el('body');
  const roots=()=>[...new Set([body,...nodes.values()])];
  const listeners={};
  const context=vm.createContext({console,URL,URLSearchParams,setTimeout,clearTimeout,Date,
    el,uiIcon:name=>{const node=el('svg','ui-icon');node.dataset.icon=name;return node;},document:{body,addEventListener(){},querySelectorAll(selector){return [...new Set(roots().flatMap(all))].filter(node=>matches(node,selector));},
      querySelector(selector){return this.querySelectorAll(selector)[0]??null;},
      getElementById(id){const found=all(body).find(node=>node.id===id);if(found)return found;if(!nodes.has(id)){const node=el('div');node.id=id;nodes.set(id,node);}return nodes.get(id);}},
    window:{addEventListener(name,fn){listeners[name]=fn;}},state:{portfolioDeletePending:false},portfolioContext:{id:'default'},
    instrumentName:r=>r.name,instrumentBriefNode:()=>el('span'),updateInstrumentBrief(){},setView:view=>nav.push(view),
    formatPortfolioUnitPrice:(v,c)=>v==null?'--':`${v.toFixed(2)} ${c}`,showToast(){},refreshDashboard:async()=>{},openPositionRisk(){}});
  const run=code=>vm.runInContext(code,context);
  run(fs.readFileSync('src/quant_news_monitor/ui/research.js','utf8'));
  run(fs.readFileSync('src/quant_news_monitor/ui/portfolio_workspace.js','utf8'));
  return {run,context,all,body,nav,el,nodes,listeners};
}
const holding={market:'US',symbol:'MU',name:'Micron',currency:'USD',price:100,average_cost:80,quote_status:'live',
  risk_settings:{take_profit_pct:25,stop_loss_pct:10},plan:{currency:'USD',valuation_low:90,valuation_high:110,usage:'核心',opened_date:'2026-01-02',valuation_basis:'盈利假设'},
  workspace:{sector:'半导体',pe:{value:25,basis:'TTM',as_of:'2026-11-01'},cards:[]},analysis:{action:'继续观察',reason:'样本判断'}};

const panel=(root,name)=>[root,...root.querySelectorAll('.pw-panel')].find(node=>node.dataset.pwPanel===name);
const text=root=>[root,...root.querySelectorAll('*')].map(node=>node.textContent).join(' ');

test('DSA setup shows missing key, then enables analysis when local credentials are available', async()=>{
  const {run,context,nav}=setup();
  context.state.currentView='portfolio';
  context.state.dashboard={portfolio:{id:'default',positions:[holding]},
    settings:{analysis_mode:'rules',api_credential:{configured:false}}};
  context.portfolioContext.detail=true;
  const calls=[];
  context.api=async(_,options)=>{calls.push(options?.method || 'GET');return {portfolio_id:'default',items:{}};};
  run("window.PortfolioWorkspace.setMode('research')");
  await new Promise(resolve=>setImmediate(resolve));
  const node=id=>context.document.getElementById(id);
  assert.equal(node('pw-ai-config').hidden,false);
  assert.match(node('pw-ai-config-status').textContent,/填写所选服务商的 API Key/);
  node('pw-ai-config-settings').events.click();
  assert.deepEqual(nav,['settings']);
  assert.equal(node('analysis-key-input').focused,true);
  assert.deepEqual(calls,['GET']);
  context.state.dashboard.settings.api_credential.configured=true;
  run('window.PortfolioWorkspace.syncAnalysis()');
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(node('pw-ai-config-status').textContent,/新分析使用 DSA 方法/);
  assert.equal(node('pw-ai-config-settings').hidden,true);
  assert.equal(node('pw-ai-config').hidden,true);
  assert.deepEqual(calls,['GET','POST']);
});

test('PDF export requests new analysis for the selected holding or portfolio', async()=>{
  const {run,context}=setup();
  context.holding=holding;
  context.state.currentView='portfolio';
  context.state.dashboard={portfolio:{id:'default',positions:[holding]},
    settings:{api_credential:{configured:true}}};
  context.portfolioContext.detail=true;
  context.formatDate=value=>value;
  const generated_at='2026-11-09T08:00:00Z';
  context.api=async()=>({portfolio_id:'default',items:{'US:MU':{status:'ready',analysis:{summary:'已生成',generated_at}}}});
  const requests=[];
  context.fetch=async (path,options)=>{requests.push({url:new URL(path,'http://localhost'),options});return {ok:true};};
  const downloads=[];
  context.downloadAttachment=async(_,name)=>{downloads.push(name);};
  run("window.PortfolioWorkspace.setMode('research')");
  const button=run('window.PortfolioWorkspace.render(holding)').querySelector('[data-analysis-export]');
  const portfolioButton=context.document.getElementById('pw-export-portfolio-analysis');
  assert.equal(button.disabled,false);
  assert.equal(portfolioButton.disabled,false);
  context.document.body.append(button);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(button.disabled,false);
  button.events.click({stopPropagation(){}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests[0].url.pathname,'/api/portfolio/instrument-analysis.pdf');
  assert.equal(requests[0].options.method,'POST');
  assert.deepEqual(JSON.parse(requests[0].options.body),{portfolio_id:'default',target:'US:MU'});
  assert.deepEqual(downloads,['STock-个股AI分析.pdf']);
  assert.equal(portfolioButton.disabled,false);
  portfolioButton.events.click({currentTarget:portfolioButton});
  assert.equal(portfolioButton.disabled,true);
  await new Promise(resolve=>setImmediate(resolve));
  portfolioButton.events.click({currentTarget:portfolioButton});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.length,3);
  for(const {url,options} of requests.slice(1)){
    assert.equal(url.pathname,'/api/portfolio/instrument-analysis/portfolio.pdf');
    assert.equal(options.method,'POST');
    assert.deepEqual(JSON.parse(options.body),{portfolio_id:'default'});
  }
  assert.deepEqual(downloads.slice(1),['STock-全组合AI分析.pdf','STock-全组合AI分析.pdf']);
  run("window.PortfolioWorkspace.setMode('holdings')");
  assert.equal(portfolioButton.hidden,true);
});

test('holding row PDF shortcut works outside research and stays busy across row replacement',async()=>{
  const {run,context,body}=setup();context.holding=holding;
  context.state.currentView='portfolio';context.portfolioContext.detail=true;
  context.state.dashboard={portfolio:{id:'default',positions:[holding]},settings:{api_credential:{configured:true}}};
  const requests=[],downloads=[];let finish;
  context.fetch=(url,options)=>{requests.push({url,options});return new Promise(resolve=>{finish=()=>resolve({ok:true});});};
  context.downloadAttachment=async(_,name)=>downloads.push(name);
  context.portfolioContext.switching=true;
  const button=run('window.PortfolioWorkspace.analysisExportButton(holding)');body.append(button);
  assert.equal(button.disabled,true);
  context.portfolioContext.switching=false;run('window.PortfolioWorkspace.syncAnalysis()');
  assert.equal(run('window.PortfolioWorkspace.getMode()'),'holdings');assert.equal(button.disabled,false);
  button.events.click({stopPropagation(){}});
  assert.equal(button.getAttribute('aria-busy'),'true');assert.equal(button.disabled,true);
  assert.equal(button.children[0].dataset.icon,'refresh-cw');
  assert.equal(button.classList.contains('icon-button'),true);
  assert.match(button.getAttribute('aria-label'),/Micron.*基本面与技术面分析 PDF/);
  const replacement=run('window.PortfolioWorkspace.analysisExportButton(holding)');body.append(replacement);
  assert.equal(replacement.disabled,true);replacement.events.click({stopPropagation(){}});
  assert.equal(requests.length,1);assert.deepEqual(JSON.parse(requests[0].options.body),{portfolio_id:'default',target:'US:MU'});
  finish();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(replacement.children[0].dataset.icon,'download');assert.equal(replacement.getAttribute('aria-busy'),'false');
  assert.equal(replacement.disabled,false);assert.equal(downloads.length,1);
  replacement.events.click({stopPropagation(){}});assert.equal(requests.length,2);
  finish();await new Promise(resolve=>setImmediate(resolve));assert.equal(downloads.length,2);
  context.portfolioContext.id='different';replacement.events.click({stopPropagation(){}});assert.equal(requests.length,2);
});

test('holding PDF shortcut indicates missing key and recovers after export error',async()=>{
  const {run,context,body}=setup();context.holding=holding;
  context.state.currentView='portfolio';context.portfolioContext.detail=true;
  context.state.dashboard={portfolio:{id:'default',positions:[holding]},settings:{api_credential:{configured:false}}};
  const missing=run('window.PortfolioWorkspace.analysisExportButton(holding)');assert.equal(missing.disabled,true);assert.match(missing.title,/API Key/);
  context.state.dashboard.settings.api_credential.configured=true;
  const notices=[];context.showToast=message=>notices.push(message);
  context.fetch=async()=>({ok:false,json:async()=>({error:'最新资料不足，未生成报告'})});
  const button=run('window.PortfolioWorkspace.analysisExportButton(holding)');body.append(button);
  button.events.click({stopPropagation(){}});await new Promise(resolve=>setImmediate(resolve));
  assert.equal(button.disabled,false);assert.equal(button.children[0].dataset.icon,'download');
  assert.equal(button.getAttribute('aria-busy'),'false');assert.match(notices[0],/资料不足/);
});

test('denied model retains a sourced price reading and one account-level action', async()=>{
  const {run,context}=setup();
  context.holding={...holding, quote_time:'2026-11-19T04:00:00Z', change_pct:-0.89};
  context.formatDate=v=>v;
  context.signedPercent=v=>v.toFixed(2)+'%';
  context.state.currentView='portfolio';
  context.state.dashboard={portfolio:{id:'default',positions:[context.holding]},settings:{api_credential:{configured:true}}};
  context.portfolioContext.detail=true;
  context.api=async()=>({portfolio_id:'default',items:{'US:MU':{status:'error',credential_error:true,error:'服务商拒绝访问（403）'}}});
  run("window.PortfolioWorkspace.setMode('research')");
  await new Promise(resolve=>setImmediate(resolve));
  const row=text(panel(run('window.PortfolioWorkspace.render(holding)'),'research'));
  assert.match(row,/规则初判/);
  assert.match(row,/-0.89%/);
  assert.doesNotMatch(row,/403/);
  assert.equal(context.document.getElementById('pw-ai-config').hidden,false);
  assert.match(context.document.getElementById('pw-ai-config-status').textContent,/403/);
});

test('automatic ratings render with their reasons and conditions, separately from manual research', async()=>{
  const {run,context,body}=setup();
  context.holding={...holding,plan:{...holding.plan,rating:'手填持有'}};
  context.formatDate=value=>value;
  context.state.currentView='portfolio';
  context.state.dashboard={portfolio:{id:'default',positions:[context.holding]}};
  context.portfolioContext.detail=true;
  context.api=async()=>({portfolio_id:'default',items:{'US:MU':context.result}});
  for(const [label,tone,status] of [['买入','positive','ready'],['观察','neutral','insufficient'],['卖出','negative','ready']]) {
    context.result={rating:label,rating_reason:'有据可查的评级理由',rating_condition:'仅在这些条件成立时适用',status,
      ...(status==='ready'?{analysis:{summary:'生成的摘要',generated_at:'2026-11-09T08:00:00Z',model:'OpenAI'}}:{})};
    run("window.PortfolioWorkspace.setMode('holdings');window.PortfolioWorkspace.setMode('research')");
    await new Promise(resolve=>setImmediate(resolve));
    const root=run('window.PortfolioWorkspace.render(holding)');
    const chip=root.querySelector('.pw-rating');
    assert.equal(chip.textContent,label);assert.ok(chip.classList.contains(tone));
    assert.match(text(root),/有据可查的评级理由/);
    await run('window.PortfolioWorkspace.showDetails(holding)');
    const dialog=body.querySelector('.pw-details-dialog');
    assert.match(text(dialog),/仅在这些条件成立时适用/);
    assert.match(text(dialog),/手填持有/);
  }
  context.result={status:'ready',analysis:{summary:'旧版文字分析'}};
  run("window.PortfolioWorkspace.setMode('holdings');window.PortfolioWorkspace.setMode('research')");
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(text(run('window.PortfolioWorkspace.render(holding)')),/待评级/);
});

test('plan panel keeps eight holding fields and risk prices use original cost currency',()=>{
  const {run,context,all}=setup();context.holding=holding;
  run("window.PortfolioWorkspace.setMode('plan')");
  const root=run('window.PortfolioWorkspace.render(holding)'),plan=panel(root,'plan'),contents=text(plan);
  for(const label of ['行业 / 分类','止盈价格','止损价格','标的用法','建仓时间','PE','当前区间','估值依据'])assert.match(contents,new RegExp(label));
  assert.match(contents,/100.00 USD/);assert.match(contents,/72.00 USD/);assert.match(contents,/25.00 倍/);assert.match(contents,/处于估值区间/);
  assert.equal(plan.hidden,false);
  context.holding={...holding,plan:{},workspace:{}};
  const empty=text(panel(run('window.PortfolioWorkspace.render(holding)'),'plan'));
  assert.match(empty,/未录入/);assert.match(empty,/未取得/);assert.match(empty,/未设置估值区间/);
});

test('mode switches replace the visible area and new renders keep the selected mode',()=>{
  const {run,context,el,nodes}=setup();context.holding=holding;
  assert.equal(run('window.PortfolioWorkspace.getMode()'),'holdings');
  const root=run('window.PortfolioWorkspace.render(holding)');
  const list=el('div');list.id='portfolio-position-list';list.append(root);nodes.set(list.id,list);
  assert.equal(panel(root,'holdings').hidden,false);
  assert.equal(panel(root,'plan').hidden,true);
  assert.equal(panel(root,'research').hidden,true);
  for(const mode of ['plan','research','holdings']){
    run(`window.PortfolioWorkspace.setMode('${mode}')`);
    assert.equal(run('window.PortfolioWorkspace.getMode()'),mode);
    for(const other of ['holdings','plan','research'])assert.equal(panel(root,other).hidden,other!==mode);
    const next=run('window.PortfolioWorkspace.render(holding)');
    assert.equal(panel(next,mode).hidden,false);
  }
  run("window.PortfolioWorkspace.setMode('unsupported')");
  assert.equal(run('window.PortfolioWorkspace.getMode()'),'holdings');
  assert.equal(panel(root,'holdings').hidden,false);
});

test('existing holding metric nodes and their actions survive content switching',()=>{
  const {run,context,el,all,nodes}=setup();context.holding=holding;
  const metrics=Object.fromEntries(['quantity','value','daily','pnl','weight'].map(name=>[name,el('div','metric-'+name,name)]));
  let invoked=0;metrics.quantity.addEventListener('click',()=>{invoked++;});context.metrics=metrics;
  const root=run('window.PortfolioWorkspace.render(holding,metrics)');
  const list=el('div');list.id='portfolio-position-list';list.append(root);nodes.set(list.id,list);
  for(const name of Object.keys(metrics))assert.ok(all(panel(root,'holdings')).includes(metrics[name]),name);
  run("window.PortfolioWorkspace.setMode('plan');window.PortfolioWorkspace.setMode('holdings')");
  metrics.quantity.events.click();assert.equal(invoked,1);
});

test('research summary and full details retain facts, scenarios, dates and evidence without leaving the portfolio',()=>{
  const {run,context,body,nav}=setup();
  const card={id:'b'.repeat(32),version:4,name:'Micron',target:'US:MU',kind:'stock',stance:'neutral',
    facts:'完整事实',business:'芯片业务',horizon:'未来12个月',data_as_of:'2026-11-01',
    scenarios:{bullish:{thesis:'情景判断',conditions:'成立条件文本',invalidation:'失效条件文本'}},
    evidence:[{role:'counter',url:'https://example.com/report',as_of:'2026-10-31',excerpt:'完整反证原文'}]};
  context.holding={...holding,workspace:{...holding.workspace,cards:[card]}};
  run("window.PortfolioWorkspace.setMode('research')");
  const root=run('window.PortfolioWorkspace.render(holding)'),summary=text(panel(root,'research'));
  assert.match(summary,/未来12个月|研究期限/);assert.match(summary,/中性|公司与策略/);
  run('window.PortfolioWorkspace.showDetails(holding)');
  const dialog=body.children.find(node=>node.tag==='dialog'&&node.open&&!node.className.includes('pw-research-dialog')&&!node.className.includes('pw-plan-dialog'));
  assert.ok(dialog,'full holding details open locally');
  const full=text(dialog);
  for(const value of ['完整事实','芯片业务','成立条件文本','失效条件文本','完整反证原文','2026-10-31'])assert.match(full,new RegExp(value));
  assert.deepEqual(nav,[]);
});

test('valuation handles boundaries, stale prices and changed currencies without inventing classifications',()=>{
  const {run,context}=setup();
  for(const [price,label] of [[89,'低于'],[90,'处于'],[110,'处于'],[111,'高于']]){
    context.holding={...holding,price};assert.match(run('window.PortfolioWorkspace.valuation(holding).label'),new RegExp(label));
  }
  context.holding={...holding,quote_status:'stale'};assert.equal(run('window.PortfolioWorkspace.valuation(holding).label'),'现价待确认');
  context.holding={...holding,currency:'HKD'};assert.equal(run('window.PortfolioWorkspace.valuation(holding).label'),'估值币种待核对');
});

test('automatic PE-TTM range renders with its evidence and respects an authored range',()=>{
  const {context,run}=setup();
  const valuation={status:'ready',method:'peer',low:76,high:94,low_pe:11,high_pe:14,peer_count:8,
    currency:'USD',source:'TradingView',as_of:'2026-11-27',basis:'同源 EPS × 同行 PE‑TTM'};
  context.holding={...holding,price:100,workspace:{...holding.workspace,valuation}};
  assert.equal(run('window.PortfolioWorkspace.valuation(holding).detail'),'90.00 USD – 110.00 USD');
  context.holding.plan={};
  const zone=run('window.PortfolioWorkspace.valuation(holding)');
  assert.equal(zone.label,'高于估值区间');
  assert.equal(zone.detail,'76.00 USD – 94.00 USD');
  assert.match(zone.source,/TradingView.*2026-11-27/);
  context.holding.workspace.valuation={...valuation,method:'sensitivity'};
  assert.equal(run('window.PortfolioWorkspace.valuation(holding).label'),'PE‑TTM 情景区间');
});

test('portfolio editor stays in the portfolio and preserves scenarios, evidence and version on save',async()=>{
  const {run,context,body,all,nav}=setup();
  const card={id:'a'.repeat(32),version:3,name:'Micron',target:'US:MU',kind:'stock',stance:'neutral',facts:'事实',
    scenarios:{bullish:{thesis:'看多',conditions:'条件',invalidation:'失效'}},evidence:[{role:'counter',url:'https://example.com/report',as_of:'2026-11-01',excerpt:'反证'}]};
  context.holding={...holding,workspace:{cards:[card]}};
  const calls=[];context.api=async(path,options)=>{calls.push({path,...options});return {version:4};};
  run('window.PortfolioWorkspace.editResearch(holding)');
  assert.deepEqual(nav,[]);
  const dialog=body.children.find(n=>n.className.includes('pw-research-dialog')),form=dialog.children[0];
  assert.equal(dialog.open,true);assert.equal(form.elements.target.readOnly,true);
  assert.equal(form.elements.bullish_thesis.value,'看多');
  form.elements.facts.value='补充事实';context.form=form;context.submit={disabled:false};
  await run('saveStrategyCard({preventDefault(){},currentTarget:form,submitter:submit})');
  assert.equal(calls[0].body.base_version,3);assert.equal(calls[0].body.id,card.id);
  assert.equal(calls[0].body.scenarios.bullish.invalidation,'失效');assert.equal(calls[0].body.evidence[0].excerpt,'反证');
  assert.equal(calls[0].body.facts,'补充事实');assert.equal(dialog.open,false);assert.deepEqual(nav,[]);
});

test('version conflict leaves the portfolio editor and its unsaved draft open',async()=>{
  const {run,context,body}=setup();context.holding=holding;
  context.api=async()=>{throw Error('研究版本已变更');};
  run('window.PortfolioWorkspace.editResearch(holding)');
  const dialog=body.children.find(n=>n.className.includes('pw-research-dialog')),form=dialog.children[0];
  form.elements.facts.value='草稿';context.form=form;
  await run('saveStrategyCard({preventDefault(){},currentTarget:form,submitter:{}})');
  assert.equal(dialog.open,true);assert.equal(form.elements.facts.value,'草稿');
  assert.match(form.querySelector('[role="alert"]').textContent,/版本已变更/);
});

test('compact research loads complete fields before editing and saves the full version',async()=>{
  const {run,context,body}=setup();
  const card={id:'a'.repeat(32),version:3,name:'Micron',target:'US:MU',kind:'stock',stance:'neutral',
    facts:'全文'.repeat(300),scenarios:{bullish:{thesis:'完整条件'}},evidence:[{role:'counter',excerpt:'原始反证'}]};
  context.holding={...holding,workspace:{cards_loaded:false,cards:[{...card,facts:'摘要',scenarios:undefined,evidence:undefined}]}};
  const calls=[];context.api=async(path,options)=>{calls.push({path,...options});return options ? {version:4} : {portfolio_id:'default',cards:[card]};};
  run('window.PortfolioWorkspace.render(holding)');assert.equal(calls.length,0);
  await run('window.PortfolioWorkspace.editResearch(holding, holding.workspace.cards[0])');
  assert.equal(calls[0].path,'/api/portfolio/details?market=US&symbol=MU');
  const dialog=body.children.find(n=>n.className.includes('pw-research-dialog')),form=dialog.children[0];
  assert.equal(form.elements.facts.value,card.facts);assert.equal(form.elements.bullish_thesis.value,'完整条件');
  context.form=form;
  await run('saveStrategyCard({preventDefault(){},currentTarget:form,submitter:{}})');
  assert.equal(calls[1].body.facts,card.facts);assert.equal(calls[1].body.base_version,3);
  assert.equal(calls[1].body.evidence[0].excerpt,'原始反证');
});

test('late research detail cannot open an old portfolio editor after switching books',async()=>{
  const {run,context,body,listeners}=setup();
  context.holding={...holding,workspace:{cards_loaded:false,cards:[]}};
  let resolve;context.api=()=>new Promise(done=>resolve=done);
  const pending=run('window.PortfolioWorkspace.editResearch(holding)');
  run("portfolioContext.id='other'");listeners['portfolio-change']();
  resolve({portfolio_id:'default',cards:[]});await pending;
  assert.ok(!body.children.find(n=>n.className.includes('pw-research-dialog')).open);
});
