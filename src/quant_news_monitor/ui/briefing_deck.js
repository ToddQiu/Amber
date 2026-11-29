/* Compact reading of frozen reports; complete evidence stays available separately. */
(() => {
  const node=(tag,cls,value)=>{const n=document.createElement(tag);n.className=cls || '';if(value!==undefined)n.textContent=value;return n;};
  const stamp=value=>{if(!value)return '时间待核实';const date=new Date(value);return Number.isFinite(date.valueOf())?new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'short',timeStyle:'medium',hour12:false}).format(date)+' 北京时间':String(value);};
  const direction=value=>/[−-]\d/.test(value || '')?'negative':/\+\d/.test(value || '')?'positive':'';
  const link=(label,url)=>{let safe=false;try{safe=['http:','https:'].includes(new URL(url).protocol);}catch{}const n=node(safe?'a':'span','',label);if(safe){n.href=url;n.target='_blank';n.rel='noopener noreferrer';}return n;};
  function metricRows(rows){
    const panel=node('div','briefing-deck-metrics');
    for(const row of rows || []){
      const card=node('section','briefing-deck-metric');
      card.append(node('h4','',row.label),node('strong','',row.value || '—'),node('span','briefing-deck-rating',row.detail || ''));
      if(row.meta)card.append(node('p','briefing-report-source',row.meta));panel.append(card);
    }
    return panel;
  }
  function metrics(report){
    const saved=report.sentiment_snapshot || {},mood=saved.market_mood || {},cnn=saved.cnn || {};
    return metricRows([[mood.mode==='offhours'?'休市情绪':'综合市场情绪',mood,mood.as_of],['CNN 恐惧与贪婪',cnn,cnn.source_time]].map(([label,data,time])=>({
      label,value:typeof data.score==='number'&&Number.isFinite(data.score)&&data.score>=0&&data.score<=100?data.score.toFixed(1):'—',
      detail:data.label || data.rating || '',meta:'数据时间 '+stamp(time)
    })));
  }
  function quotes(rows,cls=''){
    const list=node('div','briefing-digest-quotes '+cls);
    for(const row of rows || []){
      const item=node('div','briefing-digest-quote'),name=node('div','briefing-digest-quote-name');
      name.append(link(row.name,row.url));
      item.append(name,node('strong','briefing-digest-price',row.value || '—'),node('strong','briefing-digest-change '+direction(row.change),row.change || ''));
      if(row.meta)item.append(node('small','briefing-report-source',row.meta));list.append(item);
    }
    return list;
  }
  function items(title,rows,cls=''){
    const section=node('section','briefing-digest-items '+cls);
    if(title)section.append(node('h4','briefing-digest-section-title',title));
    for(const row of rows || []){
      const item=node('article','briefing-digest-item'),heading=node('h4');heading.append(link(row.title,row.url));item.append(heading);
      if(row.detail)item.append(node('p','',row.detail));
      if(row.meta)item.append(node('small','briefing-report-source',row.meta));section.append(item);
    }
    return section;
  }
  function preview(digest){
    const section=node('section','briefing-digest-preview');
    section.append(node('h3','',digest.market_title),quotes(digest.markets));
    if(digest.market_note)section.append(node('p','briefing-report-source',digest.market_note));
    if(digest.assets?.length)section.append(quotes(digest.assets,'briefing-digest-preview-assets'));
    if(digest.headline)section.append(node('p','briefing-digest-headline',digest.headline));
    if(digest.events?.length)section.append(items('关键驱动',digest.events.slice(0,3)));
    section.append(metricRows(digest.metrics));return section;
  }
  function mount(body,record){
    const digest=record.digest;
    if(!record.report || !digest){body.classList.remove('briefing-deck');return;}
    const same=body.dataset.deckRecord===record.id,oldIndex=same?Number(body.dataset.deckIndex || 0):0;
    const original=[...body.children];body.replaceChildren();body.classList.add('briefing-deck');body.dataset.deckRecord=record.id || '';
    const nav=node('nav','briefing-deck-nav');nav.setAttribute('aria-label','报告翻页');
    const previous=node('button','secondary-button','上一页'),next=node('button','secondary-button','下一页');
    const select=node('select','briefing-deck-select');select.setAttribute('aria-label','报告章节');
    const count=node('span','briefing-deck-count');count.setAttribute('aria-live','polite');
    const continuous=node('button','text-button','连续阅读'),details=node('button','text-button','详细资料');
    for(const button of [previous,next,continuous,details])button.type='button';
    continuous.setAttribute('aria-pressed','false');details.setAttribute('aria-pressed','false');
    nav.append(previous,select,count,next,continuous,details);
    if(record.pdf?.status==='ready'){
      const pdf=node('a','text-button','精简 PDF');pdf.href='/api/briefings/pdf?'+new URLSearchParams({id:record.id});pdf.target='_blank';pdf.rel='noopener noreferrer';nav.append(pdf);
    }
    const stage=node('div','briefing-deck-stage');stage.tabIndex=0;stage.setAttribute('aria-label','报告内容');
    const archive=node('div','briefing-deck-archive');archive.append(...original);archive.hidden=true;
    body.append(nav,stage,archive);
    const pages=[];
    function page(title,content){
      const section=node('section','briefing-slide');section.setAttribute('aria-label',title);
      const header=node('header','briefing-slide-header');header.append(node('span','',`STock / ${digest.session_date || ''}`),node('span','',`生成 ${stamp(digest.generated_at)}`));
      const main=node('div','briefing-slide-content');main.append(node('h3','briefing-slide-title',title),content);section.append(header,main);pages.push(section);stage.append(section);
    }
    const market=node('div','briefing-digest-market'),left=node('section'),right=node('aside');
    if(digest.market_note)left.append(node('p','briefing-report-source briefing-digest-market-note',digest.market_note));
    left.append(quotes(digest.markets));
    if(digest.headline)left.append(node('p','briefing-digest-headline',digest.headline));
    if(digest.assets?.length){right.append(node('h4','briefing-digest-section-title','跨资产'),quotes(digest.assets));}
    right.append(metricRows(digest.metrics));market.append(left,right);
    page(digest.market_title || (digest.kind==='morning'?'隔夜行情':'今日行情'),market);
    const focusCount=(digest.watchpoints?.length || 0)+(digest.portfolios?.length || 0)+(digest.sectors?.length || 0);
    const separateFocus=focusCount>6,focusTitle=digest.kind==='morning'?'今日关注':'下一交易日关注';
    const events=items(focusCount&&!separateFocus?'关键驱动':'',digest.events,'briefing-digest-events');
    if(!digest.events?.length)events.append(node('p','quiet-note','本期没有已核实的重要新事件。'));
    if(focusCount&&!separateFocus){
      const combined=node('div','briefing-digest-combined'),related=node('aside','briefing-digest-sidebar');
      if(digest.watchpoints?.length)related.append(items(focusTitle,digest.watchpoints));
      if(digest.portfolios?.length)related.append(items('组合表现',digest.portfolios));
      if(digest.sectors?.length)related.append(items('行业强弱',digest.sectors));
      combined.append(events,related);page('关键驱动与关注',combined);
    }else page('关键驱动',events);
    if(separateFocus){
      const focus=node('div','briefing-digest-focus'),left=node('div'),right=node('div');
      if(digest.watchpoints?.length)left.append(items('关注事项',digest.watchpoints));
      else if(digest.sectors?.length)left.append(items('行业强弱',digest.sectors));
      if(digest.portfolios?.length)right.append(items('组合表现',digest.portfolios));
      if(digest.watchpoints?.length&&digest.sectors?.length)right.append(items('行业强弱',digest.sectors));
      if(left.children.length)focus.append(left);if(right.children.length)focus.append(right);
      if(focus.children.length===1)focus.classList.add('briefing-digest-focus-single');
      page(focusTitle,focus);
    }
    pages.forEach((section,index)=>{section.append(node('footer','briefing-slide-footer',`${index+1} / ${pages.length}`));const option=node('option','',`${index+1}. ${section.getAttribute('aria-label')}`);option.value=String(index);select.append(option);});
    let index=Math.min(oldIndex,pages.length-1),all=same&&body.dataset.deckContinuous==='true',detail=same&&body.dataset.deckDetail==='true';
    function show(value){
      index=Math.max(0,Math.min(value,pages.length-1));body.dataset.deckIndex=String(index);body.dataset.deckContinuous=String(all);body.dataset.deckDetail=String(detail);
      pages.forEach((section,i)=>section.hidden=!all&&i!==index);select.value=String(index);count.textContent=`${index+1} / ${pages.length}`;
      stage.hidden=detail;archive.hidden=!detail;previous.disabled=detail||all||index===0;next.disabled=detail||all||index===pages.length-1;select.disabled=detail||all;
      continuous.disabled=detail;continuous.textContent=all?'分页阅读':'连续阅读';continuous.setAttribute('aria-pressed',String(all));
      details.textContent=detail?'返回行情速读':'详细资料';details.setAttribute('aria-pressed',String(detail));stage.scrollTop=0;
    }
    previous.addEventListener('click',()=>show(index-1));next.addEventListener('click',()=>show(index+1));select.addEventListener('change',()=>show(Number(select.value)));
    continuous.addEventListener('click',()=>{all=!all;show(index);});details.addEventListener('click',()=>{detail=!detail;show(index);});
    stage.addEventListener('keydown',event=>{if(all || event.target!==stage)return;if(event.key==='ArrowRight'){event.preventDefault();show(index+1);}if(event.key==='ArrowLeft'){event.preventDefault();show(index-1);}});
    show(index);
  }
  window.BriefingDeck={mount,metrics,preview};
})();
