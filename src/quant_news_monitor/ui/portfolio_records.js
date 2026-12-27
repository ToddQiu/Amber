(function () {
  'use strict';
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const dialog = document.getElementById('portfolio-records-panel');
  let selected = '', data = null, part = 'meetings', editing = '', busy = false, request = 0, syncNote = '';
  const input = (label, key, value, type = 'text') => `<label>${label}<input name="${key}" type="${type}" value="${esc(value)}" ${type === 'number' ? 'min="0" step="any"' : 'maxlength="120"'}></label>`;
  const area = (label, key, value) => `<label>${label}<textarea name="${key}" maxlength="6000" rows="3">${esc(value)}</textarea></label>`;
  function select(label, key, value, choices) {
    const options = value && !choices.includes(value) ? [...choices, value] : choices;
    return `<label>${label}<select name="${key}"><option value="">未填写</option>
      ${options.map(choice => `<option value="${esc(choice)}"${choice === value ? ' selected' : ''}>${esc(choice)}</option>`).join('')}
    </select></label>`;
  }
  function showQuotaEstimate(form, market) {
    const average = form.elements[`${market}_average20_value`];
    const output = form.elements[`${market}_quota_estimate`];
    const renderEstimate = () => {
      const value = average.valueAsNumber;
      if (!Number.isFinite(value) || value < 0 || value > 1e15) {
        output.value = average.value ? '请填写有效市值' : '待填实际市值';
        return;
      }
      const estimate = value < 10000 ? 0 : Math.floor(value / 5000) * 500;
      output.value = `${estimate.toLocaleString('zh-CN')} 股`;
    };
    average.addEventListener('input', renderEstimate);
    renderEstimate();
  }
  const values = form => JSON.stringify([...new FormData(form)].filter(([key]) => key !== 'meeting_id'));
  function dirty() {
    const form = dialog.querySelector('form');
    return form && form.dataset.original !== values(form);
  }
  function discard() {
    return !dirty() || window.confirm('有未保存的修改，放弃修改并切换？');
  }
  function syncControls() {
    dialog.querySelector('footer .form-note').textContent = syncNote || '保存到当前组合，随“导出复盘”写入 Excel。';
    dialog.querySelectorAll('button').forEach(node => node.disabled = Boolean(syncNote));
  }
  function render() {
    if (editing && !data.meetings.some(row => row.id === editing)) editing = '';
    const row = (data.meetings || []).find(item => item.id === editing) || {}, ex = data.execution || {};
    let body;
    if (part === 'meetings') body = `<label>已保存例会<select name="meeting_id"><option value="">新建例会</option>${(data.meetings || []).map(m => `<option value="${esc(m.id)}" ${m.id === editing ? 'selected' : ''}>${esc(m.date || '未填日期')} · ${esc(m.name)}</option>`).join('')}</select></label>
      <div class="form-grid two-columns">${input('会议名称','name',row.name)}${select('会议类型','kind',row.kind,['晨会','周会','月会'])}${input('会议日期','date',row.date,'date')}<p class="form-note">例会编号：${esc(row.id || '保存后自动生成')}</p></div>
      ${[['会议纪要','minutes'],['会议结论','conclusion'],['调研讨论','research'],['个股讨论','stocks']].map(([label,key]) => area(label,key,row[key])).join('')}`;
    else body = `${input('打新资金上限（人民币元）','budget',ex.budget,'number')}${area('执行说明','notes',ex.notes)}<p class="form-note">金额单位为人民币元。模板推算额度随实际 20 日均市值更新，券商核实结果单独填写。历史导入额度请按执行说明复核。</p><div class="records-markets">${[['SH','沪市'],['SZ','深市']].map(([market,label]) => {
      const item = ex.markets?.[market] || {};
      return `<fieldset><legend>${label}</legend>
        ${input('目标普通股市值',`${market}_target_value`,item.target_value,'number')}
        ${input('整手模拟市值',`${market}_simulated_value`,item.simulated_value,'number')}
        ${input('实际20日均市值',`${market}_average20_value`,item.average20_value,'number')}
        <p class="form-note">模板推算额度 <output name="${market}_quota_estimate"></output></p>
        ${select('主板权限',`${market}_permission`,item.permission,['待确认','已开通','未开通'])}
        ${input('已录入额度（股）',`${market}_quota`,item.quota,'number')}
        <label>当前状态<textarea name="${market}_status" maxlength="500" rows="2">${esc(item.status)}</textarea></label>
      </fieldset>`;
    }).join('')}</div>`;
    dialog.innerHTML = `<article><header class="trade-heading"><h2>${part === 'meetings' ? '例会管理' : '打新与执行'} · ${esc(state.dashboard?.portfolio?.name || '')}</h2></header><form>${body}<p role="alert" class="negative"></p><footer class="modal-actions">${part === 'meetings' && editing ? '<button type="button" class="secondary-button danger-button" data-delete>删除例会</button>' : ''}<span class="form-note" role="status"></span><button type="submit" class="primary-button">${part === 'meetings' ? '保存例会' : '保存执行记录'}</button></footer></form></article>`;
    const form = dialog.querySelector('form');
    const active = () => !dialog.hidden && dialog.querySelector('form') === form;
    if (part === 'meetings') {
      form.elements.name.required = true;
      form.elements.meeting_id.onchange = event => {if (!active() || busy || !discard()) {event.target.value = editing; return;} editing = event.target.value; render();};
    } else {
      for (const market of ['SH','SZ']) showQuotaEstimate(form, market);
    }
    dialog.querySelector('[data-delete]')?.addEventListener('click', () => {if (active() && window.confirm('删除这条例会记录？')) save({action:'meeting_delete',id:editing});});
    form.onsubmit = event => {
      event.preventDefault();
      if (!active()) return;
      const fields = Object.fromEntries(new FormData(form));
      if (part === 'meetings') save({...fields,action:'meeting_save',id:editing});
      else {
        const execution = {budget:fields.budget,notes:fields.notes,markets:{}};
        for (const market of ['SH','SZ']) execution.markets[market] = Object.fromEntries(['target_value','simulated_value','average20_value','quota','permission','status'].map(key => [key,fields[`${market}_${key}`]]));
        save({action:'execution_save',execution});
      }
    };
    form.dataset.original = values(form);
    syncControls();
  }
  async function save(body) {
    if (busy || syncNote || dialog.hidden) return;
    const form = dialog.querySelector('form'), alert = form.querySelector('[role="alert"]');
    const current = ++request, book = selected;
    const controls = dialog.querySelectorAll('button,select,input,textarea');
    busy = true; controls.forEach(n => n.disabled = true);
    try {
      if (book !== portfolioContext.id) throw Error('组合已切换，请重新打开');
      const saved = await api('/api/portfolio/records', {method:'POST',body:{...body,portfolio_id:book}});
      if (current !== request || book !== portfolioContext.id) return;
      data = saved;
      if (body.action === 'meeting_delete') editing = '';
      else if (body.action === 'meeting_save') editing = body.id || data.meetings.at(-1).id;
      render();
      showToast('组合记录已保存','success');
    } catch (error) {alert.textContent = error.message;}
    finally {if (current === request) {busy = false; controls.forEach(n => n.disabled = false);}}
  }
  async function open(section = 'meetings') {
    if (busy || portfolioContext.switching || portfolioContext.writes) return;
    const current = ++request, book = portfolioContext.id;
    if (selected !== book) { selected = book; data = null; editing = ''; }
    part = section === 'execution' ? 'execution' : 'meetings';
    dialog.hidden = false; dialog.setAttribute('aria-labelledby', 'pw-tab-' + part);
    syncNote = data ? '正在更新记录，确认后可保存。' : '';
    if (data) render();
    else dialog.textContent = '正在读取组合记录…';
    try {
      const latest = await api(`/api/portfolio/records?portfolio_id=${encodeURIComponent(book)}`);
      if (current !== request || book !== portfolioContext.id) return;
      const changed = !data || JSON.stringify(data[part]) !== JSON.stringify(latest[part]);
      data = latest;
      if (changed && dirty()) {
        syncNote = '记录已变化，已保留输入。请复制修改内容后重新打开核对。';
        syncControls();
        return;
      }
      syncNote = '';
      if (changed) render(); else syncControls();
    } catch (error) {
      if (current !== request || book !== portfolioContext.id) return;
      if (data) { syncNote = '更新失败，保留上次记录。请重新打开后再保存。'; syncControls(); }
      else dialog.textContent = error.message;
      showToast(error.message,'error');
    }
  }
  function hide() {
    ++request; dialog.hidden = true;
    if (selected !== portfolioContext.id || busy) {
      selected = ''; data = null; editing = ''; busy = false; dialog.textContent = '';
    }
  }
  function canLeave() { return dialog.hidden || (!busy && discard()); }
  window.addEventListener('portfolio-change', hide);
  window.PortfolioRecords = {open, hide, canLeave};
})();
