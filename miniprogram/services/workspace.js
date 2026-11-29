const KEY = 'signal.workspace.v1';
const books = require('./portfolio_books');
const validation = require('./validation');
const paper = require('./paper');
const FIELDS = {business: '主营业务', facts: '事实', fundamentals: '基本面', valuation: '估值', macro: '宏观传导',
  strategic_fit: 'CVC 合作价值', expected_baseline: '预期基准', risks: '风险', review: '复盘'};
const STANCES = {bullish: '有条件看多', neutral: '中性', bearish: '有条件看空'};
const clone = value => JSON.parse(JSON.stringify(value));
function empty() { return {schema: 1, cards: [], positions: [], account: {principal: null, cash: 0, rates: {CNY: 1}},
  funds: {}, forecasts: [], inputs: [], social: [], alerts: [], watchlist: [], alertSettings: {enabled: false, gold: 0.5, btc: 1}}; }
function read(portfolioId = books.selected()) {
  const value = wx.getStorageSync(books.key(KEY, portfolioId));
  if (!value) return empty();
  if (value.schema !== 1 || !['cards','positions','forecasts','inputs','social','alerts'].every(key => Array.isArray(value[key])))
    throw new Error('本地研究库格式异常，请先导出备份，不要清空数据');
  return {...clone(value), watchlist: clone(value.watchlist || [])};
}
function write(value, portfolioId = books.selected()) {
  const encoded = JSON.stringify(value);
  if (validation.bytes(encoded) > 700000) throw new Error('本地研究库接近容量上限，请先导出备份再整理记录');
  wx.setStorageSync(books.key(KEY, portfolioId), clone(value));
  return value;
}
function change(action, portfolioId = books.selected()) { const value = read(portfolioId); action(value); return write(value, portfolioId); }
function id(prefix) { return prefix + '-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10); }
function text(value, limit = 10000) {
  if (value === undefined || value === null) return '';
  if (typeof value !== 'string' || value.length > limit) throw new Error('文字格式或长度不正确');
  return value.trim();
}
function date(value) {
  const result = text(value, 10);
  if (result && (!/^\d{4}-\d{2}-\d{2}$/.test(result) || !Number.isFinite(new Date(result + 'T00:00:00Z').getTime()) ||
    new Date(result + 'T00:00:00Z').toISOString().slice(0, 10) !== result)) throw new Error('日期须为有效的年月日');
  return result;
}
function number(value, label, optional = false) {
  if (value === '' || value === null || value === undefined || typeof value==='string'&&!value.trim()) {
    if (optional) return null;
    throw new Error('请填写' + label);
  }
  if (typeof value === 'boolean' || !Number.isFinite(Number(value)) || Number(value) < 0) throw new Error(label + '须为非负有效数字');
  return Number(value);
}
function safeUrl(value) {
  return typeof value === 'string' && /^https?:\/\/[a-z0-9][a-z0-9.-]+(?::\d{1,5})?(?:[/?#][^\s]*)?$/i.test(value) &&
    !/[\u0000-\u0020\\]/.test(value) && value.length <= 2048;
}
function validateCard(input) {
  const result = {name: text(input.name,120), target: text(input.target,120), kind: input.kind || 'stock',
    stance: input.stance || 'neutral', data_as_of: date(input.data_as_of), horizon: text(input.horizon,120), scenarios: {}, evidence: []};
  if (!result.name || !/^[A-Z]{2,8}:[A-Za-z0-9_.^-]{1,80}$/.test(result.target) ||
    !['stock','cvc','asset'].includes(result.kind) || !STANCES[result.stance]) throw new Error('请填写名称和市场:代码，并选择有效研究类型与判断');
  for (const key of Object.keys(FIELDS)) result[key] = text(input[key]);
  for (const stance of Object.keys(STANCES)) {
    const row = input.scenarios && input.scenarios[stance] || {};
    result.scenarios[stance] = {thesis: text(row.thesis), conditions: text(row.conditions), invalidation: text(row.invalidation)};
  }
  if (!Array.isArray(input.evidence || []) || (input.evidence || []).length > 50) throw new Error('证据最多 50 条');
  result.evidence = (input.evidence || []).map(row => {
    if (!safeUrl(row.url) || !['support','counter','lead'].includes(row.role) || !text(row.excerpt,4000))
      throw new Error('证据需填写 HTTP(S) 原文、摘录和有效类型');
    return {role: row.role, url: row.url, excerpt: text(row.excerpt,4000), as_of: date(row.as_of)};
  });
  result.assessment_status = Object.values(result.scenarios).every(row => Object.values(row).every(Boolean)) &&
    ['facts','fundamentals','valuation','macro','risks','horizon','data_as_of'].every(key => result[key]) &&
    result.evidence.some(row => row.role !== 'lead') ? 'conditional' : 'insufficient';
  result.baseline_status = result.expected_baseline ? 'provided_unverified' : 'missing';
  return result;
}
function saveCard(input) {
  const row = validateCard(input);
  let saved;
  change(value => {
    const versions = value.cards.filter(item => item.id === input.id);
    const latest = versions.sort((a,b)=>b.version-a.version)[0];
    if ((latest ? latest.version : 0) !== (Number(input.base_version) || 0)) throw new Error('研究已更新，请重新打开最新版本');
    if (latest && JSON.stringify(validateCard(latest)) === JSON.stringify(row)) { saved = latest; return; }
    saved = {...row, id: latest ? latest.id : id('card'), version: latest ? latest.version + 1 : 1, observed_at: new Date().toISOString()};
    value.cards.push(saved);
  });
  return saved;
}
function cards() { const latest = new Map(); read().cards.forEach(row => {if(!latest.has(row.id)||latest.get(row.id).version<row.version)latest.set(row.id,row);}); return [...latest.values()].reverse(); }
function versions(identifier) { return read().cards.filter(row => row.id === identifier).sort((a,b)=>b.version-a.version); }
function importCards(rows) {
  let imported=0,skipped=0;
  change(value=>{
    for(const row of rows){
      const existing=value.cards.find(item=>item.id===row.card.id&&item.version===row.card.version);
      if(existing){if(JSON.stringify(validateCard(existing))!==JSON.stringify(validateCard(row.card)))throw new Error('同一桌面研究版本内容冲突，未导入任何记录');skipped++;continue;}
      value.cards.push(row.card);if(!value.inputs.some(item=>item.id===row.input.id))value.inputs.push(row.input);imported++;
    }
  });
  return {imported,skipped};
}
function savePosition(input) {
  const securities=require('./securities'),identity=securities.cached(input.market,input.symbol);
  if(!identity)throw new Error('请先联网核验证券正式名称');
  const row = {id: input.id || id('position'), name: text(input.name,120), market: input.market, symbol: text(input.symbol,24).toUpperCase(),
    currency: input.currency, quantity: number(input.quantity,'数量'), cost: number(input.cost,'平均成本'),
    manual_price: number(input.manual_price,'参考价',true), price_date: date(input.price_date), business: text(input.business,1000)};
  if (!['US','HK','CN','KR','FUND','ASSET'].includes(row.market) || !/^[A-Z0-9.^=_-]{1,24}$/.test(row.symbol) ||
    !['CNY','USD','HKD','KRW'].includes(row.currency)) throw new Error('名称、市场、代码或币种不正确');
  row.name=identity.name;row.symbol=identity.symbol;row.sector=identity.sector;row.industry=identity.industry;row.identity_source=identity.source;
  if(row.currency!==identity.currency)throw new Error('报价币种与该证券不符，请在原始成本币种中填写成本来源');
  row.original_cost=row.cost;row.cost_currency=input.cost_currency||row.currency;row.cost_fx_rate=1;row.cost_fx_date=date(input.cost_fx_date);
  if(!['CNY','USD','HKD','KRW'].includes(row.cost_currency))throw new Error('成本币种无效');
  if(row.cost_currency!==row.currency){row.cost_fx_rate=number(input.cost_fx_rate,'成本换算率');if(!row.cost_fx_date||row.cost_fx_rate<=0)throw new Error('请填写成本换算率和日期');row.cost*=row.cost_fx_rate;}
  if(!Number.isFinite(row.cost)||row.cost>1e12)throw new Error('换算后成本超出允许范围');
  if (row.manual_price !== null && (!row.price_date || row.manual_price <= 0)) throw new Error('手动参考价须大于零并填写资料日期');
  change(value => {
    const index = value.positions.findIndex(item => item.id === row.id);
    if (index < 0) value.positions.push(row); else {
      const prior=value.positions[index];row.identity_corrections=prior.identity_corrections||[];
      if(prior.currency!==row.currency||prior.name!==row.name){if(row.identity_corrections.length>=100)throw new Error('校正记录达到100条，请先导出归档');row.identity_corrections=[...row.identity_corrections,{at:new Date().toISOString(),name:prior.name,currency:prior.currency,cost:prior.cost}];}
      value.positions[index]=row;
    }
  });
  return row;
}
function removePosition(identifier) { return change(value => { value.positions = value.positions.filter(row => row.id !== identifier); }); }
function saveAccount(input) {
  const rates = {CNY: 1};
  for (const currency of ['USD','HKD','KRW']) {
    const rate = number(input[currency],'人民币换算率',true);
    if (rate !== null && rate <= 0) throw new Error('汇率须大于零');
    rates[currency] = rate;
  }
  const settings={};for(const key of ['base_currency','principal_currency','cash_currency']){settings[key]=input[key]||'CNY';if(!['CNY','USD','HKD','KRW'].includes(settings[key]))throw new Error('账户币种无效');}
  for(const key of ['position_limit','sector_limit','top5_limit']){settings[key]=number(input[key]??({position_limit:35,sector_limit:50,top5_limit:80})[key],'集中度上限');if(settings[key]<=0||settings[key]>100)throw new Error('集中度上限须在0至100%之间');}
  for(const key of ['owner','strategy'])if(input[key]!==undefined){if(typeof input[key]!=='string'||input[key].length>60||/[\x00-\x1f]/.test(input[key]))throw new Error('负责人和策略须为60字以内单行文字');settings[key]=input[key].trim();}
  if(input.benchmark!==undefined){settings.benchmark='';if(input.benchmark){const parts=String(input.benchmark).trim().toUpperCase().split(':');if(parts.length!==2||!['US','HK','CN','KR'].includes(parts[0]))throw new Error('比较基准须为市场:代码');const id=require('./securities').normalize(...parts);settings.benchmark=id.market+':'+id.symbol;}}
  return change(value => {
    const changed=['USD','HKD','KRW'].some(currency=>(value.account.rates[currency]??null)!==rates[currency]);
    value.account = {...value.account,...settings,principal: number(input.principal,'本金',true), cash: number(input.cash,'现金'), rates,
      ...(changed?{rates_source:'用户手动输入',rates_as_of:{},rates_updated_at:new Date().toISOString()}: {})};
  });
}
function portfolio(quotes = [], portfolioId = books.selected()) {
  const {instrumentKey}=require('./identifiers');
  const value = read(portfolioId);
  const rows = value.positions.map(row => {
    const quote = quotes.find(item => (row.market === 'ASSET' ? item.key === row.symbol : instrumentKey(item.market,item.symbol) === instrumentKey(row.market,row.symbol)));
    const compatible = quote && quote.currency === row.currency && typeof quote.price === 'number' && Number.isFinite(quote.price) && quote.price > 0;
    const price = compatible ? quote.price : typeof row.manual_price==='number'&&Number.isFinite(row.manual_price)&&row.manual_price>0?row.manual_price:null;
    const marketValue = row.quantity===0 ? 0 : price === null ? null : price * row.quantity;
    const pnl = row.quantity===0 ? 0 : price === null ? null : (price - row.cost) * row.quantity;
    const rate = value.account.rates[row.currency];
    const previous = compatible && quote.quote_status!=='stale' && typeof quote.previous_close === 'number' && quote.previous_close > 0 ? quote.previous_close : null;
    let identity;try{identity=require('./securities').cached(row.market,row.symbol);}catch(_){}
    return {...row,...(identity?Object.fromEntries(['sector','industry','asset_type','investment_focus','daily_leverage','classification_error','product_source','product_source_url','product_as_of'].filter(k=>k in identity).map(k=>[k,identity[k]])):{}),name:identity?identity.name:row.symbol+'（名称待核验）',classification_source:identity?.classification_source||identity?.source,classification_source_url:identity?.classification_source_url||identity?.source_url,classification_as_of:identity?.classification_as_of||identity?.as_of,identity_warning:!identity, price, market_value: marketValue, pnl, pnl_pct: price !== null && row.cost > 0 ? (price/row.cost-1)*100 : null,
      daily_pnl: row.quantity===0 ? 0 : previous !== null ? (price-previous)*row.quantity : null, cny_value: marketValue===0 ? 0 : marketValue !== null && rate > 0 ? marketValue*rate : null,
      price_time: compatible ? quote.price_time : row.price_date, quote_status: compatible ? quote.quote_status : 'manual',
      source: compatible ? quote.source : quote&&quote.currency!==row.currency&&price===null ? '报价与成本币种不符，请核对原始成本；未自动换算' : '用户手动参考价（非实时报价）'};
  });
  const account=value.account,base=account.base_currency||'CNY',denominator=account.rates[base];
  const convert=(amount,currency)=>typeof amount!=='number'||!Number.isFinite(amount)?null:currency===base||amount===0?amount:account.rates[currency]>0&&denominator>0?amount*account.rates[currency]/denominator:null;
  const cash=convert(account.cash,account.cash_currency||'CNY'),principal=convert(account.principal,account.principal_currency||'CNY');
  rows.forEach(row=>{for(const key of ['market_value','pnl','daily_pnl'])row[key+'_base']=convert(row[key],row.currency);});
  const complete=rows.every(row=>row.market_value_base!==null)&&cash!==null;
  const known=rows.reduce((sum,row)=>sum+(row.market_value_base||0),0)+(cash||0),total=complete?known:null;
  return {rows,account:{...account,base_currency:base,cash_base:cash,principal_base:principal},total,complete,known_total:known,
    loss_pct:total!==null&&principal>0?(principal-total)/principal*100:null};
}
function freeze(input, quote, context) {
  const now = Date.now(), at = new Date(quote && quote.price_time).getTime();
  const seconds = {'15m':900,'1h':3600,'24h':86400}[input.horizon];
  if (!seconds || !STANCES[input.stance] || !quote || typeof quote.source!=='string' || !quote.source.trim() || !['GOLD','BTC'].includes(quote.key) || quote.quote_status !== 'live' ||
    !Number.isFinite(quote.price) || quote.price <= 0 || !Number.isFinite(at) || at > now+60000 || now-at > 120000)
    throw new Error('前向记录需要黄金/BTC的两分钟内有效来源报价及有效周期');
  const policy = paper.policy(input);
  const probability = number(input.up_probability, '研究者主观上涨概率', true);
  if (probability !== null && probability > 1) throw new Error('主观概率须在 0 至 1 之间；未经校准，不是模型上涨概率');
  let result;
  change(value => {
    if (value.forecasts.some(row=>row.asset===quote.key && row.horizon===input.horizon && row.status==='pending'))
      throw new Error('该标的与周期还有待核对记录');
    result = {id:id('forecast'), asset:quote.key, horizon:input.horizon, stance:input.stance, created_at:new Date(now).toISOString(),
      due_at:new Date(now+seconds*1000).toISOString(), reference:quote.price, quote_time:quote.price_time, source:quote.source,
      status:'pending', note:text(input.note,4000), inputs:clone(context || {}), policy, up_probability:probability,
      cohort:'manual-v2-fee'+policy.fee_bps+'-slip'+policy.slippage_bps};
    value.forecasts.push(result);
  });
  return result;
}
function advance(quotes) {
  const current = read();
  let changed = false;
  for (const row of current.forecasts.filter(row => row.status === 'pending')) {
    const due = new Date(row.due_at).getTime();
    const quote = quotes.find(item => item.key === row.asset && item.source === row.source);
    const at = new Date(quote && quote.price_time).getTime();
    if (quote && quote.quote_status === 'live' && quote.price > 0 && Number.isFinite(at) && at >= due && at <= due+180000 &&
      Math.abs(Date.now()-at) <= 120000) {
      row.status = 'evaluated'; row.outcome_price = quote.price; row.outcome_time = quote.price_time;
      row.actual_pct = (quote.price/row.reference-1)*100;
      row.hit = row.stance === 'neutral' ? null : row.stance === 'bullish' ? row.actual_pct > 0 : row.actual_pct < 0;
      if (row.policy) row.paper = paper.returns(row.stance === 'neutral' ? 0 : row.stance === 'bullish' ? 1 : -1, row.reference, quote.price, row.policy);
      changed = true;
    } else if (Date.now() > due+180000) { row.status = 'missing'; changed = true; }
  }
  if (changed) write(current);
  return current.forecasts;
}
function statistics() {
  const rows = read().forecasts;
  return ['GOLD','BTC'].flatMap(asset => ['15m','1h','24h'].flatMap(horizon => {
    const group = rows.filter(row=>row.asset===asset && row.horizon===horizon);
    return [...new Set(group.map(row=>row.cohort||'manual-v1').concat(group.length?[]:['manual-v1']))].map(cohort=>({asset,horizon,cohort,
      ...paper.statistics(group.filter(row=>(row.cohort||'manual-v1')===cohort))}));
  }));
}
function saveSocial(input) {
  const row = {id:id('social'),platform:text(input.platform,30),symbol:text(input.symbol,24).toUpperCase(),
    stance:input.stance, excerpt:text(input.excerpt,4000),url:text(input.url,2048),as_of:date(input.as_of),observed_at:new Date().toISOString()};
  if (!['X','Threads','小红书','抖音','Trump'].includes(row.platform) || !STANCES[row.stance] || row.stance==='neutral' || !row.excerpt || !safeUrl(row.url))
    throw new Error('请填写明确看多/看空表态、原文和平台；不收未表态讨论');
  change(value=>{value.social.push(row);});
  return row;
}
function clearPositions() { return change(value=>{value.positions=[];value.account=empty().account;}); }
function validateWatch(input) {
  const row={key:text(input.key,100).toUpperCase(),name:text(input.name,120),brief:text(input.brief,1000),url:text(input.url,2048),reviewedAt:date(input.reviewedAt)};
  if(!validation.target(row.key)||row.key.startsWith('COMPANY:')||!row.name||!row.brief||row.url&&!safeUrl(row.url))throw new Error('请填写有效市场:代码、名称和主营简介；来源需为 HTTP(S)');
  return row;
}
function saveWatch(input) { const row=validateWatch(input);return change(value=>{value.watchlist=value.watchlist.filter(item=>item.key!==row.key);if(value.watchlist.length>=100)throw new Error('自建股票池最多 100 个标的');value.watchlist.push(row);}); }
function removeWatch(key) { return change(value=>{value.watchlist=value.watchlist.filter(row=>row.key!==key);if(value.favorites)value.favorites=value.favorites.filter(item=>item!==key);}); }
function exportData() { return JSON.stringify({...read(),favorites:require('./favorites').read()},null,2); }
function parseBackup(content) {
  if(typeof content!=='string'||validation.bytes(content)>1000000)throw new Error('备份须为小于 1 MB 的 JSON 文件');
  const input=JSON.parse(content);validation.assertJson(input);
  if(!validation.plain(input)||input.schema!==1||!['cards','positions','forecasts','inputs','social','alerts'].every(key=>Array.isArray(input[key])&&input[key].length<=2000)||
    !validation.plain(input.account)||!validation.plain(input.account.rates)||!validation.plain(input.funds)||!validation.plain(input.alertSettings))throw new Error('请选择 STock 完整个人备份，格式校验未通过');
  const result={...empty(),...input};
  function identifier(row){if(!validation.plain(row)||typeof row.id!=='string'||!row.id||row.id.length>150)throw new Error('记录标识无效');}
  result.cards=input.cards.map(row=>{identifier(row);if(!Number.isInteger(row.version)||row.version<1||!validation.timestamp(row.observed_at))throw new Error('研究版本或时间无效');return {...row,...validateCard(row)};});
  const versions=result.cards.map(row=>row.id+'@'+row.version);if(new Set(versions).size!==versions.length)throw new Error('备份包含重复研究版本');
  for(const row of result.positions){identifier(row);if(!['US','HK','CN','KR','FUND','ASSET'].includes(row.market)||!validation.target(row.market+':'+row.symbol)||!['USD','CNY','HKD','KRW'].includes(row.currency)||!text(row.name,120))throw new Error('持仓主体无效');
    for(const key of ['quantity','cost'])row[key]=number(row[key],key);if(row.manual_price!==null){row.manual_price=number(row.manual_price,'参考价');if(!(row.manual_price>0)||!date(row.price_date))throw new Error('手动报价无效');}text(row.business,1000);}
  result.account.principal=number(result.account.principal,'本金',true);result.account.cash=number(result.account.cash,'现金');
  for(const key of ['base_currency','principal_currency','cash_currency'])if(result.account[key]&&!['CNY','USD','HKD','KRW'].includes(result.account[key]))throw new Error('备份账户币种无效');
  for(const key of ['position_limit','sector_limit','top5_limit'])if(result.account[key]!==undefined&&(!(result.account[key]>0)||result.account[key]>100))throw new Error('备份集中度阈值无效');
  for(const key of ['owner','strategy'])if(result.account[key]!==undefined&&(typeof result.account[key]!=='string'||result.account[key].length>60||/[\x00-\x1f]/.test(result.account[key])))throw new Error('备份负责人或策略无效');
  if(result.account.benchmark&&!/^(US|CN|HK|KR):[A-Z0-9.-]{1,24}$/.test(result.account.benchmark))throw new Error('备份比较基准无效');
  if(result.account.rates.CNY!==1)throw new Error('人民币基准汇率须为 1');
  for(const key of ['USD','HKD','KRW']){const rate=number(result.account.rates[key],'汇率',true);if(rate!==null&&rate<=0)throw new Error('汇率无效');result.account.rates[key]=rate;}
  for(const [symbol,fund]of Object.entries(result.funds)){
    if(!['IGV','XSW','WCLD','BUG'].includes(symbol)||!validation.plain(fund)||fund.symbol!==symbol||!date(fund.as_of)||!Array.isArray(fund.holdings)||!fund.holdings.length||fund.holdings.length>2000)throw new Error('ETF 快照格式无效');
    for(const row of fund.holdings)if(!validation.plain(row)||!text(row.name,200)||typeof row.weight!=='number'||!Number.isFinite(row.weight)||!['stock','cash','future','other'].includes(row.type))throw new Error('ETF 持仓格式无效');
  }
  for(const row of result.forecasts){identifier(row);if(!['GOLD','BTC'].includes(row.asset)||!['15m','1h','24h'].includes(row.horizon)||!STANCES[row.stance]||!['pending','evaluated','missing'].includes(row.status)||
    !validation.timestamp(row.created_at)||!validation.timestamp(row.due_at)||!validation.timestamp(row.quote_time)||!(number(row.reference,'冻结价')>0)||!text(row.source,200))throw new Error('前向记录格式无效');
    const seconds={'15m':900,'1h':3600,'24h':86400}[row.horizon];if(Date.parse(row.due_at)-Date.parse(row.created_at)!==seconds*1000)throw new Error('前向记录周期不符');
    if(row.policy){row.policy=paper.policy(row.policy);row.cohort='manual-v2-fee'+row.policy.fee_bps+'-slip'+row.policy.slippage_bps;}
    const probability=number(row.up_probability,'主观概率',true);if(probability!==null&&probability>1)throw new Error('主观概率无效');row.up_probability=probability;
    if(row.status==='evaluated'){if(!(number(row.outcome_price,'结果价')>0)||!validation.timestamp(row.outcome_time)||Date.parse(row.outcome_time)<Date.parse(row.due_at)||Date.parse(row.outcome_time)>Date.parse(row.due_at)+180000)throw new Error('前向结果时间不在核对窗口');
      row.actual_pct=(row.outcome_price/row.reference-1)*100;row.hit=row.stance==='neutral'?null:row.stance==='bullish'?row.actual_pct>0:row.actual_pct<0;
      if(row.policy)row.paper=paper.returns(row.stance==='neutral'?0:row.stance==='bullish'?1:-1,row.reference,row.outcome_price,row.policy);
    }else{delete row.paper;delete row.hit;delete row.actual_pct;}
  }
  for(const row of result.social){identifier(row);if(!['X','Threads','小红书','抖音','Trump'].includes(row.platform)||!['bullish','bearish'].includes(row.stance)||!safeUrl(row.url)||!text(row.excerpt,4000))throw new Error('社交记录必须有明确表态及原文');date(row.as_of);}
  for(const row of result.inputs)identifier(row);
  for(const row of result.alerts){identifier(row);if(!['GOLD','BTC'].includes(row.asset)||typeof row.change!=='number'||!Number.isFinite(row.change)||!validation.timestamp(row.time))throw new Error('提醒记录无效');}
  if(typeof result.alertSettings.enabled!=='boolean'||!['gold','btc'].every(key=>number(result.alertSettings[key],'阈值')>0))throw new Error('提醒阈值无效');
  if(!Array.isArray(result.watchlist)||result.watchlist.length>100)throw new Error('股票池格式无效');result.watchlist=result.watchlist.map(validateWatch);
  if(result.favorites!==undefined&&(!Array.isArray(result.favorites)||result.favorites.length>100||!result.favorites.every(validation.target)))throw new Error('关注格式无效');
  for(const key of ['positions','forecasts','inputs','social','alerts','watchlist']){const ids=result[key].map(row=>row.id||row.key);if(new Set(ids).size!==ids.length)throw new Error('备份存在重复记录');}
  if(validation.bytes(JSON.stringify(result))>700000)throw new Error('备份超过本地研究库容量');
  return result;
}
function restoreBackup(content) { const result=parseBackup(content);return write(result); }
function importArchive(rows) {
  let imported=0,skipped=0;
  change(value=>{for(const row of rows){const old=value.inputs.find(item=>item.id===row.id);
    if(old){if(JSON.stringify(old.payload)!==JSON.stringify(row.payload))throw new Error('同一桌面原始记录内容冲突，未导入任何数据');skipped++;}
    else{value.inputs.push(row);imported++;}
  }});return {imported,skipped};
}
function saveInbox(input){
  const payload={title:text(input.title,500),summary:text(input.summary,10000),url:text(input.url,2048),source:text(input.source,120),
    target:text(input.target,100).toUpperCase(),business:text(input.business,1000),published_at:text(input.published_at,40)||null,stance:'unknown',private:true};
  if(!payload.title||!safeUrl(payload.url)||!payload.source||payload.target&&!validation.target(payload.target)||
    payload.published_at&&(!validation.timestamp(payload.published_at)||Date.parse(payload.published_at)>Date.now()+60000))throw new Error('请填写标题、HTTP(S) 原文与来源；发布时间须含时区，未知可留空');
  const [market,symbol]=(payload.target||'').split(':');payload.market=market||'';payload.symbol=symbol||'';
  let saved;change(value=>{const prior=value.inputs.filter(row=>row.archive_kind==='manual_news'&&row.payload.url===payload.url).slice(-1)[0];
    if(prior&&JSON.stringify(prior.payload)===JSON.stringify(payload)){saved=prior;return;}
    saved={id:id('inbox'),archive_kind:'manual_news',name:payload.title,brief:payload.summary,subtitle:new Date().toISOString(),version:prior?prior.version+1:1,payload};value.inputs.push(saved);
  });return saved;
}

module.exports = {KEY,FIELDS,STANCES,read,write,change,cards,versions,saveCard,validateCard,importCards,savePosition,removePosition,saveAccount,
  portfolio,freeze,advance,statistics,saveSocial,clearPositions,exportData,safeUrl,date,number,id,saveWatch,removeWatch,parseBackup,restoreBackup,importArchive,saveInbox};
