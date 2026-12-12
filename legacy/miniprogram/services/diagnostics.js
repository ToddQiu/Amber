const api = require('./api');
const direct = require('./direct');
const quotes = require('./quotes');

function candles(data) {
  const chart = quotes.parseYahoo(data, 'US:MSFT', 'daily');
  if (!chart.points.length) throw new Error('来源未返回有效 K 线');
  return chart.points.length+' 根日 K · 数据截至 '+chart.points[chart.points.length-1].time;
}
const probes = [
  {label:'中文新闻',url:()=>direct.URLS.news,parse:(data,at)=>{
    const rows=direct.parseNews(data,at);if(!rows.length)throw new Error('来源可达，但近七日没有有效资讯');return rows.length+' 条近七日资讯';}},
  {label:'黄金现货',url:()=>direct.URLS.gold,parse:data=>direct.parseGold(data).price_time},
  {label:'BTC 现货',url:()=>direct.URLS.btc,parse:data=>direct.parseBtc(data).price_time},
  {label:'原油参考',url:()=>direct.URLS.oil,parse:data=>direct.parseOil(data).price_time},
  {label:'五年期美债',url:()=>direct.URLS.treasury+'&cosd='+new Date(Date.now()-30*86400000).toISOString().slice(0,10),parse:data=>direct.parseTreasury(data).price_time},
  ...['query1','query2'].map((host,index)=>({label:index?'备用股票图表':'股票图表',
    url:()=> 'https://'+host+'.finance.yahoo.com/v8/finance/chart/MSFT?interval=1d&range=3mo',parse:candles})),
  {label:'基金检索',url:()=> 'https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx?m=1&key=000001',parse:data=>{
    const rows=quotes.parseFundSearch(data);if(!rows.length)throw new Error('样本基金检索未返回有效结果');return rows.length+' 条基金结果';}},
  {label:'基金净值',url:()=> 'https://api.fund.eastmoney.com/f10/lsjz?fundCode=000001&pageIndex=1&pageSize=200',parse:data=>{
    const rows=quotes.parseFundHistory(data);return rows.length+' 条净值 · 数据截至 '+rows[rows.length-1].time;}},
  {label:'备用证券报价',url:()=> 'https://web.ifzq.gtimg.cn/appstock/app/minute/query?code=usAAPL',parse:data=>require('./public_quotes').parse(data,'US','AAPL').price_time},
  {label:'年度一致预期',url:()=> 'https://api.nasdaq.com/api/analyst/MSFT/earnings-forecast',parse:(data,at)=>{
    const core=require('./portfolio_research_core'),snapshot=core.consensusSnapshot(data,'US:MSFT',at),model=core.consensusModel('US:MSFT',snapshot);
    const valid=model.rows.filter(r=>core.finite(r.eps)&&r.samples>=2);if(!valid.length)throw new Error('来源未返回有效年度一致预期');return valid.length+' 个财年；预测币种及会计口径仍须核验';}},
  {label:'同行财务指标',url:()=> 'https://scanner.tradingview.com/america/scan',
    body:{symbols:{tickers:['NASDAQ:AAPL'],query:{types:[]}},columns:['name','market_cap_basic']},parse:data=>{
      const row=data?.data?.find(r=>r.s==='NASDAQ:AAPL');
      if(!row||row.d?.[0]!=='AAPL'||!Number.isFinite(row.d[1])||row.d[1]<=0)throw new Error('同行来源缺少有效市值');return 'AAPL 市值样本有效';}}
];
let rows=[],pending=null;
function state(){return {checking:!!pending,rows:rows.map(row=>({...row}))};}
function check(onProgress=()=>{}){
  if(pending)return pending;
  const urls=probes.map(probe=>probe.url());
  rows=probes.map((probe,index)=>({label:probe.label,host:urls[index].match(/^https:\/\/[^/]+/)[0],phase:'waiting',status:'等待检查',time:'',detail:''}));
  let next=0;
  const publish=()=>{try{onProgress(state());}catch(_){ /* Leaving the page must not interrupt diagnostics. */ }};
  async function worker(){
    while(next<probes.length){
      const index=next++,probe=probes[index];
      rows[index]={...rows[index],phase:'checking',status:'检查中'};publish();
      let stage='request';
      try{
        const result=await api.readSource(urls[index],0,{recheck:true,...(probe.body?{body:probe.body}:{})});stage='data';
        const detail=probe.parse(result.data,result.fetchedAt);
        rows[index]={...rows[index],phase:'ok',status:'样本数据有效',time:result.fetchedAt,detail};
      }catch(error){rows[index]={...rows[index],phase:'error',status:stage==='data'?'响应数据不可用':'请求失败',time:new Date().toISOString(),detail:error.message};}
      publish();
    }
  }
  // Start after pending is assigned so every progress event has a consistent running state.
  pending=Promise.resolve().then(()=>Promise.all([worker(),worker(),worker()])).then(()=>state().rows).finally(()=>{pending=null;publish();});
  return pending;
}
module.exports={check,state};
