(function () {
  'use strict';
  const root = document.querySelector('[data-view="portfolio"]');
  const detail = el('div', 'portfolio-book-detail');
  detail.id = 'portfolio-book-detail';
  while (root.firstChild) detail.append(root.firstChild);
  const header = el('div', 'portfolio-book-header');
  const heading = el('h2', '', '持仓组合');
  const tools = el('div', 'portfolio-book-actions');
  function button(label, icon, handler, primary = false) {
    const node = el('button', primary ? 'primary-button' : 'icon-button');
    node.type = 'button'; node.title = label; node.setAttribute('aria-label', label);
    const glyph = icon === 'trash' ? el('span', 'trash-icon') : uiIcon(icon);
    glyph.setAttribute('aria-hidden', 'true'); node.append(glyph); if (primary) node.append(el('span', '', label));
    node.addEventListener('click', handler); return node;
  }
  const back = button('返回组合列表', 'arrow-left', () => {
    if (sharedBookId) { leaveShared('portfolio'); return; }
    show(false);cards.get(portfolioContext.id)?.querySelector('.portfolio-book-open').focus();
  });
  back.className='icon-button portfolio-book-back';
  const create = button('新建组合', 'plus', () => edit(), true);
  const refresh = button('刷新组合', 'refresh-cw', async () => {
    refresh.disabled = true;
    try { await api('/api/portfolio/refresh', {method:'POST', body:{}}); await refreshDashboard(); }
    catch (e) { status.textContent = e.message; } finally { refresh.disabled = false; }
  });
  if (document.documentElement.dataset.hostedUser === 'stock') {
    const link = el('a', 'secondary-button', '所有持仓');
    link.href = '/account/holdings';
    tools.append(link);
  }
  tools.append(refresh, create); header.append(heading, tools);
  const status = el('p', 'portfolio-book-status'); status.setAttribute('role', 'status');
  const list = el('div', 'portfolio-book-list'); list.id = 'portfolio-book-list';
  root.append(header, status, list, detail);
  const pageHeading = document.querySelector('.page-heading');
  detail.querySelector('.portfolio-commandbar').prepend(back);
  function syncHeader() {
    const inPortfolio = state.currentView === 'portfolio';
    const inDetail = inPortfolio && portfolioContext.detail;
    document.querySelector('.topbar').classList.toggle('portfolio-header', inPortfolio);
    pageHeading.classList.toggle('portfolio-heading', inDetail);
    back.hidden = !inDetail;
    if (inPortfolio) {
      const readOnly = inDetail && document.documentElement.dataset.bookPermission === 'view';
      document.getElementById('page-title').textContent = inDetail ? heading.textContent + (readOnly ? ' · 只读' : '') : '持仓组合';
    }
  }
  const formDialog = el('dialog', 'modal portfolio-book-dialog');
  formDialog.innerHTML = '<form><h3 id="book-dialog-title">新建组合</h3><label for="book-name">组合名称</label><input id="book-name" name="name" maxlength="60" required autocomplete="off"><p class="negative" role="alert"></p><div class="portfolio-book-actions"><button type="button" class="secondary-button" data-cancel>取消</button><button class="primary-button" type="submit">保存</button></div></form>';
  formDialog.setAttribute('aria-labelledby', 'book-dialog-title'); document.body.append(formDialog);
  const form = formDialog.querySelector('form'); let editing, books = [], loading = false;
  const cards = new Map();
  function edit(identifier) {
    if (portfolioContext.switching || portfolioContext.writes) return;
    editing = identifier;
    form.reset(); form.querySelector('[role="alert"]').textContent = '';
    document.getElementById('book-dialog-title').textContent = identifier ? '重命名组合' : '新建组合';
    form.elements.name.value = books.find(b => b.id === identifier)?.name || '';
    formDialog.showModal(); form.elements.name.focus();
  }
  formDialog.querySelector('[data-cancel]').onclick = () => formDialog.close();
  form.addEventListener('submit', async event => {
    event.preventDefault(); const submit = form.querySelector('[type="submit"]'); submit.disabled = true;
    try {
      const saved = await api('/api/portfolios', {method:'POST', body:{name:form.elements.name.value, ...(editing ? {id:editing} : {})}});
      formDialog.close(); await refreshList();
      if (!editing) await open(saved.id);
      else refreshDashboard({silent:true});
    } catch (e) { form.querySelector('[role="alert"]').textContent = e.message; }
    finally { submit.disabled = false; }
  });
  function show(value) {
    portfolioContext.detail = value;
    root.classList.toggle('portfolio-directory', !value);
    detail.hidden = !value || loading; list.hidden = value;
    back.hidden = !value; create.hidden = value;
    refresh.hidden = value;
    heading.textContent = value ? (sharedBookId ? state.dashboard?.portfolio?.name : books.find(b => b.id === portfolioContext.id)?.name) || '正在读取组合' : '持仓组合';
    header.hidden = value;
    syncHeader();
  }
  function canSwitch(identifier) {
    if (portfolioContext.writes || loading) { status.textContent = '正在保存或读取，请稍候再切换组合'; return false; }
    if (identifier === portfolioContext.id) return true;
    if (window.PortfolioRecords?.canLeave() === false) return false;
    const dirty = document.getElementById('pr-account')?.dataset.dirty === '1' || state.portfolioPrincipalDirty;
    return !dirty || window.confirm('账户口径有未保存的修改，放弃修改并切换组合？');
  }
  function leaveShared(view) {
    if (!canSwitch()) return;
    queueMicrotask(() => {
      saveStartupPreferences();
      location.assign('/?view=' + encodeURIComponent(view));
    });
  }
  function select(identifier) {
    portfolioContext.id = identifier; apiReadGeneration += 1; pendingGetRequests.clear();
    try { localStorage.setItem('stock.portfolio.selected', identifier); } catch {}
    state.portfolioSearch = ''; document.getElementById('portfolio-search').value = '';
    state.portfolioPrincipalDirty = false;document.getElementById('portfolio-principal-error').textContent='';
    window.dispatchEvent(new Event('portfolio-change'));
  }
  async function open(identifier) {
    if (!canSwitch(identifier)) return;
    const generation = apiReadGeneration;
    // Only the current book has mounted panels. A startup preview is never editable.
    if (state.currentView === 'portfolio' && !sharedBookId && !document.documentElement.dataset.bookPermission
        && identifier === portfolioContext.id && state.dashboard?.portfolio?.id === identifier
        && !state.dashboard._startup_cache && state.dashboardGeneration === generation
        && books.some(book => book.id === identifier && !book.role)) {
      status.textContent = '';
      show(true);
      window.PortfolioWorkspace?.syncAnalysis();
      refreshDashboard({silent:true}).catch(error => {
        if (generation === apiReadGeneration && portfolioContext.detail) status.textContent = error.message;
      });
      return;
    }
    loading = true; portfolioContext.switching = true; status.textContent = '正在读取组合…';
    if (portfolioContext.id !== identifier) select(identifier);
    window.Investment.selectSection('holdings');
    show(true);
    try {
      const result = await refreshDashboard({silent:true});
      if (!result) throw new Error('组合暂时无法读取，请重试');
      status.textContent = '';
    } catch (e) { status.textContent = e.message; portfolioContext.detail = false; }
    finally { loading = false; portfolioContext.switching = false; show(portfolioContext.detail); window.PortfolioWorkspace?.syncAnalysis(); }
  }
  function card(book) {
    const row = el('article', 'portfolio-book'); row.dataset.portfolioId = portfolioBookKey(book);
    const openButton = book.role ? sharedPortfolioLink(book, 'portfolio-book-open') : el('button', 'portfolio-book-open');
    if (!book.role) { openButton.type = 'button'; openButton.onclick = () => open(book.id); }
    const identity = el('span', 'portfolio-book-identity');
    const mark = el('span', 'portfolio-book-mark'); mark.append(uiIcon('wallet')); mark.setAttribute('aria-hidden', 'true');
    const name = el('span', 'portfolio-book-name'); name.append(el('h3'), el('span', 'portfolio-book-count'));
    identity.append(mark, name);
    const balance = el('span', 'portfolio-book-metric');
    balance.append(el('span', 'portfolio-book-label', '净资产'), el('strong', 'portfolio-book-value'));
    const daily = el('span', 'portfolio-book-metric');
    const dailyValue = el('span', 'portfolio-book-daily-value');
    dailyValue.append(el('strong', 'portfolio-book-daily'), el('small', 'portfolio-book-daily-pct'));
    daily.append(el('span', 'portfolio-book-label', '当日盈亏'), dailyValue, el('small', 'portfolio-book-daily-status'));
    const performance = el('span', 'portfolio-book-metric');
    performance.append(el('span', 'portfolio-book-label', '持仓盈亏'), el('strong', 'portfolio-book-pnl'), el('small', 'portfolio-book-valuation'));
    openButton.append(identity, balance, daily, performance, el('small', 'portfolio-book-time'));
    if (book.role) {
      row.append(openButton);
      list.insertBefore(row, list.querySelector('.portfolio-book:not([data-shared])'));
      row.dataset.shared = '';
      return row;
    }
    const actions = el('div', 'portfolio-book-actions');
    actions.append(button('重命名组合', 'notebook-pen', () => edit(book.id)));
    actions.append(button('删除空组合', 'trash', async () => {
      if (!canSwitch() || !window.confirm('删除这个空组合？有持仓、待建仓标的、本金、现金、股息或成交记录的组合不能删除。')) return;
      try {
        await api('/api/portfolios/' + book.id, {method:'DELETE', body:{confirmed:true}});
        await refreshList();
        if (portfolioContext.id === book.id && books.length) select(books[0].id);
        refreshDashboard({silent:true}); status.textContent = '空组合已删除';
      } catch (e) { status.textContent = e.message; }
    }));
    row.append(openButton, actions); list.append(row); return row;
  }
  function render(data) {
    books = data.portfolios || [{id:'default', name:'默认组合', base_currency:data.portfolio?.base_currency, summary:data.portfolio?.summary || {}}];
    const visible = [...(data.shared_portfolios || []), ...books];
    // Several empty books can share the name "默认组合"; disambiguate them
    // in the list so three identical cards no longer look like a bug.
    const nameCounts = new Map();
    for (const book of visible) nameCounts.set(book.name, (nameCounts.get(book.name) || 0) + 1);
    const nameSeen = new Map();
    for (const book of visible) {
      const seen = (nameSeen.get(book.name) || 0) + 1;
      nameSeen.set(book.name, seen);
      book.display_name = nameCounts.get(book.name) > 1 ? `${book.name} ${seen}` : book.name;
    }
    const ids = new Set(visible.map(portfolioBookKey));
    for (const [id, row] of cards) if (!ids.has(id)) { row.remove(); cards.delete(id); }
    if (!sharedBookId && data.portfolios && !books.some(book => book.id === portfolioContext.id)) {
      portfolioContext.detail = false;
    }
    visible.forEach(book => {
      const key = portfolioBookKey(book);
      let row = cards.get(key); if (!row) { row = card(book); cards.set(key, row); }
      const s = book.summary, currency = book.base_currency || 'CNY';
      row.querySelector('h3').textContent = book.display_name || book.name;
      row.querySelector('.portfolio-book-open').setAttribute('aria-label', '打开组合 ' + (book.display_name || book.name));
      row.querySelector('.portfolio-book-count').textContent = `${s.position_count || 0} 项持仓 · ${currency}` + (book.role ? ' · ' + sharedRoleLabel(book) : '');
      row.querySelector('.portfolio-book-value').textContent = formatPortfolioMoney(s.net_assets_base, currency, true);
      const daily = row.querySelector('.portfolio-book-daily');
      daily.textContent = formatPortfolioMoney(s.daily_pnl_base, currency, true);
      const dailyPct = row.querySelector('.portfolio-book-daily-pct');
      dailyPct.textContent = pnlPercent(s.daily_pnl_pct);
      for (const node of [daily, dailyPct]) {
        node.classList.toggle('positive', s.daily_pnl_base > 0);
        node.classList.toggle('negative', s.daily_pnl_base < 0);
      }
      row.querySelector('.portfolio-book-daily-status').textContent = !s.daily_pnl_count && (s.daily_pnl_total_count ?? s.position_count) ? '等待有效行情' : s.daily_pnl_complete === false ? `部分汇总 ${s.daily_pnl_count}/${s.daily_pnl_total_count ?? s.position_count}` : s.daily_pnl_closed_count ? `含当日清仓 ${s.daily_pnl_closed_count} 项` : '';
      daily.parentElement.title = [...portfolioDailyQuoteNotes(s), '含当日成交和已记费用，不含汇兑损益'].join('；');
      const pnl = row.querySelector('.portfolio-book-pnl');
      pnl.textContent = formatPortfolioMoney(s.total_pnl_base, currency, true);
      const confirmed = s.base_valuation_complete !== false && Number.isFinite(s.total_pnl_base);
      pnl.classList.toggle('positive', confirmed && s.total_pnl_base > 0);
      pnl.classList.toggle('negative', confirmed && s.total_pnl_base < 0);
      row.querySelector('.portfolio-book-valuation').textContent = [s.base_valuation_complete === false ? '估值不完整' : '', portfolioRecordedValuationNote(s)].filter(Boolean).join(' · ');
      row.querySelector('.portfolio-book-time').textContent = book.updated_at ? '行情截至 ' + formatDate(book.updated_at, true) : '尚无行情快照';
    });
    show(portfolioContext.detail);
  }
  async function refreshList() {
    if (!books.length) status.textContent = '正在读取组合列表…';
    try {
      render(await api('/api/portfolios'));
      if (status.textContent === '正在读取组合列表…') status.textContent = '';
    } catch (e) { status.textContent = e.message; }
  }
  window.PortfolioBooks = {render, open, show, syncHeader, leaveShared, async recoverMissing() {
    if (sharedBookId) { location.replace('/?view=portfolio'); return; }
    const data = await api('/api/portfolios');
    const next = data.portfolios?.[0];
    if (!next || next.id === portfolioContext.id) return;
    select(next.id); render(data); show(false); status.textContent = '原组合已不存在，已返回组合列表';
    return refreshDashboard({silent:true});
  }};
  // Hide the old detail before setView checks whether to resume its analysis.
  document.addEventListener('click', event => {
    if (event.target.closest('[data-view-target="portfolio"]')) {
      if (sharedBookId) { leaveShared('portfolio'); return; }
      // setView refreshes the snapshot, including both local and shared directories.
      show(false);
    }
  }, {capture:true});
  if (state.dashboard) render(state.dashboard); else show(portfolioContext.detail);
  if (!sharedBookId && (!state.dashboard?.portfolios || state.dashboard._startup_cache)) refreshList();
})();
