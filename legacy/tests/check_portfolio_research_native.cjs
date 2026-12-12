const automator=require('../.qa-runtime/node_modules/miniprogram-automator'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const out=process.argv[2],base=process.argv[3];if(!out||!base)throw Error('QA output and isolated fixture URL required');
const timeout=setTimeout(()=>{console.error('Native test timed out');process.exit(1);},150000);
(async()=>{
 const research=await (await fetch(base+'/api/portfolio/research')).json();research.records=[];research.imports=[];
 const now=new Date().toISOString(),workspace={schema:1,cards:[],positions:['AAPL','MSFT'].map((symbol,i)=>({id:'qa-'+i,name:'Old label',symbol,market:'US',currency:'USD',quantity:2,cost:100,manual_price:null,business:''})),account:{base_currency:'USD',principal:2800,principal_currency:'CNY',cash:70,cash_currency:'CNY',rates:{CNY:1,USD:7}},funds:{},forecasts:[],inputs:[],social:[],alerts:[],watchlist:[],alertSettings:{enabled:false,gold:0.5,btc:1}};
 const seed={'signal.workspace.v1':workspace,'signal.portfolio-research.v1':research,'signal.quotes.v1':['AAPL','MSFT'].map(symbol=>({market:'US',symbol,currency:'USD',price:120,price_time:now,quote_status:'delayed',source:'QA synthetic quote'}))};
 console.log('Connecting to isolated WeChat IDE');
 const mini=await automator.connect({wsEndpoint:'ws://127.0.0.1:9427'}),exceptions=[];mini.on('exception',e=>exceptions.push(e));fs.mkdirSync(out,{recursive:true});
 console.log('Installing storage mocks');
 try{
  await mini.mockWxMethod('getStorageSync',(key,seed)=>{const app=getApp();if(!app.qaStore)app.qaStore=seed;return app.qaStore[key];},seed);
  await mini.mockWxMethod('setStorageSync',(key,value)=>{getApp().qaStore[key]=value;});
  await mini.mockWxMethod('request',options=>options.fail({errMsg:'QA network unavailable'}));
  console.log('Opening native research page');
  let page=await mini.reLaunch('/pages/portfolio-research/index');await page.waitFor('.page-title');
  console.log('Checking portfolio metrics');
  assert.equal((await page.data('summary'))[0].value,'490.00');assert.equal(await page.data('baseCurrency'),'USD');assert.equal(await page.data('events').then(r=>r.length),1);
  await mini.screenshot({path:path.join(out,'native-portfolio-analysis.png')});
  await (await page.$('textarea[data-key="note"]')).input('QA: source-backed conditions and counterevidence');
  console.log('Freezing research record');
  await page.waitFor('#pr-native-freeze');await (await page.$('#pr-native-freeze')).tap();await page.waitFor(async()=> (await page.data('backtestRows')).length===1);
  assert.equal((await page.data('backtestRows'))[0].status,'pending');
  console.log('Checking native editor');
  page=await mini.navigateTo('/pages/editor/index?kind=position');await page.waitFor('.page-title');
  await (await page.$('input[data-key="symbol"]')).input('AAPL');await page.waitFor(async()=> (await page.data('fields')).find(r=>r.key==='name').value==='Apple Inc.');
  const name=(await page.data('fields')).find(r=>r.key==='name');assert.equal(name.type,'readonly');
  await mini.screenshot({path:path.join(out,'native-security-identity.png')});
  const geometry=await mini.evaluate(()=>new Promise(resolve=>{wx.createSelectorQuery().selectAll('.surface .field').boundingClientRect(rows=>{const width=wx.getSystemInfoSync().windowWidth;resolve({width,overflow:rows.filter(r=>r.width&&r.right>width+2).length});}).exec();}));
  assert.equal(geometry.overflow,0);
  assert.deepEqual(exceptions,[]);fs.writeFileSync(path.join(out,'native-portfolio-report.json'),JSON.stringify({scope:'Official WeChat IDE, mocked private data and network; not physical-device acceptance',geometry,checks:['portfolio-metrics','base-currency','event','freeze-persistence','readonly-company-name'],exceptions},null,2));
  console.log('PASS native WeChat compilation, portfolio analysis, frozen record and automatic formal name.');
 }finally{for(const name of ['getStorageSync','setStorageSync','request'])await mini.restoreWxMethod(name).catch(()=>{});mini.disconnect();clearTimeout(timeout);}
})().catch(error=>{clearTimeout(timeout);console.error(error.stack);process.exitCode=1;});
