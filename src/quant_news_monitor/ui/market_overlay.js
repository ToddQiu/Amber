/* Cross-market price comparison. Keep each exchange's sessions for SMA warm-up. */
(() => {
  'use strict';
  const palette = ['#235abd','#cb6416','#07826e','#8051b4','#c12d58','#0088ad','#827516','#66514a','#42516b','#aa4397','#408921','#a73329'];
  const colorAt=i=>palette[i] || `hsl(${(i*137.508)%360} 64% ${i%2?38:48}%)`;
  const valid = x => Number.isFinite(x) && x > 0;
  function instrument(input, market='auto') {
    const raw = input.trim().toUpperCase().replace(/\.SH$/,'.SS');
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
      bars.set(key,first ? {...row,open:first.open,high:Math.max(first.high,row.high),low:Math.min(first.low,row.low)} : row);
    }
    const result = new Map(), prices=[];
    let sum=0;
    for (const [date,bar] of bars) {
      prices.push(bar.close);
      sum+=bar.close;
      if (prices.length>period) sum-=prices.shift();
      if (prices.length===period) result.set(date,{...bar,value:period===1?bar.close:sum/period});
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
  if (typeof module!=='undefined') {module.exports={instrument,series,compare,stats,pairs,colorAt,loadCharts};return;}

  const root=document.getElementById('market-overlay');
  const get=s=>root.querySelector(s);
  const pct=v=>(v>0?'+':'')+v.toFixed(2)+'%';
  const price=v=>Number(v.toFixed(4)).toLocaleString('zh-CN',{maximumFractionDigits:4});
  const group=(key,choices,selected)=>choices.map(([v,label])=>
    `<button type="button" data-${key}="${v}" aria-pressed="${v===selected}">${label}</button>`).join('');
  let data=[], rows=[], weekly=false, mode='ma', months=3, cursor=0, loadedAt=0;
  const period=()=>mode==='ma'?Number(get('#ov-ma').value):1;
  const unit=()=>weekly?'周':'日';
  let focus=null, page=0;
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
    get('.ov-result').hidden=true;
    fold(false);
    slots();
    get('.ov-status').textContent='输入至少 2 个不同代码，按回车开始对比。';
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
  async function run() {
    const form=get('form'), status=get('.ov-status');
    if (form.querySelector('fieldset').disabled) return;
    get('.ov-result').hidden=true;
    status.textContent='正在读取行情…';
    try {
      const list=Array.from(form.querySelectorAll('.ov-slot'),box=>instrument(box.querySelector('input').value,box.querySelector('select').value));
      if (new Set(list.map(d=>d.symbol)).size!==list.length) throw Error('标的重复，请换一个代码');
      form.querySelector('fieldset').disabled=true;
      const next=await loadCharts(list,async item=>{
        try {
          const chart=await api('/api/portfolio/chart?'+new URLSearchParams({...item,mode:'daily',period:'1y'}));
          if (!chart.candles?.length) throw Error('没有可用日线');
          return {...item,candles:chart.candles,source:chart.source,currency:chart.currency,retained:chart.retained_from_cache};
        } catch(e) {throw Error(item.symbol+' · '+e.message);}
      },done=>{status.textContent=`正在读取行情… ${done} / ${list.length}`;});
      data=next;
      focus=null;
      page=0;
      loadedAt=Date.now();
      fold(true);
      status.textContent='';
      draw();
    } catch(e) {fold(false);status.textContent=e.message;}
    finally {form.querySelector('fieldset').disabled=false;}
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

  function draw() {
    const n=period();
    rows=compare(data,weekly,n,months);
    get('.ov-result').hidden=false;
    get('.ov-graph').hidden=rows.length<2;
    get('#ov-ma').hidden=mode!=='ma';
    get('.ov-hint').textContent=rows.length<2 ? '共同样本不足，请缩短均线周期、改用日线或更换标的。' : '';
    if (rows.length<2) return;
    cursor=rows.length-1;
    const type=mode==='ma'?n+unit()+'均线':mode==='k'?unit()+' K':'收盘价';
    get('.ov-period').textContent=type+'　'+rows[0].date+' 至 '+rows.at(-1).date+' · '+rows.length+' 个共同'+(weekly?'周（周一标记）':'交易日');
    get('.ov-sources').textContent=data.map(d=>d.symbol+' · '+(d.source||'行情接口')+' · '+d.candles.at(-1).date+(d.retained?'（缓存）':'')).join('　');
    get('.ov-legend').innerHTML=data.map((d,i)=>`<button type="button" data-series="${i}" title="聚焦此标的，再次点击恢复全部"><strong>${dot(i)}${d.symbol}</strong><b></b><small></small></button>`).join('');
    get('svg').style.minWidth=mode==='k'?(70+rows.length*data.length*3)+'px':'0';
    table();
    plot();
    const pane=get('.ov-scroll');
    pane.scrollLeft=pane.scrollWidth;
  }
  let xAt,yAt,lane;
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
      data.map((d,i)=>`<circle id="ov-point-${i}" r="${lane?2.4:4.4}" stroke="white" stroke-width="1.5" fill="${colorAt(i)}"/>`).join('');
    highlight();
    svg.onpointermove=svg.onpointerdown=e=>select(Math.floor((e.clientX-svg.getBoundingClientRect().left-left)/w));
    svg.onkeydown=e=>{
      if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();select(cursor+(e.key==='ArrowLeft'?-1:1));}
    };
    select(cursor);
  }
  function open(){
    if (get('form')) {
      suggest();
      if (!get('.ov-result').hidden && Date.now()-loadedAt>300000) run();
      return;
    }
    root.innerHTML=`
      <header><h2>走势对比</h2><span>可粘贴多个代码，用空格、逗号或换行分隔</span></header>
      <form><fieldset><div class="ov-slots"></div><datalist id="ov-list"></datalist>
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
          <div class="ov-scroll"><svg tabindex="0" role="img" aria-label="走势叠加图，使用左右方向键逐期查看"></svg></div>
          <div class="ov-sub"><h3>两两对比 <small class="ov-count"></small></h3>
            <div class="ov-pages" hidden><button type="button" class="secondary-button" id="ov-prev">上一页</button>
              <button type="button" class="secondary-button" id="ov-next">下一页</button></div>
            <label>重合容差 <select id="ov-tolerance">${[0.5,1,2,3,5].map(n=>`<option value="${n}" ${n===1?'selected':''}>${n} 个百分点</option>`).join('')}</select></label>
          </div>
          <div class="ov-scroll"><table><thead><tr><th>标的组合</th><th>重合度</th><th>涨跌相关性</th><th>期末差值</th><th>平均绝对偏离</th><th>最大绝对偏离及日期</th></tr></thead><tbody></tbody></table></div>
          <p>差值与偏离均以百分点计，期末差值为前者减后者。重合度为除起点外，两条线相差不超过容差的期数占比。</p>
          <details><summary>计算口径与行情来源</summary>
            <p>各标的以首个共同交易期的均线或收盘价为 0%，按原币计算，不含汇率和分红。相关性为共同交易期间相邻两期涨跌幅的皮尔逊相关系数，波动不足时显示横线。</p>
            <p>取近一年日线，按各市场本地交易日先算简单移动平均，再取共同日期。周线按周一分组，用当周已有行情合成。均线预热或上市较晚会缩短区间。行情可能含未收盘时段，跨市场收盘时点不同。</p>
            <p>K 线按标的配色，空心表示收涨或平盘，实心表示收跌。开高低收沿用来源行情，除权与拆股可能影响比较。</p>
            <p class="ov-sources"></p>
          </details>
        </div>
      </div>`;
    slot('SPY');slot('QQQ');slots();suggest();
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
    };
    get('#ov-prev').onclick=()=>{page--;table();};
    get('#ov-next').onclick=()=>{page++;table();};
    get('#ov-add').onclick=()=>{const input=slot();edit();input.focus();};
    get('#ov-edit').onclick=()=>fold(!get('.ov-slots').hidden);
    get('#ov-ma').onchange=draw;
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
    run();
  }
  window.MarketOverlay={open};
})();
