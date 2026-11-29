let marketMoodData = null;
let marketMoodPending = false;

function renderCnnGauge(data) {
  const gauge = document.getElementById('cnn-gauge');
  if (!gauge) return;
  const sectors = document.getElementById('cnn-gauge-sectors');
  const point = (radius, value) => {
    const angle = Math.PI * value / 100;
    return [100 - radius * Math.cos(angle), 98 - radius * Math.sin(angle)];
  };
  const boundaries = [0, 25, 45, 55, 75, 100];
  if (!sectors.children.length) {
    for (let i = 0; i < 5; i++) {
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('d', `M${point(86,boundaries[i])} A86 86 0 0 1 ${point(86,boundaries[i+1])} L${point(62,boundaries[i+1])} A62 62 0 0 0 ${point(62,boundaries[i])} Z`);
      sectors.append(path);
    }
    for (const value of [0, 25, 50, 75, 100]) {
      const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
      const [x,y] = point(52,value);
      text.setAttribute('x', x); text.setAttribute('y', y+3); text.setAttribute('text-anchor','middle');
      text.textContent = value;
      document.getElementById('cnn-gauge-ticks').append(text);
    }
  }
  const cnn = data?.cnn;
  const valid = Number.isFinite(cnn?.score) && cnn.score >= 0 && cnn.score <= 100;
  const sourceDate = cnn?.source_time ? new Date(cnn.source_time) : null;
  const date = sourceDate && Number.isFinite(sourceDate.getTime()) ? sourceDate.toLocaleDateString('zh-CN', {timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit'}) : '—';
  const band = valid ? Math.min(4,boundaries.slice(1).filter(n=>cnn.score >= n).length) : -1;
  [...sectors.children].forEach((node,index)=>{node.dataset.active = String(index === band);});
  gauge.dataset.tone = band < 0 ? 'neutral' : band < 2 ? 'fear' : band > 2 ? 'greed' : 'neutral';
  document.getElementById('cnn-gauge-needle').toggleAttribute('hidden', !valid);
  document.getElementById('cnn-gauge-needle').setAttribute('transform', `rotate(${valid ? cnn.score*1.8 : 0} 100 98)`);
  document.getElementById('cnn-gauge-value').textContent = valid ? Math.round(cnn.score) : '—';
  document.getElementById('cnn-gauge-rating').textContent = valid ? `${cnn.rating}${cnn.stale ? ' · 已过期' : data.error ? ' · 上次值' : ''}` : data?.refreshing ? '正在采集' : '暂无日频数据';
  document.getElementById('cnn-gauge-date').textContent = valid ? `日频 · ${date} 北京时间` : '点击查看来源与分项';
  gauge.setAttribute('aria-label', valid ? `CNN恐惧与贪婪指数 ${cnn.score.toFixed(2)}，${cnn.rating}，来源日期${date}北京时间，点击查看依据` : 'CNN暂无日频数据，点击查看依据');
  gauge.title = gauge.getAttribute('aria-label');
}

function renderDailySentiment(data) {
  renderCnnGauge(data);
  const container = document.getElementById('daily-sentiment');
  if (!container) return;
  const opened = new Set([...container.querySelectorAll('details[open]')].map(node => node.id));
  container.replaceChildren();
  const el = (tag, text, parent = container, css = '') => {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = css;
    parent.append(node);
    return node;
  };
  const date = value => value ? new Date(value).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai', hour12:false}) : '—';
  const num = value => Number.isFinite(value) ? value.toFixed(2) : '—';
  el('h3', '网页日频情绪');
  const cnn = data?.cnn;
  if (cnn) {
    el('p', `CNN 恐惧与贪婪 ${num(cnn.score)} / 100 · ${cnn.rating}`, container, 'daily-reading');
    el('p', `前收 ${num(cnn.previous_close)} · 一周前 ${num(cnn.previous_1_week)} · 一月前 ${num(cnn.previous_1_month)}`);
    el('p', `来源时间 ${date(cnn.source_time)} · 采集 ${date(cnn.captured_at)}（北京时间）`, container, 'daily-meta');
    if (cnn.stale) el('p', '来源超过4天未更新，请结合日期使用。');
    const details = el('details', '');
    details.id = 'daily-parts'; details.open = opened.has(details.id);
    el('summary', '七个分项 · 查看依据', details);
    for (const part of cnn.parts || []) {
      const row = el('div', '', details, 'daily-component');
      el('strong', `${part.name} · ${num(part.score)} / 100 · ${part.rating}`, row);
      el('p', part.description, row);
      el('p', `分项时间 ${date(part.source_time)}`, row, 'daily-meta');
      if (Number.isFinite(part.raw_value)) el('p', `原值 ${num(part.raw_value)} ${part.unit} · ${date(part.raw_time)}`, row, 'daily-meta');
    }
    const history = el('details', '');
    history.id = 'daily-history'; history.open = opened.has(history.id);
    el('summary', `采集记录 · 最近 ${data.history?.length || 0} 次`, history);
    for (const row of data.history || []) el('p', `${date(row.captured_at)} · ${num(row.score)} · 来源 ${date(row.source_time)}`, history, 'daily-meta');
  } else {
    el('p', data?.refreshing ? 'CNN 正在采集，完成后自动显示。' : 'CNN 暂无有效采集值。');
  }
  if (data?.error) el('p', data.error);
  const source = el('a', 'CNN 原始页面');
  source.href = 'https://edition.cnn.com/markets/fear-and-greed';
  source.target = '_blank'; source.rel = 'noopener noreferrer';
  el('p', data?.schedule || '每日北京时间07:15采集。', container, 'daily-meta');
  el('p', data?.method || 'CNN总分仅计一次，七分项不额外计权。', container, 'daily-meta');
  if (data?.model) {
    el('p', data.model.status === 'trial' ? '顶部：CNN 20% + 原情绪 80% · 参考权重试运行' : 'CNN本次未计入；顶部沿用原模型或等待有效行情。');
    el('p', `分档阈值：${data.model.thresholds.join(' / ')}。历史检验未证明正向预测能力。`, container, 'daily-meta');
  }
  const smart = data?.smart_money?.data;
  el('p', smart ? `Smart Money Confidence：${smart.smart.toFixed(1)}% · ${smart.date} · 日频${smart.stale ? ' · 已过期' : ''}；在市场监测 → SentimenTrader 查看曲线。` : `Smart Money Confidence：${data?.smart_money?.message || '等待公开日频数据。'}`, container, 'daily-meta');
}

function renderMarketMood(data) {
  const bar = document.querySelector('.market-mood');
  if (!bar) return;
  const valid = Number.isFinite(data.score) && data.score >= 0 && data.score <= 100;
  const text = valid ? data.score.toFixed(1) : '—';
  const status = valid ? `${data.label} · ${data.coverage}/${data.total || 4}` : data.refreshing ? '计算中' : data.label;
  bar.querySelector('.market-mood-label').textContent = data.mode === 'offhours' ? '休市情绪' : '综合市场情绪';
  bar.querySelector('.market-mood-value').textContent = text;
  bar.querySelector('.market-mood-status').textContent = status;
  bar.querySelector('.market-mood-pointer').hidden = !valid;
  bar.style.setProperty('--mood-score', `${valid ? data.score : 50}%`);
  const thresholds = data.cnn_blend?.thresholds || [20,40,60,80];
  bar.dataset.tone = valid && data.score < thresholds[1] ? 'bear' : valid && data.score >= thresholds[2] ? 'bull' : 'neutral';
  const summary = `${text} / 100 · ${status} · ${data.basis || '暂无行情'}`;
  bar.title = `${summary}，点击查看依据`;
  bar.setAttribute('aria-label', `${data.mode === 'offhours' ? '休市情绪' : '综合市场情绪'} ${summary}，点击查看依据`);
  bar.querySelector('.market-mood-scale span:nth-child(2)').textContent = data.mode === 'offhours' ? '休市参考' : data.basis === '收盘参考' ? '收盘参考' : '中性';
  document.getElementById('market-mood-summary').textContent = summary;
  document.getElementById('market-mood-method').textContent = data.method || '';
  document.getElementById('market-mood-title').textContent = data.mode === 'offhours' ? '休市情绪' : '综合市场情绪';
  renderDailySentiment({...data.daily_sentiment, model:data.cnn_blend});
  const container = document.getElementById('market-mood-components');
  container.replaceChildren();
  for (const row of data.components || []) {
    const p = document.createElement('p');
    const change = Number.isFinite(row.change_pct) ? ` · ${data.mode === 'offhours' ? '24h' : '涨跌'} ${row.change_pct > 0 ? '+' : ''}${row.change_pct.toFixed(2)}%` : '';
    const score = Number.isFinite(row.score) ? `${row.score.toFixed(1)}分 · 权重 ${row.weight}%${change}` : '未计入';
    const stamp = row.quote_time ? new Date(row.quote_time).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai', hour12:false}) + ' 北京时间' : '暂无报价时间';
    p.textContent = `${row.market_name} · ${row.name} (${row.symbol})\n${score} · ${row.status}\n${row.source || '来源暂不可用'} · ${stamp}${row.factors ? '\n' + row.factors : ''}`;
    container.append(p);
  }
  for (const article of data.articles || []) {
    const p = document.createElement('p');
    const title = document.createElement('a');
    title.textContent = article.title;
    try {
      const url = new URL(article.url);
      if (['https:', 'http:'].includes(url.protocol)) { title.href=url.href; title.target='_blank'; title.rel='noopener noreferrer'; }
    } catch (_) {}
    p.append(title, document.createTextNode(`\n${article.source} · ${article.judgment} · ${article.reason}\n${new Date(article.published_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})} 北京时间`));
    container.append(p);
  }
  if (data.stock_reference) {
    const p = document.createElement('p');
    p.textContent = `股票收盘参考：${Number.isFinite(data.stock_reference.score) ? data.stock_reference.score.toFixed(1) : '—'} / 100 · ${data.stock_reference.coverage}/4市场`;
    container.append(p);
  }
  if (data.news_sources?.length) {
    const p = document.createElement('p');
    p.textContent = '新闻采集：' + data.news_sources.map(row => `${row.source} ${row.status === 'connected' ? row.count + '条' : '暂不可用'}`).join(' · ');
    container.append(p);
  }
  if (data.archive_status) {
    const p = document.createElement('p');
    p.textContent = data.archive_status === 'recording' ? '已按实际采集时点留档，用于后续样本外检验。' : data.archive_status === 'error' ? '回测留档异常，本次分数仍可查看。' : '等待首次情绪留档。';
    container.append(p);
  }
}

async function refreshMarketMood() {
  if (marketMoodPending) return;
  marketMoodPending = true;
  try {
    marketMoodData = await api('/api/market-mood');
    renderMarketMood(marketMoodData);
  } catch (_) {
    renderMarketMood({...marketMoodData, score:null, label:'连接中断', refreshing:false, basis:'等待重新连接', cnn_blend:null, daily_sentiment:{...marketMoodData?.daily_sentiment,error:'工作台连接中断，显示上次采集值。'}, components:(marketMoodData?.components || []).map(row=>({...row, score:null, weight:0, status:'连接中断，等待更新'}))});
  } finally {
    marketMoodPending = false;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const bar = document.querySelector('.market-mood');
  const dialog = document.getElementById('market-mood-dialog');
  renderCnnGauge(null);
  document.getElementById('cnn-gauge')?.addEventListener('click', () => {
    if (!dialog.open) dialog.showModal();
    document.getElementById('daily-sentiment')?.scrollIntoView({block:'nearest'});
  });
  bar.addEventListener('click', () => { if (!dialog.open) dialog.showModal(); });
  bar.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); bar.click(); }
  });
  document.getElementById('market-mood-close').addEventListener('click', () => dialog.close());
});
