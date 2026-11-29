const rules = require('../static/news_rules');
const aliases = require('../static/company_names');
const {newsId} = require('./identifiers');
const {bytes} = require('./validation');
const KEY = 'signal.news.archive.v1';
const TOPICS = {GOLD: /黄金|黃金|贵金属|貴金屬|\bXAU\b|\bgold\b/i,
  BTC: /比特币|比特幣|\bbitcoin\b|\bBTC\b/i, OIL: /原油|\bWTI\b|\bOPEC\b/i,
  US5Y: /美债|美債|美国国债|美國國債|美國公債|美债收益率/};
const NAMES = {GOLD:'黄金', BTC:'Bitcoin', OIL:'WTI 原油', US5Y:'五年期美债收益率'};
const LABELS = {asserted:'陈述线索',opinion:'观点 / 评级',denied_or_unconfirmed:'否认 / 未确认',negated:'否定',
  historical:'历史事件',conditional:'假设 / 预计',unattributed_quote:'未归属引用',ambiguous:'多个主体未拆清',
  missing:'主体不足',other_company:'其他公司',contradicted_by_summary:'摘录纠正标题'};
const STANCES = {bullish:'有条件偏多',bearish:'有条件偏空',neutral:'多空混合',unknown:'待核验'};
const POSITIVE = {...rules.positive, '利好':0.8, '利多':0.8, '看多':0.8};
const NEGATIVE = {...rules.negative, '利空':0.8, '看空':0.8};
const PRICES = new Set(rules.price_action);
const escape = value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const NEGATED_SIGNAL = new RegExp('(?:并非|並非|不是|没有|沒有|未曾|不曾|不会|不會|不再|未|不|没|沒|\\b(?:not|no|never)\\b).{0,8}(?:'+
  [...Object.keys(POSITIVE),...Object.keys(NEGATIVE)].map(escape).join('|')+')','i');
function contains(text, word) {
  return /[^\x00-\x7f]/.test(word) ? text.toLowerCase().includes(word.toLowerCase()) :
    new RegExp('(^|[^a-z0-9])' + escape(word) + '([^a-z0-9]|$)', 'i').test(text);
}
function entities(directory) {
  const unique = new Map();
  for (const row of directory) {
    if (row.key.startsWith('ASSET:') || row.key.startsWith('FUND:')) continue;
    const target = row.company && row.symbol !== '未上市 / 非交易标的' ? 'US:' + row.symbol : row.key;
    const symbol = target.split(':')[1];
    const names = [row.name, ...(aliases[row.key] || []), ...(rules.names[target] || [])]
      .filter(name => name && name !== row.key && name !== symbol && name.length >= 2);
    const previous = unique.get(target);
    unique.set(target, {target, name: names.find(name=>/[^\x00-\x7f]/.test(name)) || names[0] || symbol, business: row.brief || '',
      names:[...new Set([...(previous ? previous.names : []), ...names])], symbol, fund:/ETF/.test(row.brief || '')});
  }
  return [...unique.values()];
}
function mentioned(text, entity) {
  if (entity.names.some(name => contains(text, name))) return true;
  const symbol = entity.symbol;
  if (/^[A-Z]{1,5}$/.test(symbol)) return contains(text, '$' + symbol) ||
    (entity.fund ? new RegExp('(^|[^A-Za-z0-9])'+escape(symbol)+'\\s*(?:ETF\\b|基金|fund\\b)','i').test(text) :
      !rules.ambiguous.includes(symbol) && new RegExp('(^|[^A-Za-z0-9])' + escape(symbol) + '([^A-Za-z0-9]|$)').test(text));
  return /^[0-9][A-Z0-9._-]+$/.test(symbol) && contains(text, symbol);
}
function assertion(text) {
  const value = text.replace(/\bnot only\b|不仅|不僅|不但/gi, '');
  if (/否认|否認|辟谣|闢謠|不实|不實|未获确认|未獲確認|未经确认|未經確認|未确认|未確認|不能确认|不能確認|无法确认|無法確認|尚无证据|尚無證據|传闻|傳聞|据传|據傳|\bden(?:y|ies|ied|ying)\b|\bunconfirmed\b|\brumou?rs?\b/i.test(value)) return 'denied_or_unconfirmed';
  if (NEGATED_SIGNAL.test(value)) return 'negated';
  if (/(?:并非|並非|不是|没有|沒有|未曾|不会|不會|不再|不|没|沒|未)(?:\s|将|將|计划|計劃|宣布|出现|出現|上调|上調|下调|下調|超|低于|低於|获|獲|亏|虧|调查|調查|增|减|減)|\b(?:not|never|no longer|did not|does not|has not|is not|isn't|wasn't|didn't|doesn't|hasn't|won't)\b/i.test(value)) return 'negated';
  if (/去年|前年|此前曾|曾经|曾經|\d{4}年曾|\b(?:last year|years? ago|previously|used to)\b/i.test(value)) return 'historical';
  if (/如果|假如|若|可能|或将|或將|预计|預計|计划|計劃|有望|\b(?:if|unless|may|might|could|expects? to|expected to|predicts?|forecasts?|plans? to)\b/i.test(value)) return 'conditional';
  if (/分析师|分析師|利好|利多|利空|看多|看空|\b(?:analysts?|bullish|bearish|buy rating|sell rating|price target)\b/i.test(value)) return 'opinion';
  if (/["“”]/.test(value) && !/公告|宣布|表示|称|稱|说|說|\b(?:said|says|reports?|announc(?:es|ed))\b/i.test(value)) return 'unattributed_quote';
  return 'asserted';
}
function split(text) {
  return text.replace(/([^\d])[,，](?!\d)/g,'$1\n').split(/[;；。\n!?！？]|\.(?=\s)|\b(?:but|while|whereas|however|and)\b|但是|然而|不过|不過|但|而/i)
    .filter(value => value && !/^[\s,，]+$/.test(value)).map(value => value.trim()).filter(Boolean);
}
function eventTypes(text) { return rules.events.filter(([, words]) => words.some(word => contains(text, word))).map(([key]) => key); }
function weighted(text, table) {
  const chosen = [];
  for (const phrase of Object.keys(table).sort((a,b) => b.length - a.length))
    if (contains(text, phrase) && !chosen.some(([word]) => word.includes(phrase))) chosen.push([phrase, table[phrase]]);
  return chosen;
}
function assess(row, target, directory) {
  const full = (row.title || '') + ' ' + (row.summary || ''), matchedEntities = directory.filter(entity => mentioned(full, entity));
  const clauses = [];
  for (const [field, text] of [['title',row.title || ''], ['summary',row.summary || '']]) {
    let owner = field === 'summary' && matchedEntities.length === 1 && mentioned(row.title || '',target) ? target.target : '';
    for (const textPart of split(text)) {
      const owners = directory.filter(entity => mentioned(textPart, entity));
      let attribution = 'missing';
      if (owners.length > 1) { owner = ''; attribution = 'ambiguous'; }
      else if (owners.length === 1) { owner = owners[0].target; attribution = owner === target.target ? 'explicit' : 'other_company'; }
      else if (owner === target.target) attribution = 'continuation';
      const status = owner === target.target ? assertion(textPart) : attribution;
      clauses.push({field,text:textPart.slice(0,1500),status,attribution});
    }
  }
  const corrections = clauses.filter(clause => clause.field === 'summary' && ['denied_or_unconfirmed','negated','historical'].includes(clause.status));
  for (const clause of clauses.filter(clause => clause.field === 'title' && ['asserted','opinion'].includes(clause.status))) {
    const events = eventTypes(clause.text);
    if (corrections.some(other => !events.length || eventTypes(other.text).some(event => events.includes(event)))) clause.status = 'contradicted_by_summary';
  }
  const accepted = clauses.filter(clause => ['asserted','opinion'].includes(clause.status));
  const text = accepted.map(clause => clause.text).join('。');
  const baseline = /(?:预期|預期|一致预期|consensus|estimates?).{0,15}\d|\d.{0,15}\b(?:vs|versus)\b.{0,20}\d/i.test(text);
  const comparable = ([word]) => baseline || !/超预期|低于预期|低於預期|expectations|estimates|than expected/i.test(word);
  const positives = weighted(text,POSITIVE).filter(comparable), negatives = weighted(text,NEGATIVE).filter(comparable);
  const fundamental = [...positives,...negatives].some(([word]) => !PRICES.has(word));
  const total = words => words.reduce((sum,[word,weight]) => sum + weight * (fundamental && PRICES.has(word) ? 0.25 : 1),0);
  const positive = total(positives), negative = total(negatives), mixed = positive > 0 && negative > 0;
  const priceOnly = !fundamental && positive + negative > 0;
  let direction = positive + negative ? (positive - negative) / Math.max(1.4,(positive + negative)*0.78) : null;
  if (direction !== null && mixed) direction *= 0.5;
  const opinionOnly = accepted.length > 0 && accepted.every(clause => clause.status === 'opinion');
  if (direction !== null && opinionOnly) direction *= 0.45;
  direction = direction === null || priceOnly ? null : Math.max(-1,Math.min(1,direction));
  const stance = direction === null ? 'unknown' : mixed ? 'neutral' : direction > 0.04 ? 'bullish' : direction < -0.04 ? 'bearish' : 'neutral';
  const basis = [...positives,...negatives].map(([word]) => word);
  const horizon = /明年|next year|long.term/i.test(text) ? '3m+' : /下季度|next quarter/i.test(text) ? '1-3m' : priceOnly ? 'intraday' : '1-5d';
  const risks = ['本地规则，仅依据标题与公开摘录，未核对全文；信号不是上涨概率'];
  if (!baseline) risks.push('缺少可核对的预期基准，不确认超预期');
  if (mixed) risks.push('同一主体多空线索并存');
  if (priceOnly) risks.push('仅描述已发生的价格变化，不作为未来方向判断');
  if (opinionOnly) risks.push('属于观点或评级，不等于公司公告');
  const rejected = clauses.filter(clause => !['asserted','opinion'].includes(clause.status));
  const reason = target.name + '：' + STANCES[stance] + '。' + (basis.length ? '方向线索：' + basis.join('、') + '。' : '没有可归属的明确方向证据。') +
    (rejected.length ? '已排除：' + [...new Set(rejected.map(clause => LABELS[clause.status] || clause.status))].join('、') + '。' : '') +
    (priceOnly ? '价格变化不等于未来方向。' : '') + (!baseline?'预期基准缺失，不确认超预期。':'基准仍需核对原文。') + '需核对原文与当前估值。';
  return {target:target.target,name:target.name,business:target.business,stance,direction,horizon,
    evidence_status:mixed?'mixed':direction===null?'insufficient':'conditional',expected_baseline_available:baseline,
    reason,clauses:clauses.slice(0,20).map(clause=>({...clause,status_label:LABELS[clause.status] || clause.status})),risk_flags:risks};
}
function analyze(row, directory) {
  const all = entities(directory), full = (row.title || '') + ' ' + (row.summary || '');
  const targets = all.filter(entity => mentioned(full,entity));
  for (const key of Object.keys(TOPICS).filter(key => TOPICS[key].test(full)))
    targets.push({target:'ASSET:'+key,symbol:key,name:NAMES[key],business:'市场指标，不是上市公司',names:[]});
  const withAssets = [...all,...targets.filter(target => target.target.startsWith('ASSET:')).map(target => ({...target,
    names:{GOLD:['黄金','黃金','gold','XAU'],BTC:['比特币','比特幣','bitcoin','BTC'],OIL:['原油','WTI','OPEC'],US5Y:['美债','美債','美国国债','美國國債','美國公債']}[target.symbol]}))];
  const assessments = targets.slice(0,10).map(target => assess(row,target,withAssets));
  const eligible = assessments.filter(item => item.stance !== 'unknown');
  const stance = eligible.length && new Set(eligible.map(item=>item.stance)).size === 1 ? eligible[0].stance : 'unknown';
  return {...row,stance,assessments,analysis_engine:rules.engine,analysis_scope:row.summary?'标题与公开摘录':'仅标题',
    impact_reason:assessments.length ? assessments.map(item=>item.reason).join('\n') : '主体与方向证据不足，保留待核验；不从泛行业词给所有公司分配同一分数。'};
}
function merge(rows, now=Date.now()) {
  const unique = new Map(), titles = new Set();
  for (const row of rows.filter(row => row && typeof row.title === 'string' && typeof row.url === 'string' &&
    /^https:\/\/finance\.sina\.(?:com\.cn|cn)\//i.test(row.url) && row.private !== true &&
    Number.isFinite(new Date(row.published_at).getTime()) && new Date(row.published_at).getTime() <= now + 60000 &&
    new Date(row.published_at).getTime() >= now - 7*86400000).sort((a,b) => b.published_at.localeCompare(a.published_at) ||
      (b.collected_at||'').localeCompare(a.collected_at||''))) {
    const title = row.title.toLowerCase().replace(/[\s，,。.!！?？:：;；“”"'「」]/g,'');
    if (unique.has(row.url) || titles.has(title)) continue;
    unique.set(row.url,row);titles.add(title);
  }
  return [...unique.values()].slice(0,200);
}
function readArchive() {
  const value = wx.getStorageSync(KEY);
  return value && value.schema === 1 && Array.isArray(value.news) ? merge(value.news) : [];
}
function remember(rows) {
  const news = merge(rows).map(({assessments,analysis_engine,analysis_scope,impact_reason,...row}) => ({...row,stance:'unknown'}));
  while (news.length && bytes(JSON.stringify(news)) > 450000) news.pop();
  wx.setStorageSync(KEY,{schema:1,news});
}
function summary(rows, target, now=Date.now()) {
  const selected = rows.filter(row => {
    const at = new Date(row.published_at).getTime();
    return at <= now && at >= now-86400000 && (!target || (row.assessments || []).some(item=>item.target===target) ||
      target.startsWith('ASSET:') && (row.topics || []).includes(target.slice(6)));
  });
  const counts = {bullish:0,bearish:0,neutral:0,unknown:0};
  for (const row of selected) {
    const assessment = (row.assessments || []).find(item=>item.target===target);
    counts[(target ? assessment && assessment.stance : row.stance) || 'unknown'] += 1;
  }
  return {total:selected.length,counts,latest:selected.slice(0,5).map(row=>({id:newsId(row),title:row.title,time:row.published_at})),
    text:selected.length ? '本设备已取得 '+selected.length+' 条去重线索：有条件偏多 '+counts.bullish+'、有条件偏空 '+counts.bearish+'、多空混合 '+counts.neutral+'、待核验 '+counts.unknown+'。' : '本设备没有取得该范围的 24 小时线索，不表示市场没有发生事件。',
    coverage:'仅已抓取样本，非过去 24 小时全网覆盖；转载标题按同一事件计数。'};
}
function sentiment(rows, now=Date.now()) {
  const groups = new Map();
  for (const row of rows) {
    const at = new Date(row.published_at).getTime();
    if (at > now || at < now-86400000 || !Number.isFinite(at)) continue;
    for (const assessment of row.assessments || []) {
      let group = groups.get(assessment.target);
      if (!group) { group = {id:assessment.target,name:assessment.name,business:assessment.business,count:0,
        bullish:0,bearish:0,neutral:0,unknown:0,latest:row.published_at,items:[]}; groups.set(assessment.target,group); }
      group.count += 1;group[assessment.stance] += 1;group.latest = row.published_at > group.latest ? row.published_at : group.latest;
      group.items.push({id:newsId(row),title:row.title,stance:assessment.stance,published_at:row.published_at,reason:assessment.reason});
    }
  }
  return [...groups.values()].sort((a,b)=>b.count-a.count || b.latest.localeCompare(a.latest));
}
module.exports={KEY,TOPICS,STANCES,analyze,entities,assertion,merge,readArchive,remember,summary,sentiment};
