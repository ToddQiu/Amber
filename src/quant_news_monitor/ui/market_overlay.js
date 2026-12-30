/* Cross-market price comparison. Keep each exchange's sessions for SMA warm-up. */
(() => {
  'use strict';
  const palette = ['#235abd','#cb6416','#07826e','#8051b4','#c12d58','#0088ad','#827516','#66514a','#42516b','#aa4397','#408921','#a73329'];
  const colorAt=i=>palette[i] || `hsl(${(i*137.508)%360} 64% ${i%2?38:48}%)`;
  const valid = x => Number.isFinite(x) && x > 0;
  function instrument(input, market='auto') {
    const raw = input.trim().toUpperCase().replace(/\.SH$/,'.SS');
    if (raw==='GC007') throw Error('逆回购利率不能与证券价格叠加');
    if (market==='auto') {
      market = /\.(KS|KQ)$/.test(raw) ? 'KR' : /^\d{1,5}(\.HK)?$/.test(raw) ? 'HK'
        : /^\d{6}(\.(SS|SZ|BJ))?$/.test(raw) ? 'CN' : 'US';
    }
    if (market==='US' && /^[A-Z][A-Z0-9.-]{0,22}$/.test(raw) && !/\.(KS|KQ|SS|SZ|BJ|HK)$/.test(raw))
      return {market,symbol:raw};
    const m = /^(\d{1,6})(?:\.([A-Z]{2}))?$/.exec(raw);
    const suffixes = {CN:['SS','SZ','BJ'], HK:['HK'], KR:['KS','KQ']}[market];
    if (!m || !Number(m[1]) || !suffixes || (m[2] && !suffixes.includes(m[2])) ||
        (market==='HK' ? m[1].length>5 : m[1].length!==6)) throw Error('请检查证券代码及对应市场');
    const code = String(Number(m[1])).padStart(market==='HK'?4:6,'0');
    const ext = m[2] || (market==='CN' ? /^[569]/.test(code)?'SS':/^[48]/.test(code)?'BJ':'SZ' : suffixes[0]);
    if (code==='204007' && ext==='SS') throw Error('逆回购利率不能与证券价格叠加');
    return {market,symbol:code+'.'+ext};
  }

  function series(candles, weekly, period) {
    const sessions = new Map();
    for (const bar of candles) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(bar.date) || ![bar.open,bar.high,bar.low,bar.close].every(valid)
          || bar.low>Math.min(bar.open,bar.close) || bar.high<Math.max(bar.open,bar.close)) continue;
      sessions.set(bar.date,bar);
    }
    const bars = new Map();
    for (const date of [...sessions.keys()].sort()) {
      const row = sessions.get(date);
      let key=date;
      if (weekly) {
        const d=new Date(date+'T00:00:00Z');
        d.setUTCDate(d.getUTCDate()-(d.getUTCDay()+6)%7);
        key=d.toISOString().slice(0,10);
      }
      const first=bars.get(key);
      bars.set(key,first ? {...row,open:first.open,high:Math.max(first.high,row.high),low:Math.min(first.low,row.low),
        volume:Number.isFinite(first.volume)&&Number.isFinite(row.volume)?first.volume+row.volume:null} : row);
    }
    const result = new Map(), prices=[];
    let sum=0;
    for (const [date,bar] of bars) {
      prices.push(bar.close);
      sum+=bar.close;
      const outgoing=prices.length>period?prices.shift():null;
      if (outgoing!==null) sum-=outgoing;
      if (prices.length===period) result.set(date,{...bar,outgoing,value:period===1?bar.close:sum/period});
    }
    return result;
  }

  function compare(data, weekly, period, months) {
    const maps=data.map(item=>series(item.candles,weekly,period));
    const common=[...maps[0].keys()].filter(date=>maps.every(map=>map.has(date)));
    if (!common.length) return [];
    const latest=new Date(common.at(-1)+'T00:00:00Z');
    const start=new Date(Date.UTC(latest.getUTCFullYear(),latest.getUTCMonth()-months,1));
    const lastDay=new Date(Date.UTC(start.getUTCFullYear(),start.getUTCMonth()+1,0)).getUTCDate();
    start.setUTCDate(Math.min(latest.getUTCDate(),lastDay));
    const dates=common.filter(date=>date>=start.toISOString().slice(0,10));
    return dates.map(date=>{
      const bars=maps.map(map=>{
        const bar=map.get(date), base=map.get(dates[0]).value;
        const scale=v=>(v/base-1)*100;
        return {raw:bar,change:scale(bar.value),open:scale(bar.open),low:scale(bar.low),high:scale(bar.high)};
      });
      const values=bars.map(b=>b.change);
      return {date,bars,spread:Math.max(...values)-Math.min(...values)};
    });
  }

  function stats(rows, a, b, tolerance) {
    // The common starting point coincides by construction. Exclude it.
    const diffs=[], x=[], y=[];
    for (let k=1;k<rows.length;k++) {
      const bar=rows[k].bars, prev=rows[k-1].bars;
      diffs.push(bar[a].change-bar[b].change);
      x.push(bar[a].raw.value/prev[a].raw.value-1);
      y.push(bar[b].raw.value/prev[b].raw.value-1);
    }
    const mean=arr=>arr.reduce((s,v)=>s+v,0)/arr.length;
    const mx=mean(x),my=mean(y);
    let xx=0,yy=0,xy=0;
    x.forEach((v,i)=>{xx+=(v-mx)**2; yy+=(y[i]-my)**2; xy+=(v-mx)*(y[i]-my);});
    const max=Math.max(...diffs.map(Math.abs));
    return {gap:diffs.at(-1), avg:mean(diffs.map(Math.abs)), max,
      date:rows[1+diffs.findIndex(v=>Math.abs(v)===max)].date,
      overlap:100*diffs.filter(v=>Math.abs(v)<=tolerance+1e-9).length/diffs.length,
      corr:xx>1e-24&&yy>1e-24 ? xy/Math.sqrt(xx*yy) : null};
  }
  // Compute only the visible page of pairs, even for a long list.
  function pairs(count, focus, page, size) {
    const total=focus===null ? count*(count-1)/2 : count-1;
    let skip=page*size;
    const items=[];
    for (let i=0;i<count-1 && items.length<size;i++) {
      const first=focus===null || focus===i ? i+1 : focus;
      const end=focus===null || focus===i ? count : focus+1;
      if (first<=i) continue;
      if (skip>=end-first) {skip-=end-first;continue;}
      for (let j=first+skip;j<end && items.length<size;j++) items.push([i,j]);
      skip=0;
    }
    return {items,total};
  }
  async function loadCharts(list, fetchOne, progress) {
    const result=[];
    for (let i=0;i<list.length;i+=4) {
      const batch=await Promise.all(list.slice(i,i+4).map(fetchOne));
      result.push(...batch);
      progress(result.length);
    }
    return result;
  }
  function choices(records) {
    const unique=new Map();
    for (const row of records) {
      try {
        const item=instrument(row.symbol,row.market);
        if (!unique.has(item.symbol)) unique.set(item.symbol,{...item,name:row.name||item.symbol,pending:!!row.pending});
      } catch { /* Only instruments with comparable price candles. */ }
    }
    return [...unique.values()];
  }
  function bookPath(book) {
    const q=new URLSearchParams({portfolio_id:book.id});
    if (book.role) {
      q.set('shared_book',book.id);
      if (book.owner_workspace) q.set('book_workspace',book.owner_workspace);
    }
    return '/api/portfolio/snapshot?'+q;
  }
  // Scan only observations available at k. A single opposite move isn't a new trend.
  function reversals(rows,focus,relative) {
    const events=[], ref=focus??0;
    rows[0].bars.forEach((_,i)=>{
      if (relative?i===ref:focus!==null&&focus!==i) return;
      let trend=0,run=0,side=0,previous=0;
      for(let k=1;k<rows.length;k++) {
        const bars=rows[k].bars;
        if (relative) {
          const gap=bars[i].change-bars[ref].change;
          if (Math.abs(gap)<1e-9) continue;
          const sign=Math.sign(gap);
          if (side && sign!==side) events.push({k,i,sign,start:previous,ref});
          side=sign;
          previous=k;
        } else {
          const delta=bars[i].change-rows[k-1].bars[i].change;
          const sign=Math.abs(delta)<1e-9?0:Math.sign(delta);
          run=sign&&Math.sign(run)===sign?run+sign:sign;
          if (Math.abs(run)!==2) continue;
          if (trend && trend!==sign) events.push({k,i,sign,start:k-2,ref:null});
          trend=sign;
        }
      }
    });
    return events.sort((a,b)=>b.k-a.k);
  }
  function newsBefore(news,item,date) {
    const zone={US:'America/New_York',CN:'Asia/Shanghai',HK:'Asia/Hong_Kong',KR:'Asia/Seoul'}[item.market];
    const local=new Intl.DateTimeFormat('sv-SE',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit'});
    const found=new Map();
    for (const row of news) {
      if (!row.title || row.market!==item.market || !/(Z|[+-]\d\d:?\d\d)$/i.test(row.published_at)) continue;
      try {if (instrument(row.symbol,row.market).symbol!==item.symbol) continue;} catch {continue;}
      const time=Date.parse(row.published_at);
      if (!Number.isFinite(time)) continue;
      const day=local.format(time), age=(Date.parse(date)-Date.parse(day))/86400000;
      if (age>=1 && age<=3) found.set(row.title,{day,time,title:row.title_zh||row.title,source:row.source});
    }
    return [...found.values()].sort((a,b)=>b.time-a.time);
  }
  function explain(rows,event,symbols,period,unit) {
    const {i,k,start,sign,ref}=event;
    const a=rows[start].bars, b=rows[k].bars, bar=b[i].raw;
    const change=j=>(b[j].raw.value/a[j].raw.value-1)*100;
    const format=x=>(x>0?'+':'')+x.toFixed(2)+'%';
    const result=[];
    const label=period>1?'MA'+period:'收盘价';
    if (ref!==null) {
      const gap=row=>(row[i].change-row[ref].change).toFixed(2);
      const cause=sign*change(i)<=0?'主要由对方的变动推动':sign*change(ref)<0?'两者反向变动':'本标的变动幅度更大';
      result.push(`自 ${a[i].raw.date} 起，${label} · ${symbols[i]} ${format(change(i))}，${symbols[ref]} ${format(change(ref))}。归一化差距从 ${gap(a)} 变为 ${gap(b)} 个百分点，${cause}。`);
    } else {
      const same=b.filter((_,j)=>j!==i&&change(j)*sign>1e-9).length;
      const breadth=same===0?'其余标的均未同向，更偏向个别走势':same>(b.length-1)/2?'对比组多数同向，可能有共同驱动':'组内方向分化';
      result.push(`从 ${a[i].raw.date} 起，${label}连续两期${sign>0?'走高':'走低'}，累计 ${format(change(i))}。其余 ${b.length-1} 个标的中 ${same} 个同向，${breadth}。`);
    }
    if (period>1 && valid(bar.outgoing)) {
      const diff=(bar.close-bar.outgoing)/period;
      const move=(bar.close/a[i].raw.close-1)*100;
      const divergence=ref===null && move*sign<=0?'，价格与均线方向未同步':'';
      result.push(`均线拆解 · 同期收盘价 ${format(move)}${divergence}。当期收盘 ${bar.close.toFixed(3)} 替换移出的 ${bar.outgoing.toFixed(3)}，均线单${unit}变动 ${diff>0?'+':''}${diff.toFixed(4)}。`);
    }
    const prior=rows.slice(Math.max(0,k-10),k).map(r=>r.bars[i].raw.volume);
    if (prior.length>=5 && prior.every(valid) && valid(bar.volume)) {
      const ratio=bar.volume*prior.length/prior.reduce((sum,v)=>sum+v,0);
      result.push(`量价 · 当期成交量为此前 ${prior.length} 个共同交易期均量的 ${ratio.toFixed(2)} 倍，${ratio>=1.5?'明显放量':ratio<=.7?'明显缩量':'量能未显著偏离'}。`);
    }
    return result;
  }
  if (typeof module!=='undefined') {module.exports={instrument,series,compare,stats,pairs,colorAt,loadCharts,choices,bookPath,reversals,newsBefore,explain};return;}

  const root=document.getElementById('market-overlay');
  const get=s=>root.querySelector(s);
  const pct=v=>(v>0?'+':'')+v.toFixed(2)+'%';
  const price=v=>Number(v.toFixed(4)).toLocaleString('zh-CN',{maximumFractionDigits:4});
  const group=(key,choices,selected)=>choices.map(([v,label])=>
    `<button type="button" data-${key}="${v}" aria-pressed="${v===selected}">${label}</button>`).join('');
  let data=[], rows=[], weekly=false, mode='ma', months=3, cursor=0, loadedAt=0;
  const period=()=>mode==='ma'?Number(get('#ov-ma').value):1;
  const unit=()=>weekly?'周':'日';
  let focus=null, page=0, edited=false;
  let sourceId=null, selectionKey='', pendingBook=null;
  const inputHint='可粘贴多个代码，用空格、逗号或换行分隔';
  function localBook(d) {
    const scope=document.documentElement?.dataset;
    if (scope?.hostedUser || scope?.sharedBook) return;
    return (d.portfolios?.length?d.portfolios:[d.portfolio]).find(b=>
      b?.id && !b.role && !b.owner_workspace && isToddPortfolio(b));
  }
  async function sync(reopen=false) {
    if (!get('form') || edited || get('#ov-dialog').open || get('form').querySelector('fieldset').disabled) return;
    const d=state.dashboard, status=get('.ov-status');
    if (!d || d._startup_cache) {
      if (!selectionKey) status.textContent='正在同步持仓，也可手动输入标的。';
      return;
    }
    const book=localBook(d);
    if (pendingBook && (pendingBook.id!==book?.id || d.portfolio?.id===book.id)) pendingBook=null;
    let list;
    if (book) {
      let portfolio=d.portfolio;
      if (portfolio?.id!==book.id) {
        if (pendingBook || (!reopen && sourceId===book.id)) return;
        if (!selectionKey) status.textContent='正在读取持仓…';
        const request=pendingBook={id:book.id};
        try {
          portfolio=(await api(bookPath(book))).portfolio;
          if (pendingBook!==request) return;
          if (portfolio?.id!==book.id) throw Error('组合已变更');
        } catch(e) {
          if (pendingBook===request && !edited) status.textContent='持仓读取失败 · '+e.message;
          return;
        } finally {if (pendingBook===request) pendingBook=null;}
        if (edited || get('#ov-dialog').open || localBook(state.dashboard||{})?.id!==book.id ||
            state.dashboard.portfolio?.id===book.id) return;
      }
      list=choices((portfolio.positions||[]).filter(x=>!x.pending && Number(x.quantity)>0));
    } else list=[instrument('SPY'),instrument('QQQ')];
    const key=JSON.stringify([book?.id,list.map(x=>x.symbol)]);
    if (key===selectionKey) {
      if (reopen) refreshStaleChart();
      return;
    }
    selectionKey=key;
    sourceId=book?.id;
    get('header span').textContent=book?book.name+' 实仓 · '+list.length+' 个可对比标的':inputHint;
    get('.ov-slots').replaceChildren();
    for (const item of list) slot(item.symbol,item.market);
    for (let i=list.length;i<2;i++) slot();
    slots();
    get('.ov-result').hidden=true;
    fold(false);
    if (list.length<2) {
      status.textContent='可对比的实仓不足 2 个，请从股票池勾选或手动输入。';
      return;
    }
    run();
  }
  const dot=i=>`<i data-color="${i}"></i>`;
  function fold(closed) {
    const toggle=get('#ov-edit'), count=get('.ov-slots').childElementCount;
    toggle.hidden=count<=4 || (!closed && get('.ov-result').hidden);
    get('.ov-slots').hidden=closed && count>4;
    toggle.textContent=(get('.ov-slots').hidden?'编辑标的':'收起输入框')+'（'+count+'）';
    toggle.setAttribute('aria-expanded',String(!get('.ov-slots').hidden));
  }
  function slot(symbol='',market='auto') {
    const box=document.createElement('div');
    box.className='ov-slot';
    box.innerHTML=`<i></i><select aria-label="市场"><option value="auto">自动</option><option value="CN">A 股</option>
      <option value="HK">港股</option><option value="US">美股</option><option value="KR">韩股</option></select>
      <input required autocomplete="off" aria-label="证券代码" placeholder="输入代码" list="ov-list" maxlength="24">
      <button type="button" aria-label="移除此标的" title="移除">×</button>`;
    box.querySelector('input').value=symbol;
    box.querySelector('select').value=market;
    box.querySelector('button').onclick=()=>{box.remove();edit();};
    get('.ov-slots').append(box);
    return box.querySelector('input');
  }
  function slots() {
    const all=root.querySelectorAll('.ov-slot');
    all.forEach((box,i)=>{
      box.querySelector('i').style.background=colorAt(i);
      box.querySelector('button').hidden=all.length<=2;
      box.querySelector('input').setAttribute('aria-label','标的 '+(i+1)+' 代码');
    });
  }
  function edit() {
    edited=true;
    get('header span').textContent=inputHint;
    get('.ov-result').hidden=true;
    fold(false);
    slots();
    get('.ov-status').textContent='勾选或输入至少 2 个不同标的。';
  }
  function suggest() {
    const d=state.dashboard||{};
    const options=new Map();
    for (const row of [...(d.watchlist||[]),...(d.stock_whitelist||[]),...(d.portfolio?.positions||[]),
        ...(d.portfolios||[]).flatMap(x=>x.positions||[])]) {
      try {
        const {symbol}=instrument(row.symbol,row.market);
        options.set(symbol,row.name||symbol);
      } catch { /* Other instrument types have no comparable OHLC. */ }
    }
    get('#ov-list').replaceChildren(...Array.from(options,([key,title])=>new Option(title,key)));
  }
  function pick() {
    const d=state.dashboard||{}, dialog=get('#ov-dialog'), source=get('#ov-source'), search=get('#ov-search');
    const list=get('.ov-options'), submit=get('#ov-apply'), all=get('#ov-all'), note=get('#ov-note');
    const books=[...(d.portfolios||[]),...(d.shared_portfolios||[])];
    if (!books.length && d.portfolio) books.push(d.portfolio);
    const selected=new Map(), cache=new Map();
    if (edited || sourceId) for (const box of root.querySelectorAll('.ov-slot')) {
      try {
        const item=instrument(box.querySelector('input').value,box.querySelector('select').value);
        selected.set(item.symbol,item);
      } catch { /* Skip incomplete manual fields. */ }
    }
    source.replaceChildren(...books.map((b,i)=>new Option((b.role?(b.owner_name||'共享')+' · ':'持仓 · ')+b.name,String(i))),
      new Option('股票池','pool'),new Option('白名单','white'),new Option('已选标的','picked'));
    const preferred=localBook(d);
    const initial=preferred?books.indexOf(preferred):books.findIndex(b=>b.summary?.position_count>0 || (!b.role && b.id===d.portfolio?.id &&
      (d.portfolio.positions?.length || d.portfolio.pending_positions?.length)));
    source.value=initial>=0?String(initial):'pool';
    search.value='';
    let items=[], visible=[], request=0, message='';
    function count() {
      submit.disabled=selected.size<2;
      submit.textContent='对比已选（'+selected.size+'）';
      all.disabled=!visible.length;
      all.textContent=visible.length&&visible.every(x=>selected.has(x.symbol))?'取消本页全选':'全选筛选结果';
      get('#ov-clear').disabled=!selected.size;
    }
    function paint() {
      const key=search.value.trim().toUpperCase();
      const records=source.value==='picked'?[...selected.values()]:items;
      visible=records.filter(x=>(x.symbol+' '+(x.name||'')).toUpperCase().includes(key));
      note.textContent=message||(!visible.length?(key?'没有匹配的标的':'此处暂无可对比标的'):
        '可选 '+visible.length+' 项 · 切换来源保留勾选，重复代码自动合并');
      list.replaceChildren(...visible.map(item=>{
        const label=document.createElement('label'), check=document.createElement('input');
        const name=document.createElement('span'), code=document.createElement('small');
        check.type='checkbox';
        check.checked=selected.has(item.symbol);
        check.value=item.symbol;
        check.onchange=()=>{
          if (check.checked) selected.set(item.symbol,item); else selected.delete(item.symbol);
          if (source.value==='picked') paint(); else count();
        };
        name.textContent=(item.name||item.symbol)+(item.pending?' · 待建仓':'');
        code.textContent=item.symbol;
        label.append(check,name,code);
        return label;
      }));
      count();
    }
    async function loadSource() {
      const id=++request, key=source.value;
      search.value='';
      list.scrollTop=0;
      items=[];
      message='';
      if (key==='pool') items=choices(d.watchlist||[]);
      else if (key==='white') items=choices(d.stock_whitelist||[]);
      else if (key!=='picked') {
        const book=books[Number(key)];
        try {
          if (!cache.has(key)) {
            message='正在读取持仓…';
            paint();
            const p=(!book.role && book.id===d.portfolio?.id)?d.portfolio:(await api(bookPath(book))).portfolio;
            if (id!==request || !dialog.open) return;
            if (!p || p.id!==book.id) throw Error('组合已变更，请重新打开');
            cache.set(key,choices([...(p.positions||[]),...(p.pending_positions||[]).map(x=>({...x,pending:true}))]));
          }
          items=cache.get(key);
          message='';
        } catch(e) {
          if (id!==request || !dialog.open) return;
          message='无法读取此组合 · '+e.message;
        }
      }
      paint();
    }
    source.onchange=loadSource;
    search.oninput=paint;
    all.onclick=()=>{
      const remove=visible.every(x=>selected.has(x.symbol));
      for (const x of visible) if (remove) selected.delete(x.symbol); else selected.set(x.symbol,x);
      paint();
    };
    get('#ov-clear').onclick=()=>{selected.clear();paint();};
    get('#ov-cancel').onclick=()=>dialog.close();
    dialog.onclose=()=>{request++;list.replaceChildren();source.replaceChildren();sync();};
    submit.onclick=()=>{
      dialog.close();
      get('.ov-slots').replaceChildren();
      for (const x of selected.values()) slot(x.symbol,x.market);
      edit();
      run();
    };
    dialog.showModal();
    loadSource();
  }
  async function run() {
    const form=get('form'), fields=form.querySelector('fieldset'), status=get('.ov-status'), result=get('.ov-result');
    if (fields.disabled) return;
    const dashboard=state.dashboard;
    let retain=false;
    try {
      const list=Array.from(form.querySelectorAll('.ov-slot'),box=>instrument(box.querySelector('input').value,box.querySelector('select').value));
      if (new Set(list.map(d=>d.symbol)).size!==list.length) throw Error('标的重复，请换一个代码');
      retain=!result.hidden && data.length===list.length &&
        list.every((item,i)=>item.symbol===data[i].symbol && item.market===data[i].market);
      result.hidden=!retain;
      const message=retain?'正在后台更新行情，当前显示上次结果…':'正在读取行情…';
      status.textContent=message;
      fields.disabled=true;
      const missing=[];
      const loaded=await loadCharts(list,async item=>{
        try {
          const chart=await api('/api/portfolio/chart?'+new URLSearchParams({...item,mode:'daily',period:'1y'}));
          if (!chart.candles?.length) throw Error('没有可用日线');
          return {...item,candles:chart.candles,source:chart.source,currency:chart.currency,retained:chart.retained_from_cache};
        } catch(e) {
          if (edited || !sourceId || retain) throw Error(item.symbol+' · '+e.message);
          missing.push(item.symbol);
          return null;
        }
      },done=>{status.textContent=`${message} ${done} / ${list.length}`;});
      const next=loaded.filter(Boolean);
      const note=missing.length?'未取得日线 · '+missing.join('、'):'';
      if (next.length<2) throw Error('可用行情不足 2 个，请更新对比或更换标的。'+note);
      if (!retain) {focus=null;page=0;fold(true);}
      draw(next,retain);
      loadedAt=Date.now();
      status.textContent=note;
    } catch(e) {
      if (!retain) {result.hidden=true;fold(false);}
      status.textContent=retain?'更新失败，保留上次结果 · '+e.message:e.message;
    } finally {
      fields.disabled=false;
      if (!edited && dashboard!==state.dashboard && state.currentView==='overlay') sync();
    }
  }
  function table() {
    const tolerance=Number(get('#ov-tolerance').value);
    let html='';
    const size=20;
    const {items,total}=pairs(data.length,focus,page,size);
    const first=page*size+1;
    get('.ov-count').textContent=(focus===null?'':data[focus].symbol+' · ')+
      (total>size?`${first}–${first+items.length-1} / `:'')+total+' 对';
    get('.ov-pages').hidden=total<=size;
    get('#ov-prev').disabled=page===0;
    get('#ov-next').disabled=first+items.length>total;
    for (const [i,j] of items) {
      const left=data[i], right=data[j], s=stats(rows,i,j,tolerance);
      html+=`<tr><td>${dot(i)}${left.symbol}　${dot(j)}${right.symbol}</td><td><strong>${s.overlap.toFixed(1)}%</strong></td>
        <td>${s.corr===null?'—':s.corr.toFixed(3)}</td><td>${s.gap>0?'+':''}${s.gap.toFixed(2)}</td>
        <td>${s.avg.toFixed(2)}</td><td>${s.max.toFixed(2)} <small>${s.date}</small></td></tr>`;
    }
    get('tbody').innerHTML=html;
    root.querySelectorAll('i[data-color]').forEach(dot=>dot.style.background=colorAt(Number(dot.dataset.color)));
  }

  function highlight() {
    root.querySelectorAll('.ov-legend button').forEach((b,i)=>b.setAttribute('aria-pressed',String(focus===i)));
    root.querySelectorAll('.ov-path').forEach((path,i)=>{
      path.setAttribute('opacity',focus===null || focus===i ? 1 : .18);
      get('#ov-point-'+i).setAttribute('opacity',focus===null || focus===i ? 1 : .18);
    });
  }

  function draw(next=data,retain=false) {
    const n=period();
    const nextRows=compare(next,weekly,n,months);
    if (retain && rows.length>=2 && nextRows.length<2) throw Error('共同样本不足');
    const selectedDate=retain && cursor<rows.length-1 ? rows[cursor].date : null;
    const selectedSignal=retain && rows.length>=2 && signals[active] ? titleOf(signals[active]) : null;
    data=next;
    rows=nextRows;
    get('.ov-result').hidden=false;
    get('.ov-graph').hidden=rows.length<2;
    get('#ov-ma').hidden=mode!=='ma';
    get('.ov-hint').textContent=rows.length<2 ? '共同样本不足，请缩短均线周期、改用日线或更换标的。' : '';
    if (rows.length<2) return;
    cursor=selectedDate ? rows.findIndex(row=>row.date===selectedDate) : -1;
    if (cursor<0) cursor=rows.length-1;
    const type=mode==='ma'?n+unit()+'均线':mode==='k'?unit()+' K':'收盘价';
    get('.ov-period').textContent=type+'　'+rows[0].date+' 至 '+rows.at(-1).date+' · '+rows.length+' 个共同'+(weekly?'周（周一标记）':'交易日');
    get('.ov-sources').textContent=data.map(d=>d.symbol+' · '+(d.source||'行情接口')+' · '+d.candles.at(-1).date+(d.retained?'（缓存）':'')).join('　');
    get('.ov-legend').innerHTML=data.map((d,i)=>`<button type="button" data-series="${i}" title="聚焦此标的，再次点击恢复全部"><strong>${dot(i)}${d.symbol}</strong><b></b><small></small></button>`).join('');
    get('svg').style.minWidth=mode==='k'?(70+rows.length*data.length*3)+'px':'0';
    table();
    refreshSignals(selectedSignal);
    plot();
    const pane=get('.ov-scroll');
    if (!retain) pane.scrollLeft=pane.scrollWidth;
  }
  let xAt,yAt,lane;
  let signals=[], active=0;
  function titleOf(e) {
    const date=rows[e.k].bars[e.i].raw.date;
    const arrow=e.sign>0?'▲':'▼';
    const text=e.ref===null?(e.sign>0?'转涨':'转跌'):(e.sign>0?'超越 ':'落后于 ')+data[e.ref].symbol;
    return date+'　'+data[e.i].symbol+' '+arrow+' '+text;
  }
  function refreshSignals(selected=null) {
    const type=get('#ov-signal').value;
    signals=type==='off'?[]:reversals(rows,focus,type==='cross');
    const picker=get('#ov-event');
    picker.hidden=!signals.length;
    picker.replaceChildren(...signals.map((e,i)=>new Option(titleOf(e),i)));
    get('.ov-analysis').hidden=!signals.length;
    const rule=type==='cross'?'相对 '+data[focus??0].symbol+' 换位，点击图例可换基准':'趋势确立后连续两期反向，▲ 转涨　▼ 转跌';
    get('.ov-rule').textContent=type==='off'?'':rule+' · '+signals.length+' 处';
    active=selected ? Math.max(0,signals.findIndex(e=>titleOf(e)===selected)) : 0;
    if (signals.length) analyze(active,false);
  }
  async function analyze(index,jump) {
    const e=signals[index];
    active=index;
    get('#ov-event').value=String(index);
    const panel=get('.ov-analysis'), date=rows[e.k].bars[e.i].raw.date;
    const lines=explain(rows,e,data.map(d=>d.symbol),period(),unit());
    lines[0]=titleOf(e)+'　'+lines[0];
    const paragraph=text=>{const row=document.createElement('p');row.textContent=text;return row;};
    panel.replaceChildren(...lines.map(paragraph));
    if (jump) {
      select(e.k);
      const pane=get('.ov-scroll');
      pane.scrollLeft=seriesX(e.k,e.i)-pane.clientWidth/2;
      markSignals();
    }
    const item=data[e.i], news=[...(state.dashboard?.news||[]),...(state.liveNews?.news||[])];
    const watched=choices(state.dashboard?.watchlist||[]).some(x=>x.symbol===item.symbol);
    if (watched && Date.now()-Date.parse(date)<7*86400000) {
      const status=paragraph('正在核对相关消息…');
      panel.append(status);
      const params=new URLSearchParams({market:item.market,symbol:item.symbol});
      item.newsRequest??=api('/api/news/instrument?'+params).then(r=>r.news||[]).catch(()=>[]);
      const extra=await item.newsRequest;
      if (signals[active]!==e || !panel.contains(status)) return;
      status.remove();
      news.push(...extra);
    }
    const related=newsBefore(news,item,date);
    if (related.length) {
      for (const n of related.slice(0,2)) panel.append(paragraph('同期线索 · '+n.day+' '+(n.source||'')+'　'+n.title));
      panel.append(paragraph('仅关联信号日前 3 个自然日的同标的消息，时间接近不能证明因果。'));
    } else panel.append(paragraph('已加载新闻中没有信号日前 3 天的匹配消息，具体事件原因未核实。'));
  }
  function markSignals() {
    const layer=get('.ov-marks');
    if (!layer) return;
    layer.innerHTML=signals.map((e,index)=>{
      const x=seriesX(e.k,e.i), y=yAt(rows[e.k].bars[e.i].change);
      const size=active===index?7:4.5;
      return `<path data-event="${index}" transform="translate(${x},${y}) scale(${size},${size*e.sign})"
        d="M0,-1 L1,.85 H-1 Z" stroke="${index===active?'#172b4b':'white'}" stroke-width=".22" fill="${colorAt(e.i)}"><title>${titleOf(e)}</title></path>`;
    }).join('');
    if (layer.children[active]) layer.append(layer.children[active]);
  }
  const seriesX=(j,i)=>xAt(j)+lane*(i-(data.length-1)/2);
  function select(k) {
    cursor=Math.max(0,Math.min(rows.length-1,k));
    const row=rows[cursor], x=xAt(cursor);
    get('.ov-guide').setAttribute('x1',x);
    get('.ov-guide').setAttribute('x2',x);
    get('.ov-stamp').textContent=(weekly?'周起始 ':'')+row.date+'　最大差距 '+row.spread.toFixed(2)+' 个百分点';
    row.bars.forEach((bar,i)=>{
      const marker=get('#ov-point-'+i);
      marker.setAttribute('cx',seriesX(cursor,i));
      marker.setAttribute('cy',yAt(bar.change));
      const label=get('.ov-legend').children[i], raw=bar.raw;
      label.querySelector('b').textContent=pct(bar.change);
      label.querySelector('small').textContent=(data[i].currency||'')+' '+(mode==='k'?
        '开 '+price(raw.open)+' 高 '+price(raw.high)+' 低 '+price(raw.low)+' 收 '+price(raw.close):
        (mode==='ma'?'MA'+period()+' ':'收 ')+price(raw.value));
    });
  }
  function plot() {
    const svg=get('svg'), width=svg.clientWidth, height=svg.clientHeight;
    if (!width || !height || rows.length<2) return;
    const left=56, right=width-10, top=14, bottom=height-33;
    let lo=0,hi=0;
    for(const row of rows) for(const b of row.bars){
      lo=Math.min(lo,mode==='k'?b.low:b.change);
      hi=Math.max(hi,mode==='k'?b.high:b.change);
    }
    const span=Math.max(hi-lo,.1), power=10**Math.floor(Math.log10(span/5));
    const tick=[1,2,2.5,5,10].find(t=>t*power>=span/5)*power;
    const min=Math.floor(lo/tick)-Number(lo===0), max=Math.ceil(hi/tick)+Number(hi===0);
    const w=(right-left)/rows.length;
    lane=mode==='k'?Math.min(10,w*.88/data.length):0;
    xAt=i=>left+(i+.5)*w;
    yAt=v=>top+(max-v/tick)/(max-min)*(bottom-top);
    let html='';
    for(let j=min;j<=max;j++){
      const y=yAt(j*tick);
      html+=`<path d="M${left},${y} H${right}" stroke="${j===0?'#97a7c0':'#e7ebf1'}" stroke-dasharray="${j===0?'5 3':'none'}"/>
        <text x="${left-8}" y="${y+4}" text-anchor="end">${Number((j*tick).toFixed(3))}%</text>`;
    }
    const ticks=Math.min(rows.length,Math.max(2,Math.floor((width-70)/100)));
    for (let i=0;i<ticks;i++){
      const j=Math.round(i*(rows.length-1)/(ticks-1));
      html+=`<text x="${xAt(j)}" y="${height-9}" text-anchor="${i===0?'start':i===ticks-1?'end':'middle'}">${rows[j].date.slice(5)}</text>`;
    }
    data.forEach((d,i)=>{
      const line=rows.map((row,j)=> (j?'L':'M')+seriesX(j,i)+','+yAt(row.bars[i].change)).join(' ');
      const color=colorAt(i);
      html+='<g class="ov-path">';
      html+=`<path fill="none" stroke="${color}" stroke-width="${mode==='k'?0.7:2.15}" opacity="${mode==='k' ? .45 : 1}" stroke-linejoin="round" d="${line}"/>`;
      if(mode==='k'){
        const body=Math.max(.6,lane*.72);
        rows.forEach((r,j)=>{
          const b=r.bars[i], x=seriesX(j,i);
          const a=yAt(b.open), c=yAt(b.change);
          html+=`<path stroke="${color}" stroke-width=".9" d="M${x},${yAt(b.high)} V${yAt(b.low)}"/>
            <rect x="${x-body/2}" y="${Math.min(a,c)}" width="${body}" height="${Math.max(1,Math.abs(a-c))}" fill="${a>=c?'white':color}" stroke="${color}" stroke-width=".8"/>`;
        });
      }
      html+='</g>';
    });
    svg.innerHTML=html+`<line class="ov-guide" y1="${top}" y2="${bottom}" stroke="#627086" stroke-dasharray="3 3"/>`+
      data.map((d,i)=>`<circle id="ov-point-${i}" r="${lane?2.4:4.4}" stroke="white" stroke-width="1.5" fill="${colorAt(i)}"/>`).join('')+'<g class="ov-marks"></g>';
    markSignals();
    svg.onclick=e=>{if (e.target.hasAttribute('data-event')) analyze(Number(e.target.dataset.event),true);};
    highlight();
    svg.onpointermove=svg.onpointerdown=e=>select(Math.floor((e.clientX-svg.getBoundingClientRect().left-left)/w));
    svg.onkeydown=e=>{
      if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();select(cursor+(e.key==='ArrowLeft'?-1:1));}
    };
    select(cursor);
  }
  function refreshStaleChart(){
    if (!get('.ov-result').hidden && Date.now()-loadedAt>300000) run();
  }
  function open(){
    if (get('form')) {
      suggest();
      // A background refresh disables the form. Resolve the default book before
      // starting it, or the new selection can be left paired with the old chart.
      if (edited) refreshStaleChart();
      else sync(true);
      return;
    }
    root.innerHTML=`
      <header><h2>走势对比</h2><span>${inputHint}</span></header>
      <dialog id="ov-dialog" aria-labelledby="ov-pick-title">
        <h3 id="ov-pick-title">选择对比标的</h3>
        <div class="ov-picker-row"><select id="ov-source" aria-label="标的来源"></select>
          <input id="ov-search" type="search" placeholder="搜索名称或代码" aria-label="搜索名称或代码"></div>
        <div class="ov-picker-row"><small id="ov-note" role="status"></small>
          <button id="ov-all" type="button" class="secondary-button"></button></div>
        <div class="ov-options"></div>
        <small>仅列出支持价格对比的标的。确认后替换图中列表，可在「已选标的」复核。</small>
        <div class="ov-picker-row"><button id="ov-clear" type="button" class="secondary-button">清空已选</button>
          <button id="ov-cancel" type="button" class="secondary-button">取消</button>
          <button id="ov-apply" class="primary-button" type="button"></button></div>
      </dialog>
      <form><fieldset>
        <button id="ov-pick" type="button" class="secondary-button">持仓组合 / 股票池选股</button>
        <div class="ov-slots"></div><datalist id="ov-list"></datalist>
        <button id="ov-edit" type="button" class="secondary-button" hidden></button>
        <button id="ov-add" type="button" class="secondary-button">＋ 添加标的</button>
        <button type="submit" class="primary-button">更新对比</button>
      </fieldset></form>
      <div class="ov-status" role="status"></div>
      <div class="ov-result" hidden>
        <div class="ov-controls">
          <div role="group" aria-label="图形">${group('mode',[['ma','均线'],['k','K 线'],['close','收盘价']],mode)}</div>
          <select id="ov-ma" aria-label="均线周期">${[5,10,20,30,60].map(n=>`<option value="${n}" ${n===20?'selected':''}>MA${n}</option>`).join('')}</select>
          <div role="group" aria-label="周期">${group('unit',[['day','日'],['week','周']],'day')}</div>
          <div role="group" aria-label="对比区间">${group('months',[[1,'近1月'],[3,'近3月'],[6,'近半年'],[12,'近1年']],months)}</div>
        </div>
        <div class="ov-hint" role="status"></div>
        <div class="ov-graph">
          <div class="ov-meta"><span class="ov-period"></span><strong class="ov-stamp"></strong></div>
          <div class="ov-focus-hint">点击标的突出显示并筛选下方对比，再次点击恢复全部</div>
          <div class="ov-legend"></div>
          <div class="ov-signal-row"><select id="ov-signal" aria-label="反转标记">
            <option value="turn">趋势反转</option><option value="cross">强弱换位</option><option value="off">隐藏标记</option>
          </select><small class="ov-rule"></small>
          <select id="ov-event" aria-label="选择反转日期和标的"></select></div>
          <div class="ov-scroll"><svg tabindex="0" role="img" aria-label="走势叠加图，使用左右方向键逐期查看"></svg></div>
          <section class="ov-analysis" aria-label="反转分析" aria-live="polite"></section>
          <div class="ov-sub"><h3>两两对比 <small class="ov-count"></small></h3>
            <div class="ov-pages" hidden><button type="button" class="secondary-button" id="ov-prev">上一页</button>
              <button type="button" class="secondary-button" id="ov-next">下一页</button></div>
            <label>重合容差 <select id="ov-tolerance">${[0.5,1,2,3,5].map(n=>`<option value="${n}" ${n===1?'selected':''}>${n} 个百分点</option>`).join('')}</select></label>
          </div>
          <div class="ov-scroll"><table><thead><tr><th>标的组合</th><th>重合度</th><th>涨跌相关性</th><th>期末差值</th><th>平均绝对偏离</th><th>最大绝对偏离及日期</th></tr></thead><tbody></tbody></table></div>
          <p>差值与偏离均以百分点计，期末差值为前者减后者。重合度为除起点外，两条线相差不超过容差的期数占比。</p>
          <details><summary>计算口径与行情来源</summary>
            <p>反转按所选均线或收盘价判断。连续两次同向变化建立趋势，随后连续两次反向变化才标记在第二期。强弱换位按两线从领先到落后或相反判断，持平跳过。点击三角查看分析。</p>
            <p>比较采用共同交易期，标记日期取标的当地行情日期。未收盘的日线和周线可能变化。成交量与前 5–10 个共同期比较，达到 1.5 倍为放量，低于或等于 0.7 倍为缩量。历史信号不代表后续走势。</p>
            <p>各标的以首个共同交易期的均线或收盘价为 0%，按原币计算，不含汇率和分红。相关性为共同交易期间相邻两期涨跌幅的皮尔逊相关系数，波动不足时显示横线。</p>
            <p>取近一年日线，按各市场本地交易日先算简单移动平均，再取共同日期。周线按周一分组，用当周已有行情合成。均线预热或上市较晚会缩短区间。行情可能含未收盘时段，跨市场收盘时点不同。</p>
            <p>K 线按标的配色，空心表示收涨或平盘，实心表示收跌。开高低收沿用来源行情，除权与拆股可能影响比较。</p>
            <p class="ov-sources"></p>
          </details>
        </div>
      </div>`;
    slot();slot();slots();suggest();
    get('#ov-pick').onclick=pick;
    get('form').onsubmit=e=>{e.preventDefault();run();};
    get('form').oninput=edit;
    get('form').onpaste=e=>{
      if (!e.target.matches('.ov-slot input')) return;
      const codes=e.clipboardData.getData('text').trim().split(/[\s,，、;；]+/).filter(Boolean);
      if (codes.length<2) return;
      e.preventDefault();
      const fields=Array.from(root.querySelectorAll('.ov-slot input'));
      const start=fields.indexOf(e.target);
      codes.forEach((code,i)=>{
        const field=fields[start+i]||slot();
        field.value=code;
        field.parentNode.querySelector('select').value='auto';
      });
      edit();
    };
    get('.ov-legend').onclick=e=>{
      const button=e.target.closest('button');
      if(!button)return;
      const i=Number(button.dataset.series);
      focus=focus===i?null:i;
      page=0;
      highlight();
      table();
      refreshSignals();
      markSignals();
    };
    get('#ov-signal').onchange=()=>{refreshSignals();markSignals();};
    get('#ov-event').onchange=e=>analyze(Number(e.target.value),true);
    get('#ov-prev').onclick=()=>{page--;table();};
    get('#ov-next').onclick=()=>{page++;table();};
    get('#ov-add').onclick=()=>{const input=slot();edit();input.focus();};
    get('#ov-edit').onclick=()=>fold(!get('.ov-slots').hidden);
    get('#ov-ma').onchange=()=>draw();
    get('#ov-tolerance').onchange=table;
    get('.ov-controls').onclick=e=>{
      const button=e.target.closest('button');
      if (!button) return;
      for (const b of button.parentNode.children) b.setAttribute('aria-pressed',String(b===button));
      const d=button.dataset;
      if (d.mode) mode=d.mode;
      if (d.unit) {
        weekly=d.unit==='week';
        get('#ov-ma option[value="60"]').disabled=weekly;
        if (weekly && get('#ov-ma').value==='60') get('#ov-ma').value='20';
      }
      if (d.months) months=Number(d.months);
      draw();
    };
    new ResizeObserver(plot).observe(get('svg'));
    sync(true);
  }
  window.MarketOverlay={open,sync};
})();
