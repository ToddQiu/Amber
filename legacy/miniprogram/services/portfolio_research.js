const w=require('./workspace'),quotes=require('./quotes'),core=require('./portfolio_research_core'),ref=require('../static/research_reference'),api=require('./api');
const KEY='signal.portfolio-research.v1';
const books=require('./portfolio_books');
function read(){const cached=wx.getStorageSync(books.key(KEY))||{histories:{},events:[],peers:[],posts:[],errors:[]};
  const inputs=w.read().inputs;return {...cached,imports:inputs.filter(r=>r.archive_kind==='portfolio_research_import').map(r=>r.payload),records:inputs.filter(r=>r.archive_kind==='portfolio_event_record').map(r=>r.payload)};}
function remember(kind,payload){w.change(value=>value.inputs.push({id:w.id('portfolio-research'),archive_kind:kind,name:kind==='portfolio_event_record'?'14日冻结研究':'事件与平台资料',subtitle:new Date().toISOString(),payload}));}
function importData(value){remember('portfolio_research_import',core.validateImport(value));}
function freeze(target,options){const data=read();const row=core.freeze(target,data.histories[target],[...(data.events||[]),...data.imports.flatMap(r=>r.events||[])],{...options,posts:data.posts||[]});
  const parent=options.parent_id?data.records.find(r=>r.id===options.parent_id):null;
  if(options.parent_id&&(!parent||parent.target!==target))throw new Error('原版本不属于当前组合和标的');
  row.id=w.id('judgment');row.version=parent?(parent.version||1)+1:1;
  row.inputs={...row.inputs,history:data.histories[target],benchmark:data.histories[row.benchmark]||null};
  remember('portfolio_event_record',row);return row;}
async function peerMetrics(rows,market='US',industry=''){
  const region={US:'america',CN:'china',HK:'hongkong',KR:'korea'}[market],currency={US:'USD',CN:'CNY',HK:'HKD',KR:'KRW'}[market];if(!region)return [];
  const columns=['name','description','sector','industry','market_cap_basic','price_earnings_ttm','dividends_yield_current','debt_to_equity_fq','net_income_ttm','earnings_release_next_date','earnings_per_share_forecast_next_fq','price_book_fq','price_sales_current','return_on_equity','net_margin_ttm','total_revenue_yoy_growth_ttm','free_cash_flow_margin_ttm','currency','type','typespecs','is_primary','dividend_payout_ratio_ttm'];
  const tickers=rows.filter(r=>r.exchange||r.provider_ticker).map(r=>r.provider_ticker||r.exchange+':'+r.symbol);if(!tickers.length&&!industry)return [];
  const body=industry?{filter:[{left:'industry',operation:'equal',right:industry},{left:'type',operation:'equal',right:'stock'},{left:'typespecs',operation:'has',right:['common']},{left:'is_primary',operation:'equal',right:true}],sort:{sortBy:'market_cap_basic',sortOrder:'desc'},range:[0,16],columns}:{symbols:{tickers,query:{types:[]}},columns};
  const response=await api.readSource('https://scanner.tradingview.com/'+region+'/scan',3600000,{body,recheck:true});
  if(!Array.isArray(response.data?.data))throw new Error('同行来源响应无效');
  return response.data.data.flatMap(row=>{if(!row||typeof row.s!=='string'||!row.s.includes(':')||(!industry&&!tickers.includes(row.s))||!Array.isArray(row.d)||row.d.length!==columns.length)return [];
    const fields=Object.fromEntries(columns.map((column,i)=>[column,row.d[i]])),[exchange,raw]=row.s.split(':');if(raw!==fields.name||industry&&fields.industry!==industry)return [];
    if(fields.currency!==currency)return [];
    const common=fields.type==='stock'&&Array.isArray(fields.typespecs)&&fields.typespecs.includes('common');if(industry&&(!common||fields.is_primary!==true))return [];
    if(market==='CN'&&!['SSE','SZSE','BSE'].includes(exchange)||market==='HK'&&exchange!=='HKEX'||market==='KR'&&exchange!=='KRX')return [];
    let symbol;try{symbol=require('./securities').normalize(market,raw+(market==='CN'?{SSE:'.SS',SZSE:'.SZ',BSE:'.BJ'}[exchange]:'')).symbol;}catch(_){return [];}
    const result={target:market+':'+symbol,market,symbol,name:fields.description,sector:fields.sector,industry:fields.industry,currency:fields.currency,asset_type:common?'stock':fields.type==='fund'?'fund':'other',observed_at:response.fetchedAt,source:'TradingView',source_url:'https://www.tradingview.com/symbols/'+row.s.replace(':','-')+'/financials-overview/'};
    for(const [key,column,basis,unit] of [['market_cap','market_cap_basic','来源当前总市值',currency],['pe','price_earnings_ttm','来源TTM市盈率','ratio'],['dividend_yield','dividends_yield_current','来源当前股息率(%)，非派息率','percent'],['payout_ratio','dividend_payout_ratio_ttm','来源TTM派息率(%)：已宣告每股股息/同期EPS，含特别股息','percent'],['leverage','debt_to_equity_fq','来源最近季度债务/权益','ratio'],['net_income','net_income_ttm','来源TTM净利润，报告币种未核验','unverified'],['pb','price_book_fq','来源最近季度市净率','ratio'],['ps','price_sales_current','来源当前市销率','ratio'],['roe','return_on_equity','来源最新ROE(%)','percent'],['net_margin','net_margin_ttm','来源TTM净利率(%)','percent'],['revenue_growth','total_revenue_yoy_growth_ttm','来源TTM收入同比增长(%)','percent'],['fcf_margin','free_cash_flow_margin_ttm','来源TTM自由现金流率(%)','percent']])result[key]=core.finite(fields[column])?{value:fields[column],basis,currency:unit,as_of:response.fetchedAt,date_kind:'provider_snapshot',provider_field:column}:null;
    if(core.finite(fields.earnings_release_next_date)&&fields.earnings_release_next_date>0&&fields.earnings_release_next_date<4102444800){result.earnings_date=new Date(fields.earnings_release_next_date*1000).toISOString().slice(0,10);result.eps_forecast=core.finite(fields.earnings_per_share_forecast_next_fq)?fields.earnings_per_share_forecast_next_fq:null;}
    result.eps_basis='下一财季EPS，具体财季及会计口径未取得';return [result];});
}
async function refresh(target,onProgress=()=>{},active=()=>true){
  const portfolioId=books.selected(),wasActive=active;active=()=>wasActive()&&portfolioId===books.selected();
  const id=require('./securities').normalize(...target.split(':'));target=id.market+':'+id.symbol;
  const previous=read(),histories={...previous.histories},errors=[],identities=ref.earnings.items,own=identities.find(r=>'US:'+r.symbol===target);
  const benchmark=w.read().account.benchmark||({US:'US:SPY',CN:'CN:510300.SS',HK:'HK:2800.HK',KR:'KR:069500.KS'})[id.market]||'US:SPY';
  const targets=[...new Set([target,benchmark,...w.read().positions.map(r=>r.market+':'+r.symbol)])];
  if(targets.filter(t=>t!==benchmark).length>60)throw new Error('单次分析支持最多60个持仓，未截断组合计算');
  let metrics=[];try{
    if(id.market==='US'){
      const identity=own||require('./securities').cached(id.market,id.symbol);
      metrics=identity?.exchange?await peerMetrics([identity]):[];
    }
    else if(['CN','HK','KR'].includes(id.market)){
      const exchange=id.market==='CN'?{SS:'SSE',SZ:'SZSE',BJ:'BSE'}[id.symbol.slice(-2)]:id.market==='HK'?'HKEX':'KRX',symbol=id.market==='HK'?String(Number(id.symbol.split('.')[0])):id.symbol.split('.')[0];
      metrics=await peerMetrics([{provider_ticker:exchange+':'+symbol}],id.market);
    }
    if(metrics[0]?.asset_type==='stock'&&metrics[0]?.industry){
      try{metrics.push(...(await peerMetrics([],id.market,metrics[0].industry)).filter(r=>r.target!==target));}
      catch(error){errors.push('同行候选未更新，保留当前公司资料：'+error.message);}
    }
  }catch(error){errors.push('同行指标未更新：'+error.message);}
  for(const market of ['US','CN','HK','KR']){
    const missing=targets.filter(t=>t.startsWith(market+':')&&!metrics.some(r=>r.target===t)&&t!==benchmark);
    const held=missing.flatMap(t=>{const symbol=t.split(':')[1];if(market==='US'){const row=identities.find(r=>r.symbol===symbol&&r.exchange);return row?[row]:[];}
      const exchange=market==='CN'?{SS:'SSE',SZ:'SZSE',BJ:'BSE'}[symbol.slice(-2)]:market==='HK'?'HKEX':'KRX',code=market==='HK'?String(Number(symbol.split('.')[0])):symbol.split('.')[0];return exchange?[{provider_ticker:exchange+':'+code}]:[];});
    if(held.length)try{metrics.push(...await peerMetrics(held,market));}catch(error){errors.push(market+' 持仓行业资料未更新：'+error.message);}
  }
  for(const row of metrics)if(!targets.includes(row.target))targets.push(row.target);
  metrics=core.peerRows([...(previous.peers||[]),...metrics]).sort((a,b)=>String(a.observed_at).localeCompare(String(b.observed_at))).slice(-120);
  let consensus={...(previous.consensus||{})};
  if(id.market==='US'&&!['fund','etf','etn'].includes(metrics.find(r=>r.target===target)?.asset_type))try{
    const response=await api.readSource('https://api.nasdaq.com/api/analyst/'+id.symbol+'/earnings-forecast',3600000,{recheck:true});
    consensus[target]=core.consensusSnapshot(response.data,target,response.fetchedAt);
  }catch(error){errors.push('年度一致预期未更新，保留旧快照：'+error.message);}
  consensus=Object.fromEntries(Object.entries(consensus).sort((a,b)=>String(a[1].observed_at).localeCompare(String(b[1].observed_at))).slice(-60));
  const reviewTargets=[...new Set(previous.records.flatMap(r=>[r.target,r.benchmark]).filter(Boolean))],extra=reviewTargets.filter(t=>!targets.includes(t));
  if(extra.length>40)errors.push('历史复盘额外标的超过40个，其余保留旧行情');targets.push(...extra.slice(-40));
  const queue=targets.slice();let done=0;
  const worker=async()=>{while(queue.length&&active()){const identifier=queue.shift();try{const result=await quotes.chart(identifier,'daily',{research:true});
    histories[identifier]={source:result.source,source_url:result.source_url,currency:result.currency||result.quote?.currency,points:result.points.filter(r=>r.time.slice(0,10)<new Date().toISOString().slice(0,10)).slice(-150),observed_at:new Date().toISOString()};
  }catch(error){errors.push(identifier+'：'+error.message);}done++;onProgress(done,targets.length);}};
  await Promise.all([worker(),worker(),worker()]);if(!active())return previous;
  const now=new Date().toISOString(),events=identities.filter(r=>targets.includes('US:'+r.symbol)&&r.earnings_date).map(row=>({target:'US:'+row.symbol,title:row.name+' 财报',kind:'earnings',date:row.earnings_date,status:'estimated',eps_forecast:row.eps_forecast??null,eps_basis:'财季截至 '+(row.fiscal_quarter||'未核验')+'；会计口径待核验',eps_currency:row.eps_currency,source:'公开财报目录快照',source_url:row.sources?.find(s=>s.name==='Nasdaq')?.url||row.sources?.[0]?.url,observed_at:now,data_as_of:ref.earnings.collected_at}));
  for(const row of metrics)if(row.earnings_date)events.push({target:row.target,title:row.name+' 财报',kind:'earnings',date:row.earnings_date,status:'estimated',source:'TradingView 公开目录',source_url:row.source_url,observed_at:row.observed_at,eps_basis:row.eps_basis,eps_forecast:row.eps_forecast});
  const data={target,benchmark,consensus,histories:Object.fromEntries([...new Set([...targets,...reviewTargets,...metrics.map(r=>r.target)])].filter(t=>histories[t]).map(t=>[t,histories[t]])),events,peers:metrics,posts:[...w.read().social,...w.read().inputs.filter(r=>r.archive_kind==='manual_news').map(r=>({...r.payload,observed_at:r.subtitle}))],errors,observed_at:now};
  const publicNews=api.news();data.posts.push(...publicNews.map(row=>({...row,observed_at:row.observed_at||row.collected_at})));
  data.posts=data.posts.map(row=>{
    if(row.platform&&!row.target&&row.symbol){try{const identity=require('./securities').cached(...(row.symbol.includes(':')?row.symbol.split(':'):['US',row.symbol]));if(identity)return {...row,target:identity.market+':'+identity.symbol};}catch(_){} }
    return row;
  });
  data.events=core.rememberEvents([...events,...core.newsEventLeads(data.posts,target)],previous.events||[]);
  const diary=new Map((previous.attention||[]).map(r=>[r.target+'|'+r.platform+'|'+r.date,r]));for(const row of core.sampleAttention(data.posts,target))diary.set(row.target+'|'+row.platform+'|'+row.date,row);
  data.attention=[...diary.values()].sort((a,b)=>a.observed_at.localeCompare(b.observed_at)).slice(-600);
  if(JSON.stringify(data).length>550000)throw new Error('研究缓存过大，旧缓存未改变');wx.setStorageSync(books.key(KEY,portfolioId),data);return read();
}
module.exports={read,refresh,importData,freeze,peerMetrics};
