const api=require('./api');
function providerKey(market,symbol){
  if(market==='US'&&/^[A-Z][A-Z0-9.-]{0,23}$/.test(symbol))return 'us'+symbol;
  if(market==='HK'&&/^\d{4,5}\.HK$/.test(symbol))return 'hk'+symbol.split('.')[0].padStart(5,'0');
  if(market==='CN'&&/^\d{6}\.(SS|SZ|BJ)$/.test(symbol))return {SS:'sh',SZ:'sz',BJ:'bj'}[symbol.slice(-2)]+symbol.slice(0,6);
  throw new Error('备用来源不支持该证券');
}
function parse(payload,market,symbol){
  const id=providerKey(market,symbol),fields=payload?.data?.[id]?.qt?.[id];
  if(payload?.code!==0||!Array.isArray(fields)||fields.length<47)throw new Error('备用报价缺少完整证券字段');
  const expected=market==='US'?symbol:symbol.split('.')[0].replace(/^0+/,''),actual=String(fields[2]).split('.')[0];
  if((market==='US'?actual:actual.replace(/^0+/,''))!==expected)throw new Error('备用行情主体不符');
  const price=Number(fields[3]),previous=Number(fields[4]);if(!Number.isFinite(price)||price<=0)throw new Error('备用价格无效');
  const raw=String(fields[30]),match=(market==='CN'?/^(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)$/:/^(\d{4})[-/](\d\d)[-/](\d\d) (\d\d):(\d\d):(\d\d)$/).exec(raw);
  if(!match)throw new Error('备用行情来源时间无效');
  const [y,m,d,h,min,s]=match.slice(1).map(Number),local=Date.UTC(y,m-1,d,h,min,s),offset=market==='US'?require('./earnings').easternOffset(local):8,at=local-offset*3600000;
  if(!Number.isFinite(at)||at>Date.now()+60000||new Date(local).toISOString().slice(0,10)!==`${y}-${String(m).padStart(2,'0')}-${String(d).padStart(2,'0')}`)throw new Error('备用行情日期异常');
  return {market,symbol,name:market==='US'?fields[46]:fields[1],price,previous_close:previous>0?previous:null,change_pct:previous>0?(price/previous-1)*100:null,
    currency:{US:'USD',HK:'HKD',CN:'CNY'}[market],price_time:new Date(at).toISOString(),quote_status:Date.now()-at>7*86400000?'stale':'delayed',source:'腾讯财经 · 公开参考',source_url:'https://gu.qq.com/'+id,quote_note:'保留来源最后报价，不保证实时；报价时间不是本次获取时间。'};
}
async function fetchQuote(market,symbol){const response=await api.readSource('https://web.ifzq.gtimg.cn/appstock/app/minute/query?code='+providerKey(market,symbol),60000,{recheck:true});return parse(response.data,market,symbol);}
module.exports={parse,fetchQuote,providerKey};
