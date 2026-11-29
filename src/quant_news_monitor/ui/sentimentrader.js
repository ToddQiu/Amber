// Vendor observations are private to the signed-in account, not the shared mood feed.
(() => {
  const el = id => document.getElementById(id);
  let settings = null, selected = new Set(), timer = null, busy = false;
  const states = {unconfigured:'尚未配置数据账号', disabled:'同步已关闭', unselected:'请先读取目录并选择指标', waiting:'等待首次同步', ready:'已读取可用指标', error:'本轮部分数据未更新'};
  const number = value => Number.isFinite(value) ? value.toLocaleString('zh-CN', {maximumFractionDigits:2}) : '—';
  const node = (tag, text, className) => { const item = document.createElement(tag); item.textContent = text; if (className) item.className = className; return item; };

  function catalog() {
    const root = el('st-catalog-list'), query = el('st-filter').value.trim().toLowerCase();
    root.replaceChildren();
    const matches = (settings?.catalog || []).filter(row => `${row.name} ${row.id}`.toLowerCase().includes(query));
    for (const row of matches.slice(0, 150)) {
      const label = node('label', '', 'st-choice'), input = document.createElement('input');
      input.type = 'checkbox'; input.checked = selected.has(row.id); input.value = row.id;
      input.addEventListener('change', () => {
        if (input.checked) selected.add(row.id); else selected.delete(row.id);
        el('st-selected-count').textContent = `已选 ${selected.size} / ${settings.max_selection} 项`;
      });
      label.append(input, node('span', row.name)); root.append(label);
    }
    if (matches.length > 150) root.append(node('p', `共 ${matches.length} 项，显示前 150 项；可输入名称查找。`, 'st-note'));
    el('st-catalog-status').textContent = settings?.catalog?.length ? `已授权目录 ${settings.catalog.length} 项` : '尚无订阅目录；保存账号后读取';
    el('st-selected-count').textContent = `已选 ${selected.size} / ${settings?.max_selection || 100} 项`;
  }

  function applySettings(data) {
    settings = data; selected = new Set(data.selected);
    el('st-email').value = data.email; el('st-password').value = '';
    el('st-password').placeholder = data.configured ? '已加密保存，留空则不更改' : '未配置';
    el('st-enabled').checked = data.enabled;
    el('st-config').open = !data.configured || !data.selected.length;
    el('st-clear').disabled = !data.configured; el('st-catalog').disabled = !data.configured;
    el('st-selection-save').disabled = !data.configured || !data.catalog.length;
    el('st-data-refresh').disabled = !(data.enabled && data.selected.length);
    el('st-recommended').replaceChildren(...data.recommended.map(row => node('li', `${row.name} · ${row.use}`)));
    catalog();
  }

  function render(data) {
    el('st-data-status').textContent = data.refreshing ? '正在同步日频指标…' : data.error || states[data.status] || '等待数据';
    el('st-data-method').textContent = data.method;
    const root = el('st-data-results'); root.replaceChildren();
    if (!data.rows.length) { root.append(node('p', '配置官方 Data API 后，这里显示原始数值、相邻期变动、样本内分位和数据日期。', 'st-note')); return; }
    const scroller = node('div', '', 'st-results-scroll'), table = node('table', '', 'st-results-table');
    const head = document.createElement('thead'), tr = document.createElement('tr');
    ['指标', '数值', '较上期', '样本内分位', '数据日期'].forEach((text, i) => {const th = node('th', text, i > 0 && i < 4 ? 'st-number' : ''); th.scope='col'; tr.append(th);});
    head.append(tr); table.append(head);
    const body = document.createElement('tbody');
    for (const row of data.rows) {
      const line = document.createElement('tr'), label = document.createElement('td');
      label.append(node('strong', row.name));
      if (row.status !== 'ready') label.append(node('p', row.error || '暂无数据', 'st-note'));
      line.append(label);
      [number(row.value), `${row.change > 0 ? '+' : ''}${number(row.change)}`, Number.isFinite(row.percentile) ? `${number(row.percentile)}%` : '—'].forEach(text => line.append(node('td', text, 'st-number')));
      line.append(node('td', row.date || '—')); body.append(line);
    }
    table.append(body); scroller.append(table); root.append(scroller);
    const details = document.createElement('details'); details.append(node('summary', '查看原始序列与采集时点'));
    const list = node('div', '', 'st-history');
    for (const row of data.rows) {
      const stamp = row.captured_at ? new Date(row.captured_at).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai', hour12:false}) : '—';
      list.append(node('h4', `${row.name} · ${row.samples} 期 · 采集 ${stamp} 北京时间`));
      list.append(node('p', [...(row.history || [])].reverse().map(p => `${p.date}：${number(p.value)}`).join(' / ')));
    }
    details.append(list); root.append(details);
  }

  async function refresh(force=false) {
    clearTimeout(timer);
    try {
      const data = await api(`/api/sentimentrader${force ? '/refresh' : ''}`, force ? {method:'POST', body:{}} : undefined);
      render(data);
      if (el('st-data-dialog').open && settings?.enabled && settings?.selected?.length) timer = setTimeout(() => refresh(), data.refreshing ? 2000 : 300000);
    } catch (error) { el('st-data-status').textContent = `读取失败：${error.message}`; }
  }

  async function action(path, payload, success) {
    if (busy) return;
    busy = true; el('st-config-status').textContent = '正在处理…';
    const controls = [...el('st-config').querySelectorAll('button,input')];
    const disabled = controls.map(control => control.disabled); controls.forEach(control => {control.disabled=true;});
    try {
      const data = await api(path, {method:'POST', body:payload});
      controls.forEach((control,i) => {control.disabled=disabled[i];});
      applySettings(data); el('st-config-status').textContent = success;
      await refresh();
    } catch (error) {
      controls.forEach((control,i) => {control.disabled=disabled[i];});
      el('st-config-status').textContent = error.message;
    } finally { busy=false; }
  }

  let dailyData = null, dailyPending = false, dailyTimer = null;
  const dateTime = value => value ? new Date(value).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai',hour12:false}) + ' 北京时间' : '—';

  function dailyChart(rows, series, bounded=true) {
    if (!rows.length) return node('p', '所选范围暂无日频记录。', 'st-daily-empty');
    const width = Math.max(280, el('st-daily-results').clientWidth - 42), height = 220;
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox',`0 0 ${width} ${height}`); svg.setAttribute('role','img'); svg.classList.add('st-daily-chart');
    svg.setAttribute('aria-label',`${series.map(s=>s.name).join('、')}日频曲线，${rows[0].date}至${rows.at(-1).date}；精确读数见下方明细。`);
    const add = (tag,attrs,text) => { const child=document.createElementNS(svg.namespaceURI,tag); for (const [k,v] of Object.entries(attrs)) child.setAttribute(k,v); if(text!=null)child.textContent=text;svg.append(child);return child; };
    const values=rows.flatMap(row=>series.map(s=>row[s.key])).filter(Number.isFinite);
    if(!values.length)return node('p','暂无有效曲线。','st-daily-empty');
    let low=bounded?0:Math.min(...values), high=bounded?100:Math.max(...values);
    if(!bounded){const pad=Math.max((high-low)*.08,1);low-=pad;high+=pad;}
    const start=Date.parse(rows[0].date), end=Date.parse(rows.at(-1).date);
    const x=date=>end===start?width/2:52+(Date.parse(date)-start)/(end-start)*(width-70);
    const y=value=>18+(high-value)/(high-low)*168;
    for(let i=0;i<=4;i++){
      const value=low+(high-low)*i/4, yy=y(value);
      add('line',{x1:52,x2:width-18,y1:yy,y2:yy,class:'st-grid'});
      add('text',{x:44,y:yy+4,'text-anchor':'end'},value.toFixed(0));
    }
    for(const s of series){
      const points=rows.filter(row=>Number.isFinite(row[s.key]));
      add('polyline',{points:points.map(row=>`${x(row.date)},${y(row[s.key])}`).join(' '),class:`st-series ${s.css}`});
      for(const row of points){
        const dot=add('circle',{cx:x(row.date),cy:y(row[s.key]),r:points.length===1?3:2,class:s.css});
        const title=document.createElementNS(svg.namespaceURI,'title');title.textContent=`${row.date} · ${s.name} ${number(row[s.key])}${s.unit || ''}`;dot.append(title);
      }
    }
    add('text',{x:52,y:211,'text-anchor':'start'},rows[0].date);
    if(rows.length>1)add('text',{x:width-18,y:211,'text-anchor':'end'},rows.at(-1).date);
    return svg;
  }

  function dailyTable(rows, columns) {
    const details=document.createElement('details');details.className='st-daily-table';
    details.append(node('summary',`每日明细 · ${rows.length} 期`));
    const scroll=node('div','','st-results-scroll'),table=node('table','','st-results-table'),head=document.createElement('thead'),tr=document.createElement('tr');
    for(const [index,label] of ['日期',...columns.map(c=>c.name)].entries()){const th=node('th',label,index?'st-number':'');th.scope='col';tr.append(th);}head.append(tr);table.append(head);
    const body=document.createElement('tbody');
    for(const row of [...rows].reverse()){const tr=document.createElement('tr');tr.append(node('td',row.date));for(const c of columns)tr.append(node('td',number(row[c.key]),'st-number'));body.append(tr);}table.append(body);scroll.append(table);details.append(scroll);return details;
  }

  function renderDaily() {
    if(!dailyData)return;
    const root=el('st-daily-results'),smart=dailyData.smart_money || {},data=smart.data,cnn=dailyData.cnn;
    root.replaceChildren();
    el('st-daily-status').textContent = [dailyData.refreshing || smart.refreshing ? '正在采集日频数据，保留已有记录。' : '日频记录', smart.error, dailyData.error].filter(Boolean).join(' · ');
    const days=Number(el('st-daily-range').value),cutoff=Date.now()-days*86400000;
    const filter=rows=>(rows||[]).filter(row=>Number.isFinite(Date.parse(row.date))&&Date.parse(row.date)>=cutoff).sort((a,b)=>a.date.localeCompare(b.date));
    const panel=node('section','','st-daily-panel');panel.append(node('h3','Smart / Dumb Money Confidence'));
    const meta=node('div','','st-daily-meta'),link=node('a','SentimenTrader 公开图表');link.href='https://sentimentrader.com/';link.target='_blank';link.rel='noopener noreferrer';
    meta.append(node('span',data?`数据日期（源站）${data.date}${data.stale?' · 已超过4天未更新':''}`:'等待首次采集','st-note'),link);panel.append(meta);
    if(data){
      const readings=document.createElement('dl');readings.className='st-daily-readings';
      for(const [name,value,unit,css] of [['Smart Money',data.smart,'%', 'st-series-smart'],['Dumb Money',data.dumb,'%', 'st-series-dumb'],['Smart − Dumb',data.spread,' 个百分点',''],['标普 500',data.spx,'','']]){
        const group=document.createElement('div');group.append(node('dt',name),node('dd',number(value)+unit,css));readings.append(group);
      }
      const rows=filter(data.history),series=[{name:'Smart Money',key:'smart',unit:'%',css:'st-series-smart'},{name:'Dumb Money',key:'dumb',unit:'%',css:'st-series-dumb'}];
      panel.append(readings,dailyChart(rows,series),node('h4','标普 500 · 独立点数坐标'),dailyChart(rows,[{name:'标普500',key:'spx',css:'st-series-cnn'}],false),node('p',`采集时间：${dateTime(data.captured_at)}`,'st-note'),dailyTable(rows,[...series,{name:'差值（百分点）',key:'spread'},{name:'标普500',key:'spx'}]));
    }else panel.append(node('p',smart.error || '正在等待公开日频曲线；取得数据后自动显示。','st-daily-empty'));
    root.append(panel);
    const cnnPanel=node('section','','st-daily-panel');cnnPanel.append(node('h3','CNN 恐惧与贪婪指数'));
    const cnnMeta=node('div','','st-daily-meta'),cnnLink=node('a','CNN 原始页面');cnnLink.href='https://edition.cnn.com/markets/fear-and-greed';cnnLink.target='_blank';cnnLink.rel='noopener noreferrer';
    cnnMeta.append(node('span',cnn?`${number(cnn.score)} / 100 · ${cnn.rating}${cnn.stale?' · 已过期':''} · 数据时间 ${dateTime(cnn.source_time)}`:'暂无日频读数','st-note'),cnnLink);cnnPanel.append(cnnMeta);
    if(cnn){const rows=filter(cnn.history);cnnPanel.append(dailyChart(rows,[{key:'score',name:'CNN 恐惧与贪婪',css:'st-series-cnn'}]),node('p',`采集时间：${dateTime(cnn.captured_at)}；低分表示恐惧，高分表示贪婪。`,'st-note'),dailyTable(rows,[{key:'score',name:'指数（0–100）'}]));}
    root.append(cnnPanel);
  }

  async function refreshDaily() {
    if(dailyPending)return;
    dailyPending=true;clearTimeout(dailyTimer);el('st-daily-refresh').disabled=true;
    try {
      dailyData=await api('/api/daily-sentiment');renderDaily();
      if(state.currentView==='sentimentrader' && (dailyData.refreshing || dailyData.smart_money?.refreshing))dailyTimer=setTimeout(refreshDaily,3000);
    }catch(error){el('st-daily-status').textContent=`读取失败，保留上次曲线：${error.message}`;}
    finally{dailyPending=false;el('st-daily-refresh').disabled=false;}
  }
  window.SentimenTrader={refreshDaily};

  document.addEventListener('DOMContentLoaded', () => {
    el('st-daily-refresh').addEventListener('click',refreshDaily);
    el('st-daily-range').addEventListener('change',renderDaily);
    document.querySelectorAll('[data-sentimentrader-daily]').forEach(button=>button.addEventListener('click',()=>{el('market-mood-dialog').close();setView('sentimentrader');}));
    let resizeTimer;
    window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(state.currentView==='sentimentrader')renderDaily();},150);});
    document.querySelectorAll('[data-sentimentrader-open]').forEach(button => button.addEventListener('click', async () => {
      const mood = el('market-mood-dialog'); if (mood.open) mood.close();
      el('st-data-dialog').showModal(); el('st-config-status').textContent='';
      try { applySettings(await api('/api/sentimentrader/settings')); await refresh(); }
      catch (error) { el('st-data-status').textContent = `配置读取失败：${error.message}`; }
    }));
    el('st-data-close').addEventListener('click', () => el('st-data-dialog').close());
    el('st-data-dialog').addEventListener('close', () => {clearTimeout(timer); el('st-password').value='';});
    el('st-filter').addEventListener('input', catalog);
    el('st-data-refresh').addEventListener('click', () => refresh(true));
    el('st-save').addEventListener('click', () => {
      const payload = {email:el('st-email').value.trim(), enabled:el('st-enabled').checked};
      if (el('st-password').value) payload.password=el('st-password').value;
      action('/api/sentimentrader/settings', payload, '账号已加密保存；请读取订阅目录。');
    });
    el('st-clear').addEventListener('click', () => action('/api/sentimentrader/settings', {clear:true}, '已清除数据账号和所选指标。'));
    el('st-catalog').addEventListener('click', () => action('/api/sentimentrader/catalog', {}, '已读取账号实际可用的指标目录。'));
    el('st-selection-save').addEventListener('click', () => action('/api/sentimentrader/settings', {selected:[...selected], enabled:el('st-enabled').checked}, '指标选择已保存。'));
  });
})();
