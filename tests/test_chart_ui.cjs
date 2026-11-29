const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const vm = require('node:vm');

function setup() {
  const nodes = new Map();
  const calls = [];
  const drawCalls = [];
  const drawing = {globalAlpha:1, measureText:value=>({width:String(value).length*6})};
  for (const method of ['setTransform','clearRect','fillRect','beginPath','moveTo','lineTo','stroke','fill','closePath','fillText','save','restore','setLineDash','arc']) {
    drawing[method] = function(...args) { drawCalls.push({method,args,fill:this.fillStyle,stroke:this.strokeStyle,alpha:this.globalAlpha}); };
  }
  const canvas = {clientWidth:400,clientHeight:300,getContext:()=>drawing};
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, {textContent: '', hidden: true, setAttribute() {}, removeAttribute() {}});
    return nodes.get(id);
  };
  const context = vm.createContext({
    URLSearchParams,
    document: {addEventListener() {}, getElementById: node},
    window: {requestAnimationFrame() {}},
    getComputedStyle: () => ({fontFamily: 'KaiTi, serif'}),
    apiMock: url => new Promise((resolve, reject) => calls.push({url, resolve, reject})),
    canvasMock: canvas,
  });
  const run = code => vm.runInContext(code, context);
  run(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/app.js'), 'utf8'));
  run(`api = (...args) => apiMock(...args);
    briefAfterTitle = () => {};
    renderPortfolioTechnicalAnalysis = () => {};
    syncPortfolioChartPeriodControls = () => {};
    syncPortfolioChartPolling = () => {};
    state.portfolioChartItem = {market:'US',symbol:'AAPL',name:'Apple',currency:'USD'};
    state.portfolioChartMode = 'intraday'; state.portfolioChartPeriod = '1d';`);
  return {calls, run, node, canvas, drawCalls};
}

const chart = latest => ({mode: 'intraday', kind: 'intraday', symbol: 'AAPL', period: '1d', interval: '1m',
  stats: {latest, change_pct: 1, high: latest, low: latest - 1, points: 2, latest_timestamp: 1789027200},
  note: '分钟行情，含盘前盘后', source: 'Yahoo Finance', source_url: 'https://finance.yahoo.com/quote/AAPL/chart/', candles: []});

test('missing technical values never turn into zero, while a genuine zero is preserved',()=>{
  const {run}=setup();
  for(const value of ['null','undefined','true','""','" "','NaN','Infinity'])assert.equal(run(`formatTechnicalIndicator({value:${value}})`),'--');
  assert.equal(run('formatTechnicalIndicator({value:0})'),'0.0');
  assert.equal(run('formatTechnicalIndicator({value:0,format:"signed"})'),'+0.0000');
});

test('index candles display precise points, never a stock currency',()=>{
  const {run}=setup();
  assert.equal(run('formatPortfolioChartValue(5917.53,{market:"KR",currency:"KRW",instrument_type:"INDEX"})'),'5,917.53 点');
  assert.equal(run('formatPortfolioChartValue(5917.53,{instrument_type:"INDEX"},false)'),'5,917.53');
});

test('reference charts expose their own percentage baseline and futures point unit',async()=>{
  const {calls,run,node}=setup();
  run("state.portfolioChartItem={market:'US',symbol:'NQ=F',name:'纳指100期货',instrument_type:'FUTURE',unit:'points',currency:'USD'}");
  let request=run('loadPortfolioChart()');
  calls[0].resolve({...chart(25500),symbol:'NQ=F',currency:'USD',stats:{...chart(25500).stats,baseline_label:'较来源前收'}});
  await request;
  assert.equal(node('portfolio-chart-latest').textContent,'25,500.00 点');
  assert.equal(node('portfolio-chart-change').title,'较来源前收');
  run("state.portfolioChartItem={market:'US',symbol:'SOXX',name:'SOXX 半导体 ETF',instrument_type:'ETF',unit:'USD',currency:'USD'}");
  request=run('loadPortfolioChart()');
  calls[1].resolve({...chart(250),symbol:'SOXX',currency:'USD',stats:{...chart(250).stats,baseline_label:'较常规收盘'}});
  await request;
  assert.doesNotMatch(node('portfolio-chart-latest').textContent,/点/);
  assert.equal(node('portfolio-chart-change').title,'较常规收盘');
});

test('CFD close-only samples render a finite price line and tooltip without fabricated OHLC or volume',async()=>{
  const {calls,run,node,drawCalls}=setup();
  const samples={...chart(26500),symbol:'NQ.CFD',kind:'price_line',currency:'USD',exchange_timezone:'Asia/Shanghai',
    stats:{...chart(26500).stats,points:2,baseline_label:'较来源前收盘'},candles:[
      {timestamp:1789027140,datetime:'2026-09-10T05:19:00Z',date:'2026-09-10',session:'reference',close:26490},
      {timestamp:1789027200,datetime:'2026-09-10T05:20:00Z',date:'2026-09-10',session:'reference',close:26500}]};
  run("state.portfolioChartItem={market:'US',symbol:'NQ.CFD',name:'纳指CFD',instrument_type:'CFD',unit:'points',currency:'USD'}");
  const request=run('loadPortfolioChart()');calls[0].resolve(samples);await request;
  assert.equal(node('portfolio-chart-kind').textContent,'分时采样');
  assert.equal(node('portfolio-chart-price-label').textContent,'最新采样报价');
  assert.equal(node('portfolio-chart-high-label').textContent,'采样最高');
  assert.equal(node('portfolio-chart-low-label').textContent,'采样最低');
  assert.equal(node('portfolio-chart-points').textContent,'2 个采样点');
  run(`state.portfolioChartData=${JSON.stringify(samples)};drawPortfolioChart(canvasMock,state.portfolioChartData)`);
  assert.equal(drawCalls.filter(call=>call.method==='fillRect').length,1,'only the background is a rectangle; no fake candles/volume');
  assert.ok(drawCalls.some(call=>call.method==='stroke'&&call.stroke==='#b9384c'));
  assert.ok(drawCalls.filter(call=>['moveTo','lineTo'].includes(call.method)).every(call=>call.args.every(Number.isFinite)));
  run(`canvasMock.getBoundingClientRect=()=>({left:0,top:0,width:400,height:300});
    document.getElementById('portfolio-chart-stage').getBoundingClientRect=()=>({left:0,top:0,width:400,height:300});
    el=(tag,cls,text)=>({textContent:text});
    globalThis.tip=document.getElementById('portfolio-chart-tooltip');tip.style={};tip.offsetWidth=180;tip.offsetHeight=50;
    tip.replaceChildren=(...children)=>{tip.children=children};tip.append=(...children)=>tip.children.push(...children);
    updatePortfolioChartTooltip({currentTarget:canvasMock,clientX:200,clientY:100});`);
  assert.match(run('tip.children.map(c=>c.textContent).join(" ")'),/采样报价.*点/);
  assert.doesNotMatch(run('tip.children.map(c=>c.textContent).join(" ")'),/成交量|开 |高 |低 |收 /);
});

test('CFD sample views reject unsupported candle intervals and daily or five-day requests',async()=>{
  const {calls,run}=setup();
  run("state.portfolioChartItem={market:'US',symbol:'NQ.CFD',instrument_type:'CFD'}");
  await run('selectPortfolioChartInterval("5m")');assert.equal(calls.length,0);
  await run('state.portfolioChartMode="daily";loadPortfolioChart()');assert.equal(calls.length,0);
  await run('state.portfolioChartMode="intraday";state.portfolioChartPeriod="5d";loadPortfolioChart()');assert.equal(calls.length,0);
});

test('failed silent refresh keeps the matching chart and labels it as old data', async () => {
  const {calls, run, node} = setup();
  run(`state.portfolioChartData = ${JSON.stringify(chart(100))}; state.portfolioChartLoadedKey = 'US:AAPL:intraday:1d:1m';`);
  const request = run('loadPortfolioChart({silent:true})');
  calls[0].reject(new Error('行情连接中断'));
  await request;
  assert.equal(run('state.portfolioChartData.stats.latest'), 100);
  assert.match(node('portfolio-chart-note').textContent, /保留上一份图表.*数据截至/);
  assert.equal(node('portfolio-chart-status').hidden, true);
  assert.equal(run('state.portfolioChartLoading'), false);
});

test('initial automatic failure shows an error instead of remaining in loading state', async () => {
  const {calls, run, node} = setup();
  const request = run('loadPortfolioChart({silent:true})');
  calls[0].reject(Object.assign(new Error('请求受限'), {retryAfterSeconds: 120}));
  await request;
  assert.match(node('portfolio-chart-status').textContent, /请求受限/);
  assert.equal(node('portfolio-chart-status').hidden, false);
  await run('loadPortfolioChart()');
  assert.equal(calls.length, 1);
  assert.match(node('portfolio-chart-status').textContent, /秒后可重试/);
});

test('switching chart modes never retains data from another mode', async () => {
  const {calls, run, node} = setup();
  run(`state.portfolioChartData = ${JSON.stringify({...chart(100), mode:'daily'})}; state.portfolioChartLoadedKey = 'US:AAPL:daily:3m';`);
  const request = run('loadPortfolioChart({silent:true})');
  calls[0].reject(new Error('暂不可用'));
  await request;
  assert.equal(run('state.portfolioChartData'), null);
  assert.equal(node('portfolio-chart-latest').textContent, '--');
  assert.match(node('portfolio-chart-status').textContent, /暂不可用/);
});

test('successful recovery replaces retained data and removes the failure note', async () => {
  const {calls, run, node} = setup();
  run(`state.portfolioChartData = ${JSON.stringify(chart(100))}; state.portfolioChartLoadedKey = 'US:AAPL:intraday:1d:1m';`);
  let request = run('loadPortfolioChart({silent:true})');
  calls[0].reject(new Error('连接中断'));
  await request;
  request = run('loadPortfolioChart({silent:true})');
  calls[1].resolve(chart(101));
  await request;
  assert.equal(run('state.portfolioChartData.stats.latest'), 101);
  assert.match(node('portfolio-chart-note').textContent, /^分钟行情，含盘前盘后.*数据截至/);
  assert.equal(run('state.portfolioChartRetryAt'), 0);
});

test('backup charts display their actual denominator and instrument instead of original spot/USD labels', async () => {
  const {calls,run,node}=setup();
  run("state.portfolioChartItem={market:'ASSET',symbol:'BTC',name:'Bitcoin',currency:'USD'}");
  const request=run('loadPortfolioChart()');
  calls[0].resolve({...chart(100),symbol:'BTCUSDT',currency:'USDT',source:'Binance',
    instrument_note:'BTC/USDT，不是 Coinbase BTC/USD'});
  await request;
  assert.match(node('portfolio-chart-latest').textContent,/USDT/);
  assert.match(node('portfolio-chart-title-brief').textContent,/不是 Coinbase/);
  assert.match(node('portfolio-chart-note').textContent,/数据截至/);
});

test('recovering the primary source clears alternate-asset labels and units', async () => {
  const {calls,run,node}=setup();
  run("state.portfolioChartItem={market:'ASSET',symbol:'BTC',name:'Bitcoin',currency:'USD'}");
  let request=run('loadPortfolioChart()');
  calls[0].resolve({...chart(100),currency:'USDT',instrument_note:'BTC/USDT 备用图'});await request;
  request=run('loadPortfolioChart()');
  calls[1].resolve({...chart(101),currency:'USD',instrument_note:'Coinbase BTC/USD'});await request;
  assert.doesNotMatch(node('portfolio-chart-latest').textContent,/USDT/);
  assert.equal(node('portfolio-chart-title-brief').textContent,'Coinbase BTC/USD');
});

test('closed sessions show saved minute data with its original cutoff and no empty error overlay', async () => {
  const {calls,run,node}=setup();
  const request=run('loadPortfolioChart()');
  calls[0].resolve({...chart(100),session_status:'closed',retained_from_cache:true,note:'休市，保留最近有效行情。'});
  await request;
  assert.equal(node('portfolio-chart-price-label').textContent,'休市前分钟收');
  assert.match(node('portfolio-chart-kind').textContent,/休市/);
  assert.match(node('portfolio-chart-note').textContent,/数据截至/);
  assert.equal(node('portfolio-chart-status').hidden,true);
  assert.equal(run('state.portfolioChartData.stats.latest_timestamp'),1789027200);
});

test('chart cutoffs show exchange-local minute time and date-only daily closes', () => {
  const {run}=setup();
  assert.match(run(`portfolioChartCutoff({mode:'intraday',exchange_timezone:'Asia/Seoul',stats:{latest_timestamp:1791441000}})`),/2026\/10\/08 15:30.*首尔时间/);
  assert.equal(run(`portfolioChartCutoff({mode:'daily',candles:[{date:'2026-10-09'}],stats:{latest_timestamp:1791532800}})`),'2026/10/09');
  assert.doesNotMatch(run(`portfolioChartCutoff({mode:'weekly',stats:{latest_timestamp:1791532800}})`),/:/);
  assert.equal(run(`portfolioChartCutoff({mode:'intraday',stats:{}})`),'');
});

test('intraday draws rising/falling bodies and wicks, not an area line; preserves volume and margins', () => {
  const {run,canvas,drawCalls}=setup();
  const data={...chart(102),candles:[
    {date:'2026-09-03',timestamp:1788393600,open:100,high:105,low:99,close:103,volume:10},
    {date:'2026-09-03',timestamp:1788393660,open:103,high:106,low:98,close:102,volume:20},
  ]};
  run(`state.portfolioChartData=${JSON.stringify(data)};drawPortfolioChart(canvasMock,state.portfolioChartData)`);
  assert.equal(canvas.getContext('2d').font, '11px KaiTi, serif');
  const bodies=drawCalls.filter(row=>row.method==='fillRect'&&['#b9384c','#167459'].includes(row.fill)&&row.alpha===1);
  assert.deepEqual(bodies.map(row=>row.fill),['#b9384c','#167459']);
  assert.equal(drawCalls.filter(row=>row.method==='stroke'&&['#b9384c','#167459'].includes(row.stroke)).length,2);
  assert.equal(drawCalls.filter(row=>row.method==='fillRect'&&row.alpha===0.34).length,2);
  assert.equal(drawCalls.filter(row=>row.method==='closePath').length,0);
  const {left,right}=canvas._portfolioChartGeometry;
  assert.ok(bodies.every(row=>row.args[0]>=left&&row.args[0]+row.args[2]<=right));
});

test('minute history has a readable latest window, earlier navigation, and follows new bars only at the end', () => {
  const {run,canvas,node}=setup();
  const data={...chart(102),candles:Array.from({length:200},(_,i)=>({date:'2026-09-03',timestamp:1788393600+i*60,open:100,high:105,low:99,close:102,volume:10}))};
  run(`state.portfolioChartData=${JSON.stringify(data)};drawPortfolioChart(canvasMock,state.portfolioChartData)`);
  const count=canvas._portfolioChartGeometry.entries.length;
  assert.ok(count>=30&&count<100);
  assert.equal(canvas._portfolioChartGeometry.offset,200-count);
  assert.equal(node('portfolio-chart-navigator').hidden,false);
  run('state.portfolioChartWindowStart=10;drawPortfolioChart(canvasMock,state.portfolioChartData)');
  assert.equal(canvas._portfolioChartGeometry.entries[0].timestamp,data.candles[10].timestamp);
  run('state.portfolioChartData.candles.push({...state.portfolioChartData.candles.at(-1),timestamp:1788405600});drawPortfolioChart(canvasMock,state.portfolioChartData)');
  assert.equal(canvas._portfolioChartGeometry.offset,10);
  run('state.portfolioChartWindowStart=null;drawPortfolioChart(canvasMock,state.portfolioChartData)');
  assert.equal(canvas._portfolioChartGeometry.offset,201-count);
});

test('fund NAV remains a line with no fabricated candle bodies or volume', () => {
  const {run,drawCalls}=setup();
  run(`drawPortfolioChart(canvasMock,{kind:'nav',mode:'daily',points:[{date:'2026-09-01',nav:1},{date:'2026-09-02',nav:1.1}]})`);
  assert.equal(drawCalls.filter(row=>row.method==='closePath').length,1);
  assert.equal(drawCalls.filter(row=>row.method==='fillRect'&&row.fill!=='#ffffff').length,0);
});

test('the compact interval dropdown keeps seconds unavailable and contains the common minute intervals', () => {
  const html=readFileSync(resolve(__dirname,'../src/quant_news_monitor/ui/index.html'),'utf8');
  const select=html.match(/<select id="portfolio-chart-candle-interval"[\s\S]*?<\/select>/)[0];
  for(const value of ['1m','5m','10m','15m','30m','60m']) assert.match(select,new RegExp(`value="${value}"`));
  for(const value of ['1s','30s']) assert.match(select,new RegExp(`value="${value}" disabled`));
  assert.doesNotMatch(html,/data-chart-mode="intraday"/);
});

test('selecting an interval activates intraday, sends the selected period and labels the returned candles', async () => {
  const {run,calls,node}=setup();
  run("state.portfolioChartMode='daily';state.portfolioChartPeriod='3m'");
  for(const interval of ['5m','10m','30m','60m','1m']) {
    const request=run(`selectPortfolioChartInterval('${interval}')`);
    const call=calls.at(-1),query=new URLSearchParams(call.url.split('?')[1]);
    assert.equal(query.get('mode'),'intraday');assert.equal(query.get('period'),'1d');assert.equal(query.get('interval'),interval);
    call.resolve({...chart(102),interval});await request;
    assert.match(node('portfolio-chart-kind').textContent,new RegExp(`${parseInt(interval)} 分钟 K`));
    assert.match(node('portfolio-chart-interval').textContent,new RegExp(`${parseInt(interval)} 分钟`));
  }
});

test('switching intervals clears the old chart and ignores a late response from another interval', async () => {
  const {run,calls,node}=setup();
  run(`state.portfolioChartData=${JSON.stringify(chart(100))};state.portfolioChartLoadedKey='US:AAPL:intraday:1d:1m'`);
  const first=run("selectPortfolioChartInterval('5m')");
  assert.equal(run('state.portfolioChartData'),null);
  const second=run("selectPortfolioChartInterval('30m')");
  calls[1].resolve({...chart(103),interval:'30m'});await second;
  calls[0].resolve({...chart(101),interval:'5m'});await first;
  assert.equal(run('state.portfolioChartData.interval'),'30m');
  assert.match(node('portfolio-chart-kind').textContent,/30 分钟 K/);
  const failed=run("selectPortfolioChartInterval('10m')");
  calls[2].reject(new Error('暂不可用'));await failed;
  assert.equal(run('state.portfolioChartData'),null);
});

test('unsupported seconds and fund intervals do not load; intraday interval selection preserves the five-day window', async () => {
  const {run,calls}=setup();
  run("selectPortfolioChartInterval('1s');selectPortfolioChartInterval('30s')");
  assert.equal(calls.length,0);
  run("state.portfolioChartItem.market='FUND';selectPortfolioChartInterval('5m')");
  assert.equal(calls.length,0);
  run("state.portfolioChartItem.market='US';state.portfolioChartPeriod='5d'");
  const pending=run("selectPortfolioChartInterval('15m')");
  assert.match(calls[0].url,/period=5d/);
  calls[0].resolve({...chart(100),interval:'15m',period:'5d'});await pending;
});
