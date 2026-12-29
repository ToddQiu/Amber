async function toggleAssetAlerts(enabled) {
  const toggle = document.getElementById("asset-alert-toggle");
  try {
    const result = await api("/api/assets/notifications", {
      method: "POST",
      body: { enabled },
    });
    state.assetAlertsEnabled = Boolean(result.enabled);
    toggle.checked = state.assetAlertsEnabled;
  } catch (error) {
    toggle.checked = !enabled;
    showToast(error.message, "error");
  }
}

async function testAssetAlerts() {
  const button = document.getElementById("asset-alert-test-button");
  const original = button.textContent;
  button.disabled = true;
  try {
    await api("/api/assets/alert-test", { method: "POST", body: {} });
    button.textContent = "✓";
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    window.setTimeout(() => {
      button.textContent = original;
      button.disabled = false;
    }, 1200);
  }
}

function renderAssets(data) {
  if (state.assets === data) return;
  state.assets = data;
  const runtime = data.runtime || {};
  const errors = runtime.errors || [];
  const updating = Boolean(runtime.refresh_in_progress);
  const caption = document.getElementById("asset-update-caption");
  caption.textContent = runtime.last_updated_at
    ? `黄金/BTC ${intervalLabel(runtime.price_interval_seconds)} · 原油 ${intervalLabel(runtime.oil_tick_interval_seconds || runtime.oil_price_interval_seconds, 60)} · 美债 1 分钟 · RSS ${intervalLabel(runtime.news_interval_seconds, 15)} · 搜索 ${intervalLabel(runtime.search_interval_seconds,60)} · 更新于 ${formatDate(runtime.last_updated_at, true)}`
    : updating ? "正在连接行情" : "等待首次行情";
  const liveDot = document.getElementById("asset-live-dot");
  liveDot.className = runtime.restored_from_cache || runtime.disconnected ? "warning" : updating ? "running" : errors.length ? "warning" : "";
  document.getElementById("asset-live-text").textContent = runtime.disconnected ? "连接中断 · 自动重试中" : updating
    ? "正在更新"
    : runtime.restored_from_cache ? "上次行情快照 · 待确认" : errors.length ? `${errors.length} 项数据警告` : "实时监控中";
  document.getElementById("asset-news-sync").textContent = runtime.news_updated_at
    ? `新闻同步 ${formatDate(runtime.news_updated_at, true)} · ${Number(runtime.news_channel_count || 0)} 渠道`
    : "新闻等待同步";
  state.assetAlertsEnabled = Boolean(runtime.system_notifications_enabled);
  const alertToggle = document.getElementById("asset-alert-toggle");
  alertToggle.checked = state.assetAlertsEnabled;
  alertToggle.disabled = !runtime.system_notifications_available;
  document.getElementById("asset-alert-test-button").disabled = !runtime.system_notifications_available;
  document.getElementById("probability-method").textContent = `${runtime.probability_method || "多因子研究信号"}；不代表真实命中率，也不构成投资建议。`;
  updateAssetRefreshButton(updating);
  const history = data.assets || [], current = data.current_quotes || {};
  const items = [...history,...Object.values(current).filter(q=>!history.some(row=>row.key===q.key))];
  if (!items.some(row => row.key === "OIL")) items.push({key:"OIL",name:"WTI 原油"});
  if (data.treasury_reference && !items.some(row => row.key === "US5Y")) items.push({key:"US5Y",name:ASSET_NAMES.US5Y});
  renderAssetPriceCards(items, runtime, current, data.oil_reference, data.treasury_reference);
  renderProbabilityTable(data.probabilities || []);
  renderFreshnessStatus();
  renderAssetOutlooks(data.outlooks || []);
  renderAssetNewsColumns(data.news || []);
}

function recentAssetQuote(quote) {
  if (!quote || quote.restored_from_cache || quote.delayed || (quote.quote_status && quote.quote_status !== "live") ||
      !Number.isFinite(quote.price) || quote.price <= 0) return null;
  const age = Date.now() - Date.parse(quote?.price_time || "");
  return age >= 0 && age <= 120000 ? quote : null;
}

function assetReferenceQuote(quote) {
  if (!quote || !["OIL", "US5Y"].includes(quote.key) || quote.restored_from_cache) return null;
  const age = Date.now() - Date.parse(quote.price_time || "");
  const maxAge = quote.quote_status === "closed" ? 72 * 3600000 : quote.quote_status === "delayed" ? 1800000 : 0;
  return maxAge && age >= 0 && age <= maxAge && typeof quote.price === "number" && Number.isFinite(quote.price) ? quote : null;
}

function displayAssetQuote(key, item, current, oilReference, treasuryReference) {
  const direct = recentAssetQuote(current?.[key]);
  if (direct) return {quote:direct, status:"实时"};
  const reference = key === "OIL" && recentAssetQuote(oilReference);
  if (reference) return {quote:reference, status:"实时参考", reference};
  const history = assetReferenceQuote(item);
  const previous = current?.US5Y;
  if (key === "US5Y" && !treasuryReference && previous?.quote_status === "live" && !previous.delayed &&
      previous.source === "CNBC / Tradeweb") {
    treasuryReference = {...previous, quote_status:"last"};
  }
  if (key === "US5Y" && treasuryReference?.key === key && !treasuryReference.restored_from_cache &&
      ["reference","streaming_reference","last"].includes(treasuryReference.quote_status) &&
      Number.isFinite(treasuryReference.price) && treasuryReference.price > 0) {
    const stamp = Date.parse(treasuryReference.price_time), age = Date.now() - stamp;
    const last = treasuryReference.quote_status === "last";
    const maxAge = last && treasuryReference.source === "CNBC / Tradeweb" ? 12 * 3600000 : 1800000;
    if (age >= 0 && age <= maxAge && (!history || stamp >= Date.parse(history.price_time))) {
      const status = last || age > 120000 ? "上次报价" : treasuryReference.quote_status === "streaming_reference" ? "实时参考" : "参考";
      return {quote:treasuryReference, status};
    }
  }
  return {quote:history, status:history?.quote_status === "closed" ? "休市参考" : history ? "延迟参考" : "实时源缺失"};
}

function renderAssetPriceCards(items, runtime = {}, current = {}, oilReference = null, treasuryReference = null) {
  const containers = {
    GOLD: document.getElementById("asset-price-gold"),
    BTC: document.getElementById("asset-price-btc"),
    OIL: document.getElementById("asset-price-oil"),
    US5Y: document.getElementById("asset-price-us5y"),
  };
  Object.values(containers).forEach((container) => container.replaceChildren());
  items.forEach((item) => {
    const container = containers[item.key];
    if (!container) return;
    const card = el("article", `asset-price-card asset-${item.key.toLowerCase()}`);
    const header = el("div", "asset-card-header");
    const identity = el("div", "asset-identity");
    const chartContexts = {
      GOLD: ["黄金期货 · COMEX", "COMEX 黄金期货参考 K 线，不是上方的 XAU/USD 现货报价。"],
      BTC: ["Bitcoin · BTC/USD", "BTC/USD 现货；分钟 K 来自 Coinbase，日 / 周 K 来自 Yahoo 公开参考。"],
      OIL: ["WTI 原油期货", "WTI 连续期货参考 K 线，具体交割月份以来源为准。"],
      US5Y: ["五年期美债收益率", "Cboe 五年期收益率指标，单位 %；不是债券价格。"],
    };
    const chartContext = chartContexts[item.key];
    const nameRow = el("div", "asset-name-row");
    nameRow.append(el("strong", "", item.name));
    if (chartContext) nameRow.append(minuteChartButton({market:"ASSET", symbol:item.key, name:chartContext[0], currency:item.key === "US5Y" ? "%" : "USD", chartBrief:chartContext[1]}));
    const {quote:live, status:quoteState, reference} = displayAssetQuote(item.key, item, current, oilReference, treasuryReference);
    identity.append(nameRow, el("small", "", item.key === "OIL" ?
      (reference ? `${reference.name} · ${reference.source}` : live?.symbol?.endsWith(":USOIL") ? `CFD · ${live.source}` : "NYMEX WTI 近月期货 · USD/桶") :
      item.key === "US5Y" && live?.source ? "5年期收益率 · " + live.source :
      [item.subtitle, item.symbol].filter(Boolean).join(" · ")));
    const source = el("a", "asset-quote-time", live ? formatDate(live.price_time, true) : "—");
    if (live?.source_url || item.source_url) source.href = live?.source_url || item.source_url;
    source.target = "_blank";
    source.rel = "noopener noreferrer";
    source.title = live ? live.source : [quoteState, item.contract_name, item.quote_note].filter(Boolean).join(" · ");
    source.setAttribute("aria-label", `${item.name} · ${source.title}`);
    header.append(identity);

    const quote = el("div", "asset-quote-row");
    const price = el("div", "asset-current-price");
    price.append(el("strong", "", live ? formatAssetPrice(live) : "—"), el("span", "", live?.unit || item.unit || (item.key === "OIL" ? "USD/桶" : item.currency || "USD")));
    const yieldQuote = item.key === "US5Y";
    const changeValue = yieldQuote ? live?.change_bps : live?.change_pct ?? live?.change_24h;
    const change = el("div", `asset-change ${changeValue == null ? "neutral" : Number(changeValue) >= 0 ? "positive" : "negative"}`);
    const changeText = changeValue == null ? "—" : yieldQuote ? `${Number(changeValue) >= 0 ? "+" : ""}${Number(changeValue).toFixed(2)} bp` : signedPercent(changeValue);
    change.append(el("strong", "", changeText), el("span", "", yieldQuote ? "较前收 · 收益率变化" : live?.change_pct != null ? "较前收" : changeValue != null ? "近24小时" : "涨跌幅"));
    quote.append(price, change);

    const canvas = document.createElement("canvas");
    canvas.className = "asset-sparkline";
    canvas.width = 640;
    canvas.height = 92;
    canvas.setAttribute("aria-label", `${item.name} 近八小时价格走势`);

    const metrics = el("div", "asset-mini-metrics");
    const slow = item.key === "US5Y" || item.key === "OIL";
    const chartTime = item.chart?.at(-1)?.[0];
    const chartAge = Date.now() - chartTime;
    const historical = slow && (item.quote_status !== "delayed" || !(chartAge >= 0 && chartAge <= 1800000));
    if (slow && Number.isFinite(chartTime)) {
      const series = item.key === "US5Y" ? "^FVX" : "WTI 期货";
      const at = formatDate(chartTime, true);
      const caption = `${series} · ${historical ? "历史走势" : "延迟走势"}截至 ${at}`;
      metrics.append(el("small", "asset-series-note", caption));
      canvas.setAttribute("aria-label", caption);
    } else if (slow) {
      metrics.append(el("small", "asset-series-note", "分时走势待更新"));
    }
    if (!slow || (Number.isFinite(chartTime) && assetReferenceQuote(item))) {
      metrics.append(
        assetMetric(historical ? "历史高点" : "24h 高点", formatAssetPrice({ ...item, price: item.high_24h })),
        assetMetric(historical ? "历史低点" : "24h 低点", formatAssetPrice({ ...item, price: item.low_24h })),
      );
    }
    const timing = el("div", "asset-quote-timing");
    timing.append(el("span", "", quoteState ? `报价时间 · ${quoteState}` : "报价时间"), source);
    metrics.append(timing);
    card.append(header, quote, canvas, metrics);
    container.append(card);
    window.requestAnimationFrame(() => drawAssetSparkline(canvas, item.chart || [], Number(item.change_24h) >= 0));
  });
  Object.entries(containers).forEach(([key, container]) => {
    if (!container.children.length) {
      const failed = (runtime.slow_errors?.[key] || []).length;
      const description = failed ? "报价源暂不可用，将按分钟自动重试；新闻独立更新" : "首次连接通常需要几秒钟";
      container.append(emptyState(`${failed ? "暂未获取" : "正在获取"}${ASSET_NAMES[key]}行情`, description));
    }
  });
}

function minuteChartButton(item) {
  const button = el("button", "asset-chart-button");
  button.append(uiIcon("chart-no-axes-combined"), el("span", "", "分时图"));
  button.type = "button";
  button.title = `${item.name || item.shortName} · ${item.instrument_type === "CFD" ? "分时采样" : "1 分钟 K 线"}`;
  button.setAttribute("aria-label", `${item.name || item.shortName}分时图`);
  button.addEventListener("click", () => openPortfolioChart({...item, name:item.name || item.shortName}, "intraday"));
  return button;
}

function assetMetric(label, value) {
  const metric = el("div");
  metric.append(el("span", "", label), el("strong", "", value));
  return metric;
}

function drawAssetSparkline(canvas, points, positive) {
  const context = canvas.getContext("2d");
  if (!context || points.length < 2) return;
  const values = points.map((point) => Number(point[1])).filter(Number.isFinite);
  if (values.length < 2) return;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(0.0001, max - min);
  const padding = 7;
  context.clearRect(0, 0, canvas.width, canvas.height);
  context.strokeStyle = "#dfe4e6";
  context.lineWidth = 1;
  context.beginPath();
  context.moveTo(padding, canvas.height - padding);
  context.lineTo(canvas.width - padding, canvas.height - padding);
  context.stroke();
  context.strokeStyle = positive ? "#b9384c" : "#167459";
  context.lineWidth = 3;
  context.lineJoin = "round";
  context.beginPath();
  values.forEach((value, index) => {
    const x = padding + index / (values.length - 1) * (canvas.width - padding * 2);
    const y = padding + (max - value) / span * (canvas.height - padding * 2);
    if (index === 0) context.moveTo(x, y); else context.lineTo(x, y);
  });
  context.stroke();
}

function renderProbabilityTable(items) {
  const containers = {
    GOLD: document.getElementById("probability-gold"),
    BTC: document.getElementById("probability-btc"),
    OIL: document.getElementById("probability-oil"),
    US5Y: document.getElementById("probability-us5y"),
  };
  Object.values(containers).forEach((container) => container.replaceChildren());
  items.forEach((item) => {
    const container = containers[item.asset];
    if (!container) return;
    const row = el("div", "probability-row");
    const identity = el("div", "probability-identity");
    identity.append(el("strong", "", item.horizon_label), el("span", "", item.horizon));
    if (item.available === false || item.up_probability == null || item.down_probability == null) {
      row.append(identity, el("span", "", "--"), el("span", "", "--"), el("span", "probability-signal neutral", "待确认"));
      row.append(el("div", "probability-unavailable", (item.drivers || []).join("；") || "行情不足，暂不提供研究信号"));
      container.append(row);
      return;
    }
    const up = probabilityCell(item.up_probability, "up");
    const down = probabilityCell(item.down_probability, "down");
    const signalClass = ["偏多", "上行"].includes(item.signal) ? "bullish" : ["偏空", "下行"].includes(item.signal) ? "bearish" : "neutral";
    const signal = el("span", `probability-signal ${signalClass}`, item.signal);
    const confidence = el("div", "probability-confidence");
    confidence.append(el("strong", "", `${Number(item.confidence).toFixed(0)} 点`), el("span", "", `变化 ${Number(item.probability_change) >= 0 ? "+" : ""}${Number(item.probability_change).toFixed(1)}`));
    const drivers = el("div", "probability-drivers");
    (item.drivers || []).forEach((driver) => drivers.append(el("span", "", driver)));
    if (item.basis_note) drivers.append(el("span", "probability-basis", `${item.basis_note} · 报价 ${formatDate(item.quote_time, true)}`));
    row.append(identity, up, down, signal, confidence, drivers);
    container.append(row);
  });
  Object.values(containers).forEach((container) => {
    if (!container.children.length) {
      container.append(emptyState("正在计算研究信号", "行情与新闻到齐后会自动生成"));
    }
  });
}

function probabilityCell(value, direction) {
  const cell = el("div", `probability-cell probability-${direction}`);
  const available = value !== null && value !== undefined && Number.isFinite(Number(value));
  cell.append(el("strong", "", available ? `${Number(value).toFixed(1)} 点` : "--"));
  const track = el("div", "probability-track");
  const fill = el("span");
  fill.style.width = `${available ? clamp(Number(value), 0, 100) : 0}%`;
  track.append(fill);
  cell.append(track);
  return cell;
}

function renderAssetOutlooks(items) {
  const containers = {
    GOLD: document.getElementById("asset-outlook-gold"),
    BTC: document.getElementById("asset-outlook-btc"),
    OIL: document.getElementById("asset-outlook-oil"),
    US5Y: document.getElementById("asset-outlook-us5y"),
  };
  Object.values(containers).forEach((container) => container.replaceChildren());
  items.forEach((item) => {
    const container = containers[item.asset];
    if (!container) return;
    const summary = item.news_summary || {};
    const forecast = item.forecast || {};

    const summarySection = renderOutlookSummary(summary, (summary.key_events || []).slice(0, 2));

    const forecastSection = el("article", "asset-outlook-section");
    const forecastHeader = el("div", "asset-outlook-header");
    const forecastTitle = el("div", "asset-outlook-title");
    forecastTitle.append(el("span", "", "NEXT 24H"), el("strong", "", "未来24小时预测"));
    const signalClass = ["偏多", "上行"].includes(forecast.signal) ? "positive" : ["偏空", "下行"].includes(forecast.signal) ? "negative" : "neutral";
    forecastHeader.append(forecastTitle, el("span", `asset-outlook-state ${signalClass}`, forecast.signal || "震荡"));
    forecastSection.append(forecastHeader, el("p", "asset-outlook-text", forecast.text || "正在生成未来24小时研究信号"));
    if (forecast.basis_note) forecastSection.append(el("p", "asset-quote-note", forecast.basis_note));
    if (forecast.available === false) {
      container.append(summarySection, forecastSection);
      return;
    }
    const forecastMetrics = el("div", "asset-outlook-metrics");
    forecastMetrics.append(
      el("span", "positive", `${item.asset === "US5Y" ? "收益率上行" : "多向"} ${Number(forecast.up_probability ?? 50).toFixed(1)} 点`),
      el("span", "negative", `${item.asset === "US5Y" ? "收益率下行" : "空向"} ${Number(forecast.down_probability ?? 50).toFixed(1)} 点`),
      el("span", "", `信号强度 ${Number(forecast.confidence || 0).toFixed(0)} 点`),
      el("span", "", item.asset === "US5Y" ? `波动 ±${Number(forecast.expected_move_bps || 0).toFixed(2)} bp` : `波动 ±${Number(forecast.expected_move_pct || 0).toFixed(2)}%`),
    );
    const range = el(
      "div",
      "asset-outlook-risk",
      `基准区间 ${formatAssetPrice({ key: item.asset, price: forecast.expected_low })}–${formatAssetPrice({ key: item.asset, price: forecast.expected_high })} ${forecast.currency || "USD"} · ${forecast.risk_text || ""}`,
    );
    forecastSection.append(forecastMetrics, range);
    container.append(summarySection, forecastSection);
  });
  Object.values(containers).forEach((container) => {
    if (!container.children.length) {
      container.append(emptyState("正在生成24小时展望", "行情与新闻到齐后会自动更新"));
    }
  });
}

function renderAssetNewsColumns(items) {
  Object.keys(ASSET_NAMES).forEach((asset) => {
    const assetItems = items.filter((item) => item.asset === asset);
    const channelCount = new Set(assetItems.flatMap((item) => item.channels || [])).size;
    document.getElementById(`asset-news-count-${asset.toLowerCase()}`).textContent = `${assetItems.length} 条 · ${channelCount} 渠道`;
    renderAssetNews(document.getElementById(`asset-news-${asset.toLowerCase()}`), assetItems);
  });
}

function renderAssetNews(container, items) {
  container.replaceChildren();
  if (!items.length) {
    container.append(emptyState("暂无可验证的关联新闻", "新闻服务会按高频周期自动重试"));
    return;
  }
  const fragment = document.createDocumentFragment();
  items.forEach((item) => {
    const row = el("article", "asset-news-row");
    const badge = el("span", `asset-news-badge asset-news-${item.asset.toLowerCase()}`, ASSET_NAMES[item.asset] || item.asset);
    const main = el("div", "asset-news-main");
    const meta = el("div", "asset-news-meta");
    const channelLabel = Number(item.channel_count || 1) > 1
      ? `${Number(item.channel_count)} 渠道`
      : (item.channels || [])[0] || "直接来源";
    const provenance = el("span", "asset-news-provenance", `${item.source || "新闻来源"} · ${channelLabel}`);
    provenance.title = (item.channels || []).join("、");
    meta.append(badge, el("span", "event-badge", assetEventLabels[item.event_type] || "市场消息"), provenance);
    if (item.relevance_reason==="宏观间接关联") meta.append(el("span","event-badge","宏观间接关联"));
    if (Number(item.source_count || 1) > 1) {
      meta.append(el("span", "source-confirmation-badge", `${Number(item.source_count)} 源确认`));
    }
    const headline = el("h3", "", newsTitle(item));
    appendNewsTranslation(headline, item);
    headline.title = item.title || "";
    main.append(meta, instrumentBriefNode({asset:item.asset}), headline, appendNewsTranslation(el("p", "", item.summary || ""), item, "summary"));
    const impact = el("div", "asset-news-impact");
    const impactClass = item.direction === "bullish" ? "positive" : item.direction === "bearish" ? "negative" : "neutral";
    impact.append(el("strong", impactClass, item.probability_eligible===false ? "观察 · 方向待确认" : `${scoreLabel(item.impact_score)} ${formatScore(item.impact_score)}`), el("time", "", formatDate(item.published_at, true)));
    const link = el("a", "text-button asset-news-link", "原文 ↗");
    link.href = item.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.title = `打开 ${item.source || "新闻来源"} 原文`;
    row.append(main, impact, link);
    fragment.append(row);
  });
  container.append(fragment);
}

function renderAssetDisconnect() {
  if (!state.assets) {
    updateAssetRefreshButton(false);
    return;
  }
  const data = state.assets;
  const reason = "连接中断，等待新行情";
  renderAssets({...data, runtime:{...data.runtime, refresh_in_progress:false, disconnected:true},
    probabilities:(data.probabilities || []).map(row => ({...row, available:false, up_probability:null,
      down_probability:null, confidence:null, probability_change:null, signal:"待确认", drivers:[reason]})),
    outlooks:(data.outlooks || []).map(row => ({...row, forecast:{available:false, signal:"待确认", text:reason}}))});
}

async function refreshAssets({ silent = false } = {}) {
  try {
    const data = await api("/api/assets");
    renderAssets(data);
  } catch (error) {
    renderAssetDisconnect();
    if (!silent) showToast(error.message, "error");
  }
}

function updateAssetRefreshButton(running) {
  const button = document.getElementById("asset-refresh-button");
  button.disabled = running;
  button.lastChild.textContent = running ? " 更新中" : " 刷新价格与新闻";
  button.querySelector(".scan-symbol").classList.toggle("spinning", running);
}

async function runAssetRefresh() {
  updateAssetRefreshButton(true);
  try {
    await api("/api/assets/refresh", { method: "POST", body: {} });
    showToast("黄金、BTC、原油与美债更新已开始", "success");
    pollAssetStatus();
  } catch (error) {
    if (error.status !== 409) showToast(error.message, "error");
    pollAssetStatus();
  }
}

function pollAssetStatus() {
  window.clearInterval(state.assetPoller);
  const timer = state.assetPoller = window.setInterval(async () => {
    try {
      const data = await api("/api/assets");
      if (state.assetPoller !== timer) return;
      renderAssets(data);
      if (!data.runtime.refresh_in_progress) {
        window.clearInterval(state.assetPoller);
        state.assetPoller = null;
        const errors = data.runtime.errors || [];
        showToast(errors.length ? `更新完成，${errors.length} 项数据警告` : "黄金、BTC、原油与美债已更新", errors.length ? "error" : "success");
      }
    } catch (_) {
      if (state.assetPoller !== timer) return;
      window.clearInterval(timer);
      state.assetPoller = null;
      renderAssetDisconnect();
    }
  }, 1000);
}

function renderTrump(data) {
  const trump = (data.trump?.independent ? data.trump : state.currentView === "social" && socialState.data?.trump) || data.trump || { posts: [], factors: [], runtime: {} };
  const runtime = trump.runtime || {};
  const posts = trump.posts || [];
  const factors = trump.factors || [];
  const globalFactor = trump.global_factor || {};
  const dot = document.getElementById("trump-status-dot");
  dot.className = runtime.refresh_in_progress
    ? "running"
    : runtime.connected ? "connected" : runtime.status === "error" ? "error" : "";
  const publicMode = runtime.source_mode === "public_rss" || runtime.public_enabled;
  document.getElementById("trump-status-text").textContent = runtime.connected
    ? publicMode ? "公开媒体已连接" : "X API 已连接"
    : runtime.status === "error" ? "连接异常" : publicMode || runtime.configured ? "正在连接" : "尚未配置";
  document.getElementById("trump-status-detail").textContent = runtime.last_checked_at
    ? `${runtime.message || "Trump 动态监测"} · ${intervalLabel(runtime.poll_interval_seconds, 30)}轮询 · 检查于 ${formatDate(runtime.last_checked_at, true)}`
    : runtime.message || (publicMode ? "等待公开媒体更新" : "等待连接 X API");

  const globalScore = document.getElementById("trump-global-score");
  globalScore.textContent = globalFactor.post_count ? formatScore(globalFactor.score) : "--";
  globalScore.className = scoreClass(globalFactor.score);
  document.getElementById("trump-global-direction").textContent = globalFactor.post_count ? trumpDirectionLabel(globalFactor) : "暂无有效因子";
  document.getElementById("trump-post-count").textContent = posts.length;
  document.getElementById("trump-last-post").textContent = posts.length ? formatDate(posts[0].created_at, true) : "--";
  const covered = factors.filter((item) => Number(item.post_count || 0) > 0).length;
  document.getElementById("trump-covered-assets").textContent = `${covered}/${factors.length}`;
  document.getElementById("trump-post-result").textContent = `${posts.length} 条`;
  document.getElementById("trump-factor-count").textContent = `${factors.length} 个标的`;

  const refresh = document.getElementById("trump-refresh-button");
  refresh.disabled = Boolean(runtime.refresh_in_progress) || !(publicMode || runtime.configured);
  refresh.lastChild.textContent = runtime.refresh_in_progress ? " 正在读取" : " 刷新 Trump 动态";
  refresh.querySelector(".scan-symbol").classList.toggle("spinning", Boolean(runtime.refresh_in_progress));
  renderTrumpPosts(posts, runtime);
  renderTrumpFactors(factors);
}

function renderTrumpPosts(posts, runtime) {
  const container = document.getElementById("trump-posts");
  const publicMode = runtime.source_mode === "public_rss" || runtime.public_enabled;
  container.replaceChildren();
  if (!posts.length) {
    const empty = emptyState(
      publicMode ? "当前窗口暂无相关政策报道" : runtime.configured ? "暂无已读取的 Trump 帖文" : "尚未连接 X API",
      publicMode ? "公开媒体按计划更新，无需 X Token。" : runtime.configured ? "监控器会在下一轮自动重试" : "可使用默认的公开政策来源，无需购买接口。",
    );
    if (!runtime.configured && !publicMode) {
      const button = el("button", "text-button", "打开设置 →");
      button.type = "button";
      button.addEventListener("click", () => setView("settings"));
      empty.firstElementChild?.append(button);
    }
    container.append(empty);
    return;
  }

  const fragment = document.createDocumentFragment();
  posts.forEach((post) => {
    const analysis = post.analysis || {};
    const row = el("article", "trump-post-row");
    const meta = el("div", "trump-post-meta");
    const reported = post.source_kind === "media_report" || (!post.source_kind && publicMode);
    meta.append(el("span", "market-badge", reported ? post.publisher || post.source || "公开媒体报道" : "@realDonaldTrump"));
    (analysis.theme_labels || []).slice(0, 2).forEach((theme) => meta.append(el("span", "trump-theme-badge", theme)));
    meta.append(el("time", "", formatDate(post.created_at, true)));

    const main = el("div", "trump-post-analysis");
    main.append(appendNewsTranslation(el("p", "", post.text || ""), post, "text"), el("small", "", `${reported ? "规则推断（非已核实政策事实）：" : "分析："}${analysis.summary || "等待主题分析"}`));
    const score = el("div", "trump-post-score");
    score.append(el("strong", scoreClass(analysis.market_score), formatScore(analysis.market_score)));
    const link = el("a", "", reported ? "查看媒体原文" : "查看原帖");
    if (/^https?:\/\//i.test(post.url || "")) link.href = post.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    score.append(link);
    row.append(meta, main, score);
    fragment.append(row);
  });
  container.append(fragment);
}

function renderTrumpFactors(factors) {
  const container = document.getElementById("trump-factor-table");
  container.replaceChildren();
  if (!factors.length) {
    container.append(emptyState("股票池暂无 Trump 因子"));
    return;
  }
  const fragment = document.createDocumentFragment();
  factors.forEach((factor) => {
    const row = el("article", "trump-factor-row");
    const asset = el("div", "trump-factor-asset");
    asset.append(el("strong", "", factor.symbol), el("span", "", `${marketLabels[factor.market] || factor.market} · ${factor.name}`));
    asset.append(instrumentBriefNode(factor));
    const signal = el("div", "trump-factor-signal");
    signal.append(el("strong", scoreClass(factor.score), factor.post_count ? formatScore(factor.score) : "--"), el("span", "", factor.post_count ? trumpDirectionLabel(factor) : "暂无相关样本"));
    const reason = el("div", "trump-factor-reason");
    reason.append(el("p", "", factor.reason || "暂无相关动态"), el("small", "", factor.theme_labels?.join(" · ") || "无活跃主题"));
    const time = el("div", "trump-factor-time");
    time.append(el("span", "", factor.latest_post_at ? formatDate(factor.latest_post_at, true) : "--"));
    if (/^https?:\/\//i.test(factor.latest_post_url || "")) {
      const link = el("a", "", "依据来源");
      link.href = factor.latest_post_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      time.append(link);
    }
    row.append(asset, signal, reason, time);
    fragment.append(row);
  });
  container.append(fragment);
}

async function runTrumpRefresh() {
  try {
    await api("/api/trump/refresh", { method: "POST", body: {} });
    showToast("Trump 动态刷新已开始", "success");
  } catch (error) {
    if (error.status !== 409) showToast(error.message, "error");
  }
  pollTrumpStatus();
}

function pollTrumpStatus() {
  window.clearInterval(state.trumpPoller);
  state.trumpPoller = window.setInterval(async () => {
    try {
      const data = await api("/api/runtime");
      renderRuntime(data);
      if (!data.trump?.runtime?.refresh_in_progress) {
        window.clearInterval(state.trumpPoller);
        state.trumpPoller = null;
        await refreshDashboard({silent:true});
        const runtime = data.trump?.runtime || {};
        showToast(runtime.connected ? "Trump 动态已同步" : runtime.message || "X API 未连接", runtime.connected ? "success" : "error");
      }
    } catch (_) { /* regular refresh will recover */ }
  }, 1000);
}
