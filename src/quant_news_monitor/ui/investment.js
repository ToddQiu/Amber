(function () {
  'use strict';
  const C = window.InvestmentCore, esc = value => String(value == null ? '' : value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = (value, digits = 2) => value == null || !Number.isFinite(value) ? '--' : value.toLocaleString('zh-CN', {maximumFractionDigits: digits, minimumFractionDigits: digits});
  const today = () => {const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;};
  const uid = prefix => prefix + '-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2,8);
  const M = {items: [], id:'', tab:'holdings', mode:'actual', page:0, search:'', exposureKey:'direct', exposureOrder:'desc', planSort:{key:'',order:'desc'}, busy:false, preview:null, includeArchived:false, extraFunds:{}, fundChecks:{}, exposureSignature:'', sourceGeneration:0};
  const portfolio = document.querySelector('[data-view="portfolio"]'), original = document.createElement('div');
  original.id = 'investment-original';
  const commandbar = portfolio.querySelector('.portfolio-commandbar');
  commandbar.remove();
  while (portfolio.firstChild) original.append(portfolio.firstChild);
  const tabs = document.createElement('div'); tabs.className='investment-tabs'; tabs.setAttribute('role','tablist'); tabs.setAttribute('aria-label','组合栏目');
  const sections = [['holdings','我的资产','investment-original','investment-holdings'], ['analysis','组合分析','portfolio-insights','investment-analysis'],
    ['exposure','ETF穿透','investment-assets','investment-exposure'], ['trades','交易记录','investment-assets','investment-trades'],
    ['whitelist','白名单','investment-whitelist','']];
  tabs.innerHTML = sections.map(([id,label,panel,icon])=>`<button type="button" role="tab" id="investment-tab-${id}" data-section="${id}" aria-controls="${panel}" aria-selected="${id==='holdings'}" aria-pressed="${id==='holdings'}" tabindex="${id==='holdings'?0:-1}" aria-label="${label}" data-name="${label}" ${id==='whitelist'?'hidden':''}>${icon?`<svg class="ui-icon" aria-hidden="true"><use href="/icons.svg#${icon}"></use></svg>`:label}</button>`).join('');
  original.setAttribute('role','tabpanel'); original.setAttribute('aria-labelledby','investment-tab-holdings');
  const root = document.createElement('section'); root.className='investment-surface'; root.hidden=true; root.id='investment-assets';
  root.setAttribute('role','tabpanel');
  const whitelistTab = tabs.querySelector('[data-section="whitelist"]');
  const whitelistPanel = el('section','panel');
  whitelistPanel.id = 'investment-whitelist';
  whitelistPanel.hidden = true;
  whitelistPanel.setAttribute('role','tabpanel');
  whitelistPanel.setAttribute('aria-labelledby',whitelistTab.id);
  const whitelistHeading = el('header','stock-whitelist-heading');
  const whitelistTitle = el('h3');
  const whitelistList = el('div');
  whitelistHeading.append(whitelistTitle);
  whitelistPanel.append(whitelistHeading,whitelistList);
  let whitelist = null, whitelistRequest = null;
  const navigation = document.createElement('div'); navigation.className='investment-navigation';
  const converters = document.createElement('div'); converters.className='portfolio-fx-converters'; converters.setAttribute('aria-label','人民币汇率换算器');
  converters.innerHTML = [['HKD','港币','人民币'],['USD','美元','人民币'],['CNY_HKD','人民币','港币']].map(([code,label,target])=>`<section class="portfolio-fx-converter" data-fx="${code}"><label for="portfolio-fx-${code}">${label} → ${target} <span data-fx-rate>暂无汇率</span></label><div><input id="portfolio-fx-${code}" type="text" inputmode="decimal" value="1.00" aria-label="${label}换算${target}金额"><span aria-hidden="true">=</span><output for="portfolio-fx-${code}" aria-live="polite">--</output></div></section>`).join('');
  navigation.append(tabs,converters);
  portfolio.append(commandbar,navigation,original,root,whitelistPanel);
  function renderWhitelist() {
    whitelistTab.hidden = !whitelist?.region;
    whitelistPanel.hidden = M.tab !== 'whitelist' || !whitelist?.region;
    if (whitelistPanel.hidden) return;
    whitelistTitle.textContent = `${whitelist.region}白名单 · ${whitelist.items.length} 项`;
    window.StockWatchlist.renderWhitelist({stock_whitelist:whitelist.items, portfolio:state.dashboard?.portfolio},
      whitelistList, {canTrade:whitelist.can_trade, canEdit:false});
  }
  async function loadWhitelist(refresh = false) {
    if (!document.documentElement.dataset.hostedUser || state.currentView !== 'portfolio' ||
        portfolioContext.id === 'default' || whitelistRequest || (!refresh && whitelist)) return;
    const request = api('/api/portfolio/whitelist');
    whitelistRequest = request;
    try {
      const result = await request;
      if (whitelistRequest !== request) return;
      whitelist = result;
      if (M.tab === 'whitelist' && !whitelist.region) selectSection('holdings');
      else renderWhitelist();
    } catch (error) {
      if (refresh && whitelistRequest === request) showToast(error.message, 'error');
    } finally {
      if (whitelistRequest === request) whitelistRequest = null;
    }
  }
  function renderFx() {
    renderWhitelist();
    loadWhitelist();
    const snapshot=state.dashboard?.portfolio||{};
    converters.querySelectorAll('[data-fx]').forEach(group=>{
      const code=group.dataset.fx,reverse=code==='CNY_HKD',raw=snapshot.fx_rates?.[reverse?'HKD':code],input=group.querySelector('input');
      const rate=reverse?(Number.isFinite(raw)&&raw>0?1/raw:null):raw;
      const valid=Number.isFinite(rate)&&rate>0,amount=portfolioPrincipalValue(input.value);
      input.setAttribute('aria-invalid',String(amount===null&&input.value.trim()!==''));
      group.querySelector('output').textContent=valid&&amount!==null?(reverse?'HK$':'¥')+num(amount*rate):'--';
      group.querySelector('[data-fx-rate]').textContent=valid?'参考 '+num(rate,4):'暂无汇率';
      const legs=code==='HKD'||reverse?['USD_CNY','USD_HKD']:['USD_CNY'];
      group.title=(valid?`1 ${reverse?'CNY':code} = ${num(rate,4)} ${reverse?'HKD':'CNY'}`:'等待有效汇率')+'\n'+legs.map(key=>{
        const quote=snapshot.fx_details?.[key];
        return quote?`${key} · ${quote.source||''} · ${quote.quote_time?formatDate(quote.quote_time,true):'时间未知'}${quote.error?' · 更新失败，保留参考值':''}`:'';
      }).filter(Boolean).join('\n');
    });
  }
  converters.addEventListener('input',renderFx);
  converters.addEventListener('focusout',event=>{if(event.target.matches('input')){const amount=portfolioPrincipalValue(event.target.value);if(amount!==null)event.target.value=formatPortfolioPrincipal(amount);}});
  const research = document.createElement('section'); research.className='investment-surface investment-section'; research.id='investment-research';
  document.getElementById('research-allocation-panel').append(research);
  const error = document.createElement('p'); error.className='investment-error'; error.setAttribute('role','alert'); portfolio.insertBefore(error,root);
  const dialog = document.createElement('dialog'); dialog.className='investment-dialog investment-surface'; document.body.append(dialog);
  const current = () => M.items.find(row=>row.plan.id===M.id);
  function message(value) {error.textContent=value || ''; const r=research.querySelector('[data-error]'); if(r)r.textContent=value||'';}
  function table(headers, rows, numericColumns = []) {return `<div class="investment-table-wrap"><table class="investment-table"><thead><tr>${headers.map((h,i)=>`<th scope="col"${numericColumns.includes(i)?' class="money"':''}>${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;}
  const td = value => `<td>${esc(value)}</td>`;
  const money = value => `<td class="money" data-sort-value="${Number.isFinite(value)?value:''}">${num(value)}</td>`;
  function sortHeader(label,key) {
    return `<button type="button" class="investment-sort" data-sort="${key}" title="按${label}排序">${label}<svg class="ui-icon" aria-hidden="true"><use href="/icons.svg#arrow-down"></use></svg></button>`;
  }
  function compareValues(a,b,order) {
    const missing=v=>v==null||v===''||(typeof v==='number'&&!Number.isFinite(v));
    if(missing(a))return missing(b)?0:1;
    if(missing(b))return -1;
    return (order==='asc'?1:-1)*(typeof a==='number'?a-b:String(a).localeCompare(String(b),'zh-CN',{numeric:true}));
  }
  function markSort(key,order) {
    root.querySelectorAll('th:has([data-sort])').forEach(th=>th.setAttribute('aria-sort',th.querySelector(`[data-sort="${key}"]`)?(order==='asc'?'ascending':'descending'):'none'));
    root.querySelectorAll('[data-sort]').forEach(button=>{
      const active=button.dataset.sort===key;
      button.classList.toggle('is-sorted',active);
      button.querySelector('use').setAttribute('href','/icons.svg#arrow-'+(active&&order==='asc'?'up':'down'));
      const next=active?(order==='asc'?'降序':'升序'):(['name','category','source'].includes(button.dataset.sort)?'升序':'降序');
      button.title=`按${button.textContent}排序：${next}`;
    });
  }
  function sortPlanRows() {
    const body=root.querySelector('[data-form="budget"] tbody'),{key,order}=M.planSort;
    if(!body||!key)return;
    const value=row=>{
      if(key==='name')return row.querySelector('strong').textContent;
      if(key==='category')return row.dataset.category;
      const prefix={amount:'amount_',price:'price_',date:'date_'}[key];
      if(prefix){const input=row.querySelector(`[name="${prefix}${row.dataset.planIndex}"]`);return key==='date'?input.value:input.valueAsNumber;}
      const raw=row.cells[key==='actual'?2:3].dataset.sortValue;
      return raw===''?null:Number(raw);
    };
    // Move existing rows so unsaved input values and their target indexes stay intact.
    [...body.rows].sort((a,b)=>compareValues(value(a),value(b),order)).forEach(row=>body.append(row));
    markSort(key,order);
  }
  function toggleSort(button) {
    const key=button.dataset.sort,initial=['name','category','source'].includes(key)?'asc':'desc';
    if(M.tab==='plan'){
      M.planSort={key,order:M.planSort.key===key?(M.planSort.order==='asc'?'desc':'asc'):initial};
      sortPlanRows();
    }else if(M.tab==='exposure'){
      M.exposureOrder=M.exposureKey===key?(M.exposureOrder==='asc'?'desc':'asc'):initial;
      M.exposureKey=key;M.page=0;renderExposure(current()?.plan);
      root.querySelector(`[data-sort="${key}"]`).focus();
    }
  }
  function icon(action, name, title) {return `<button type="button" class="icon-button" data-action="${action}" title="${title}" aria-label="${title}"><svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg></button>`;}
  function field(label,name,value='',type='text',extra='') {return `<label>${label}<input name="${name}" type="${type}" value="${esc(value)}" ${extra}></label>`;}
  function textarea(label,name,value='') {return `<label class="wide">${label}<textarea name="${name}">${esc(value)}</textarea></label>`;}
  function options(p, selected='') {return p.targets.map(t=>`<option value="${esc(t.key)}" ${selected===t.key?'selected':''}>${esc(t.name)} · ${esc(t.symbol)}</option>`).join('');}
  function toolbar() {
    const rows=M.items.filter(r=>M.includeArchived||!r.plan.archived);
    return `<div class="investment-toolbar"><select data-plan aria-label="配置方案">${rows.length?rows.map(r=>`<option value="${esc(r.plan.id)}" ${r.plan.id===M.id?'selected':''}>${esc(r.plan.name)}${r.plan.archived?' · 已归档':''}</option>`).join(''):'<option>尚无方案</option>'}</select>
      <button type="button" class="secondary-button" data-action="new">新建方案</button><button type="button" class="secondary-button" data-action="import">导入 Excel / 方案</button>
      ${icon('refresh','refresh-cw','刷新方案')}${current()?icon('export','download','导出当前私人方案'):''}
      <button type="button" class="text-button" data-action="archived">${M.includeArchived?'隐藏':'显示'}归档</button></div>`;
  }
  function actualRows(p, currency=p?.currency||'CNY') {
    const portfolio=state.dashboard?.portfolio;
    return (portfolio?.positions||[]).map(r=>({...r, amount:currency===portfolio.base_currency && r.market_value_base!==undefined?r.market_value_base:currency==='CNY'?r.market_value_cny:r.currency===currency?r.market_value:null,
      is_etf:Boolean(p?.funds?.[C.key(r.market,r.symbol)]||M.extraFunds[C.key(r.market,r.symbol)]||p?.targets?.find(t=>t.key===C.key(r.market,r.symbol))?.is_etf||['etf','fund','leveraged_etf','inverse_etf','etn'].includes(r.asset_type)||r.market==='FUND'||r.market==='US'&&['AIPO','SOXL','GDXU','INTW','BUG','ARKK'].includes(r.symbol)||r.market==='CN'&&/^(15|50|51|52|56|58)\d{4}(?:\.|$)/.test(r.symbol)||/\bETF\b|基金/i.test(r.name))}));
  }
  function exposureFunds(p) {
    const funds={...(p?.funds||{})};
    for(const [key,fund] of Object.entries(M.extraFunds))if(!funds[key]||fund.as_of>=funds[key].as_of)funds[key]=fund;
    return funds;
  }
  function keepFund(fund) {
    if(!fund?.holdings?.length)return;
    const market=fund.market||(/^\d{6}(?:\.|$)/.test(fund.symbol)?'CN':/\.HK$/.test(fund.symbol)?'HK':'US');
    const keys=[C.key(market,fund.symbol)];
    if(market==='CN')keys.push(C.key('FUND',fund.symbol.split('.')[0]));
    for(const key of keys)if(!M.extraFunds[key]||fund.as_of>=M.extraFunds[key].as_of)M.extraFunds[key]={...fund,market};
  }
  function updateFunds(funds) {
    for(const [identifier,fund] of Object.entries(funds||{})){
      const parts=identifier.split(':'),market=parts.length===2?parts[0]:undefined,symbol=parts.at(-1);
      keepFund({...fund,symbol:fund.symbol||symbol,market:fund.market||market,as_of:fund.as_of||fund.holdings_date||''});
    }
    updateExposure();
  }
  function updateExposure() {
    if(M.tab!=='exposure')return;
    const active=root.contains(document.activeElement)?document.activeElement:null;
    if(active?.matches('select'))return;
    const p=current()?.plan;
    const {base_currency='CNY',summary}=state.dashboard?.portfolio||{};
    const signature=JSON.stringify([M.mode,base_currency,summary?.cash_base,summary?.cash_status,
      actualRows(p,base_currency).map(r=>[r.market,r.symbol,r.name,r.amount,r.is_etf]),exposureFunds(p),M.fundChecks]);
    if(signature===M.exposureSignature)return;
    const focusedSearch=active?.matches('[data-search]'),selection=focusedSearch?[active.selectionStart,active.selectionEnd]:null;
    const focusedAction=active?.dataset.action,focusedSort=active?.dataset.sort;
    M.exposureSignature=signature;renderExposure(p);
    const replacement=focusedSearch?root.querySelector('[data-search]'):focusedAction?root.querySelector(`[data-action="${focusedAction}"]`):focusedSort?root.querySelector(`[data-sort="${focusedSort}"]`):null;
    if(replacement){replacement.focus({preventScroll:true});if(selection)try{replacement.setSelectionRange(...selection);}catch(_){}}
  }
  function syncPortfolio() {
    const selected=portfolioContext.id,generation=M.sourceGeneration,now=Date.now();
    const positions=[...actualRows(current()?.plan),...(current()?.plan.targets||[])].filter(row=>row.is_etf);
    for(const row of positions){
      const key=C.key(row.market,row.symbol),previous=M.fundChecks[key];
      if(previous&&(previous.pending||previous.next>now))continue;
      M.fundChecks[key]={pending:true,warnings:[],next:0};
      api('/api/research/etf?symbol='+encodeURIComponent(row.symbol)).then(result=>{
        if(selected!==portfolioContext.id||generation!==M.sourceGeneration)return;
        keepFund(result.fund);
        M.fundChecks[key]={pending:false,warnings:result.warnings||[],checked_at:result.checked_at,next:Date.now()+((result.warnings||[]).length?900000:21600000)};
        updateExposure();
      }).catch(error=>{
        if(selected!==portfolioContext.id||generation!==M.sourceGeneration)return;
        M.fundChecks[key]={pending:false,warnings:[error.message||'披露更新失败，稍后自动重试'],next:Date.now()+900000};updateExposure();
      });
    }
    updateExposure();
  }
  function reference(p,target) {
    const row=((state.dashboard||{}).portfolio?.positions||[]).find(r=>C.key(r.market,r.symbol)===target.key&&r.currency===target.currency);
    return row && row.price>0 ? {price:row.price,date:row.quote_time||'',source:row.quote_source||'持仓报价'} : target.reference_price>0&&target.reference_date ? {price:target.reference_price,date:target.reference_date,source:'方案手动参考价'} : {price:null,date:'',source:'未取得有效参考价'};
  }
  function ledgerRows(p, book=C.ledger(p)) {return book.positions.map(r=>({...r, amount:reference(p,r).price==null?null:r.quantity*reference(p,r).price}));}
  function renderPlan(p) {
    const actual=actualRows(p), book=ledgerRows(p), stress=C.stress(p);
    root.innerHTML=toolbar()+`<p class="investment-source">${esc(p.source.filename||'本机方案')} · 方案日期 ${esc(p.as_of||'未填写')} · v${current().version} · ${esc(p.currency)}</p>
      <form data-form="budget"><div class="investment-fields">${field('方案名称','name',p.name,'text','required maxlength="120"')}<label>记账币种<select name="currency" ${p.targets.length||p.trades.length?'disabled':''}>${C.currencies.map(c=>`<option ${c===p.currency?'selected':''}>${c}</option>`).join('')}</select></label>${field('总预算','budget',p.budget,'number','required min="0" step="0.01"')}${field('现金预留','cash_target',p.cash_target,'number','required min="0" step="0.01"')}${field('方案日期','as_of',p.as_of,'date')}${icon('submit','save','保存配置计划')}</div>
      ${table([sortHeader('标的','name')+' / '+sortHeader('分类','category'),sortHeader('目标金额','amount'),sortHeader('当前持仓市值','actual'),sortHeader('方案账本市值','book'),sortHeader('参考价','price')+' / '+sortHeader('日期','date')],p.targets.map((t,i)=>`<tr data-plan-index="${i}" data-category="${esc(t.category)}"><td><strong>${esc(t.name)}</strong><small>${esc(t.key)} · ${esc(t.category)}</small></td><td><input name="amount_${i}" type="number" min="0" step="0.01" value="${t.amount}" aria-label="${esc(t.name)}目标金额" required></td>${money(actual.find(r=>C.key(r.market,r.symbol)===t.key)?.amount??null)}${money(book.filter(r=>r.key===t.key).some(r=>r.amount==null)?null:book.filter(r=>r.key===t.key).reduce((s,r)=>s+r.amount,0))}<td><input name="price_${i}" type="number" min="0.000001" step="any" value="${t.reference_price??''}" aria-label="${esc(t.name)}参考价"><input name="date_${i}" type="date" value="${esc(t.reference_date)}" aria-label="${esc(t.name)}参考价日期"></td></tr>`),[2,3])}</form>
      <p class="investment-note">配置预算不是实际资产。当前持仓与方案账本单独核对，不相加；未取得市值显示 --。手动参考价只用于带日期的估算。</p>
      <div class="investment-stats"><div><span>目标证券金额</span><strong>${num(p.targets.reduce((s,r)=>s+r.amount,0))}</strong></div><div><span>未分配预算</span><strong>${num(p.budget-p.cash_target-p.targets.reduce((s,r)=>s+r.amount,0))}</strong></div><div><span>情景损益估算</span><strong>${num(stress.pnl)}</strong></div></div>
      <p class="investment-note">${stress.complete?'情景损益按目标金额测算，不是预测。':'情景假设未填全；已填部分损益 '+num(stress.known_pnl)+'，不能代表全组合。'}</p>
      <details class="investment-section"><summary>添加配置标的</summary><form data-form="target"><div class="investment-fields">${field('市场:代码','key','','text','required placeholder="CN:600000"')}${field('名称','name','','text','required')}${field('类别','category')}${field('目标金额','amount',0,'number','min="0" required step="0.01"')}<label>类型<select name="type"><option value="stock">股票</option><option value="etf">ETF / 基金</option></select></label><button class="primary-button" type="submit">添加标的</button></div></form></details>
      <details class="investment-section"><summary>A 股打新条件备忘</summary><p class="investment-note">ETF 市值与普通股票市值分开。申购资格、历史日均市值与权限以券商为准；这里仅保存人工核对记录，不自动申购。</p><button class="secondary-button" type="button" data-action="research">记录核对结论</button></details>
      <button class="text-button" type="button" data-action="archive">${p.archived?'恢复方案':'归档方案'}</button>`;
    root.querySelector('[data-action="submit"]').type='submit';
    sortPlanRows();
  }
  const tradeNames={deposit:'入金',withdraw:'出金',initial:'期初持仓',buy:'买入',sell:'卖出',dividend:'分红'};
  function renderPlanTrades(p) {
    const book=C.ledger(p);
    root.innerHTML=toolbar()+`<h3>方案交易账本</h3><p class="investment-note">独立记录 ${esc(p.name)} 的成交，不自动修改“当前持仓”。首次使用先录入实际现金和期初持仓；期初价格是成本，不是实时价格。</p>
      <form data-form="trade"><div class="investment-fields">${field('交易日','date',today(),'date','required')}${field('账户','account','方案账户','text','required maxlength="80"')}
      <label>类型<select name="kind">${Object.entries(tradeNames).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></label>
      <label>标的<select name="target"><option value="">出入金不选标的</option>${options(p)}</select></label>
      ${field('数量','quantity','','number','min="0.000001" step="any"')}${field('成交价 / 期初成本','price','','number','min="0.000001" step="any"')}${field('费用','fee',0,'number','required min="0" step="0.01"')}${field('出入金 / 税前分红','amount','','number','min="0.01" step="0.01"')}${field('备注','note')}<button class="primary-button" type="submit">记录流水</button></div></form>
      ${table(['账户','币种','现金','净投入（含期初成本）','已实现收益 / 分红'],book.accounts.map(r=>`<tr>${td(r.account)}${td(r.currency)}${money(r.cash)}${money(r.net_funding)}${money(r.realized)}</tr>`),[2,3,4])}
      ${table(['标的 / 账户','数量','平均成本','成本金额','参考市值','浮动盈亏'],book.positions.map(r=>{const price=reference(p,r),value=price.price==null?null:r.quantity*price.price;return `<tr><td>${esc(r.name)}<small>${esc(r.account)} · ${esc(price.source)} ${esc(price.date)}</small></td>${money(r.quantity)}${money(r.average_cost)}${money(r.cost_amount)}${money(value)}${money(value==null?null:value-r.cost_amount)}</tr>`;}),[1,2,3,4,5])}
      ${table(['日期 / 账户','类型 / 标的','数量 × 价格','资金 / 费用','备注','操作'],p.trades.slice().reverse().map(r=>`<tr><td>${esc(r.date)}<small>${esc(r.account)}</small></td><td>${tradeNames[r.kind]}<small>${esc(r.target)}</small></td>${td(r.quantity==null?'--':num(r.quantity)+' × '+num(r.price))}${td(num(r.amount)+' / '+num(r.fee))}${td(r.note)}<td><button type="button" class="text-button" data-delete-trade="${esc(r.id)}">删除记录</button></td></tr>`))}
      ${!p.trades.length?'<p class="investment-empty">尚无实际流水。配置金额不会自动生成成交。</p>':''}`;
  }
  function renderTrades(p) {
    root.innerHTML = '<section class="portfolio-ledger-inline" data-portfolio-ledger></section>';
    window.PortfolioTrades?.mount(root.querySelector('[data-portfolio-ledger]'));
  }
  function renderExposure(p) {
    if(!p)M.mode='actual';
    const {base_currency='CNY',summary={}}=state.dashboard?.portfolio||{};
    const currency=M.mode==='actual'?base_currency:p.currency, modes={actual:'当前持仓',target:'配置计划',book:'方案账本'};
    const book=M.mode==='book'?C.ledger(p):null;
    const inputs=M.mode==='target'?p.targets:book?ledgerRows(p,book):actualRows(p,currency);
    const cash=M.mode==='target'?{currency,name:'预留现金',amount:p.cash_target,source:'配置计划'}:
      book?{currency,name:'账本现金',amount:book.accounts.some(a=>a.currency!==currency&&a.cash!==0)?null:book.accounts.reduce((sum,a)=>sum+a.cash,0),source:'方案账本'}:
      {currency,name:'库存现金',amount:summary.cash_base,source:summary.cash_status==='estimated'?'自动估算':summary.cash_status==='manual'?'手动录入':'账户余额'};
    const result=C.exposure(inputs,exposureFunds(p),M.mode==='target'?p.budget:null,cash,M.mode==='target'?{denominator_definition:'总预算'}:{});
    const basis=M.mode==='target'?'总预算':Number.isFinite(cash.amount)?'证券市值＋现金':'证券市值（现金待核实）';
    const ticker=key=>key.split(':').at(-1);
    const names={'US:GDX':'VanEck 金矿 ETF','US:GDXJ':'VanEck 小盘金银矿 ETF'};
    const label=r=>names[r.key]||r.name;
    const held=r=>Boolean(r.cash)||r.directMissing||Boolean(r.direct);
    const overlap=r=>r.key!=='GROUP:CASH' && r.sources.length+Number(held(r))>1;
    const type=r=>r.sources.some(s=>s.proxy)?'含估算':r.key.startsWith('INDEX:')?'指数互换':r.sources.some(s=>s.basis==='index_reference')?'基金参考':r.reference?'参考':r.sources.some(s=>s.type==='fund')?'基金':'';
    const scopes=[['all','全部',()=>true],['fund','基金穿透',r=>r.sources.length],['direct','直接持有',r=>!r.cash&&held(r)],
      ['overlap','重复持有',overlap]];
    const scope=scopes.find(([key])=>key===M.scope)||scopes[0];
    if(!result.breakdown.some(f=>f.key===M.product))M.product='';
    const search=M.search.toLowerCase().trim();
    const matching=result.rows.filter(r=>(!M.product||r.sources.some(s=>s.key===M.product)) &&
      [r.name,label(r),r.key,r.code,r.industry||'',...(r.parts||[]).map(part=>part.name+' '+label(part)),...r.sources.map(s=>s.fund+' '+s.key)].join(' ').toLowerCase().includes(search));
    const dates=r=>[...new Set(r.sources.map(s=>s.as_of).filter(Boolean))].sort();
    const value=r=>M.exposureKey==='date'?dates(r).at(-1):M.exposureKey==='source'?r.sources.map(s=>s.key).join(' / '):r[M.exposureKey];
    const filtered=matching.filter(scope[2]).sort((a,b)=>{
      if(M.exposureKey==='direct' && M.exposureOrder==='desc' && held(a)!==held(b))return held(a)?-1:1;
      return compareValues(value(a),value(b),M.exposureOrder)||compareValues(a.total,b.total,'desc');
    });
    M.page=Math.min(M.page,Math.max(0,Math.ceil(filtered.length/50)-1));
    const page=filtered.slice(M.page*50,M.page*50+50);
    M.exposureView={rows:filtered,currency,mode:modes[M.mode],base:result.denominator,meta:result.rows.exposureMeta};
    const proxy=filtered.flatMap(r=>r.sources).find(s=>s.proxy)?.proxy;
    const notices=[...result.missing];
    let pending=0;
    for (const f of inputs.filter(r=>r.is_etf)) {
      const status=M.fundChecks?.[C.key(f.market,f.symbol)];
      if (status?.pending) pending++;
      for (const w of status?.warnings||[]) notices.push(f.symbol+' · '+w);
    }
    const row=(r,j)=>{
      const codes=r.sources.map(s=>ticker(s.key)), reports=dates(r);
      const sources=r.cash?[r.cash]:[...(held(r)?[codes.length?'直持':'直接持有']:[]),...codes];
      const source=sources.slice(0,2).join(' + ')+(sources.length>2?' 等 '+sources.length+' 项':'');
      const date=reports.length===1?reports[0]:reports.length?'多期':'';
      return `<tr><td><button type="button" class="etf-name" data-underlying="${M.page*50+j}" title="${esc(r.key+' · '+r.name+' · 点击查看构成')}">
        <span>${esc(r.code||ticker(r.key))}</span><strong>${esc(label(r))}</strong>${r.industry?`<em>${esc(window.STockPortfolioResearch?.classificationName(r.industry)||r.industry)}</em>`:''}${type(r)?`<em>${type(r)}</em>`:''}</button></td>
        ${held(r)?money(r.direct):'<td class="money etf-none">—</td>'}${money(r.indirect)}${money(r.total)}<td class="money">${r.pct==null?'--':`<meter min="0" max="100" value="${Math.min(100,Math.abs(r.pct))}" aria-hidden="true"></meter><span class="etf-pct">${num(r.pct)}%</span>`}</td>
        <td><button class="etf-from" type="button" data-underlying="${M.page*50+j}" title="${esc(sources.join(' + ')+' · 查看构成')}"><span>${esc(source||'直接持有')}</span><time>${esc(date)}</time>›</button></td></tr>`;
    };
    const detailsOpen=root.querySelector?.('.etf-info')?.open;
    root.innerHTML=`<div class="etf-view">
      <div class="etf-head"><h3>底层持仓与敞口</h3>
        <select data-mode aria-label="穿透金额来源">${Object.entries(modes).filter(([key])=>p||key==='actual').map(([key,label])=>`<option value="${key}" ${M.mode===key?'selected':''}>${label}</option>`).join('')}</select>
        <select data-product aria-label="按来源基金筛选"><option value="">全部产品</option>${result.breakdown.map(f=>`<option value="${esc(f.key)}" ${M.product===f.key?'selected':''}>来源含 ${esc(ticker(f.key))} · ${esc(f.name)}</option>`).join('')}</select>
        <input data-search type="search" placeholder="名称、代码或来源" value="${esc(M.search)}" aria-label="搜索底层持仓">
        ${icon('refresh-etf','refresh-cw','更新成分披露')}
        <button type="button" data-action="export-etf" class="primary-button" ${filtered.length?'':'disabled'} title="导出全部筛选结果（含所有分页）">导出 CSV · ${filtered.length} 项</button>
      </div>
      <div class="etf-filters"><div role="group" aria-label="持有方式">${scopes.map(([key,label,test])=>`<button type="button" data-scope-etf="${key}" aria-pressed="${key===scope[0]}">${label} ${matching.filter(test).length}</button>`).join('')}</div>
        <span>${pending?'更新披露中 · ':''}${esc(currency)} · 占比基数为${basis}${result.rows.some(r=>r.reference)?' · 含杠杆参考敞口':''} · 点击标的查看构成</span>
      </div>
      ${proxy?`<div class="etf-info">SOXL 指数互换已按 <a href="${esc(proxy.source_url)}" target="_blank" rel="noopener noreferrer">SOXX · ${esc(proxy.as_of)}</a> 的股票权重估算并计入各股。</div>`:''}
      ${notices.length?`<details class="etf-notices"><summary>${notices.length} 项数据说明，缺项未按零计算</summary>${notices.map(s=>`<p>${esc(s)}</p>`).join('')}</details>`:''}
      <div class="etf-rows">${table([sortHeader('底层标的','name'),sortHeader('直接持有','direct'),sortHeader('基金间接','indirect'),sortHeader('合计敞口','total'),sortHeader('占比','pct'),sortHeader('来源','source')+' / '+sortHeader('报告日','date')],page.map(row),[1,2,3,4])}</div>
      ${filtered.length?'':`<p class="investment-empty">${!inputs.length?'当前组合还没有标的。':pending?'正在获取基金成分…':!result.rows.length?'暂无可计算的底层敞口。':'没有匹配的标的，请调整筛选条件。'}</p>`}
      ${filtered.length>50?`<div class="investment-toolbar"><button type="button" class="secondary-button" data-action="prev" ${M.page===0?'disabled':''}>上一页</button><span>${M.page+1} / ${Math.ceil(filtered.length/50)}</span><button type="button" class="secondary-button" data-action="next" ${(M.page+1)*50>=filtered.length?'disabled':''}>下一页</button></div>`:''}
      <details class="etf-info" ${detailsOpen?'open':''}><summary>产品披露与计算口径 · ${result.breakdown.length} 只产品</summary>
        <p>合计敞口为直接持有加基金间接敞口。来源筛选保留该标的在组合中的全部贡献。重复持有按独立来源统计，同一产品的多笔明细只算一个来源。条形按占比绝对值显示，满格为 100%，超出时保留实际百分比。</p>
        ${result.rows.some(r=>r.parts)?'<p>同一行的多个代码按公司或基金类别汇总，点击可查看各项金额。基金内现金及结算按披露净额列示，与账户库存现金分开。</p>':''}
        <p>成分以报告日为准。杠杆产品的名义或日目标敞口可超 100%，不增加账户市值，不重复计算杠杆或现金抵押品。普通基金未映射余额可能包含现金、其他资产或披露精度差异。</p>
        ${table(['产品 / 披露范围','持仓报告日','产品市值','已披露敞口金额','未映射余额'],result.breakdown.map(r=>`<tr><td>${esc(r.name)}<small>${r.weight_basis==='notional_exposure'?'名义敞口（已含杠杆）':r.weight_basis==='index_reference'?'日目标参考敞口':r.coverage==='disclosed_top_holdings'?'部分重仓披露':r.coverage==='full'?'发行商完整披露':'导入持仓'}${r.source_url?` · <a href="${esc(r.source_url)}" target="_blank" rel="noopener noreferrer">来源</a>`:''}</small>${r.note?`<small>${esc(r.note)}</small>`:''}</td>${td(r.as_of)}${money(r.amount)}${money(r.mapped)}${money(r.residual)}</tr>`),[2,3,4])}
      </details></div>`;
    markSort(M.exposureKey,M.exposureOrder);
  }
  function renderResearch(p) {
    research.innerHTML=`<h3>配置研究 · 估值与复盘</h3><p class="investment-error" data-error role="alert"></p>`+toolbar();
    if (!p) {research.innerHTML+='<p class="investment-empty">导入配置方案后，在这里查看原始研究与估值假设。</p>';return;}
    research.innerHTML+=`<p class="investment-source">${esc(p.source.filename||p.name)} · 文件中的评级是人工历史观点，非 STock 当前结论。</p>`+
      p.research.map((r,i)=>`<details class="investment-section"><summary>${esc(r.name)} · ${esc(r.target)} · 原评级 ${esc(r.original_rating||'未填')}</summary><p class="investment-note">资料日期 ${esc(r.as_of||'未填写')} · ${esc(r.business)}</p><form data-form="research" data-index="${i}"><div class="investment-fields">${textarea('原始投资逻辑 / 后续补充','thesis',r.thesis)}${textarea('风险与反证','risks',r.risks)}${textarea('复盘备注','review',r.review)}${field('来源网址','source_url',r.source_url,'url')}${field('资料日期','as_of',r.as_of,'date')}<button class="secondary-button" type="submit">保存研究版本</button></div></form></details>`).join('');
    research.innerHTML+=`<details class="investment-section" open><summary>条件估值</summary><form data-form="valuation"><div class="investment-fields"><label>标的<select name="target">${options(p)}</select></label><label>情景<select name="scenario"><option value="base">中性</option><option value="bull">看多</option><option value="bear">看空</option></select></label>${field('正常化 EPS','eps','','number','min="0" step="any"')}${field('年增长率 %','growth','','number','min="-99.99" max="1000" step="any"')}${field('目标 PE','pe','','number','min="0.01" step="any"')}${field('折现率 %','discount','','number','min="0" step="any"')}${field('分红现值 / 股','dividends','','number','min="0" step="any"')}${field('年数','years',4,'number','min="1" max="50" required')}${field('资料日期','as_of','','date')}${field('来源网址','source_url','','url')}${textarea('成立条件','conditions')}${textarea('失效条件','invalidation')}<button class="primary-button" type="submit">保存估值假设</button></div><p class="investment-result" data-valuation-result>缺失输入不计算估值；不计分红时明确填 0。</p></form>
      ${table(['标的 / 情景','折现价值','相对参考价 %','参考价来源 / 日期','成立 / 失效条件'],p.valuations.map(r=>{const t=p.targets.find(t=>t.key===r.target),ref=reference(p,t),v=C.valuation(r,ref.price);return `<tr>${td((t?.name||r.target)+' / '+({base:'中性',bull:'看多',bear:'看空'}[r.scenario]))}${money(v.value)}${money(v.upside)}<td>${esc(ref.source)}<small>${esc(ref.date)}</small></td><td>${esc(r.conditions||'待补充')}<small>${esc(r.invalidation||'待补充')}</small></td></tr>`;}),[1,2])}
      <p class="investment-note">估值由填写的假设计算，不是上涨概率。未填完整输入不产出数值，没有预期基准不称超预期。</p></details>
      <section class="investment-section"><h3>决策与复盘记录</h3><form data-form="review"><div class="investment-fields">${field('日期','date',today(),'date','required')}${field('标题','title','','text','required maxlength="160"')}<label>标的<select name="target"><option value="">整个方案</option>${options(p)}</select></label><label>判断<select name="decision"><option>待核验</option><option>有条件看多</option><option>中性</option><option>有条件看空</option><option>原判断失效</option><option>打新资格核对</option></select></label>${field('来源网址','source_url','','url')}${textarea('证据、反证、条件与后续核对','body')}<button class="primary-button" type="submit">保存复盘</button></div></form>
      ${p.reviews.slice().reverse().map(r=>`<article class="investment-review-item"><strong>${esc(r.title)}</strong><small> · ${esc(r.date)} · ${esc(r.decision)} · ${esc(r.target||'整个方案')}</small><p>${esc(r.body)}</p>${r.source_url?`<a href="${esc(r.source_url)}" target="_blank" rel="noopener noreferrer">查看来源</a>`:''}</article>`).join('')||'<p class="investment-empty">尚无复盘记录。</p>'}</section>`;
    fillValuation();
  }
  function fillValuation() {
    const f=research.querySelector('[data-form="valuation"]'),p=current()?.plan;if(!f||!p)return;
    const row=p.valuations.find(r=>r.target===f.elements.target.value&&r.scenario===f.elements.scenario.value)||{years:4};
    for(const k of ['eps','growth','pe','discount','dividends','years','conditions','invalidation','source_url','as_of'])f.elements[k].value=row[k]??'';
  }
  function render() {
    window.PortfolioTrades?.unmount();
    const p=current()?.plan;original.hidden=M.tab!=='holdings';root.hidden=['holdings','analysis','whitelist'].includes(M.tab);
    renderWhitelist();
    const insights=document.getElementById('portfolio-insights');if(insights)insights.hidden=M.tab!=='analysis';
    root.setAttribute('aria-labelledby','investment-tab-'+M.tab);
    tabs.querySelectorAll('button').forEach(b=>{const chosen=b.dataset.section===M.tab;b.setAttribute('aria-pressed',String(chosen));b.setAttribute('aria-selected',String(chosen));b.tabIndex=chosen?0:-1;});
    if(p&&M.tab==='plan')renderPlan(p);else if(M.tab==='trades')renderTrades(p);else if(M.tab==='exposure')renderExposure(p);
    else root.innerHTML=toolbar()+'<p class="investment-empty">暂无配置方案。可导入工作簿，或新建一份独立方案。</p>';
    renderResearch(p);
    document.querySelectorAll('#investment-assets button,#investment-research button').forEach(b=>{if(M.busy)b.disabled=true;});
  }
  async function load() {
    if(M.busy)return;M.busy=true;message('');
    const selected=portfolioContext.id,generation=M.sourceGeneration;
    try {const result=await api('/api/investment');if(selected!==portfolioContext.id||generation!==M.sourceGeneration)return;M.items=result.items;
      if(!M.id)try{M.id=localStorage.getItem('stock.investment.selected')||'';}catch(_){}
      if(!current()||current().plan.archived&&!M.includeArchived)M.id=M.items.find(r=>!r.plan.archived)?.plan.id||'';
      const saved=await api('/api/research/inputs?kind=etf_holdings');
      if(selected!==portfolioContext.id||generation!==M.sourceGeneration)return;
      const funds=saved.items.find(r=>r.identity==='IGV-XSW-WCLD-BUG')?.payload?.funds||{};
      for(const f of Object.values(funds))keepFund(f);
    } catch(e){if(selected===portfolioContext.id&&generation===M.sourceGeneration)message(e.message);} finally{M.busy=false;if(selected!==portfolioContext.id||generation!==M.sourceGeneration)load();else{render();syncPortfolio();}}
  }
  async function save(p, version=current()?.version||0) {
    if(M.busy)return;p=C.validatePlan(p);M.busy=true;let saved=false;
    const enabled=[...document.querySelectorAll('#investment-assets button:not(:disabled),#investment-research button:not(:disabled)')];enabled.forEach(b=>b.disabled=true);
    try {const row=await api('/api/investment/save',{method:'POST',body:{plan:p,base_version:version}});
      M.items=M.items.filter(r=>r.plan.id!==p.id);M.items.unshift(row);M.id=p.id;message('');saved=true;
    } finally {M.busy=false;if(saved)render();else enabled.forEach(b=>b.disabled=false);}
  }
  function showUnderlying(index) {
    const view=M.exposureView, row=view.rows[index];
    const lines=[], baskets=[];
    for(const part of row.parts||[row]) {
      const asset=row.parts?td(part.key.includes(':unmapped:')?part.name:part.key):'';
      if(part.cash||part.direct||part.directMissing) lines.push(`<tr>${asset}${td(part.cash||'直接持有')}<td>—</td><td>—</td>${money(part.directMissing?null:part.direct)}</tr>`);
      for(const s of part.sources) {
        const kind=s.proxy?'含互换估算':s.basis==='index_reference'?'日目标参考':s.type==='index'?'指数互换':s.reference?'名义敞口':'披露持仓';
        if(s.proxy) baskets.push(`<p>SOXL 贡献 ${num(s.amount)} ${esc(view.currency)}，其中实物股票 ${num(s.amount-s.estimated)}，互换估算 ${num(s.estimated)}（按 SOXX ${esc(s.proxy.as_of)} 的股票相对权重分配）。</p>`);
        lines.push(`<tr>${asset}<td title="${esc(s.fund)}">${esc(s.key)} · ${kind}</td>${td(s.as_of||'—')}<td class="money">${num(s.weight,4)}%</td>${money(s.amount)}</tr>`);
      }
    }
    dialog.innerHTML=`<h2>${esc(row.name)}</h2><p>${esc(row.code||row.key)} · 合计敞口 ${num(row.total)} ${esc(view.currency)}${row.pct==null?'':' · 占比 '+num(row.pct)+'%'}</p>
      ${table([...(row.parts?['标的']:[]),'来源','报告日','产品内权重','贡献金额'],lines,row.parts?[3,4]:[2,3])}
      ${row.key==='GROUP:CASH'?'<p>仅反映基金内部的现金、货币基金及结算余额，已含在基金市值中，不能作为账户可用现金。</p>':''}
      ${baskets.join('')}
      ${row.sources.map(s=>`<p class="investment-note">${esc(s.key)} · ${esc(s.fund)}</p>`).join('')}
      ${row.reference?'<p class="investment-note">含名义或日目标敞口，用于衡量价格波动影响，不代表直接持有该金额的证券。</p>':''}
      <form method="dialog"><button class="secondary-button" type="submit">关闭</button></form>`;
    dialog.showModal();
  }
  function downloadExposure() {
    const {rows,currency,mode,base,meta}=M.exposureView;
    if(!rows.length)return;
    const csv=C.exposureCsv(rows,currency,mode,base,meta);
    const link=document.createElement('a');
    link.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
    link.download=`ETF穿透-${state.dashboard?.portfolio?.name||'组合'}-${mode}-${today()}.csv`;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  }
  async function action(name) {
    const p=current()?.plan;
    if(name==='export-etf')return downloadExposure();
    if(name==='refresh-etf'){for(const check of Object.values(M.fundChecks))check.next=0;syncPortfolio();return;}
    if(name==='refresh')return load();
    if(name==='submit')return;
    if(name==='new'){const next=C.emptyPlan();await save(next,0);M.tab='plan';render();return;}
    if(name==='research'){selectCompanyResearch('allocation');research.scrollIntoView({block:'start'});return;}
    if(name==='export'){window.location.href=portfolioRequestPath('/api/investment/export?id='+encodeURIComponent(p.id));return;}
    if(name==='archive'){if(!confirm(p.archived?'恢复这份方案？':'归档方案？原始版本保留，可通过“显示归档”恢复。'))return;await save({...p,archived:!p.archived});M.includeArchived=true;render();return;}
    if(name==='archived'){M.includeArchived=!M.includeArchived;if(p?.archived&&!M.includeArchived)M.id=M.items.find(r=>!r.plan.archived)?.plan.id||'';render();return;}
    if(name==='prev'||name==='next'){M.page+=name==='next'?1:-1;renderExposure(p);return;}
    if(name==='import'){
      const input=document.createElement('input');input.type='file';input.accept='.xlsx,.xlsm,.json';
      input.onchange=async()=>{try{const file=input.files[0];if(!file)return;if(file.size>1000000)throw new Error('请选择 1 MB 内的文件');
        const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});
        M.preview={filename:file.name,data};const result=await api('/api/investment/preview',{method:'POST',body:M.preview});const plan=result.plan;
        dialog.innerHTML=`<h2>确认导入独立配置方案</h2><p>${esc(plan.name)}</p><p>${plan.targets.length} 个标的 · ${Object.keys(plan.funds).length} 只 ETF · ${num(plan.budget)} ${esc(plan.currency)} 配置预算</p>${result.warnings.map(w=>`<p class="investment-note">${esc(w)}</p>`).join('')}<p class="investment-error" data-import-error></p><div class="investment-toolbar"><button type="button" class="primary-button" data-confirm-import>确认导入</button><button type="button" class="secondary-button" data-cancel-import>取消</button></div>`;dialog.showModal();
      }catch(e){message(e.message);}};input.click();
    }
  }
  function formValue(f) {return Object.fromEntries(new FormData(f).entries());}
  async function submit(form) {
    const p=C.clone(current().plan),v=formValue(form),kind=form.dataset.form;
    if(kind==='budget') {p.name=v.name;p.currency=v.currency||p.currency;p.budget=C.number(v.budget,'预算');p.cash_target=C.number(v.cash_target,'现金预留');p.as_of=v.as_of;
      p.targets.forEach((t,i)=>{t.amount=C.number(v['amount_'+i],'金额');t.reference_price=C.number(v['price_'+i],'参考价',true);t.reference_date=v['date_'+i];});}
    if(kind==='target'){const parts=v.key.toUpperCase().trim().split(':');const id=C.key(parts[0],parts[1]);p.targets.push({key:id,market:parts[0],symbol:id.split(':')[1],name:v.name,currency:p.currency,category:v.category,amount:C.number(v.amount,'金额'),is_etf:v.type==='etf',reference_price:null,reference_date:'',shock_pct:null});p.research.push({target:id,name:v.name,business:'',thesis:'',risks:'',original_rating:'',as_of:'',source_url:'',review:''});}
    if(kind==='trade')p.trades.push({...v,id:uid('trade'),currency:p.currency,fee:C.number(v.fee,'费用'),quantity:C.number(v.quantity,'数量',true),price:C.number(v.price,'价格',true),amount:C.number(v.amount,'金额',true)});
    if(kind==='research')Object.assign(p.research[Number(form.dataset.index)],v);
    if(kind==='valuation'){const row={...v,years:C.number(v.years,'年数'),eps:C.number(v.eps,'EPS',true),growth:C.number(v.growth,'增长率',true,-99.99,1000),pe:C.number(v.pe,'PE',true),discount:C.number(v.discount,'折现率',true),dividends:C.number(v.dividends,'分红现值',true)};
      p.valuations=p.valuations.filter(r=>r.target!==row.target||r.scenario!==row.scenario);p.valuations.push(row);}
    if(kind==='review')p.reviews.push({...v,id:uid('review')});
    await save(p);
  }
  for(const surface of [root,research]) {
    surface.addEventListener('click',async event=>{const button=event.target.closest('button');if(!button||M.busy)return;try{
      if(button.dataset.scopeEtf){
        M.scope=button.dataset.scopeEtf;
        if(M.scope==='all'){M.search='';M.product='';M.exposureKey='direct';M.exposureOrder='desc';}
        M.page=0;renderExposure(current()?.plan);return;
      }
      if(button.dataset.underlying!==undefined)return showUnderlying(Number(button.dataset.underlying));
      if(button.dataset.sort)toggleSort(button);
      if(button.dataset.action)await action(button.dataset.action);
      if(button.dataset.deleteTrade&&confirm('删除这条流水并重新核算？若影响后续成交，操作会被拒绝。')){const p=C.clone(current().plan);p.trades=p.trades.filter(r=>r.id!==button.dataset.deleteTrade);await save(p);}
    }catch(e){message(e.message);}});
    surface.addEventListener('submit',event=>{event.preventDefault();if(M.busy)return;submit(event.target).catch(e=>message(e.message));});
    surface.addEventListener('change',event=>{if(event.target.matches('[data-plan]')){M.id=event.target.value;M.page=0;try{localStorage.setItem('stock.investment.selected',M.id);}catch(_){}render();}
      if(event.target.matches('[data-product]')){M.product=event.target.value;M.scope='all';M.page=0;renderExposure(current()?.plan);}
      if(event.target.matches('[data-mode]')){M.mode=event.target.value;M.page=0;M.product='';M.scope='all';renderExposure(current()?.plan);}
      if(event.target.closest('[data-form="valuation"]')&&['target','scenario'].includes(event.target.name))fillValuation();});
  }
  root.addEventListener('input',event=>{if(event.target.matches('[data-search]')){M.search=event.target.value;M.page=0;const focus=event.target.selectionStart;renderExposure(current()?.plan);const input=root.querySelector('[data-search]');input.focus();try{input.setSelectionRange(focus,focus);}catch(_){}}});
  root.addEventListener('focusout',()=>setTimeout(updateExposure,0));
  function selectSection(id) {
    if (!sections.some(([key])=>key===id) || (id==='whitelist' && whitelistTab.hidden)) return;
    M.tab=id;render();
    if(id==='exposure')syncPortfolio();
    if(id==='whitelist')loadWhitelist(true);
  }
  window.Investment = {selectSection, renderFx, syncPortfolio, updateFunds};
  tabs.addEventListener('click',event=>{const button=event.target.closest('[data-section]');if(button)selectSection(button.dataset.section);});
  tabs.addEventListener('keydown',event=>{
    const keys=[...tabs.querySelectorAll('button:not([hidden])')].map(button=>button.dataset.section),index=keys.indexOf(M.tab);let next;
    if(event.key==='ArrowRight')next=keys[(index+1)%keys.length];
    if(event.key==='ArrowLeft')next=keys[(index+keys.length-1)%keys.length];
    if(event.key==='Home')next=keys[0];if(event.key==='End')next=keys.at(-1);
    if(next){event.preventDefault();selectSection(next);document.getElementById('investment-tab-'+next).focus();}
  });
  dialog.addEventListener('click',async event=>{
    if(event.target.matches('[data-cancel-import]'))dialog.close();
    if(event.target.matches('[data-confirm-import]')){event.target.disabled=true;try{const row=await api('/api/investment/import',{method:'POST',body:M.preview});M.items=M.items.filter(r=>r.plan.id!==row.plan.id);M.items.unshift(row);M.id=row.plan.id;M.tab='plan';M.includeArchived=row.plan.archived;dialog.close();render();}catch(e){dialog.querySelector('[data-import-error]').textContent=e.message;event.target.disabled=false;}}
  });
  window.addEventListener('portfolio-change',()=>{whitelist=null;whitelistRequest=null;whitelistList.replaceChildren();delete whitelistList.dataset.signature;M.sourceGeneration++;M.extraFunds={};M.fundChecks={};M.exposureSignature='';M.items=[];M.id='';M.tab='holdings';M.mode='actual';M.preview=null;M.product='';M.scope='all';M.search='';M.page=0;M.exposureView=null;dialog.close();render();load();});
  render();renderFx();load();
})();
