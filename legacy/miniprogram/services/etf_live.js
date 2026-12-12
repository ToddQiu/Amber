const api=require('./api');
const etf=require('./etf');
const PREFIX='signal.etf.market.';
function cached(symbol){try{return wx.getStorageSync(PREFIX+symbol)||null;}catch(_){return null;}}
async function load(symbol){
  const url='https://query1.finance.yahoo.com/v8/finance/chart/'+encodeURIComponent(symbol)+'?interval=1d&range=3mo';
  const response=await api.readSource(url,900000),market=response.data&&response.data.chart&&response.data.chart.result&&response.data.chart.result[0];
  if(!etf.etfMarketAnalysis(market,symbol))throw new Error('来源未返回该 ETF 的有效行情，请核对代码');
  const value={market,checked_at:response.fetchedAt};
  try{wx.setStorageSync(PREFIX+symbol,value);}catch(_){value.warning='行情缓存未保存；当前结果仍可查看';}
  return value;
}
module.exports={cached,load};
