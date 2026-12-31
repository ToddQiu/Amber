const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

function setup(width=1000, dashboard=null) {
  const calls=[],nodes=new Map(),events=new Map(),requests=[];
  const ctx={};
  for(const method of ['scale','clearRect','fillRect','strokeRect','beginPath','moveTo','lineTo','stroke','fill','closePath','fillText','setLineDash','arc']) {
    ctx[method]=function(...args){calls.push({method,args,color:this.fillStyle,stroke:this.strokeStyle,width:this.lineWidth});};
  }
  const node=id=>{
    if(!nodes.has(id))nodes.set(id,{value:id==='st-target'?'US:NVDA':id==='st-model'?'auto':'5',classList:{contains:()=>true},options:[],
      addEventListener:(event,fn)=>events.set(id+':'+event,fn),querySelector(s){return s==='[data-custom]'?this.options.find(o=>o.dataset.custom):s.startsWith('#')?node(s.slice(1)):null;},querySelectorAll:()=>[],
      append(option){this.options.push(option);option.remove=()=>{this.options.splice(this.options.indexOf(option),1);};},
      replaceChildren(...children){this.children=children;},showModal(){this.open=true;},close(){this.open=false;},focus(){},
      getContext:()=>ctx,clientWidth:width,clientHeight:320,getBoundingClientRect:()=>({left:0}),setAttribute(){},insertAdjacentHTML(){}});
    return nodes.get(id);
  };
  const context=vm.createContext({document:{getElementById:node},window:{devicePixelRatio:1,addEventListener(){}},state:{dashboard},ResizeObserver:class{observe(){}},setTimeout(){return 0;},clearInterval(){},setInterval(){return 0;},requestAnimationFrame(fn){fn();},
    uiIcon:()=>({outerHTML:'<svg></svg>'}),el:(tag,cls,text)=>({dataset:{},textContent:text,setAttribute(name,value){this[name]=value;}}),formatDate:v=>v||'--',openPortfolioChart:(...args)=>calls.push({method:'openChart',args}),Intl,URLSearchParams,setInterval(){},api:async(url,options)=>{requests.push({url,options});return url.endsWith('/catalog')?{models:{}}:{result:{available:false,reason:'QA no quotes',history:[]}};}});
  const source=fs.readFileSync(path.resolve(__dirname,'../src/quant_news_monitor/ui/short_term.js'),'utf8');
  vm.runInContext(source.replace('new ResizeObserver(() => { draw(); drawBoard(); }).observe(host);method();','globalThis.subject={setData(value){data=value},draw,drawBoard,boardSeries,setBoard(rows){boardRows=rows},plotPath,predictionCandles,projection,contextView,resultDuration};'),context);
  return {subject:context.subject,calls,node,events,requests};
}

const history=Array.from({length:30},(_,i)=>({timestamp:1793388000+i*60,open:100,close:i%2?99.9:100.1,
  high:100.2,low:99.8,volume:100+i}));
const payload=mode=>({mode,result:{available:true,history,hours:24,start_timestamp:1793389800,end_timestamp:1793476200,
  path:[{timestamp:1793389800,price:100,low:100,high:100},{timestamp:1793476200,price:100.1,low:99.5,high:100.5}]}});

for(const mode of ['forecast','daily','intraday'])test(`${mode} draws aligned candles and volume, never future volume`,()=>{
  const {subject,calls}=setup();subject.setData(payload(mode));subject.draw();
  const colored=calls.filter(c=>c.method==='fillRect'&&['#167459','#b9384c','#6d7785'].includes(c.color));
  const candles=colored.filter(c=>c.args[1]<214),volumes=colored.filter(c=>c.args[1]>214);
  assert.equal(candles.length,30);assert.equal(volumes.length,30);
  for(let i=0;i<30;i++){
    assert.equal(candles[i].args[0],volumes[i].args[0]);assert.equal(candles[i].args[2],volumes[i].args[2]);assert.equal(candles[i].color,volumes[i].color);
    if(mode==='forecast')assert.ok(volumes[i].args[0]+volumes[i].args[2]<58+(1000-70)*.52);
  }
  assert.ok(calls.some(c=>c.method==='lineTo'));assert.ok(calls.some(c=>c.method==='fillText'&&c.args[0]==='成交量'));
  if(mode==='forecast'){
    assert.ok(calls.some(c=>c.method==='stroke'&&c.stroke==='#285bb1'&&c.width>=2.5));
    assert.ok(calls.some(c=>c.method==='arc'));
    assert.ok(calls.some(c=>c.method==='fillText'&&c.args[0]==='100.1'));
  }
});

test('missing volume stays empty while available OHLC still renders without a forecast',()=>{
  const {subject,calls,node}=setup(320),data=payload('forecast');
  data.result.available=false;data.result.history=history.map(r=>({...r,volume:null}));
  subject.setData(data);subject.draw();
  const bars=calls.filter(c=>c.method==='fillRect');assert.equal(bars.length,30);
  assert.ok(calls.some(c=>c.method==='fillText'&&c.args[0]==='成交量未提供'));
  assert.match(node('st-chart-readout').textContent,/量 --/);
});

test('price chart command always opens minutes',()=>{
  const {events,calls}=setup();events.get('st-chart:click')();
  assert.equal(calls.at(-1).method,'openChart');assert.equal(calls.at(-1).args[1],'intraday');
});

test('frozen automatic forecast draws without bands and actual gaps do not connect',()=>{
  const {subject,calls}=setup(),data=payload('forecast');
  data.result.path=data.result.path.map(({timestamp,price})=>({timestamp,price}));
  data.actual=[{timestamp:1793389800,price:100},{timestamp:1793390000,price:null},{timestamp:1793390200,price:99}];
  subject.setData(data);subject.draw();
  const actual=calls.filter(c=>c.stroke==='#af6316');
  assert.equal(actual.filter(c=>c.method==='moveTo').length,2);
  assert.equal(actual.filter(c=>c.method==='lineTo').length,0);
  for(const c of calls.filter(c=>['moveTo','lineTo','fillRect','arc'].includes(c.method)))assert.ok(c.args.every(Number.isFinite));
});

test('full selected window is default and optional short view uses model horizon',()=>{
  const {subject,calls,events,node}=setup(),data=payload('forecast'),r=data.result;
  const horizon=r.start_timestamp+1200;
  r.path.splice(1,0,{timestamp:horizon,price:100.1,low:99.7,high:100.5});
  r.path.at(-1).low=90;r.path.at(-1).high=110;
  r.projection_basis={horizon_timestamp:horizon,effective_horizon_minutes:20};
  subject.setData(data);subject.draw();
  assert.equal(subject.plotPath(r).at(-1).timestamp,r.end_timestamp);
  assert.ok(calls.some(c=>c.method==='setLineDash'&&c.args[0].length===2));
  calls.length=0;
  events.get('short-term-workspace:change')({target:{id:'st-plot-window',value:'short'}});
  assert.equal(subject.plotPath(r).at(-1).timestamp,horizon);
  assert.equal(r.path.at(-1).high,110);
  assert.ok(!calls.some(c=>c.method==='setLineDash'&&c.args[0].length));
  calls.length=0;
  events.get('short-term-workspace:change')({target:{id:'st-plot-window',value:'selected'}});
  assert.equal(subject.plotPath(r).length,3);
  assert.ok(calls.some(c=>c.method==='setLineDash'&&c.args[0].length===2));
  assert.match(node('st-plot-range').textContent,/90 ~ 110/);
  assert.match(node('st-plot-range').textContent,/虚线段/);
});

test('news evidence is escaped and unsafe URLs never become links',()=>{
  const {subject}=setup();
  const html=subject.contextView({as_of:'2026-11-02',news:{summary:'1条已采集新闻',items:[
    {title:'<img src=x onerror=alert(1)>',url:'javascript:alert(1)',source:'<source>',published_at:'2026-11-01',direction:1,impact_reason:'<script>test</script>'},
    {title:'官方公告',url:'https://example.org/release',direction:-1,after_price:true}]},fundamentals:{summary:'年度财报背景'}});
  assert.ok(!html.includes('<img'));assert.ok(!html.includes('<script>'));assert.ok(!html.includes('javascript:'));
  assert.match(html,/https:\/\/example.org\/release/);assert.match(html,/noopener noreferrer/);
  assert.match(html,/最新价格之后发布/);assert.match(html,/尚未校准为价格涨跌幅/);
  assert.match(subject.contextView(null),/未保存新闻/);
});

function minutePrediction() {
  const data=payload('forecast'),r=data.result;
  r.path=Array.from({length:21},(_,i)=>({timestamp:r.start_timestamp+i*60,price:100+i*.05,
    low:95-i*.1,high:105+i*.1,trading_minutes:i,session_active:i>0}));
  r.end_timestamp=r.path.at(-1).timestamp;
  r.projection_basis={horizon_timestamp:r.end_timestamp,effective_horizon_minutes:20};
  return data;
}

for(const width of [1000,390])test(`forecast draws20 hollow minute candles at width${width} without future wicks or volume`,()=>{
  const {subject,calls,node}=setup(width),data=minutePrediction();
  data.result.path[10].price=100.35;
  const frozen=JSON.stringify(data);
  subject.setData(data);subject.draw();
  const candles=calls.filter(c=>c.method==='strokeRect');
  assert.equal(candles.length,20);
  assert.ok(candles.some(c=>c.stroke==='#167459'));
  assert.ok(candles.some(c=>c.stroke==='#b9384c'));
  assert.ok(candles.every(c=>c.args[0]>=58+(width-70)*.52&&c.args.every(Number.isFinite)));
  assert.ok(!calls.some(c=>c.method==='stroke'&&['#167459','#b9384c'].includes(c.stroke)&&c.width===1.5));
  assert.ok(!calls.some(c=>c.method==='fill'&&c.color==='#d0deef'));
  assert.equal(subject.predictionCandles(data.result,data.result.path)[0].open,100);
  assert.equal(subject.predictionCandles(data.result,data.result.path)[0].close,100.05);
  assert.equal(JSON.stringify(data),frozen);
  node('st-canvas').onpointermove({clientX:58+(width-70)*.53});
  assert.match(node('st-chart-readout').textContent,/预测K线（情景）.*起点估计.*终点估计.*高低点、成交量未知/);
});

test('band toggle restores uncertainty fill and scale without changing candle estimates',()=>{
  const {subject,calls,events}=setup(),data=minutePrediction();
  subject.setData(data);subject.draw();
  const before=subject.predictionCandles(data.result,data.result.path);
  const firstHeight=calls.find(c=>c.method==='strokeRect').args[3];
  calls.length=0;
  events.get('short-term-workspace:change')({target:{id:'st-bands',checked:true}});
  assert.ok(calls.some(c=>c.method==='fill'&&c.color==='#d0deef'));
  assert.ok(calls.find(c=>c.method==='strokeRect').args[3]<firstHeight);
  assert.deepEqual(subject.predictionCandles(data.result,data.result.path),before);
});

test('sparse checkpoints, gaps and nontrading minutes never become invented minute candles',()=>{
  const {subject,calls}=setup(),sparse=payload('forecast');
  subject.setData(sparse);subject.draw();
  assert.equal(calls.filter(c=>c.method==='strokeRect').length,0);
  assert.ok(calls.some(c=>c.method==='fillText'&&c.args[0]==='预测线 · 缺少逐分钟估计'));
  const r=minutePrediction().result;
  r.path[2].session_active=false;
  r.path[4].trading_minutes=r.path[3].trading_minutes;
  r.path.splice(6,1);
  const candles=subject.predictionCandles(r,r.path);
  assert.ok(candles.every(c=>c.end_timestamp-c.timestamp===60));
  assert.ok(!candles.some(c=>c.end_timestamp===r.path[2].timestamp||c.end_timestamp===r.path[4].timestamp));
  assert.equal(subject.predictionCandles(r,[r.path[0],{...r.path[1],timestamp:r.path[0].timestamp+86400}]).length,0);
});

test('minute presets and custom durations send exact minutes instead of rounded hours',async()=>{
  const {node,events,requests}=setup();
  const markup=node('short-term-workspace').innerHTML;
  for(const value of [1,5,10,15,30,45,60,90,120])assert.match(markup,new RegExp(`option value="${value}"`));
  assert.match(markup,/option value="5" selected>5分钟/);
  for(const minutes of [1,5,10,60,120]){
    node('st-duration').value=String(minutes);
    await events.get('st-form:submit')({preventDefault(){}});
    const request=requests.at(-1);
    assert.equal(request.url,'/api/short-term/predict');
    assert.deepEqual(JSON.parse(request.options.body),{market:'US',symbol:'NVDA',name:'NVDA',minutes,model_id:'auto'});
  }
  events.get('st-custom:click')();
  assert.equal(node('st-duration-dialog').open,true);
  node('st-custom-minutes').value='8';
  events.get('st-duration-form:submit')({preventDefault(){}});
  assert.equal(node('st-duration').value,'8');
  assert.equal(node('st-duration').options.at(-1).textContent,'8分钟');
  assert.equal(node('st-duration-dialog').open,false);
  await events.get('st-form:submit')({preventDefault(){}});
  assert.equal(JSON.parse(requests.at(-1).options.body).minutes,8);
});

test('invalid custom minutes leave the selected duration unchanged',()=>{
  const {node,events}=setup();
  events.get('st-custom:click')();
  for(const value of ['',0,-1,1.5,43201,'abc']){
    node('st-custom-minutes').value=String(value);
    events.get('st-duration-form:submit')({preventDefault(){}});
    assert.equal(node('st-duration').value,'5');
    assert.equal(node('st-duration-dialog').open,true);
  }
});

test('duration labels support minute records and legacy hour records without decimal-hour labels',()=>{
  const {subject}=setup();
  for(const [minutes,label] of [[1,'1分钟'],[5,'5分钟'],[10,'10分钟'],[60,'1小时'],[90,'1小时30分钟'],[120,'2小时']]){
    assert.equal(subject.resultDuration({duration_minutes:minutes,hours:minutes/60}),label);
    assert.equal(subject.resultDuration({hours:minutes/60}),label);
  }
  assert.equal(subject.resultDuration({hours:24}),'24小时');
});

test('market field defaults to the first current holding and keeps a manual edit',()=>{
  const dashboard={portfolio:{positions:[
    {market:'HK',symbol:'0700.HK',name:'腾讯控股'},
    {market:'US',symbol:'AAPL',name:'Apple'}
  ]},watchlist:[{market:'US',symbol:'MSFT',name:'Microsoft'}]};
  const {node,events}=setup(1000, dashboard);
  assert.equal(node('st-target').value,'HK:0700.HK');
  node('st-target').value='US:MSFT';
  events.get('st-target:input')();
  events.get('st-target:focus')();
  assert.equal(node('st-target').value,'US:MSFT');
  const source=fs.readFileSync(path.resolve(__dirname,'../src/quant_news_monitor/ui/short_term.js'),'utf8');
  assert.doesNotMatch(source,/value="US:NVDA"/);
});

test('current holdings are listed together in one row',()=>{
  const positions=Array.from({length:8},(_,i)=>({market:'US',symbol:'H'+i,name:'Holding '+i}));
  const {node}=setup(1000,{portfolio:{positions},watchlist:[]});
  const items=node('st-holding-list').children||[];
  assert.equal(items.length,8);
  assert.equal(node('st-holding-list').hidden,false);
  assert.deepEqual(items.map(item=>item.dataset.holding),positions.map(row=>'US:'+row.symbol));
  assert.deepEqual(items.map(item=>item.textContent),positions.map(row=>'US:'+row.symbol));
  const css=fs.readFileSync(path.resolve(__dirname,'../src/quant_news_monitor/ui/short_term.css'),'utf8');
  assert.match(css,/\.st-holding-list \{ display: flex; flex-direction: row;/);
  assert.match(css,/\.st-board-canvas \{ display: block; width: 100%;/);
});

test('forecast generates every current holding together',async()=>{
  const positions=Array.from({length:8},(_,i)=>({market:'US',symbol:'H'+i,name:'Holding '+i}));
  const {requests,node}=setup(1000,{portfolio:{positions},watchlist:[]});
  await new Promise(resolve=>setImmediate(resolve));
  const predicts=requests.filter(item=>item.url==='/api/short-term/predict');
  assert.equal(predicts.length,8);
  assert.deepEqual(predicts.map(item=>JSON.parse(item.options.body).symbol).sort(),positions.map(row=>row.symbol).sort());
  assert.match(node('st-output').innerHTML||'',/st-board-canvas/);
  assert.equal((node('st-output').innerHTML.match(/st-holding-card/g)||[]).length,0);
});

test('holding forecasts share one percent chart with a time axis',()=>{
  const {subject,calls,node}=setup();
  const history=Array.from({length:8},(_,i)=>({timestamp:1793388000+i*60,open:100,close:100+i,high:101+i,low:99,volume:10}));
  subject.setBoard([
    {key:'US:AAA',result:{available:true,history,path:[{timestamp:1793388000+8*60,price:109}]}},
    {key:'US:BBB',result:{available:true,history:history.map(point=>({...point,close:50+point.close/10})),path:[{timestamp:1793388000+8*60,price:56}]}}
  ]);
  node('st-target').value='US:AAA';
  subject.drawBoard();
  assert.ok(calls.some(call=>call.method==='lineTo'&&call.stroke==='#285bb1'));
  assert.ok(calls.some(call=>call.method==='lineTo'&&call.stroke==='#b9384c'));
  assert.ok(calls.some(call=>call.method==='setLineDash'&&call.args[0].length===2));
  assert.ok(calls.some(call=>call.method==='fillText'&&String(call.args[0]).includes('%')));
  assert.match(node('st-board-readout').textContent,/US:AAA/);
  assert.match(node('st-board-readout').textContent,/US:BBB/);
});

test('a one-minute forecast draws one finite candle and its exact end time on narrow screens',()=>{
  const {subject,calls}=setup(390),data=minutePrediction();
  data.result.path=data.result.path.slice(0,2);
  data.result.end_timestamp=data.result.path[1].timestamp;
  data.result.projection_basis.horizon_timestamp=data.result.end_timestamp;
  data.result.projection_basis.effective_horizon_minutes=1;
  data.result.duration_minutes=1;
  subject.setData(data);subject.draw();
  const candles=calls.filter(c=>c.method==='strokeRect');
  assert.equal(candles.length,1);
  assert.ok(candles[0].args.every(Number.isFinite));
  assert.equal(subject.plotPath(data.result).at(-1).timestamp,data.result.start_timestamp+60);
});
