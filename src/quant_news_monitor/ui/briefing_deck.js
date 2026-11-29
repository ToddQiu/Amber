/* Presentation reading of the saved report. All content and source links stay in the DOM. */
(() => {
  const node = (tag, cls, value) => { const n=document.createElement(tag); n.className=cls || ''; if(value!==undefined)n.textContent=value; return n; };
  const stamp = value => { if(!value)return '时间待核实'; const date=new Date(value); return Number.isFinite(date.valueOf())?new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'short',timeStyle:'medium',hour12:false}).format(date)+' 北京时间':String(value); };
  const score = value => typeof value==='number' && Number.isFinite(value) && value>=0 && value<=100;
  function metrics(report) {
    const panel=node('div','briefing-deck-metrics'), saved=report.sentiment_snapshot || {};
    const mood=saved.market_mood || {}, cnn=saved.cnn || {};
    for(const [label,data,time] of [[mood.mode==='offhours'?'休市情绪':'综合市场情绪',mood,mood.as_of],['CNN 恐惧与贪婪指数',cnn,cnn.source_time]]){
      const card=node('section','briefing-deck-metric');
      card.append(node('h4','',label),node('strong','',score(data.score)?data.score.toFixed(1):'—'));
      card.append(node('span','briefing-deck-rating',data.label || data.rating || '本期未取得有效读数'));
      if(score(data.score)){const meter=node('meter');meter.min=0;meter.max=100;meter.value=data.score;meter.setAttribute('aria-label',label);card.append(meter);}
      card.append(node('p','briefing-report-source','数据时间 '+stamp(time)));panel.append(card);
    }
    return panel;
  }
  function mount(body, record) {
    const report=record.report;
    if(!report)return;
    const oldIndex=body.dataset.deckRecord===record.id?Number(body.dataset.deckIndex || 0):0;
    const original=[...body.children], groups=[{title:'报告信息',items:[]}];
    let current=groups[0];
    const add=element=>{
      if(element.classList.contains('briefing-front') || element.classList.contains('briefing-front-numbers')){[...element.children].forEach(add);return;}
      if(element.classList.contains('briefing-front-group')){[...element.children].forEach(add);return;}
      if(element.tagName==='H3'){current={title:element.textContent,items:[]};groups.push(current);return;}
      // Repeat column headings when a long table continues to the next page.
      const table=element.matches('.briefing-report-table-wrap')?element.querySelector('table'):null;
      if(table?.tBodies[0]?.rows.length>6){
        const rows=[...table.tBodies[0].rows];
        for(let i=0;i<rows.length;i+=6){const wrap=element.cloneNode(false),part=table.cloneNode(false),tbody=node('tbody');part.append(table.tHead.cloneNode(true),tbody);rows.slice(i,i+6).forEach(row=>tbody.append(row));wrap.append(part);current.items.push(wrap);}
      }else current.items.push(element);
    };
    original.forEach(add);
    body.replaceChildren();body.classList.add('briefing-deck');body.dataset.deckRecord=record.id || '';
    const nav=node('nav','briefing-deck-nav');nav.setAttribute('aria-label','报告翻页');
    const previous=node('button','secondary-button','上一页'),next=node('button','secondary-button','下一页');
    const select=node('select','briefing-deck-select');select.setAttribute('aria-label','报告章节');
    const count=node('span','briefing-deck-count');count.setAttribute('aria-live','polite');
    const continuous=node('button','text-button','连续阅读');continuous.setAttribute('aria-pressed','false');
    for(const button of [previous,next,continuous])button.type='button';
    nav.append(previous,select,count,next,continuous);
    if(record.pdf?.status==='ready'){
      const pdf=node('a','text-button','演示版 PDF');pdf.href='/api/briefings/pdf?'+new URLSearchParams({id:record.id});pdf.target='_blank';pdf.rel='noopener noreferrer';nav.append(pdf);
    }
    const stage=node('div','briefing-deck-stage');stage.tabIndex=0;stage.setAttribute('aria-label','报告内容，可滚动阅读本页');
    body.append(nav,stage);
    const pages=[];
    function page(title, items, cover=false){
      const section=node('section','briefing-slide');section.setAttribute('aria-label',title);
      const header=node('header','briefing-slide-header');header.append(node('span','',`STock / ${report.session_date || ''}`),node('span','',cover?'市场速览':'生成时数据快照'));
      const content=node('div','briefing-slide-content');content.append(node('h3','briefing-slide-title',title),...items);
      section.append(header,content);pages.push(section);stage.append(section);
    }
    const coverItems=[metrics(report),node('p','briefing-deck-lead',report.narrative?.headline || report.summary || '本期重点与完整依据见后续页面'),node('p','briefing-report-source',`第${record.revision || 1}版 · ${record.status==='partial'?'部分数据缺失':'已生成'} · 生成 ${stamp(report.generated_at)}`)];
    page(report.title || '市场早晚报',coverItems,true);
    for(const group of [...groups.slice(1),groups[0]]){
      if(!group.items.length)continue;
      let batch=[],part=0;
      const flush=()=>{if(batch.length){page(group.title+(part?' · 续':''),batch);batch=[];part++;}};
      for(const item of group.items){
        const heavy=item.matches('article,.briefing-report-table-wrap,dl,details');
        if(heavy && batch.filter(n=>n.matches('article,.briefing-report-table-wrap,dl,details')).length >= (item.matches('.briefing-front-event')?2:1))flush();
        batch.push(item);
      }
      flush();
    }
    pages.forEach((section,index)=>{
      const foot=node('footer','briefing-slide-footer',`${String(index+1).padStart(2,'0')} / ${pages.length}　·　数据时间与原始来源随正文保留`);section.append(foot);
      const option=node('option','',`${index+1}. ${section.getAttribute('aria-label')}`);option.value=String(index);select.append(option);
    });
    let index=Math.min(oldIndex,pages.length-1),all=false;
    function show(value){
      index=Math.max(0,Math.min(value,pages.length-1));body.dataset.deckIndex=String(index);
      pages.forEach((section,i)=>section.hidden=!all&&i!==index);select.value=String(index);count.textContent=`${index+1} / ${pages.length}`;
      previous.disabled=all||index===0;next.disabled=all||index===pages.length-1;select.disabled=all;stage.scrollTop=0;
    }
    previous.addEventListener('click',()=>show(index-1));next.addEventListener('click',()=>show(index+1));select.addEventListener('change',()=>show(Number(select.value)));
    continuous.addEventListener('click',()=>{all=!all;continuous.textContent=all?'分页阅读':'连续阅读';continuous.setAttribute('aria-pressed',String(all));show(index);});
    stage.addEventListener('keydown',event=>{if(all || event.target!==stage)return;if(event.key==='ArrowRight'){event.preventDefault();show(index+1);}if(event.key==='ArrowLeft'){event.preventDefault();show(index-1);}});
    show(index);
  }
  window.BriefingDeck={mount,metrics};
})();
