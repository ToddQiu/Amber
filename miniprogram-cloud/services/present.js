function number(v, digits=2) {return typeof v==='number' && Number.isFinite(v) ? v.toLocaleString('en-US',{minimumFractionDigits:digits,maximumFractionDigits:digits}) : '—';}
function pct(v) {return typeof v==='number' && Number.isFinite(v) ? '（'+(v>0?'+':'')+number(v)+'%）' : '—';}
function tone(v) {return typeof v==='number' && Number.isFinite(v) ? v>0?'gain':v<0?'loss':'' : '';}
function time(value) {const at=Date.parse(value);if(!Number.isFinite(at))return '时间待补';return new Date(at+8*3600000).toISOString().slice(0,19).replace('T',' ')+' 北京时间';}
function position(row,base) {const baseCost=row.cost_display_currency===base;return {...row,key:row.market+':'+row.symbol,quantityText:number(row.quantity,Math.floor(row.quantity)===row.quantity?0:4),
  costCurrency:baseCost?base:row.currency,costText:number(baseCost?(typeof row.cost_value_base==='number'&&row.quantity>0?row.cost_value_base/row.quantity:null):row.average_cost,4),priceText:number(row.price,4),valueText:number(row.market_value_base),
  dailyText:number(row.daily_pnl_base),dailyPct:pct(row.daily_change_pct),dailyTone:tone(row.daily_pnl_base),
  pnlText:number(row.pnl_base),pnlPct:pct(row.pnl_pct),pnlTone:tone(row.pnl_base),
  weightText:pct(row.weight_pct),quoteTime:time(row.quote_time),base,classification:[row.plan&&row.plan.strategy,(row.plan||{}).sector||row.sector,row.industry].filter(Boolean).join(' · ')};}
function directory(data) {return [...(data.portfolios||[]).map(r=>({...r,shared:false})),...(data.shared_portfolios||[]).map(r=>({...r,shared:true}))]
  .map(r=>({...r,key:[r.owner_workspace||'',r.shared?'shared':'own',r.id].join('|'),label:(r.owner_name?r.owner_name+' · ':'')+r.name,
    totalText:number((r.summary||{}).net_assets_base),valueText:number((r.summary||{}).total_market_value_base),count:(r.summary||{}).position_count||0}));}
function summary(p) {const s=p.summary||{};return [
  ['净资产',s.net_assets_base],['组合市值',s.total_market_value_base],['当日盈亏',s.daily_pnl_base,s.daily_pnl_pct],
  ['浮动盈亏',s.total_pnl_base,s.total_pnl_pct],['本金',s.principal_base],['库存现金',s.cash_base]
].map(([label,value,percent])=>({label,value:number(value),percent:percent===undefined?'':pct(percent),tone:/盈亏/.test(label)?tone(value):''}));}
function news(rows) {return (rows||[]).map((r,i)=>({...r,key:r.id||r.url||String(i),title:r.title_zh||r.title||r.headline||'消息',detail:r.analysis_summary||r.impact_reason||r.summary||'',time:time(r.published_at)}));}
function ledger(value) {
  return [...(value.records||[]).map(r=>({...r,type:r.trade_type||({buy:'买入',sell:'卖出',dividend:'分红'}[r.action])||'成交',date:r.trade_date||r.payment_date})),
    ...(value.initial_positions||[]).map(r=>({...r,type:'期初持仓导入',date:r.recorded_at,execution_price:r.original_cost==null?r.average_cost:r.original_cost,currency:r.cost_currency||r.currency,fee:null}))]
    .map((r,i)=>({...r,key:r.id||String(i),quantityText:number(r.quantity,Number.isInteger(r.quantity)?0:4),priceText:number(r.execution_price,4),feeText:number(r.fee),reason:r.sell_reason||r.buy_reason||r.note||''}))
    .sort((a,b)=>(b.date||'').localeCompare(a.date||''));
}
function assetRows(data) {
  return (data.assets||[]).map(row=>{
    const tick=(data.current_quotes||{})[row.key],r={...row,...(tick||{})};
    const change=r.change_pct==null?r.change_24h:r.change_pct;
    return {...r,value:number(r.price,4),change:r.change_bps==null?pct(change):number(r.change_bps)+' bp',time:time(r.price_time),tone:tone(r.change_bps==null?change:r.change_bps),quote_note:tick?'实时':r.quote_note};
  });
}
module.exports={number,pct,tone,time,position,directory,summary,news,ledger,assetRows};
