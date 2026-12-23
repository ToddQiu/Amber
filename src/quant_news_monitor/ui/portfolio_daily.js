/* Per-book daily securities P&L. Amounts sum, returns chain over aligned sessions. */
(function () {
  'use strict';
  const pad = n => String(n).padStart(2, '0');
  const valid = Number.isFinite;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  }[c]));
  const tone = v => v > 0 ? 'gain' : v < 0 ? 'loss' : '';
  const format = (v, rate=false) => !valid(v) ? '—' :
    v.toLocaleString('zh-CN', {minimumFractionDigits:2, maximumFractionDigits:2, signDisplay:'exceptZero'}) + (rate ? '%' : '');
  const usable = row => row.state === 'ok' || row.state === 'partial';
  function summarize(rows) {
    const days = rows.filter(usable);
    const valued = days.filter(d => valid(d.amount));
    const compound = key => days.length && days.every(d => valid(d[key]))
      ? (days.reduce((total,d) => total * (1 + d[key]/100), 1) - 1) * 100 : null;
    const parts = {};
    for (const day of valued) {
      for (const [key, change] of Object.entries(day.parts)) parts[key] = (parts[key] || 0) + change;
    }
    return {
      amount:valued.length ? valued.reduce((sum,d) => sum+d.amount, 0) : null,
      rate:compound('rate'), benchmark:compound('benchmark'), parts,
      count:days.length, partial:days.filter(d => d.state === 'partial').length,
      gains:valued.filter(d => d.amount>0).length, losses:valued.filter(d => d.amount<0).length,
      gaps:[...new Set(days.flatMap(d => d.gaps || []))],
      from:days[0]?.date, to:days.at(-1)?.date,
    };
  }

  function mount(root, getBook, yearControl, request) {
    let packet, active=false, sequence=0, key='', selected='', month, start, end, error='';
    let mode='day', chart='calendar', rate=false, simulate=false, timer;
    const button = (action,value,label,chosen,disabled=false) =>
      `<button type="button" data-dp-${action}="${esc(value)}" ${chosen == null ? '' : `aria-pressed="${chosen}"`} ${disabled?'disabled':''}>${label}</button>`;
    const group = (name,action,values,value) =>
      `<div class="dp-group" role="group" aria-label="${name}">${values.map(([v,label])=>button(action,v,label,value===v)).join('')}</div>`;
    const metric = row => rate ? row.rate : row.amount;
    const today = () => new Date(Date.now()+8*3600000).toISOString().slice(0,10);
    const year = () => Number(yearControl.value);
    const currentMonth = () => year()===Number(today().slice(0,4)) ? Number(today().slice(5,7)) : 12;
    const monthKey = () => year()+'-'+pad(month);
    const monthly = () => Array.from({length:12},(_,i) => {
      const id = year()+'-'+pad(i+1);
      const rows = packet.days.filter(d=>d.date.startsWith(id));
      const totals = summarize(rows);
      return {...totals,date:id,label:(i+1)+'月',state:totals.partial?'partial':totals.count?'ok':'empty'};
    });
    function cell(row,label,bar=false,max=1) {
      const amount = metric(row);
      const text = valid(amount) ? format(amount,rate) : ({
        closed:'休', pending:'待收盘', partial:'缺项', ok:'—', empty:''
      }[row.state] || '');
      const title = row.date+' '+text+(row.state==='partial'?' · 数据不全':'');
      const attrs = `data-dp-pick="${row.date}" aria-label="${title}" title="${title}" aria-pressed="${selected===row.date}"`;
      const tag = usable(row) ? 'button' : 'div';
      const style = `${tone(amount)} ${row.state} ${row.date===packet.today?'today':''}`;
      const body = bar
        ? `<span class="dp-track"><i style="height:${valid(amount)?Math.abs(amount)/max*48:0}%"></i></span><small>${label}</small>`
        : `<small>${label}</small><b>${text}${row.state==='partial'&&valid(amount)?'*':''}</b>`;
      return `<${tag} class="dp-cell ${style}" ${tag==='button'?'type="button" '+attrs:`title="${title}"`}>${body}</${tag}>`;
    }
    function calendar(rows) {
      const first = new Date(Date.UTC(year(),month-1,1)).getUTCDay();
      const last = new Date(Date.UTC(year(),month,0)).getUTCDate();
      const entries = new Map(rows.map(row=>[row.date,row]));
      const cells = Array.from({length:Math.ceil((first+last)/7)*7},(_,i) => {
        const day=i-first+1;
        if(day<1 || day>last) return `<span class="dp-other">${pad(new Date(Date.UTC(year(),month-1,day)).getUTCDate())}</span>`;
        const date=monthKey()+'-'+pad(day);
        return cell(entries.get(date)||{date,state:'empty'},pad(day));
      });
      return `<div class="dp-grid">${[...'日一二三四五六'].map(s=>`<span>${s}</span>`).join('')}${cells.join('')}</div>`;
    }
    function bars(rows) {
      const values = rows.filter(usable);
      if (!values.length) return '<p class="dp-empty">所选时段没有可计算的交易日</p>';
      const max=Math.max(...values.map(d=>Math.abs(metric(d)||0)))||1;
      return `<div class="dp-bars" aria-label="盈亏柱状图">${values.map(d=>cell(d,d.label||d.date.slice(mode==='day'?8:5),true,max)).join('')}</div>`;
    }
    function detail(item) {
      if(!item) return '';
      const ranked=Object.entries(item.parts||{}).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1]));
      return `<section class="dp-detail"><header><strong>${item.date} · 盈亏贡献</strong><b class="${tone(item.amount)}">${format(item.amount)}</b></header>
        ${item.gaps?.length?`<p class="dp-warn">缺少可比数据 · ${esc(item.gaps.join('、'))}</p>`:''}
        <div class="dp-list">${ranked.map(([id,v])=>`<div title="${esc(id)}"><span>${esc(packet.names[id]||id)}</span><b class="${tone(v)}">${format(v)}</b></div>`).join('')}</div></section>`;
    }
    function render() {
      if (!active) return;
      const oldFocus = root.contains(document.activeElement) ? document.activeElement : null;
      const action = oldFocus?.getAttributeNames().find(s=>s.startsWith('data-dp-'));
      const options = group('收益周期','mode',[['day','日收益'],['month','月收益'],['year','年收益'],['range','阶段收益']],mode);
      const controls = group('显示数值','metric',[['amount','金额'],['rate','收益率']],rate?'rate':'amount');
      const source = `<select data-dp-source aria-label="盈亏计算依据"><option value="book">按持仓记录估算</option><option value="sim" ${simulate?'selected':''}>当前持仓模拟</option></select>`;
      const header = `<div class="dp-toolbar">${options}<div>${source}${controls}</div></div>`;
      if (!packet) {
        root.innerHTML = header + `<p class="dp-empty" role="status">${error?esc(error)+' '+button('retry','1','重试'):'正在核对交易记录和日线…'}</p>`;
        return;
      }
      const daily = mode==='day', range = mode==='range';
      const rows = packet.days.filter(d=>daily ? d.date.startsWith(monthKey()) : !range || (d.date>=start && d.date<=end));
      const totals = summarize(rows);
      const items = daily||range ? rows : monthly();
      const chosen = items.find(d=>d.date===selected&&usable(d)) || items.filter(usable).at(-1);
      selected = chosen?.date || '';
      const period = daily ? month+'月' : range?'阶段':year()+'年';
      const switcher = daily||mode==='month' ? group('图表类型','chart',[['calendar','日历图'],['bar','柱状图']],chart)
        : `<strong>${range?'阶段内每日盈亏':year()+' 年 · 各月盈亏'}</strong>`;
      const dates = daily ? `<div class="dp-dates">${button('step','-1','‹',null,month===1&&year()===2000)}
        <input aria-label="选择月份" data-dp-month type="month" min="2000-01" max="${today().slice(0,7)}" value="${monthKey()}">
        ${button('step','1','›',null,monthKey()>=today().slice(0,7))}</div>` :
        range ? `<div class="dp-dates"><input aria-label="阶段开始" data-dp-start type="date" min="${year()}-01-01" max="${end}" value="${start}"> 至
          <input aria-label="阶段结束" data-dp-end type="date" min="${start}" max="${year()}-${year()===Number(today().slice(0,4))?today().slice(5):'12-31'}" value="${end}"></div>`
        : `<span>${year()} 年</span>`;
      const picture = chart==='bar'||mode==='year'||range ? bars(items)
        : daily ? calendar(rows) : `<div class="dp-grid months">${items.map(d=>cell(d,d.label)).join('')}</div>`;
      const index = ({'CN:000001.SS':'上证指数','US:SPY':'SPY','HK:2800.HK':'盈富基金','KR:069500.KS':'KODEX 200'})[packet.benchmark]||packet.benchmark;
      const value = metric(totals);
      const message = error || (packet.busy ? '正在更新收盘行情…' :
        !totals.count ? (rows.some(d=>d.state==='pending')?'等待收盘':simulate?'没有可用的持仓日线':'这段时间没有可还原的持仓，可切换到「当前持仓模拟」') :
        totals.partial ? `* ${totals.partial} 个交易日有缺项，仅汇总已知金额，未计算全组合收益率` : '');
      root.innerHTML = header + `<div class="dp-layout"><div class="dp-chart">
        <div class="dp-sub">${switcher}${dates}</div>${picture}
        <div class="dp-footer"><span>${period}${totals.partial?'已知':'累计'}收益 <b class="${tone(value)}">${format(value,rate)}</b></span>
        ${index?`<span>${esc(index)} <b class="${tone(totals.benchmark)}">${format(totals.benchmark,true)}</b></span>`:''}</div></div>
        <aside><div class="dp-sub"><strong>${simulate?'当前持仓模拟':'持仓盈亏估算'} · ${esc(packet.base)}</strong><span>${totals.count} 个交易日</span></div>
        <div class="dp-stats"><div><small>${period}${totals.partial?'已知':'累计'}盈亏</small><strong class="${tone(totals.amount)}">${format(totals.amount)}</strong></div>
        <div><small>累计收益率</small><strong class="${tone(totals.rate)}">${format(totals.rate,true)}</strong></div></div>
        <p class="dp-count"><span class="gain">盈利 ${totals.gains} 天</span><span class="loss">亏损 ${totals.losses} 天</span>${totals.from?totals.from.slice(5)+' 至 '+totals.to.slice(5):''}</p>
        ${message?`<p role="status" class="dp-warn">${esc(message)}</p>`:''}
        ${packet.notes.map(note=>`<p class="dp-warn">${esc(note)}</p>`).join('')}
        ${packet.excluded?.length?`<div class="dp-excluded"><strong>未计入的持仓</strong>${packet.excluded.map(e=>`<p class="dp-warn">${esc(e.name)} · ${esc({no_opening_record:'缺期初记录',quantity_mismatch:'数量不符',invalid_flow:'流水异常',calendar_unavailable:'日历不可用'}[e.reason]||e.reason)}（${esc(e.detail)}）</p>`).join('')}</div>`:''}
        ${detail(chosen)}</aside></div>
        <details class="dp-method" ${root.querySelector('details[open]')?'open':''}><summary>计算口径与来源 · ${packet.observed_at?'行情采集 '+esc(new Date(packet.observed_at).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'}))+' 北京时间':'等待年度行情'}</summary>
        <p>${simulate?'以当前数量模拟往日价差，不代表当时实际持仓，不计成交与股息。':'从期初登记日收盘或实际建仓起，按各市场交易日计算。每日盈亏为收盘市值减前收市值，减买入、加卖出、扣记录费用、加当日到账净股息。'}
        使用 Yahoo Finance 日线收盘价与基金净值，逆回购仅计本金。按当前参考汇率折算，不含现金及汇兑损益。日收益率按前收证券市值加当日买入额计算，区间按日复合。基准取对应交易日收盘涨跌。休为休市，空白表示无持仓记录或日期未到，缺项包括行情、拆股、费用或汇率无法核对。</p></details>`;
      if(action) [...root.querySelectorAll('['+action+']')].find(el=>el.getAttribute(action)===oldFocus.getAttribute(action))?.focus({preventScroll:true});
    }

    async function refresh(reset=false) {
      clearTimeout(timer);
      const ticket=++sequence, book=getBook(), next=book+'|'+year();
      if (next!==key || reset) {
        if (key.split('|')[0]!==String(book)) simulate=false;
        key=next; selected=''; packet=null; error=''; month=currentMonth();
        start=year()+'-01-01'; end=year()===Number(today().slice(0,4))?today():year()+'-12-31';
        root.replaceChildren();
      }
      if(!active) return;
      if(!packet) render();
      try {
        const data = await request('/api/portfolio/research?daily=1&year='+year()+'&simulate='+Number(simulate));
        if(ticket!==sequence || book!==getBook()) return;
        if(data.portfolio_id!==book || data.year!==year() || data.simulated!==simulate) throw Error('组合或年份已变化，请重新加载');
        packet=data; error='';
      } catch(e) {
        if(ticket!==sequence) return;
        error=(packet?'本轮更新失败，保留上次结果。':'读取失败。')+e.message;
      }
      render();
      if(active) timer=setTimeout(refresh,packet?.busy?2500:60000);
    }
    function setMonth(value) {
      if(value<'2000-01'||value>today().slice(0,7)) return;
      const [y,m]=value.split('-');
      if(Number(y)!==year()){
        yearControl.value=y;
        yearControl.dispatchEvent(new Event('change'));
      }
      month=Number(m);selected='';render();
    }
    root.addEventListener('change',e=>{
      const {dataset:d,value:v}=e.target;
      if(!v||!e.target.validity.valid) return render();
      if('dpSource' in d){simulate=v==='sim';packet=null;selected='';error='';refresh();return;}
      if('dpMonth' in d) return setMonth(v);
      if('dpStart' in d) start=v;
      if('dpEnd' in d) end=v;
      selected='';render();
    });
    root.addEventListener('click',e=>{
      const b=e.target.closest('button');
      if(!b) return;
      const d=b.dataset;
      if(d.dpRetry) return refresh();
      if(d.dpMetric) rate=d.dpMetric==='rate';
      if(d.dpMode){mode=d.dpMode;selected='';}
      if(d.dpChart) chart=d.dpChart;
      if(d.dpPick) selected=d.dpPick;
      if(d.dpStep) return setMonth(new Date(Date.UTC(year(),month-1+Number(d.dpStep),1)).toISOString().slice(0,7));
      render();
    });
    return {
      show(open){active=open;if(open)refresh();else{clearTimeout(timer);sequence++;}},
      refresh,
    };
  }
  if (typeof module !== 'undefined') module.exports={summarize};
  else window.STockDailyPnl={mount};
})();
