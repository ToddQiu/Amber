// Generated from desktop research.js by sync_mini_etf.cjs.
const etfCatalog = {
  IGV: {name:"iShares Expanded Tech-Software Sector ETF", theme:"广义软件", scope:"北美软件，兼有部分互动媒体与服务", weighting:"修正市值加权", fee:0.38, feeDate:"2026-10-06 官网核验", declared:"106 个股票 / 111 条项目 · 2026-10-02（用户说明，待导入核验）", source:"https://www.ishares.com/us/products/239771/ishares-north-american-techsoftware-etf", methodology:"https://www.spglobal.com/spdji/en/indices/equity/sp-north-american-expanded-technology-software-index-custom/", focus:"软件行业整体收入、企业 IT 预算与龙头现金流。市值加权并不等于每家公司风险相同。", condition:"收入与现金流改善，估值没有完全透支增长；需逐项核对财报。", invalidation:"IT 支出放缓、龙头增长或现金流走弱，或估值压缩抵消盈利增长。"},
  XSW: {name:"State Street SPDR S&P Software & Services ETF", theme:"软件与服务等权", scope:"应用 / 系统软件、互动娱乐、IT 咨询等", weighting:"修正等权；再平衡后会漂移", fee:0.35, feeDate:"2026-10-06 官网核验", declared:"131 个股票 / 133 条项目 · 2026-10-05（用户说明，待导入核验）", source:"https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-software-services-etf-xsw", focus:"软件行情能否从少数龙头扩散到更多公司。等权不等于低波动，也不等于每天权重相同。", condition:"行业改善具有广度，中小公司利润与融资环境也改善。", invalidation:"上涨仅集中于少数巨头，或较小公司的盈利、融资能力恶化。"},
  WCLD: {name:"WisdomTree Cloud Computing Fund", theme:"云软件", scope:"美国上市、以云软件与服务为主的企业（含 ADR）", weighting:"BVP Nasdaq Emerging Cloud Index 等权", fee:0.45, feeDate:"2026-10-05 官网资料", declared:"65 个股票 / 67 条项目 · 2026-10-05（用户说明，待导入核验）", source:"https://www.wisdomtree.com/us/products/megatrends/wcld", focus:"云收入、续费、净收入留存与自由现金流。聚焦云软件，不等于包揽所有 AI 或云基础设施龙头。", condition:"续费和增长改善，同时现金流质量提高，估值与增长相匹配。", invalidation:"增长减速、客户缩减订阅，或价格竞争与 AI 替代削弱单位经济。"},
  BUG: {name:"Global X Cybersecurity ETF", theme:"网络安全", scope:"网络安全企业；包含非美国上市证券", weighting:"持仓非等权；市值加权约束见官方 2023 摘要", fee:0.50, feeDate:"2026-10-05 官网资料", source:"https://www.globalxetfs.com/funds/bug", methodology:"https://assets.globalxetfs.com/funds/documents/bug/Index-Methodology-Summary.pdf", focus:"安全预算、续费、平台整合和竞争。安全需求长期存在，不代表成分公司每个季度都能增长。", condition:"订单与续费改善，竞争没有显著侵蚀利润，主要持仓估值合理。", invalidation:"大客户削减预算、竞争压价，或产品事故与集中持仓拖累经营。"},
};
const etfSymbols = Object.keys(etfCatalog);
const etfTypes = {stock:"股票",cash:"现金 / 货币基金",future:"期货",other:"其他"};

function parseEtfSelection(value) {
  const symbols=[...new Set(String(value).toUpperCase().trim().split(/[\s,，、;；]+/).filter(Boolean))];
  if (!symbols.length || symbols.length>6 || symbols.some(symbol=>! /^[A-Z0-9][A-Z0-9.\-]{0,14}$/.test(symbol))) throw Error("请输入 1 至 6 个 ETF 代码，以逗号或空格分隔。");
  return symbols;
}

function etfMeta(symbol, market) {
  return etfCatalog[symbol] || {name:market?.meta?.longName || symbol,theme:"自选 ETF",scope:"投资范围待发行商资料核验",weighting:"待核验",fee:null,feeDate:"待核验",
    source:`https://finance.yahoo.com/quote/${encodeURIComponent(symbol)}/`,focus:"核对基金跟踪目标、费用、持仓结构及是否使用杠杆；名称相近不代表风险相同。",
    condition:"需结合跟踪目标、盈利与估值证据判断；价格趋势不能代替基本面。",invalidation:"跟踪目标改变、持仓集中或衍生品敞口增加，需重新核验。"};
}

function etfMarketAnalysis(market, symbol) {
  if (!market || market.meta?.symbol?.toUpperCase()!==symbol || market.meta?.instrumentType!=="ETF") return null;
  const values=market.indicators?.adjclose?.[0]?.adjclose || market.indicators?.quote?.[0]?.close || [];
  const rows=(market.timestamp || []).map((time,i)=>({time,close:values[i]})).filter(row=>Number.isFinite(row.time)&&Number.isFinite(row.close)&&row.close>0).sort((a,b)=>a.time-b.time);
  if (!rows.length) return null;
  const closes=rows.map(row=>row.close),last=closes[closes.length-1],mean=n=>closes.length>=n?closes.slice(-n).reduce((a,b)=>a+b,0)/n:null;
  let peak=closes[0],drawdown=0;
  for(const value of closes){peak=Math.max(peak,value);drawdown=Math.min(drawdown,(value/peak-1)*100);}
  const ma20=mean(20),ma60=mean(60),stance=ma20===null||ma60===null?"样本不足":last>ma20&&ma20>ma60?"趋势偏多":last<ma20&&ma20<ma60?"趋势偏空":"趋势中性";
  return {name:market.meta.longName||symbol,as_of:new Date(rows[rows.length-1].time*1000).toISOString(),samples:closes.length,
    change20:closes.length>20?(last/closes[closes.length-21]-1)*100:null,change60:closes.length>60?(last/closes[closes.length-61]-1)*100:null,drawdown,stance,
    basis:market.indicators?.adjclose?.[0] ? "来源复权收盘价" : "未复权收盘价；分红和拆股可能影响比较"};
}

function etfAnalysis(fund, market, symbol) {
  const stats=etfStatistics(fund),price=etfMarketAnalysis(market,symbol),facts=[];
  if(stats){
    facts.push(`持仓 ${fund.as_of}：${stats.stocks} 条股票项目，前十大正权重股票占 ${stats.top10.toFixed(2)}%。`);
    if(stats.largest)facts.push(`最大股票 ${stats.largest.symbol} 占 ${stats.largest.weight.toFixed(2)}%。`);
    if(stats.other || !stats.stocks)facts.push(`非股票净权重 ${stats.other.toFixed(2)}%；股票交集不能衡量债券、期货或杠杆风险。`);
  }else facts.push("完整持仓缺失：不估算集中度，也不把缺失成分当作未持有。");
  if(price)facts.push(`${price.samples} 个日线样本，样本内最大回撤 ${price.drawdown.toFixed(2)}%；${price.basis}，不是未来亏损上限。`);
  return {facts,stance:price?.stance || "行情待核验",inference:stats ? (stats.top10>=50?"按前十大正权重股票超过 50% 的提示阈值，少数公司对组合影响较大。":"前十大集中度未超过 50% 提示阈值，但不能据此认定低风险或充分分散。") : "缺少持仓，暂不能判断行业暴露与分散效果。"};
}

function etfWeight(value) {
  return value == null ? "--" : Number(value).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:6})+"%";
}

function etfStockWeights(fund) {
  const weights = new Map();
  for (const row of fund?.holdings || []) {
    if (row.type !== "stock" || !row.key || !(row.weight > 0)) continue;
    weights.set(row.key,(weights.get(row.key) || 0)+row.weight);
  }
  return weights;
}

function etfStatistics(fund) {
  if (!fund || ['notional_exposure','index_reference'].includes(fund.weight_basis)) return null;
  const rows=fund.holdings, stocks=rows.filter(row=>row.type==="stock");
  const grouped=new Map();
  for (const [index,row] of stocks.entries()) {
    if (row.weight <= 0) continue;
    const key=row.key || `unmatched:${index}`, previous=grouped.get(key);
    grouped.set(key,{name:row.name,symbol:row.symbol,weight:(previous?.weight || 0)+row.weight});
  }
  const ordered=Array.from(grouped.values()).sort((a,b)=>b.weight-a.weight);
  return {stocks:stocks.length,items:rows.length,top10:ordered.slice(0,10).reduce((sum,row)=>sum+row.weight,0),largest:ordered[0],
    total:rows.reduce((sum,row)=>sum+row.weight,0),other:rows.filter(row=>row.type!=="stock").reduce((sum,row)=>sum+row.weight,0),unmatched:stocks.filter(row=>!row.key).length};
}

function etfOverlap(first, second) {
  if (!first || !second || [first,second].some(f=>['notional_exposure','index_reference'].includes(f.weight_basis))) return null;
  const a=etfStockWeights(first),b=etfStockWeights(second);let weight=0,count=0;
  for (const [key,value] of a) if (b.has(key)) {weight+=Math.min(value,b.get(key));count++;}
  return {weight,count};
}

function etfCompareRows(funds, {symbols=etfSymbols, filter="shared", search=""}={}) {
  const rows=new Map(),query=search.trim().toLocaleLowerCase();
  for (const symbol of Object.keys(funds)) for (const holding of ['notional_exposure','index_reference'].includes(funds[symbol]?.weight_basis) ? [] : funds[symbol]?.holdings || []) {
    if (holding.type!=="stock" || !holding.key) continue;
    const row=rows.get(holding.key) || {key:holding.key,name:holding.name,symbol:holding.symbol,weights:{}};
    row.weights[symbol]=(row.weights[symbol] || 0)+holding.weight;rows.set(holding.key,row);
  }
  return Array.from(rows.values()).filter(row=>{
    const count=symbols.filter(symbol=>Object.prototype.hasOwnProperty.call(row.weights,symbol)).length;
    return count>0 && (filter==="all" || (filter==="shared" ? count>=2 : count===1)) && `${row.name} ${row.symbol} ${row.key}`.toLocaleLowerCase().includes(query);
  }).sort((a,b)=>Math.max(...Object.values(b.weights))-Math.max(...Object.values(a.weights)) || a.key.localeCompare(b.key));
}

function etfFilteredHoldings(fund, {search="",type="all",sort="weight-desc"}={}) {
  const query=search.trim().toLocaleLowerCase();
  return (fund?.holdings || []).filter(row=>(type==="all" || (type==="stock" ? row.type==="stock" : row.type!=="stock")) && `${row.name} ${row.symbol}`.toLocaleLowerCase().includes(query))
    .slice().sort((a,b)=>sort==="source" ? a.source_row-b.source_row : sort==="name" ? a.name.localeCompare(b.name) : (sort==="weight-asc" ? a.weight-b.weight : b.weight-a.weight) || a.source_row-b.source_row);
}

module.exports = {etfCatalog, etfSymbols, etfTypes, etfStatistics, etfOverlap, etfCompareRows, etfFilteredHoldings, etfWeight, parseEtfSelection, etfMeta, etfMarketAnalysis, etfAnalysis};
