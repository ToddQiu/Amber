// Opt-in public-source smoke test. No real WeChat storage or owner data is read.
const fs=require('node:fs');
const path=require('node:path');
const storage=new Map();
let mini;const transportErrors=[];
global.wx={getStorageSync:key=>storage.get(key),setStorageSync:(key,value)=>storage.set(key,value),removeStorageSync:key=>storage.delete(key),
  request(options){
    if(mini){const {success,fail,...request}=options;
      mini.evaluate(request=>new Promise(resolve=>wx.request({...request,success:response=>resolve({response}),fail:error=>resolve({error})})),request)
        .then(result=>{if(result.error){transportErrors.push({url:options.url,error:result.error.errMsg});fail(result.error);}else success(result.response);})
        .catch(error=>{transportErrors.push({url:options.url,error:error.message});fail({errMsg:error.message});});return;}
    fetch(options.url,{signal:AbortSignal.timeout(12000)}).then(async response=>{
    const body=await response.text();let data=body;
    if(options.dataType!=='text')try{data=JSON.parse(body);}catch(_){}
    options.success({statusCode:response.status,data,header:Object.fromEntries(response.headers)});
  }).catch(error=>{transportErrors.push({url:options.url,error:error.message});options.fail({errMsg:error.message});});}};
const api=require('../miniprogram/services/api'),quotes=require('../miniprogram/services/quotes');
(async()=>{
  if(process.env.MINI_LIVE_WS)mini=await require('../.qa-runtime/node_modules/miniprogram-automator').connect({wsEndpoint:process.env.MINI_LIVE_WS});
  try{
  const results=[];
  for(const [label,run]of [
    ['news',async()=>{const value=await api.snapshot('overview');return {count:value.data.news.length,warning:value.warning||''};}],
    ['four_market_topics',async()=>{const value=await api.snapshot('market');return {warning:value.warning||'',assets:value.data.assets.map(row=>({key:row.key,status:row.quote_status,source:row.source,asOf:row.price_time,note:row.quote_note}))};}],
    ['us_stock_chart',async()=>{const value=await quotes.chart('US:MSFT','intraday');return {points:value.points.length,source:value.source,asOf:value.points.at(-1)?.time};}],
    ['btc_minute_chart',async()=>{const value=await quotes.chart('ASSET:BTC','intraday');return {points:value.points.length,source:value.source,asOf:value.points.at(-1)?.time};}],
    ['fund_search',async()=>({count:(await quotes.searchFunds('000001')).length})],
    ['fund_nav_chart',async()=>{const value=await quotes.chart('FUND:000001','daily');return {points:value.points.length,source:value.source,asOf:value.points.at(-1)?.time};}]
  ]){
    const started=Date.now();try{const result=await run();results.push({label,status:'returned',...result,elapsedMs:Date.now()-started});}
    catch(error){results.push({label,status:'failed',error:error.message,elapsedMs:Date.now()-started});}
    console.log(JSON.stringify(results.at(-1)));
  }
  const destination=path.resolve(__dirname,'../docs/wechat-release/qa-mobile/'+(mini?'native-live-sources':'live-sources')+'.json');
  fs.mkdirSync(path.dirname(destination),{recursive:true});
  fs.writeFileSync(destination,JSON.stringify({at:new Date().toISOString(),scope:mini?'Actual wx.request through WeChat IDE with domain validation enabled; actual mini-program parsers, isolated Node test storage. Not a physical phone.':'Public HTTPS through this Windows host and the actual mini-program parsers. NOT WeChat request-domain acceptance or phone-network verification.',results,transportErrors,sources:api.sourceStatus()},null,2));
  }finally{if(mini)mini.disconnect();}
})().catch(error=>{console.error(error);process.exitCode=1;});
