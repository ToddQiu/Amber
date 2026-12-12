const api=require('./api');
const w=require('./workspace');
const {instrumentKey}=require('./identifiers');
const KEY='signal.quotes.v1';
const CHART_KEY='signal.charts.v1';
const MODES={intraday:['1m','1d'],daily:['1d','3mo'],weekly:['1wk','1y']};
const finite=value=>typeof value==='number'&&Number.isFinite(value);
function ticker(target){
  const [market,code]=target.split(':');
  if(!['US','HK','CN','KR','FUND','ASSET'].includes(market)||!/^[A-Z0-9.^=_-]{1,24}$/.test(code||''))throw new Error('市场或代码格式无效');
  if(market==='HK'){
    if(!/^\d{1,5}(?:\.HK)?$/.test(code)||Number(code.replace(/\.HK$/,''))===0)throw new Error('港股代码格式无效');
    return instrumentKey(market,code).split(':')[1];
  }
  if(market==='KR')return code.includes('.')?code:code+'.KS';
  if(market==='CN')return code.includes('.')?code:code+(/^[569]/.test(code)?'.SS':/^[48]/.test(code)?'.BJ':'.SZ');
  return code;
}
function parseYahoo(payload,target,mode='intraday'){
  const result=payload&&payload.chart&&payload.chart.result&&payload.chart.result[0];
  if(!result||!result.meta||typeof result.meta.symbol!=='string'||payload.chart.error)throw new Error('来源未返回有效行情，可能限流或不支持该证券');
  if(instrumentKey(target.split(':')[0],result.meta.symbol)!==instrumentKey(target.split(':')[0],ticker(target)))throw new Error('行情主体与请求代码不符');
  const candle=result.indicators&&result.indicators.quote&&result.indicators.quote[0]||{};
  const adjusted=result.indicators?.adjclose?.[0]?.adjclose||[];
  let points=(result.timestamp||[]).flatMap((at,index)=>{
    const values=['open','high','low','close'].map(key=>(candle[key]||[])[index]);
    if(!finite(at)||at*1000>Date.now()+60000||!values.every(value=>finite(value)&&value>0)||values[1]<Math.max(values[0],values[2],values[3])||values[2]>Math.min(values[0],values[1],values[3]))return [];
    const volume=(candle.volume||[])[index];
    return [{time:new Date(at*1000).toISOString(),open:values[0],high:values[1],low:values[2],close:values[3],adjusted_close:mode==='daily'&&finite(adjusted[index])&&adjusted[index]>0?adjusted[index]:null,volume:finite(volume)&&volume>=0?volume:null}];
  }).sort((a,b)=>a.time.localeCompare(b.time));
  if(mode==='intraday'){
    const minutes=new Map();
    for(const point of points){
      const time=new Date(Math.floor(new Date(point.time).getTime()/60000)*60000).toISOString(),prior=minutes.get(time);
      minutes.set(time,prior?{...point,time,open:prior.open,high:Math.max(prior.high,point.high),low:Math.min(prior.low,point.low),
        volume:finite(prior.volume)&&finite(point.volume)?Math.max(prior.volume,point.volume):null}:{...point,time});
    }
    points=[...minutes.values()];
  }
  if(result.meta.dataGranularity&&result.meta.dataGranularity!==MODES[mode][0])throw new Error('来源返回的 K 线周期与请求不符');
  const meta=result.meta;
  let price=meta.regularMarketPrice,at=meta.regularMarketTime,session='regular';
  const latest=points[points.length-1];
  if(mode==='intraday'&&target.startsWith('US:')&&latest&&new Date(latest.time).getTime()>at*1000){
    price=latest.close;at=new Date(latest.time).getTime()/1000;
    const periods=meta.currentTradingPeriod||{};
    session=Object.keys(periods).find(key=>at>=periods[key].start&&at<periods[key].end)||'extended';
  }
  if(!finite(price)||price<=0||!finite(at)||at*1000>Date.now()+60000)throw new Error('报价或来源时间异常');
  let previous=mode==='intraday'?meta.previousClose||meta.chartPreviousClose:null;
  if(mode==='daily'){
    // chartPreviousClose on a multi-month chart is the range baseline, not yesterday's close.
    const offset=finite(meta.gmtoffset)?meta.gmtoffset*1000:0;
    const day=time=>new Date(time+offset).toISOString().slice(0,10),quotedDay=day(at*1000);
    const index=points.findIndex(point=>day(new Date(point.time).getTime())===quotedDay);
    previous=index>0?points[index-1].close:null;
  }
  const market=target.split(':')[0],symbol=target.split(':')[1];
  const quote={market,symbol,name:meta.longName||meta.shortName||symbol,price,price_time:new Date(at*1000).toISOString(),currency:meta.currency,
    previous_close:finite(previous)&&previous>0?previous:null,change_pct:finite(previous)&&previous>0?(price/previous-1)*100:null,
    quote_status:'delayed',source:'Yahoo Finance · 公开参考',session,quote_note:'公开参考行情，未取得实时授权；盘前/盘后注明来源时段，不能保证实时。'};
  return {quote,points,lineOnly:false,interval:MODES[mode][0],note:(mode==='intraday'?'每根 K 线为 1 分钟；缺失分钟不补造，当前分钟可能尚未收完。':'')+quote.quote_note,source:quote.source,target};
}
async function chart(target,mode='daily',options={}){
  if(!MODES[mode])throw new Error('图表周期无效');
  const code=ticker(target);
  if(target.startsWith('FUND:')){
    if(mode==='intraday')throw new Error('中国公募基金没有盘中分时成交行情');
    const response=await api.readSource('https://api.fund.eastmoney.com/f10/lsjz?fundCode='+code+'&pageIndex=1&pageSize=200',3600000);
    let points=parseFundHistory(response.data);
    if(mode==='weekly')points=weekly(points);
    return {points,target,lineOnly:true,source:'天天基金 · 已确认净值',note:'确认单位净值，不是股票开高低收，也不是盘中实时价格。'};
  }
  if(target.startsWith('ASSET:'))return assetChart(code,mode);
  let result;
  try{result=await readYahooChart(target,mode,true,options);}
  catch(error){
    if(mode!=='intraday'||!target.startsWith('US:')||!/^[A-Z][A-Z0-9.-]{0,23}$/.test(code))throw error;
    try{const response=await api.readSource('https://stock.finance.sina.com.cn/usstock/api/jsonp_v2.php/stockChart/US_MinKService.getMinK?symbol='+encodeURIComponent(code)+'&type=1&___qn=3',60000,options);
      result=parseSinaMinutes(response.data,target);
    }catch(fallbackError){throw new Error('主行情源与美股分钟备用源均不可用：'+fallbackError.message);}
  }
  storeQuote(result.quote);return result;
}
function parseFundHistory(data){
  if(!data||![0,'0'].includes(data.ErrCode)||!data.Data||!Array.isArray(data.Data.LSJZList))throw new Error('基金净值来源未返回有效数据');
  const today=new Date(Date.now()+8*3600000).toISOString().slice(0,10);
  const points=data.Data.LSJZList.filter(row=>row&&w.date(row.FSRQ)&&row.FSRQ<=today&&Number.isFinite(Number(row.DWJZ))&&Number(row.DWJZ)>0)
    .map(row=>({time:row.FSRQ,close:Number(row.DWJZ)})).sort((a,b)=>a.time.localeCompare(b.time));
  if(!points.length)throw new Error('基金净值来源没有有效观测值');
  return points;
}
function parseSinaMinutes(payload,target){
  const code=ticker(target);if(!target.startsWith('US:')||!/^[A-Z][A-Z0-9.-]{0,23}$/.test(code))throw new Error('分钟备用源仅支持美股证券代码');
  if(typeof payload!=='string'||payload.length>600000)throw new Error('分钟备用源格式异常');
  // Parse the fixed JSONP envelope as data, never execute provider scripts.
  const match=/^\s*(?:\/\*[\s\S]*?\*\/\s*)?stockChart\(([\s\S]*)\);?\s*$/.exec(payload);
  if(!match)throw new Error('分钟备用源回调格式异常');
  const rows=JSON.parse(match[1]);if(!Array.isArray(rows)||rows.length>5000)throw new Error('分钟备用源记录异常');
  const {easternOffset,easternDay}=require('./earnings'),minutes=new Map();
  const number=value=>typeof value==='number'||typeof value==='string'&&value.trim()?Number(value):NaN;
  for(const row of rows){
    if(!row||typeof row.d!=='string'||!/^20\d{2}-\d{2}-\d{2} \d{2}:\d{2}:00$/.test(row.d))continue;
    const local=Date.parse(row.d.replace(' ','T')+'Z');if(!Number.isFinite(local)||new Date(local).toISOString().slice(0,19).replace('T',' ')!==row.d)continue;
    const date=new Date(local),minute=date.getUTCHours()*60+date.getUTCMinutes();
    if(date.getUTCFullYear()<2007||[0,6].includes(date.getUTCDay())||minute<570||minute>960)continue;
    const stamp=local-easternOffset(local)*3600000;if(stamp>Date.now()+60000)continue;
    const [open,high,low,close,volume]=['o','h','l','c','v'].map(key=>number(row[key]));
    if(![open,high,low,close].every(value=>Number.isFinite(value)&&value>0)||high<Math.max(open,low,close)||low>Math.min(open,close))continue;
    const time=new Date(stamp).toISOString();minutes.set(time,{time,open,high,low,close,volume:Number.isFinite(volume)&&volume>=0?volume:null});
  }
  let points=[...minutes.values()].sort((a,b)=>a.time.localeCompare(b.time));
  if(points.length){const day=easternDay(Date.parse(points[points.length-1].time));points=points.filter(row=>easternDay(Date.parse(row.time))===day);}
  if(points.length<2)throw new Error('分钟备用源没有足够的有效 K 线');
  const latest=points[points.length-1],source='新浪财经 · 美股分钟参考',note='主行情源不可用，显示新浪美股常规时段 1 分钟 K 线；不含盘前盘后，不保证实时。未核验复权口径，除权除息可能跳变。';
  const quote={market:'US',symbol:code,name:code,price:latest.close,price_time:latest.time,currency:'USD',previous_close:null,change_pct:null,
    quote_status:Date.now()-Date.parse(latest.time)>86400000?'stale':'delayed',session:'regular',source,quote_note:note};
  return {target,source,note,quote,points,lineOnly:false,interval:'1m'};
}
async function readYahooChart(target,mode,extended=true,options={}){
  const [interval,defaultRange]=MODES[mode],range=mode==='daily'&&options.research?'6mo':defaultRange,path='/v8/finance/chart/'+encodeURIComponent(ticker(target))+'?interval='+interval+'&range='+range+'&includePrePost='+(mode==='intraday'&&extended?'true':'false');
  let response;
  try{response=await api.readSource('https://query1.finance.yahoo.com'+path,mode==='intraday'?60000:300000,options);}
  catch(_){response=await api.readSource('https://query2.finance.yahoo.com'+path,mode==='intraday'?60000:300000,options);}
  return parseYahoo(response.data,target,mode);
}
function readQuotes(){let rows;try{rows=wx.getStorageSync(KEY);}catch(_){return [];}return Array.isArray(rows)?rows.filter(row=>row&&finite(row.price)&&row.price>0&&typeof row.symbol==='string').map(row=>{
  const age=Date.now()-new Date(row.price_time).getTime();return {...row,quote_status:!Number.isFinite(age)||age< -60000||age>86400000?'stale':row.quote_status};}):[];}
function storeQuote(row){const rows=readQuotes().filter(item=>instrumentKey(item.market,item.symbol)!==instrumentKey(row.market,row.symbol));try{wx.setStorageSync(KEY,[...rows,row].slice(-100));}catch(_){/* Public cache failure must not discard a successful quote. */}}
function validChart(result){return result&&typeof result.source==='string'&&Array.isArray(result.points)&&result.points.length>=2&&result.points.length<=400&&
  result.points.every(row=>row&&typeof row.time==='string'&&Number.isFinite(Date.parse(row.time))&&finite(row.close)&&row.close>0&&
    (result.lineOnly===true||['open','high','low'].every(key=>finite(row[key])&&row[key]>0)&&row.high>=Math.max(row.open,row.close,row.low)&&row.low<=Math.min(row.open,row.close)));}
function cachedChart(target,mode){try{const rows=wx.getStorageSync(CHART_KEY);const row=Array.isArray(rows)&&rows.find(row=>row.target===target&&row.mode===mode);
  return row&&validChart(row.result)?row.result:null;}catch(_){return null;}}
function rememberChart(target,mode,result){
  if(result&&Array.isArray(result.points)&&result.points.length>400)result={...result,points:result.points.slice(-400),note:(result.note||'')+' 缓存仅保留最近 400 根。'};
  if(!MODES[mode]||!validChart(result))return;
  try{const saved=wx.getStorageSync(CHART_KEY),rows=Array.isArray(saved)?saved.filter(row=>row&&!(row.target===target&&row.mode===mode)&&validChart(row.result)):[];
    wx.setStorageSync(CHART_KEY,[...rows,{target,mode,result}].slice(-8));}catch(_){/* A full device cache must not discard a usable chart. */}
}
function weekly(points){const weeks=new Map();for(const row of points.slice().sort((a,b)=>a.time.localeCompare(b.time))){
  const date=new Date(row.time),day=(date.getUTCDay()+6)%7;date.setUTCDate(date.getUTCDate()-day);const key=date.toISOString().slice(0,10);
  const ohlc=['open','high','low','close'].every(field=>finite(row[field])),current=weeks.get(key);
  if(!ohlc){weeks.set(key,{time:row.time,close:row.close});continue;}
  if(!current)weeks.set(key,{...row,week:key,partial:true});
  else weeks.set(key,{...current,time:row.time,high:Math.max(current.high,row.high),low:Math.min(current.low,row.low),close:row.close,
    volume:finite(current.volume)&&finite(row.volume)?current.volume+row.volume:null,week:key,partial:true});
}return [...weeks.values()];}
async function assetChart(key,mode){
  const minuteAssets={
    GOLD:['GC=F','黄金期货 · COMEX','COMEX 黄金期货参考，不是 XAU/USD 现货报价。'],
    OIL:['CL=F','WTI 原油期货','WTI 连续期货参考，具体交割月份以来源为准。'],
    US5Y:['^FVX','五年期美债收益率','Cboe 五年期收益率指标，单位 %；不是债券价格，也不是 DGS5 日频序列。'],
  };
  if(minuteAssets[key]&&(mode==='intraday'||key==='GOLD'||key==='OIL')){
    const [symbol,name,note]=minuteAssets[key],result=await readYahooChart('US:'+symbol,mode,false);
    return {points:result.points,lineOnly:false,interval:result.interval,target:'ASSET:'+key,name,source:result.source,note:note+' '+result.note};
  }
  if(key==='BTC'){
    const granularity=mode==='intraday'?60:86400;
    const response=await api.readSource('https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity='+granularity,60000);
    if(!Array.isArray(response.data))throw new Error('BTC 历史数据格式异常');
    let points=response.data.filter(row=>Array.isArray(row)&&row.length===6&&row.slice(0,5).every(finite)&&row[0]*1000<=Date.now()+60000&&row[1]>0&&row[2]>=Math.max(row[1],row[3],row[4])&&row[1]<=Math.min(row[3],row[4])).map(row=>({time:new Date(row[0]*1000).toISOString(),low:row[1],high:row[2],open:row[3],close:row[4],volume:row[5]})).sort((a,b)=>a.time.localeCompare(b.time));
    if(mode==='weekly')points=weekly(points);
    return {points,target:'ASSET:BTC',lineOnly:false,interval:mode==='intraday'?'1m':mode==='weekly'?'1wk':'1d',source:'Coinbase Exchange',note:mode==='weekly'?'真实日线聚合周 K（UTC 周一开周）；首尾周可能不完整，不补造缺失日。':mode==='intraday'?'每根 K 线为 1 分钟；单次最多最近 300 根，缺失分钟不补造，当前分钟可能尚未收完。单一交易所历史报价。':'单一交易所真实日 K，不保证实时。'};
  }
  if(key==='US5Y'){
    if(mode==='intraday')throw new Error('DGS5 是日频收益率，没有盘中分时');
    const {URLS}=require('./direct'),response=await api.readSource(URLS.treasury+'&cosd='+new Date(Date.now()-370*86400000).toISOString().slice(0,10),3600000);
    if(typeof response.data!=='string'||!response.data.startsWith('observation_date,DGS5'))throw new Error('美债历史格式异常');
    let points=response.data.trim().split(/\r?\n/).slice(1).flatMap(line=>{const match=/^(\d{4}-\d{2}-\d{2}),(\d+(?:\.\d+)?)$/.exec(line);return match?[{time:match[1],close:Number(match[2])}]:[];});
    if(mode==='weekly')points=weekly(points);return {points,target:'ASSET:US5Y',lineOnly:true,source:'FRED / DGS5',note:'日频五年期收益率，单位 %；不是债券价格。'};
  }
  throw new Error('此资产没有对应的历史数据源');
}
async function searchFunds(query){
  if(query.trim().length<2)throw new Error('请输入至少两个字或完整基金代码');
  const response=await api.readSource('https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx?m=1&key='+encodeURIComponent(query.slice(0,60)),300000);
  return parseFundSearch(response.data);
}
function parseFundSearch(data){
  if(!data||Number(data.ErrCode)!==0||!Array.isArray(data.Datas))throw new Error('基金检索来源暂不可用');
  return data.Datas.flatMap(row=>{const base=row.FundBaseInfo||{},code=base.FCODE||row.CODE,name=base.SHORTNAME||row.NAME;
    if(!/^\d{6}$/.test(code)||typeof name!=='string'||!name)return [];
    let quote=null;try{if(w.date(base.FSRQ)&&base.FSRQ<=new Date(Date.now()+8*3600000).toISOString().slice(0,10)&&Number.isFinite(Number(base.DWJZ))&&Number(base.DWJZ)>0)quote={market:'FUND',symbol:code,name,price:Number(base.DWJZ),price_time:base.FSRQ,currency:'CNY',quote_status:'delayed',previous_close:null,change_pct:null,source:'天天基金公开目录 · 披露日净值'};}catch(_){}
    return [{key:'FUND:'+code,name,brief:'中国公募基金 · '+(base.FTYPE||'类型待核验'),symbol:code,quote}];}).slice(0,20);
}
async function refresh(target){
  if(!target.startsWith('FUND:')){
    const [market]=target.split(':'),symbol=ticker(target);
    if(['CN','HK'].includes(market))try{const quote=await require('./public_quotes').fetchQuote(market,symbol);storeQuote(quote);return quote;}catch(_){}
    try{return (await chart(target,'intraday',{recheck:true})).quote;}catch(error){
      if(market!=='US')throw error;const quote=await require('./public_quotes').fetchQuote(market,symbol);storeQuote(quote);return quote;
    }
  }
  const code=ticker(target),row=(await searchFunds(code)).find(item=>item.symbol===code);
  if(!row||!row.quote)throw new Error('该基金暂无有效的披露净值');storeQuote(row.quote);return row.quote;
}
async function refreshRates(){
  const portfolioId=require('./portfolio_books').selected();
  const account=w.read().account,needed=new Set(w.read().positions.map(r=>r.currency));needed.add(account.base_currency||'CNY');needed.add(account.principal_currency||'CNY');needed.add(account.cash_currency||'CNY');
  if([...needed].every(r=>r==='CNY'))return;
  const cny=(await readYahooChart('US:CNY=X','intraday',false,{recheck:true})).quote;
  if(cny.currency!=='CNY')throw new Error('美元兑人民币来源币种不符');
  const rates={USD:cny.price},dates={USD:cny.price_time};
  for(const [currency,symbol] of [['HKD','HKD=X'],['KRW','KRW=X']])if(needed.has(currency)){
    const quote=(await readYahooChart('US:'+symbol,'intraday',false,{recheck:true})).quote;if(quote.currency!==currency)throw new Error('汇率来源币种不符');rates[currency]=cny.price/quote.price;dates[currency]=quote.price_time;
  }
  w.change(value=>{value.account.rates={...value.account.rates,...rates};value.account.rates_as_of=dates;value.account.rates_source='Yahoo Finance 公开参考';},portfolioId);
}
module.exports={chart,cachedChart,rememberChart,parseYahoo,parseSinaMinutes,parseFundHistory,readQuotes,storeQuote,ticker,searchFunds,parseFundSearch,refresh,refreshRates,weekly};
