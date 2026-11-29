function newsId(row) {
  let value=2166136261;
  for(const character of (row.url||'')+'|'+row.title)value=Math.imul(value^character.charCodeAt(0),16777619);
  return 'n'+(value>>>0).toString(36);
}
function instrumentKey(market,symbol){
  market=String(market||'').toUpperCase();symbol=String(symbol||'').toUpperCase();
  if(market==='HK'&&/^\d{1,5}(?:\.HK)?$/.test(symbol))symbol=String(Number(symbol.replace(/\.HK$/,''))).padStart(4,'0')+'.HK';
  return market+':'+symbol;
}
function defaultCurrency(market){return {US:'USD',HK:'HKD',CN:'CNY',KR:'KRW',FUND:'CNY',ASSET:'USD'}[market]||'USD';}
module.exports={newsId,instrumentKey,defaultCurrency};
