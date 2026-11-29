const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const ui=path.resolve(__dirname,'../src/quant_news_monitor/ui');

function setup(){
  class Element{
    constructor(tag,cls,text){this.tag=tag;this.className=cls||'';this._text=text||'';this.children=[];this.dataset={};this.scrollLeft=0;}
    get textContent(){return this._text+this.children.map(n=>n.textContent).join('');}
    set textContent(value){this._text=value;this.children=[];}
    append(...children){this.children.push(...children);}
    replaceChildren(...children){this._text='';this.children=children;}
    setAttribute(key,value){this[key]=value;}
    getAttribute(key){return this[key] ?? null;}
    contains(node){return walk(this).includes(node);}
    addEventListener(key,handler){this[key]=handler;}
    focus(){this.focused=true;}
    scrollIntoView(){this.scrolled=true;}
    querySelector(selector){return walk(this).find(n=>selector==='canvas'?n.tag==='canvas':n.className===selector.slice(1));}
    querySelectorAll(selector){return walk(this).filter(n=>selector==='[data-overview-index]' ? n.dataset.overviewIndex != null : selector==='a' ? n.tag==='a' : n.className===selector.slice(1));}
  }
  const nodes=new Map();
  const context=vm.createContext({URL,URLSearchParams,Date,Intl,console,state:{currentView:'overview'},el:(...args)=>new Element(...args),uiIcon:()=>new Element('svg'),
    document:{activeElement:null,querySelector(selector){const id=selector.match(/data-index="([^"]+)"/)?.[1];return [...nodes.values()].flatMap(walk).find(n=>n.dataset.index===id)?.querySelector('.index-chart');},getElementById(id){if(!nodes.has(id))nodes.set(id,new Element('div'));return nodes.get(id);}}});
  const run=code=>vm.runInContext(code,context);
  const app=fs.readFileSync(path.join(ui,'app.js'),'utf8');
  run(app.slice(app.indexOf('function minuteChartButton('),app.indexOf('function assetMetric(')));
  run(fs.readFileSync(path.join(ui,'indices.js'),'utf8'));
  run('initIndexMonitor=()=>{};updateIndexScroll=()=>{};');
  return {run,context,nodes};
}
const walk=node=>[node,...node.children.flatMap(walk)];

test('index snapshot caption belongs to window header and is scoped to index navigation',()=>{
  const html=fs.readFileSync(path.join(ui,'index.html'),'utf8');
  const header=html.slice(html.indexOf('<header class="topbar">'),html.indexOf('</header>'));
  assert.match(header,/id="indices-caption"[^>]*hidden/);
  assert.equal([...html.matchAll(/id="indices-caption"/g)].length,1);
  assert.match(fs.readFileSync(path.join(ui,'app.js'),'utf8'),/getElementById\("indices-caption"\)\.hidden = view !== "indices"/);
});

test('compact index cards retain inline identity, points, close data and provenance',()=>{
  const {run,context}=setup();
  context.row={price:12345.67,change_pct:2.8,previous_close:12000,day_high:12400,day_low:11900,status:'closed',
    quote_time:'2026-10-23T07:00:00+00:00',fetched_at:'2026-10-25T15:58:22+00:00',
    delay_status:'delayed',delay_seconds:1200,session_state:'closed',source_url:'https://finance.yahoo.com/quote/%5EKS11/'};
  const card=run('indexCard(indicesDefinitions[0],row)'),all=walk(card);
  assert.equal(card.children[0].children[0].textContent,'韩国综合指数');
  assert.equal(card.children[0].children[1].textContent,'KOSPI');
  assert.equal(all.some(n=>n.className==='index-brief'||n.className.startsWith('index-status')),false);
  const price=all.find(n=>n.className==='index-value');
  assert.deepEqual(price.children.map(n=>n.className),['index-number','index-unit']);
  assert.equal(price.textContent,'12,345.67点');
  assert.match(price.title,/休市/);
  assert.match(card.textContent,/12,000.00.*12,400.00.*11,900.00/);
  assert.match(price.title,/来源标注延迟 20 分钟\n休市时段/);
  assert.match(price.title,/数据时间 · 首尔 2026\/10\/23 16:00:00/);
  assert.match(price.title,/源确认 · 北京时间 2026\/10\/25 23:58:22/);
  assert.equal(price.tabIndex,0);
  assert.match(price['aria-label'],/来源标注延迟/);
  assert.equal(all.some(n=>['index-times','index-provenance'].includes(n.className)),false);
  assert.doesNotMatch(card.textContent,/源确认|来源标注延迟|数据时间/);
  assert.equal(all.find(n=>n.className==='index-link').href,context.row.source_url);
});

test('cached and missing quotes stay distinguishable without the redundant banner',()=>{
  const {run,context,nodes}=setup();
  context.snapshot={updated_at:'2026-10-25T15:58:22+00:00',restored_from_cache:true,quotes:[
    {id:'kospi',symbol:'^KS11',instrument_type:'INDEX',price:5550.3,restored_from_cache:true,quote_time:'2026-10-23T07:00:00+00:00'},
    {id:'star50',symbol:'588000.SS',instrument_type:'ETF',price:1.234},
  ]};
  run('renderIndices(snapshot)');
  assert.equal(nodes.get('indices-message').textContent,'');
  assert.match(nodes.get('indices-caption').textContent,/2026\/10\/25 23:58:22/);
  assert.match(nodes.get('indices-caption').title,/本地保留/);
  const cards=nodes.get('indices-grid').children;
  assert.match(walk(cards[0]).find(n=>n.className==='index-value').title,/上次报价时间.*2026\/10\/23/);
  assert.equal(walk(cards[1]).find(n=>n.className==='index-value').textContent,'--点');
  assert.match(walk(cards[1]).find(n=>n.className==='index-value').title,/等待报价/);
  run('indicesState.error="行情读取失败";renderIndices()');
  assert.equal(nodes.get('indices-message').textContent,'行情读取失败');
});

test('compact cards still reject unrelated and unsafe source links',()=>{
  const {run}=setup();
  assert.equal(run('indexLink("来源","javascript:alert(1)",indicesDefinitions[0],"source")'),null);
  assert.equal(run('indexLink("来源","https://finance.yahoo.com/quote/WRONG/",indicesDefinitions[0],"source")'),null);
});

test('KOSPI shows the actual realtime quote clock and trusted Naver source',()=>{
  const {run,context}=setup();
  context.row={price:5953.28,change_pct:-.98,status:'live',quote_time:'2026-10-29T05:10:55Z',
    source:'Naver Finance',source_url:'https://m.stock.naver.com/domestic/index/KOSPI/total'};
  const card=run('indexCard(indicesDefinitions[0],row)');
  assert.match(card.textContent,/实时 13:10:55/);
  assert.equal(walk(card).find(n=>n.className==='index-link').textContent,'Naver Finance 原始报价');
  context.row.status='stale';
  assert.match(run('indexCard(indicesDefinitions[0],row)').textContent,/待更新 13:10:55/);
  assert.equal(run('indexLink("来源","https://m.stock.naver.com/domestic/index/KOSDAQ/total",indicesDefinitions[0],"source")'),null);
});

test('US inline chart labels its actual trading day and exchange time',()=>{
  const {run,context,nodes}=setup();
  context.drawAssetSparkline=()=>{};
  run("indicesState.data={selected_ids:['sox']};renderIndices();indicesState.charts.set('sox',{data:{session_date:'2026-10-28',candles:[{timestamp:1793194200,close:100},{timestamp:1793217600,close:101}],stats:{latest_timestamp:1793217600}}});renderIndexChart(indicesDefinitions[2]);");
  const chart=walk(nodes.get('indices-grid')).find(n=>n.className==='index-chart');
  assert.equal(chart.querySelector('.index-chart-status').textContent,'10/28 盘中 · 美东');
  assert.match(chart.title,/2026\/10\/28 16:00:00/);
  assert.equal(chart.dataset.hasPoints,'true');
});

test('every index keeps a minute chart button and clickable sparkline with its exact identity',()=>{
  const {run}=setup();
  run('openPortfolioChart=(item,mode)=>{globalThis.opened={item,mode}}');
  for(const definition of run('indicesDefinitions')) {
    const card=run(`indexCard(indicesDefinitions.find(d=>d.id==='${definition.id}'),{})`);
    for(const cls of ['asset-chart-button','index-chart']) {
      const button=walk(card).find(n=>n.className===cls);
      assert.equal(button.tag,'button');
      assert.ok(button['aria-label']);
      button.click();
      assert.equal(run('opened.mode'),'intraday');
      assert.equal(run('opened.item.symbol'),definition.symbol);
      assert.equal(run('opened.item.market'),definition.market);
      assert.equal(run('opened.item.instrument_type'),'INDEX');
    }
    assert.equal(walk(card).filter(n=>n.tag==='canvas').length,1);
  }
});

test('inline charts coalesce requests, reuse actual closes and retain data on refresh failure',async()=>{
  const {run,context,nodes}=setup();
  let resolveRequest,rejectRequest,requests=0;
  context.api=url=>{requests++;assert.match(url,/symbol=%5EKS11.*mode=intraday/);return new Promise((resolve,reject)=>{resolveRequest=resolve;rejectRequest=reject;});};
  context.drawAssetSparkline=(canvas,points)=>{canvas.drawn=points;};
  run("indicesState.data={selected_ids:['kospi']};renderIndices();refreshIndexCharts();refreshIndexCharts()");
  assert.equal(requests,1);
  resolveRequest({candles:[{timestamp:1,close:100},{timestamp:2,close:101}],stats:{latest_timestamp:2}});
  await new Promise(resolve=>setImmediate(resolve));
  const chart=walk(nodes.get('indices-grid')).find(n=>n.className==='index-chart');
  assert.deepEqual(Array.from(chart.querySelector('canvas').drawn,row=>Array.from(row)),[[1,100],[2,101]]);
  run('refreshIndexCharts()');assert.equal(requests,1);
  run("indicesState.charts.get('kospi').nextFetch=0;refreshIndexCharts()");
  rejectRequest(new Error('offline'));
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(chart.querySelector('canvas').hidden,false);
  assert.equal(chart.querySelector('.index-chart-status').textContent,'上次分时走势');
});

test('overview follows selected index order, preserves zero, and opens its exact index',()=>{
  const {run,context,nodes}=setup();
  context.snapshot={catalog:run('indicesDefinitions'),selected_ids:['nasdaq','kospi'],quotes:[
    {id:'kospi',symbol:'^KS11',instrument_type:'INDEX',price:5550.3,change_pct:-1.2,status:'delayed',quote_time:'2026-10-26T02:00:00Z'},
    {id:'nasdaq',symbol:'^IXIC',instrument_type:'INDEX',price:25000,change_pct:0,status:'closed',quote_time:'2026-10-23T20:00:00Z'},
  ]};
  run('setView=view=>globalThis.openedView=view;indicesState.data=snapshot;renderOverviewIndices()');
  const buttons=nodes.get('overview-index-quotes').children;
  assert.deepEqual(buttons.map(n=>n.dataset.overviewIndex),['nasdaq','kospi']);
  assert.match(buttons[0].textContent,/纳斯达克综合指数.*25,000.00.*0.00%.*休市/);
  assert.match(buttons[1].textContent,/----实时源缺失/);
  buttons[0].click();
  assert.equal(run('openedView'),'indices');
  assert.equal(nodes.get('index-heading-nasdaq').focused,true);
  assert.equal(nodes.get('index-heading-nasdaq').scrolled,true);
});

test('overview rejects foreign quotes and labels caches without claiming current values',()=>{
  const {run,context,nodes}=setup();
  context.snapshot={restored_from_cache:true,quotes:[
    {id:'kospi',symbol:'^KS11',instrument_type:'INDEX',price:5550.3,change_pct:1.2,status:'available'},
    {id:'star50',symbol:'588000.SS',instrument_type:'ETF',price:1.23,change_pct:5},
    {id:'sox',symbol:'^SOX',instrument_type:'INDEX',price:0,change_pct:2},
  ]};
  run('indicesState.data=snapshot;renderOverviewIndices()');
  const buttons=nodes.get('overview-index-quotes').children;
  assert.match(buttons[0].textContent,/----实时源缺失/);
  assert.match(buttons[0].title,/东八区/);
  for(const button of buttons.slice(1)) {
    assert.match(button.textContent,/--.*--.*实时源缺失/);
    assert.doesNotMatch(button.textContent,/%/);
  }
  run('indicesState.data={selected_ids:[],quotes:[]};renderOverviewIndices()');
  assert.equal(nodes.get('overview-index-quotes').textContent,'未选择指数');
});

test('overview refresh retains keyboard focus and horizontal position',()=>{
  const {run,context,nodes}=setup();
  const container=nodes.get('overview-index-quotes') || run('document.getElementById("overview-index-quotes")');
  container.scrollLeft=140;
  run('document.activeElement={closest:()=>({dataset:{overviewIndex:"sox"}})};renderOverviewIndices()');
  assert.equal(container.scrollLeft,140);
  assert.equal(container.children.find(n=>n.dataset.overviewIndex==='sox').focused,true);
});

function referenceRow(id='sox') {
  const future=id !== 'sox';
  return {id,symbol:future ? '^IXIC' : '^SOX',instrument_type:'INDEX',price:future ? 25000 : 6000,change_pct:1.2,status:'closed',
    quote_time:'2026-11-06T21:00:00Z',reference:{active:true,symbol:future ? 'NQ.CFD' : 'SOXX',instrument_type:future ? 'CFD' : 'ETF',
      unit:future ? 'points' : 'USD',price:future ? 25500 : 250,previous_close:future ? 25000 : 245,change_pct:future ? 2 : -1.1,
      quote_time:'2026-11-06T22:00:00Z',status:'available',session:future ? 'regular' : 'post',label:future ? '期货盘外' : '盘后',
      baseline_label:future ? '较来源前收' : '较常规收盘',source:'Yahoo Finance',
      source_url:future ? 'https://finance.sina.com.cn/futures/quotes/NQ.shtml' : 'https://finance.yahoo.com/quote/SOXX/'}};
}

test('active references switch price units, baseline, chart buttons and provenance together',()=>{
  const {run,context}=setup();
  run('openPortfolioChart=(item,mode)=>{globalThis.opened={item,mode}}');
  for(const id of ['sox','nasdaq']) {
    context.row=referenceRow(id);
    const card=run(`indexCard(indicesDefinitions.find(d=>d.id==='${id}'),row)`),nodes=walk(card);
    const price=nodes.find(n=>n.className==='index-value');
    assert.equal(price.textContent,id==='sox' ? '250.00美元' : '25,500.00点');
    assert.match(card.textContent,id==='sox' ? /SOXX ETF参考/ : /纳指CFD参考/);
    assert.match(card.textContent,id==='sox' ? /较常规收盘/ : /较来源前收/);
    assert.match(card.textContent,/指数末次点位.*指数涨跌幅/);
    assert.match(price.title,/盘外参考/);
    const change=nodes.find(n=>n.className.startsWith('index-change'));
    assert.match(change.className,id==='sox' ? /index-down/ : /index-up/);
    assert.equal(nodes.find(n=>n.className==='index-link').href,context.row.reference.source_url);
    for(const cls of ['asset-chart-button','index-chart']) {
      nodes.find(n=>n.className===cls).click();
      assert.equal(run('opened.item.symbol'),context.row.reference.symbol);
      assert.equal(run('opened.item.instrument_type'),context.row.reference.instrument_type);
      assert.equal(run('opened.item.unit'),context.row.reference.unit);
    }
  }
});

test('inactive or mismatched references cannot replace the original index',()=>{
  const {run,context}=setup();
  for(const patch of [{active:false},{symbol:'NVDA'},{instrument_type:'INDEX'},{unit:'points'},{price:NaN},{quote_time:null}]) {
    context.row=referenceRow();Object.assign(context.row.reference,patch);
    const card=run('indexCard(indicesDefinitions[2],row)');
    assert.equal(walk(card).find(n=>n.className==='index-value').textContent,'6,000.00点');
    assert.doesNotMatch(card.textContent,/SOXX ETF参考/);
  }
});

test('a fresh reference stays independent of a failed index source but offline previews remain stale',()=>{
  const {run,context,nodes}=setup();context.row=referenceRow();context.row.cached=true;context.row.restored_from_cache=true;
  run("indicesState.data={selected_ids:['sox'],quotes:[row],restored_from_cache:true};renderIndices()");
  let card=nodes.get('indices-grid').children[0];
  assert.doesNotMatch(walk(card).find(n=>n.className==='index-value').title,/上次有效报价/);
  assert.doesNotMatch(nodes.get('overview-index-quotes').children[0].textContent,/上次报价/);
  run('indicesState.data._startup_cache="2026-11-06T22:00:00Z";renderIndices()');
  card=nodes.get('indices-grid').children[0];
  assert.match(walk(card).find(n=>n.className==='index-value').title,/上次有效报价/);
  assert.match(nodes.get('overview-index-quotes').children[0].textContent,/----实时源缺失/);
});

test('reference chart request and cache identities cannot mix with an in-flight index chart',async()=>{
  const {run,context,nodes}=setup(),requests=[];
  context.drawAssetSparkline=(canvas,points)=>{canvas.drawn=points;};
  context.api=url=>new Promise(resolve=>requests.push({url,resolve}));
  context.row=referenceRow();context.row.reference.active=false;
  run("indicesState.data={selected_ids:['sox'],quotes:[row]};renderIndices();refreshIndexCharts()");
  assert.match(requests[0].url,/symbol=%5ESOX/);
  context.row.reference.active=true;
  run('renderIndices();refreshIndexCharts()');
  assert.match(requests[1].url,/symbol=SOXX/);
  requests[1].resolve({symbol:'SOXX',candles:[{timestamp:1,close:245},{timestamp:2,close:250}],stats:{latest_timestamp:2}});
  await new Promise(resolve=>setImmediate(resolve));
  requests[0].resolve({symbol:'^SOX',candles:[{timestamp:1,close:5900},{timestamp:2,close:6000}],stats:{latest_timestamp:2}});
  await new Promise(resolve=>setImmediate(resolve));
  const chart=walk(nodes.get('indices-grid')).find(n=>n.className==='index-chart');
  assert.equal(chart.dataset.symbol,'SOXX');
  assert.deepEqual(Array.from(chart.querySelector('canvas').drawn,p=>Array.from(p)),[[1,245],[2,250]]);
  assert.match(chart.querySelector('.index-chart-status').textContent,/SOXX ETF参考.*盘后/);
  assert.equal(run("indicesState.charts.get('sox').data.symbol"),'^SOX');
  assert.equal(run("indicesState.charts.get('sox:SOXX').data.symbol"),'SOXX');
});

test('overview references retain index context and never label ETF dollars as points',()=>{
  const {run,context,nodes}=setup();
  context.row=referenceRow();
  run("indicesState.data={selected_ids:['sox'],quotes:[row]};renderOverviewIndices()");
  const button=nodes.get('overview-index-quotes').children[0];
  assert.match(button.textContent,/SOXX 半导体 ETF.*250.00 美元/);
  assert.match(button.title,/费城半导体指数.*\nSOXX 半导体 ETF.*\n指数末次 6,000.00 点/);
  assert.match(button['aria-label'],/250.00美元.*较常规收盘/);
  assert.doesNotMatch(button['aria-label'],/250.00点/);
});

test('STAR50 accepts only its exact Tencent index source',()=>{
  const {run,context}=setup();
  context.row={price:1200,source:'腾讯财经 · 公开参考',source_url:'https://gu.qq.com/sh000688'};
  const card=run('indexCard(indicesDefinitions[1],row)');
  assert.equal(walk(card).find(n=>n.className==='index-link').textContent,'腾讯财经 原始报价');
  for(const url of ['https://gu.qq.com/sh000001','http://gu.qq.com/sh000688','https://gu.qq.com.evil.test/sh000688']) {
    context.url=url;assert.equal(run('indexLink("来源",url,indicesDefinitions[1],"source")'),null);
  }
  assert.equal(run('indexLink("来源","https://gu.qq.com/sh000688",indicesDefinitions[2],"source")'),null);
});

test('futures chart values keep point units without borrowing INDEX identity',()=>{
  const {run}=setup(),app=fs.readFileSync(path.join(ui,'app.js'),'utf8');
  run(app.slice(app.indexOf('function formatPortfolioChartValue('),app.indexOf('function formatChartVolume(')));
  assert.equal(run('formatPortfolioChartValue(25500.25,{instrument_type:"FUTURE",unit:"points",currency:"USD"})'),'25,500.25 点');
  assert.equal(run('formatPortfolioChartValue(25500.25,{instrument_type:"FUTURE",unit:"points"},false)'),'25,500.25');
});

test('delayed inactive futures keep the real index and disclose unavailable realtime in existing status space',()=>{
  const {run,context,nodes}=setup();context.row=referenceRow('nasdaq');
  Object.assign(context.row,{session_state:'closed'});Object.assign(context.row.reference,{active:false,delay_seconds:600,symbol:'NQ=F',instrument_type:'FUTURE'});
  run("indicesState.data={selected_ids:['nasdaq'],quotes:[row]};renderIndices()");
  const card=nodes.get('indices-grid').children[0],all=walk(card),price=all.find(n=>n.className==='index-value');
  assert.equal(price.textContent,'--点');
  assert.match(price.title,/纳指100期货来源延迟 10 分钟，未启用/);
  assert.equal(all.find(n=>n.className==='index-chart-status').textContent,'盘外实时未取得');
  assert.equal(all.find(n=>n.className==='index-symbol').textContent,'IXIC');
  assert.equal(all.filter(n=>n.className==='index-metric').length,3);
  assert.match(nodes.get('overview-index-quotes').children[0].textContent,/实时源缺失/);
});

test('CFD references use Shanghai time and exact Sina provenance while legacy futures cannot replace them',()=>{
  const {run,context}=setup();context.row=referenceRow('nasdaq');
  let card=run('indexCard(indicesDefinitions[3],row)'),all=walk(card);
  assert.match(all.find(n=>n.className==='index-value').title,/数据时间 · 上海/);
  assert.equal(all.find(n=>n.className==='index-link').textContent,'新浪财经 原始报价');
  const item=run('indexChartItem(indicesDefinitions[3],row)');
  context.item=item;
  for(const url of ['https://finance.sina.com.cn/futures/quotes/ES.shtml','http://finance.sina.com.cn/futures/quotes/NQ.shtml','https://evil.test/futures/quotes/NQ.shtml']){
    context.url=url;assert.equal(run('indexLink("来源",url,item,"source")'),null);
  }
  Object.assign(context.row.reference,{symbol:'NQ=F',instrument_type:'FUTURE'});
  card=run('indexCard(indicesDefinitions[3],row)');
  assert.equal(walk(card).find(n=>n.className==='index-value').textContent,'25,000.00点');
});
