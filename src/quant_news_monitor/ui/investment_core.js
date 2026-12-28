(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.InvestmentCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const clone = value => JSON.parse(JSON.stringify(value));
  const round = (value, digits = 6) => Math.round((value + Number.EPSILON) * 10 ** digits) / 10 ** digits;
  // No trading calendar in the browser core: >14 calendar days is the
  // equivalent of roughly >10 trading days (two trading weeks). Python
  // etf_research.disclosure_status uses the same 14-calendar-day rule.
  const DISCLOSURE_STALE_DAYS = 14;
  function disclosureAge(asOf, now = Date.now()) {
    const day = typeof asOf === 'string' ? asOf.slice(0, 10) : '';
    const at = /^\d{4}-\d{2}-\d{2}$/.test(day) ? Date.parse(day + 'T00:00:00Z') : NaN;
    const today = typeof now === 'string' ? Date.parse(now.slice(0, 10) + 'T00:00:00Z')
      : Math.floor((now instanceof Date ? now.getTime() : now) / 86400000) * 86400000;
    if (!Number.isFinite(at) || new Date(at).toISOString().slice(0, 10) !== day)
      return {as_of: asOf || null, age_days: null, stale: true, expired: true, status: 'unknown', label: '披露日期缺失或无效'};
    const age = Math.round((today - at) / 86400000);
    if (age < 0) return {as_of: day, age_days: age, stale: true, expired: true, status: 'future', label: '披露日期在未来'};
    const stale = age > DISCLOSURE_STALE_DAYS;
    return {as_of: day, age_days: age, stale, expired: stale, status: stale ? 'stale' : 'current',
      label: stale ? '披露已过期' : '披露未过期'};
  }
  function text(value, max = 2000) {
    if (value == null) return '';
    if (typeof value !== 'string' || value.length > max) throw new Error('文字格式或长度无效');
    return value.trim();
  }
  function number(value, label, optional = false, minimum = 0, maximum = 1e12) {
    if (value == null || value === '' || typeof value === 'string' && !value.trim()) {
      if (optional) return null;
      throw new Error('请填写' + label);
    }
    if (typeof value === 'boolean' || !['number', 'string'].includes(typeof value) || !Number.isFinite(Number(value)) || Number(value) < minimum || Number(value) > maximum)
      throw new Error(label + '超出有效范围');
    return Number(value);
  }
  function date(value, optional = false) {
    const s = text(value, 10), d = new Date(s + 'T00:00:00Z');
    if (!s && optional) return '';
    if (!/^\d{4}-\d{2}-\d{2}$/.test(s) || !Number.isFinite(d.getTime()) || d.toISOString().slice(0, 10) !== s) throw new Error('日期格式无效');
    return s;
  }
  function key(market, symbol) {
    market = text(market, 10).toUpperCase(); symbol = text(symbol, 32).toUpperCase();
    if (!['CN', 'HK', 'US', 'KR', 'FUND', 'ASSET'].includes(market)) throw new Error('市场无效');
    if (market === 'CN') symbol = symbol.replace(/\.(SH|SS|SZ|BJ)$/, '').replace(/^(SH|SZ|BJ)(?=\d)/, '');
    if (market === 'HK') symbol = symbol.replace(/\.HK$/, '').padStart(5, '0');
    if (market === 'KR') symbol = symbol.replace(/\.(KS|KQ)$/, '').padStart(6, '0');
    if (!/^[A-Z0-9.^=_-]{1,24}$/.test(symbol)) throw new Error('证券代码无效');
    return market + ':' + symbol;
  }
  function url(value) {
    const s = text(value, 2048);
    if (s && !/^https?:\/\/[a-z0-9][a-z0-9.-]+(?::\d+)?(?:[/?#][^\s\\]*)?$/i.test(s)) throw new Error('来源链接无效');
    return s;
  }
  function list(value, max, label) {
    if (!Array.isArray(value) || value.length > max) throw new Error(label + '数量或格式无效');
    return value;
  }
  function identifier(value) {
    const s = text(value, 80);
    if (!/^[A-Za-z0-9_-]{1,80}$/.test(s)) throw new Error('记录标识无效');
    return s;
  }
  const currencies = ['CNY', 'USD', 'HKD', 'KRW'];
  const marketCurrency = {CN:'CNY', FUND:'CNY', US:'USD', HK:'HKD', KR:'KRW', ASSET:'USD'};
  function currency(value) { if (!currencies.includes(value)) throw new Error('币种无效'); return value; }
  function validatePlan(input) {
    if (!input || typeof input !== 'object' || Array.isArray(input) || input.schema !== 1) throw new Error('不是 STock 配置方案');
    const p = {schema: 1, id: identifier(input.id), name: text(input.name, 120), currency: currency(input.currency),
      budget: number(input.budget, '预算'), cash_target: number(input.cash_target, '现金预留'),
      as_of: date(input.as_of, true), archived: Boolean(input.archived), source: {}, targets: [], funds: {}, research: [], valuations: [], reviews: [], trades: []};
    if (!p.name) throw new Error('请填写方案名称');
    const source = input.source || {};
    p.source = {filename: text(source.filename, 200), sha256: text(source.sha256, 64), note: text(source.note), imported_at: text(source.imported_at, 40)};
    p.targets = list(input.targets || [], 500, '标的').map(row => ({key: key(row.market, row.symbol), market: text(row.market,10).toUpperCase(),
      symbol: key(row.market, row.symbol).split(':')[1], name: text(row.name, 120), currency: currency(row.currency),
      category: text(row.category, 80), amount: number(row.amount, '目标金额'), is_etf: Boolean(row.is_etf),
      reference_price: number(row.reference_price, '文件参考价', true), reference_date: date(row.reference_date, true),
      shock_pct: number(row.shock_pct, '情景涨跌幅', true, -100, 1000)}));
    if (new Set(p.targets.map(row => row.key)).size !== p.targets.length || p.targets.some(row => !row.name || row.currency !== p.currency)) throw new Error('目标标的重复、名称缺失或预算币种不一致');
    if (p.targets.some(row => marketCurrency[row.market] !== row.currency)) throw new Error('方案按单一交易币种记账，请为不同币种另建方案');
    if (p.cash_target + p.targets.reduce((s, r) => s + r.amount, 0) > p.budget + 0.01) throw new Error('目标金额与现金预留合计超过预算');
    if (!input.funds || typeof input.funds !== 'object' || Array.isArray(input.funds) || Object.keys(input.funds).length > 100) throw new Error('ETF 快照格式无效');
    for (const [id, fund] of Object.entries(input.funds)) {
      if (id !== key(fund.market, fund.symbol)) throw new Error('ETF 标识不一致');
      p.funds[id] = {market: fund.market, symbol: key(fund.market, fund.symbol).split(':')[1], name: text(fund.name, 120),
        as_of: date(fund.as_of), source_urls: list(fund.source_urls || [], 10, '来源').map(url),
        holdings: list(fund.holdings, 2500, '成分持仓').map(row => ({key: row.key ? key(row.market, row.symbol) : '', market: text(row.market, 10),
          symbol: text(row.symbol, 32), name: text(row.name, 120), type: ['stock', 'cash', 'future', 'other'].includes(row.type) ? row.type : 'other', sector: text(row.sector, 80), industry: text(row.industry, 80),
          weight: number(row.weight, '持仓权重', false, -1000, 1000), source_row: number(row.source_row, '来源行', true, 0, 10000)}))};
    }
    p.research = list(input.research || [], 500, '研究').map(row => ({target: text(row.target, 40), name: text(row.name, 120),
      business: text(row.business), thesis: text(row.thesis, 10000), risks: text(row.risks, 10000), original_rating: text(row.original_rating, 80),
      as_of: date(row.as_of, true), source_url: url(row.source_url), review: text(row.review, 10000)}));
    p.valuations = list(input.valuations || [], 1500, '估值').map(row => ({target: text(row.target, 40),
      scenario: ['bull', 'base', 'bear'].includes(row.scenario) ? row.scenario : 'base',
      eps: number(row.eps, '正常化 EPS', true, 0), growth: number(row.growth, '增长率', true, -99.99, 1000),
      pe: number(row.pe, '目标 PE', true, 0.01, 10000), discount: number(row.discount, '折现率', true, 0, 1000),
      dividends: number(row.dividends, '分红现值', true), years: number(row.years, '年数', false, 1, 50),
      conditions: text(row.conditions), invalidation: text(row.invalidation), source_url: url(row.source_url), as_of: date(row.as_of, true)}));
    p.reviews = list(input.reviews || [], 1000, '复盘').map(row => ({id: identifier(row.id), date: date(row.date),
      target: text(row.target, 40), title: text(row.title, 160), decision: text(row.decision, 80), body: text(row.body, 10000), source_url: url(row.source_url)}));
    p.trades = list(input.trades || [], 2000, '流水').map(row => ({id: identifier(row.id), date: date(row.date),
      account: text(row.account, 80), kind: text(row.kind, 20), currency: currency(row.currency), target: text(row.target, 40),
      quantity: number(row.quantity, '数量', true), price: number(row.price, '价格', true), fee: number(row.fee, '费用'),
      amount: number(row.amount, '资金金额', true), note: text(row.note, 500)}));
    if (new Set(p.trades.map(row => row.id)).size !== p.trades.length || new Set(p.reviews.map(row => row.id)).size !== p.reviews.length) throw new Error('重复记录标识');
    const targets = new Set(p.targets.map(row => row.key));
    if ([...p.research,...p.valuations].some(row=>!targets.has(row.target)) || p.reviews.some(row=>!row.title || row.target&&!targets.has(row.target))) throw new Error('研究标的或复盘标题无效');
    ledger(p);
    return p;
  }
  function ledger(plan) {
    const accounts = new Map(), lots = new Map();
    const targets = new Map(plan.targets.map(r => [r.key, r]));
    const ordered = plan.trades.map((row, i) => ({...row, order: i})).sort((a, b) => a.date.localeCompare(b.date) || a.order - b.order);
    for (const row of ordered) {
      if (!row.account || !['buy', 'sell', 'initial', 'dividend', 'deposit', 'withdraw'].includes(row.kind)) throw new Error('账户或流水类型无效');
      const group = row.account + '\u001f' + row.currency;
      if (!accounts.has(group)) accounts.set(group, {account: row.account, currency: row.currency, cash: 0, net_funding: 0, realized: 0});
      const account = accounts.get(group), fee = row.fee;
      if (['deposit', 'withdraw'].includes(row.kind)) {
        if (!(row.amount > 0) || fee !== 0) throw new Error('出入金须为正数，费用请计入成交或分红');
        const delta = row.kind === 'deposit' ? row.amount : -row.amount;
        account.cash = round(account.cash + delta); account.net_funding = round(account.net_funding + delta);
      } else {
        const target = targets.get(row.target);
        if (!target || target.currency !== row.currency) throw new Error('流水标的或币种与方案不一致');
        const lotKey = group + '\u001f' + row.target;
        const lot = lots.get(lotKey) || {...target, account: row.account, quantity: 0, cost_amount: 0};
        if (row.kind === 'dividend') {
          if (!(row.amount > 0) || fee > row.amount || lot.quantity <= 0) throw new Error('分红须有持仓，净金额不能为负');
          account.cash = round(account.cash + row.amount - fee); account.realized = round(account.realized + row.amount - fee);
        } else {
          if (!(row.quantity > 0) || !(row.price > 0)) throw new Error('成交数量与价格须大于零');
          const gross = row.quantity * row.price;
          if (row.kind === 'sell') {
            if (row.quantity > lot.quantity + 1e-8) throw new Error(row.account + '：卖出数量超过持仓');
            const removed = lot.cost_amount * row.quantity / lot.quantity;
            account.cash = round(account.cash + gross - fee); account.realized = round(account.realized + gross - fee - removed);
            lot.quantity = round(lot.quantity - row.quantity); lot.cost_amount = lot.quantity ? round(lot.cost_amount - removed) : 0;
          } else {
            lot.quantity = round(lot.quantity + row.quantity); lot.cost_amount = round(lot.cost_amount + gross + fee);
            if (row.kind === 'buy') account.cash = round(account.cash - gross - fee);
            else account.net_funding = round(account.net_funding + gross + fee);
          }
        }
        lots.set(lotKey, lot);
      }
      if (account.cash < -0.000001) throw new Error(row.account + '：现金不足，请先记录实际入金');
    }
    return {accounts: [...accounts.values()], positions: [...lots.values()].filter(r => r.quantity > 0).map(r => ({...r, average_cost: r.cost_amount / r.quantity}))};
  }
  function valuation(row, price) {
    if (['eps', 'growth', 'pe', 'discount', 'dividends', 'years'].some(k => row[k] == null)) return {value: null, upside: null};
    const value = row.eps * (1 + row.growth / 100) ** row.years * row.pe / (1 + row.discount / 100) ** row.years + row.dividends;
    return {value: Number.isFinite(value) ? value : null, upside: value >= 0 && price > 0 ? (value / price - 1) * 100 : null};
  }
  function stress(plan) {
    const rows = plan.targets.map(r => ({...r, pnl: r.shock_pct == null ? null : r.amount * r.shock_pct / 100}));
    const complete = rows.every(r => r.amount === 0 || r.pnl != null);
    return {rows, complete, known_pnl: rows.reduce((s, r) => s + (r.pnl || 0), 0), pnl: complete ? rows.reduce((s, r) => s + (r.pnl || 0), 0) : null};
  }
  function exposure(positions, funds, denominator = null, cash = null, options = {}) {
    const combined = new Map(), breakdown = [], missing = [], settlementKeys = [], staleDisclosures = [];
    const now = options && options.now != null ? options.now : Date.now();
    let total = 0, complete = true, valued = true;
    function add(id, name, amount, direct, source, industry) {
      const row = combined.get(id) || {key: id, name, direct: 0, indirect: 0, sources: [], reference: false, industry: ''};
      if (!row.industry && industry) row.industry = industry;
      row.reference ||= Boolean(source?.reference);
      row[direct ? 'direct' : 'indirect'] += amount;
      if (direct) row.name=name;
      if (source) {
        const prior=row.sources.find(s=>s.key===source.key && s.as_of===source.as_of);
        if (prior) {
          prior.amount+=source.amount;
          prior.weight+=source.weight;
          if (source.proxy) {
            prior.proxy=source.proxy;
            prior.estimated=(prior.estimated||0)+source.estimated;
          }
        } else row.sources.push(source);
      }
      combined.set(id, row);
    }
    for (const position of positions) {
      const id = key(position.market, position.symbol), amount = position.amount, fund = funds[id];
      const isFund=fund||position.is_etf||['etf','fund','leveraged_etf','inverse_etf','etn'].includes(position.asset_type)
        ||position.market==='FUND'||position.market==='US'&&['AIPO','SOXL','GDXU','INTW','BUG','ARKK'].includes(position.symbol)||/\bETF\b|基金/i.test(position.name);
      if (!Number.isFinite(amount)) {
        complete = false; valued = false; missing.push(position.name + '：缺少有效市值或汇率');
        if (!isFund) {
          add(id,position.name,0,true);
          combined.get(id).directMissing=true;
        }
        continue;
      }
      total += amount;
      if (!fund) {
        if (isFund) {complete = false; missing.push(position.name + '：未取得有效成分披露');}
        else add(id, position.name, amount, true, null, position.industry || position.sector);
        continue;
      }
      const reference = ['notional_exposure','index_reference'].includes(fund.weight_basis);
      const holdings = reference ? fund.risk_holdings || [] : fund.holdings || [];
      const partial = fund.partial || fund.coverage === 'disclosed_top_holdings';
      if (reference && !holdings.length) {complete = false; missing.push(position.name + '：衍生品敞口未解析');}
      if (fund.risk_incomplete) {complete = false; missing.push(position.name + '：指数或基金层尚未完全展开');}
      if (partial) {complete = false; missing.push(position.name + '：部分持仓披露，仅展示已披露部分');}
      const disclosure = disclosureAge(fund.as_of, now);
      if (disclosure.stale) {
        complete = false;
        staleDisclosures.push({key: id, name: position.name, ...disclosure});
        missing.push(position.name + '：' + disclosure.label + (disclosure.status !== 'stale' ? '' :
          '（报告日 ' + disclosure.as_of + '，已 ' + disclosure.age_days + ' 个日历日，阈值 ' + DISCLOSURE_STALE_DAYS + ' 日）'));
      }
      let covered = 0, weightSum = 0;
      for (const [index, holding] of holdings.entries()) {
        if (!Number.isFinite(holding.weight)) {complete = false; missing.push(position.name + '：持仓权重无效'); continue;}
        weightSum += holding.weight;
        const mapped = amount * holding.weight / 100; covered += mapped;
        const identity=(holding.key||'').split(':');
        // A fund's cash leg must never collide with the account's CASH:<currency>.
        const settlement = !reference && (holding.type==='cash' ||
          !holding.key && holding.type==='other' && /^(?:KOREAN WON|OTHER PAYABLE & RECEIVABLES)$/i.test(holding.name));
        const holdingId = settlement ? id+':unmapped:'+index :
          identity.length===2&&['CN','HK','US','KR','FUND','ASSET'].includes(identity[0])?key(identity[0],identity[1]):holding.key||id+':unmapped:'+index;
        const proxy=holding.estimated_via && fund.swap_proxy;
        add(holdingId, holding.name, mapped, false, {key:id, fund:position.name, weight:holding.weight, amount:mapped,
          proxy,estimated:proxy?mapped:0,
          as_of:fund.as_of, age_days:disclosure.age_days, stale:disclosure.stale, expired:disclosure.expired, disclosure_status:disclosure.status, source_url:fund.source_url, reference, basis:fund.weight_basis, type:holding.type}, holding.industry || holding.sector);
        if (settlement) settlementKeys.push(holdingId);
      }
      if (!reference && Math.abs(weightSum - 100) > 0.05) {
        complete = false;
        missing.push(position.name + '：披露权重合计 ' + weightSum.toFixed(2) + '%，未补齐或归一化');
      }
      breakdown.push({key: id, name: position.name, as_of: fund.as_of, age_days: disclosure.age_days, stale: disclosure.stale, expired: disclosure.expired, disclosure_status: disclosure.status, disclosure_label: disclosure.label, amount, mapped: covered, residual: reference ? null : amount - covered, coverage: partial ? 'disclosed_top_holdings' : fund.coverage, source_url: fund.source_url, weight_basis: fund.weight_basis, note: fund.risk_note});
    }
    if (cash && Number.isFinite(cash.amount)) {
      total += cash.amount;
      const id = 'CASH:' + cash.currency;
      combined.set(id, {key:id, name:cash.name, cash:cash.source, direct:cash.amount, indirect:0, sources:[], reference:false});
    }
    // Roll up verified groups before filtering. Keep each original leg for drill-down and export.
    function group(keys, name, settlement=false) {
      const parts = keys.map(k=>combined.get(k)).filter(Boolean);
      if (parts.length < (settlement ? 1 : 2)) return;
      const id = settlement ? 'GROUP:CASH' : keys.join(' / ');
      add(id, name, parts.reduce((sum,r)=>sum+r.direct,0), true, null, parts.find(r=>r.industry)?.industry);
      const row = combined.get(id);
      row.parts = parts;
      row.code = settlement ? 'CASH' : keys.map(k=>k.split(':')[1]).join(' / ');
      row.directMissing = parts.some(r=>r.directMissing);
      for (const part of parts) {
        for (const source of part.sources) add(id, name, source.amount, false, {...source});
        combined.delete(part.key);
      }
    }
    group(['US:GOOG','US:GOOGL'], 'Alphabet');
    group(['US:GDX','US:GDXJ'], '金矿 ETF');
    group([...new Set(settlementKeys)], '基金内现金及结算', true);
    const base = denominator > 0 ? denominator : valued && total > 0 ? total : null;
    const denominatorDefinition = options && options.denominator_definition ? options.denominator_definition
      : denominator > 0 ? '调用方提供的占比分母（配置计划为总预算，方案账本为账本余额）'
      : cash && Number.isFinite(cash.amount) ? '证券市值+库存现金'
      : '证券市值（库存现金不可用或未提供，待核实）';
    const rows = [...combined.values()].map(r => r.directMissing?{...r,direct:null,total:null,pct:null}:
      ({...r, total: round(r.direct + r.indirect), pct: base ? (r.direct + r.indirect) / base * 100 : null}))
      .sort((a, b) => b.total - a.total);
    Object.defineProperty(rows, 'exposureMeta', {value: {complete, missing: [...missing], stale_disclosures: staleDisclosures,
      denominator: base, denominator_definition: denominatorDefinition}, enumerable: false});
    return {rows, breakdown, missing, complete, denominator: base, denominator_definition: denominatorDefinition,
      stale_disclosures: staleDisclosures, disclosure_stale_days: DISCLOSURE_STALE_DAYS, total};
  }
  function exposureCsv(rows, currency, mode, base, meta = null) {
    const cell=value=>{
      if (value==null) return '';
      if (typeof value==='number') return Number.isFinite(value)?String(round(value,6)):'';
      const clean=String(value).replace(/[\r\n\t]+/g,' ').replace(/"/g,'""');
      return '"'+(/^\s*[=+@-]/.test(clean)?"'":'')+clean+'"';
    };
    // One line per underlying, with separate columns for every contributing product.
    const funds=new Map();
    for (const row of rows) for (const s of row.sources) if (!funds.has(s.key)||s.proxy) funds.set(s.key,s);
    const headers=['底层代码','底层名称','金额来源','币种','直接持有','基金间接敞口','合计敞口','占组合比例 (%)','占比分母','敞口性质'];
    for (const s of funds.values()) {
      const labels=['贡献金额','披露或参考权重 (%)','报告日','产品名称','披露来源'];
      if(s.proxy) labels.push('其中互换估算金额','估算依据','估算报告日','估算来源');
      headers.push(...labels.map(label=>s.key+' '+label));
    }
    const grouped=rows.some(row=>row.parts);
    if (grouped) headers.push('合并明细（标的 / 来源 / 金额）');
    headers.push('占比分母定义','完整性说明','披露状态');
    const info = meta || rows.exposureMeta || null;
    const denominatorDefinition = info?.denominator_definition ||
      (mode === '当前持仓' ? '证券市值+库存现金（现金不可用时为证券市值）'
        : mode === '配置计划' ? '总预算' : /账本/.test(mode || '') ? '方案账本余额' : '占比分母金额见「占比分母」列');
    const disclosureWarning = s => {
      const name = s.fund || s.name || s.key, status = s.disclosure_status || s.status;
      if (status === 'future') return name + ' 披露日期在未来';
      if (status === 'unknown' || s.age_days == null) return name + ' 披露日期缺失或无效';
      return name + ' 披露已过期（报告日 ' + s.as_of + '，已 ' + s.age_days + ' 个日历日）';
    };
    const warnings = new Set(info?.missing || []);
    if (!warnings.size) {
      const stale = info?.stale_disclosures || [...funds.values()].filter(s => s.stale || s.expired);
      for (const s of stale) warnings.add(disclosureWarning(s));
      if (rows.some(r => r.directMissing)) warnings.add('直接持有金额待补');
    }
    const completeness = warnings.size ? '不完整：' + [...warnings].join('；')
      : !info ? '行内未见过期披露或直接持有缺失；基金披露缺失等完整性警告未随行数据传入，须与页面完整性标记一同核对'
      : info.complete ? '完整：无缺失或过期披露警告' : '不完整：存在缺失或过期披露';
    const lines=[headers.map(cell).join(',')];
    for (const row of rows) {
      const values=[row.key,row.name,mode,currency,row.direct,row.indirect,row.total,row.pct,base,row.cash||(row.directMissing?'直接持有金额待补':row.reference?'含名义或目标敞口':'持仓')];
      const sources=new Map(row.sources.map(s=>[s.key,s]));
      for (const key of funds.keys()) {
        const s=sources.get(key);
        values.push(s?.amount,s?.weight,s?.as_of,s?.fund,s?.source_url);
        if(funds.get(key).proxy) values.push(s?.estimated,s?.proxy?.symbol,s?.proxy?.as_of,s?.proxy?.source_url);
      }
      if (grouped) values.push(row.parts?.flatMap(part=>{
        const label=part.key.includes(':unmapped:')?part.name:part.key;
        const entries=part.sources.map(s=>label+' / '+s.key+' / '+round(s.amount));
        if (part.direct||part.directMissing) entries.unshift(label+' / 直接持有 / '+(part.directMissing?'待补':round(part.direct)));
        return entries;
      }).join('；'));
      const rowSources = row.parts ? row.parts.flatMap(part => part.sources) : row.sources;
      const stale = rowSources.filter(s => s.stale || s.expired);
      values.push(denominatorDefinition, completeness,
        !rowSources.length ? '无基金披露来源（直接持有或现金）'
        : stale.length ? [...new Set(stale.map(disclosureWarning))].join('；')
        : '披露未过期（报告日 ' + rowSources.map(s => s.as_of).filter(Boolean).sort()[0] + '）');
      lines.push(values.map(cell).join(','));
    }
    return '\ufeff'+lines.join('\r\n');
  }
  function emptyPlan(name = '新配置方案') {
    return {schema: 1, id: 'plan-' + Date.now().toString(36), name, currency: 'CNY', budget: 0, cash_target: 0,
      as_of: '', source: {}, targets: [], funds: {}, research: [], valuations: [], reviews: [], trades: [], archived: false};
  }
  return {clone, round, text, number, date, key, url, currencies, validatePlan, ledger, valuation, stress, exposure, exposureCsv, emptyPlan, disclosureAge, DISCLOSURE_STALE_DAYS};
});
