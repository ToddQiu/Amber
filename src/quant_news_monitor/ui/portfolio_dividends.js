(function () {
  'use strict';
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const key = r => `${r.market}:${r.symbol}`;
  const money = (v, currency) => v == null ? '--' : `${Number(v).toLocaleString('zh-CN', {minimumFractionDigits:currency === 'KRW' ? 0 : 2, maximumFractionDigits:currency === 'KRW' ? 0 : 2})} ${currency}`;
  const icon = (action, name, title, id = '') => `<button type="button" class="icon-button" data-dividend-action="${action}" data-id="${esc(id)}" title="${esc(title)}" aria-label="${esc(title)}">${name === 'trash-2' ? '<span class="trash-icon" aria-hidden="true"></span>' : `<svg class="ui-icon" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`}</button>`;
  const dialog = document.createElement('dialog');
  dialog.id = 'portfolio-dividend-dialog'; dialog.className = 'investment-dialog investment-surface';
  dialog.setAttribute('aria-labelledby', 'dividend-dialog-title'); document.body.append(dialog);
  let portfolio = {}, busy = false, editing = null, selectedBook = '', announcementRequest = 0;
  const records = () => portfolio.dividends?.records || [];
  const displayName = r => instrumentName((portfolio.positions || []).find(p => key(p) === key(r)) || r);
  const securities = () => [...new Map([...records(), ...(portfolio.positions || [])].map(r => [key(r), r])).values()];

  function open(row = null, securityKey = '') {
    if (busy) return;
    announcementRequest++; editing = row; selectedBook = portfolioContext.id;
    const options = securities();
    const selected = row ? key(row) : securityKey || (options[0] && key(options[0]));
    if (!selected) return;
    const field = (label,name,value,type='number',attrs='') => `<label>${label}<input name="${name}" type="${type}" value="${esc(value)}" ${attrs}></label>`;
    const holding=options.find(r=>key(r)===selected);
    dialog.innerHTML = `<form><header class="dividend-heading"><h3 id="dividend-dialog-title">${row ? '核对股息' : '按公告登记股息'}</h3>${icon('close','x','关闭')}</header>
      <div class="dividend-form-grid"><label class="dividend-wide">持仓<select name="security" ${row ? 'disabled' : ''}>${options.map(r => `<option value="${esc(key(r))}" ${key(r) === selected ? 'selected' : ''}>${esc(instrumentName(r))} · ${esc(r.symbol)}</option>`).join('')}</select></label>
      <div class="dividend-wide"><button type="button" class="secondary-button" data-load-announcement>读取分红公告</button><select name="announcement_choice" aria-label="选择分红公告" hidden></select><p class="dividend-hint" data-announcement-status role="status"></p></div>
      ${field('公告每股税前股息','per_share',row?.announcement?.per_share ?? '','number','min="0" step="any"')}${field('登记日享有股息的数量','eligible_quantity',row?.announcement?.eligible_quantity ?? holding?.quantity ?? '','number','min="0" step="any"')}
      <details class="dividend-wide"><summary>公告日期与来源</summary><div class="dividend-form-grid">
      ${field('公告日期','notice_date',row?.announcement?.notice_date || '','date')}${field('股权登记日','record_date',row?.announcement?.record_date || '','date')}
      ${field('除息日','ex_date',row?.ex_date || '','date')}${field('公告来源网页','source_url',row?.source_url || '','url','maxlength="2000"')}</div></details>
      <label>状态<select name="status"><option value="received">已到账</option><option value="expected">待派发</option></select></label><label>到账币种<select name="currency">${['CNY','USD','HKD','KRW'].map(c => `<option>${c}</option>`).join('')}</select></label>
      ${field('税前股息总额','gross_amount',row?.gross_amount ?? '','number','required min="0.01" max="1000000000000" step="0.01"')}${field('实际到账日','payment_date',row?.payment_date || '','date')}
      ${field('扣税总额','tax',row?.tax ?? '','number','min="0" max="1000000000000" step="0.01" placeholder="无扣税填 0"')}
      ${field('费用','fee',row?.fee ?? 0,'number','min="0" max="1000000000000" step="0.01"')}<label>净到账<output name="net">--</output></label>
      <label class="dividend-wide">现金处理<select name="cash_action"><option value="record_only">仅登记，不改现金</option><option value="credit">净额加入组合现金</option></select></label>
      ${field('到账币种 → 持仓成本币种汇率','cost_fx_rate',row?.cost_basis?.fx_rate || '','number','min="0.000001" step="any" data-cost-fx')}
      ${field('备注 / 凭证（选填）','note',row?.note || '','text','maxlength="300" class="dividend-note"')}</div>
      <p class="dividend-hint">公告仅预填待到账金额。核对净额并确认到账后，平均成本降低“净额 ÷ 当前持仓数量”；ETF 只记基金实际派给你的分红。</p><p class="investment-error" role="alert"></p>
      <footer class="dividend-footer"><button type="submit" class="primary-button">保存股息</button></footer></form>`;
    const f = dialog.querySelector('form').elements;
    f.status.value = row?.status || 'expected'; f.currency.value = row?.currency || holding?.currency || 'CNY';
    f.cash_action.value = row?.cash_action || 'record_only';
    dialog.dataset.recordId = row?.id || crypto.randomUUID();
    preview(); if(!dialog.open)dialog.showModal();
    if(!row)loadAnnouncement();
  }

  async function loadAnnouncement(){
    const f=dialog.querySelector('form').elements, security=securities().find(r=>key(r)===f.security.value);
    if(!security)return;
    const request=++announcementRequest, book=selectedBook, status=dialog.querySelector('[data-announcement-status]');
    const draft=()=>['per_share','eligible_quantity','gross_amount','tax','fee','status','currency','payment_date'].map(k=>f[k].value).join('|'),before=draft();
    status.textContent='正在读取公告…';f.announcement_choice.hidden=true;
    try{
      const data=await api('/api/portfolio/dividend-announcements?'+new URLSearchParams({market:security.market,symbol:security.symbol}));
      if(request!==announcementRequest||book!==portfolioContext.id||!dialog.open||f.security.value!==key(security))return;
      status.textContent=data.note || '';
      f.announcement_choice.replaceChildren();
      for(const item of data.items || []){const option=document.createElement('option');option.textContent=`${item.notice_date} · ${item.description}`;option.value=JSON.stringify(item);f.announcement_choice.append(option);}
      f.announcement_choice.hidden=!(data.items || []).length;
      if(data.items?.length&&!editing&&draft()===before)applyAnnouncement();
    }catch(error){if(request===announcementRequest&&book===portfolioContext.id)status.textContent=error.message;}
  }

  function applyAnnouncement(){
    const f=dialog.querySelector('form').elements;
    if(!f.announcement_choice.value)return;
    const item=JSON.parse(f.announcement_choice.value);
    for(const name of ['currency','per_share','notice_date','record_date','ex_date','source_url'])f[name].value=item[name] || '';
    f.status.value='expected';f.payment_date.value='';f.tax.value='';f.fee.value=0;
    calculateGross();preview();
  }

  function calculateGross(){
    const f=dialog.querySelector('form').elements,amount=f.per_share.valueAsNumber*f.eligible_quantity.valueAsNumber;
    if(Number.isFinite(amount)&&amount>0)f.gross_amount.value=amount.toFixed(f.currency.value==='KRW'?0:2);
  }

  function preview() {
    const f = dialog.querySelector('form').elements, received = f.status.value === 'received';
    f.tax.required = received; f.fee.required = received;
    f.payment_date.required=received;
    for(const name of ['payment_date','tax','fee','net','cash_action'])f[name].closest('label').hidden=!received;
    const security=securities().find(r=>key(r)===f.security.value),cross=security&&f.currency.value!==security.currency;
    f.cost_fx_rate.closest('label').hidden=!cross;
    f.cost_fx_rate.required=received&&cross&&!editing?.cost_basis;
    f.cost_fx_rate.disabled=Boolean(editing?.cost_basis);
    f.cash_action.disabled = !received;
    if (!received) f.cash_action.value = 'record_only';
    const unit = f.currency.value === 'KRW' ? '1' : '0.01';
    f.gross_amount.min = unit;
    for (const name of ['gross_amount','tax','fee']) f[name].step = unit;
    const gross = f.gross_amount.valueAsNumber, tax = f.tax.valueAsNumber, fee = f.fee.valueAsNumber;
    f.net.value = [gross,tax,fee].every(Number.isFinite) && gross >= tax + fee ? money(gross-tax-fee,f.currency.value) : '--';
    f.cash_action.title = '现金已包含这笔股息时选“仅登记”；修改或删除已加入现金的记录会同步调整现金';
    dialog.querySelector('button[type="submit"]').textContent=received?'确认到账并调整成本':'保存待到账记录';
  }

  async function remove(row) {
    if (!row || busy || !window.confirm(`删除${displayName(row)}的股息记录？已生效的成本调整将同时撤回。${row.cash_action === 'credit' ? '已加入的现金也会撤回。' : ''}`)) return;
    busy=true;
    try {await api(`/api/portfolio/dividends/${row.id}`,{method:'DELETE',body:{confirmed:true}}); await refreshDashboard(); showToast('股息记录已删除');}
    catch(error) {showToast(error.message,'error');}
    finally {busy=false;}
  }
  dialog.addEventListener('click', e => {if (!busy && e.target.closest('[data-dividend-action="close"]')) dialog.close();if(e.target.closest('[data-load-announcement]'))loadAnnouncement();});
  dialog.addEventListener('cancel', e => {if (busy) e.preventDefault();});
  dialog.addEventListener('input', e=>{if(['per_share','eligible_quantity'].includes(e.target.name))calculateGross();preview();});
  dialog.addEventListener('change', e => {
    if (e.target.name === 'security') {open(null,e.target.value);return;}
    if(e.target.name==='announcement_choice')applyAnnouncement();
    preview();
  });
  dialog.addEventListener('submit', async e => {
    e.preventDefault(); if (busy || selectedBook !== portfolioContext.id) return;
    const f = e.target.elements, security = securities().find(r => key(r) === f.security.value);
    const payload = {id:dialog.dataset.recordId, market:security.market, symbol:security.symbol};
    for (const k of ['status','currency','payment_date','ex_date','gross_amount','tax','fee','cash_action','note','source_url','cost_fx_rate']) payload[k]=f[k].value;
    if(f.per_share.value&&f.eligible_quantity.value)payload.announcement={per_share:f.per_share.value,eligible_quantity:f.eligible_quantity.value,notice_date:f.notice_date.value,record_date:f.record_date.value};
    const changesCash = payload.cash_action === 'credit' || editing?.cash_action === 'credit';
    if (changesCash && !window.confirm('本次保存会同步调整组合现金，请确认这笔股息没有重复计入现金。')) return;
    busy=true;
    const buttons=[...dialog.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);
    dialog.querySelector('[role="alert"]').textContent='';
    try {await api('/api/portfolio/dividends',{method:'POST',body:payload}); dialog.close(); await refreshDashboard(); showToast(payload.status==='received'?'股息到账已确认，成本已调整':'公告已记录，待确认到账');}
    catch(error) {dialog.querySelector('[role="alert"]').textContent=error.message;}
    finally {busy=false;buttons.forEach(b=>b.disabled=false);}
  });
  window.addEventListener('portfolio-change', () => {announcementRequest++;dialog.close();portfolio={};});
  window.PortfolioDividends = {open,remove,update(value) {portfolio=value || {};}};
  window.PortfolioDividends.update(state.dashboard?.portfolio);
})();
