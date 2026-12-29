function formatPortfolioChartValue(value, item, withCurrency = true) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "--";
  if (item?.instrument_type === "INDEX" || item?.unit === "points") return number.toLocaleString("zh-CN", {minimumFractionDigits:2, maximumFractionDigits:2}) + (withCurrency ? " 点" : "");
  if (!withCurrency) {
    const digits = item?.market === "FUND" || Math.abs(number) < 10 ? 4 : Math.abs(number) >= 1000 ? 0 : 2;
    return number.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  if (item?.currency === "%") return `${number.toFixed(3)}%`;
  return formatPortfolioUnitPrice(number, item?.currency || "", item?.market || "");
}

function formatChartVolume(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number)) return "--";
  if (number >= 100_000_000) return `${(number / 100_000_000).toFixed(2)} 亿`;
  if (number >= 10_000) return `${(number / 10_000).toFixed(1)} 万`;
  return number.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}

// 均线叠加开关：仅日 K / 周 K 显示；分时只保留 VWAP。默认沿用此前“MA5、MA20
// 始终显示”的做法，三条均线默认全开；每条可单独开关，状态持久化到 localStorage。
const PORTFOLIO_MA_OVERLAY_KEYS = ["ma5", "ma20", "ma60"];
const PORTFOLIO_MA_OVERLAY_STORAGE_KEY = "quantify.portfolio.chartMaOverlays";
const PORTFOLIO_MA_OVERLAY_DEFAULTS = { ma5: true, ma20: true, ma60: true };

function resolvePortfolioMaOverlayVisibility(saved) {
  const visibility = { ...PORTFOLIO_MA_OVERLAY_DEFAULTS };
  if (saved && typeof saved === "object") {
    for (const key of PORTFOLIO_MA_OVERLAY_KEYS) {
      if (typeof saved[key] === "boolean") visibility[key] = saved[key];
    }
  }
  return visibility;
}

function readPortfolioMaOverlayVisibility() {
  try {
    return resolvePortfolioMaOverlayVisibility(JSON.parse(window.localStorage.getItem(PORTFOLIO_MA_OVERLAY_STORAGE_KEY)));
  } catch (_) {
    return { ...PORTFOLIO_MA_OVERLAY_DEFAULTS };
  }
}

function writePortfolioMaOverlayVisibility(visibility) {
  try {
    window.localStorage.setItem(PORTFOLIO_MA_OVERLAY_STORAGE_KEY, JSON.stringify(resolvePortfolioMaOverlayVisibility(visibility)));
  } catch (_) { /* 隐私模式等场景下仅本次会话生效。 */ }
}

function setPortfolioMaOverlayVisibility(key, visible) {
  if (!PORTFOLIO_MA_OVERLAY_KEYS.includes(key)) return readPortfolioMaOverlayVisibility();
  const visibility = readPortfolioMaOverlayVisibility();
  visibility[key] = Boolean(visible);
  writePortfolioMaOverlayVisibility(visibility);
  return visibility;
}

function maOverlaysVisibleForMode(mode) {
  return mode === "daily" || mode === "weekly";
}

function visiblePortfolioOverlays(overlays, mode) {
  const list = Array.isArray(overlays) ? overlays : [];
  if (!maOverlaysVisibleForMode(mode)) return list.filter((overlay) => !PORTFOLIO_MA_OVERLAY_KEYS.includes(overlay?.key));
  const visibility = readPortfolioMaOverlayVisibility();
  return list.filter((overlay) => !PORTFOLIO_MA_OVERLAY_KEYS.includes(overlay?.key) || visibility[overlay.key]);
}

function syncPortfolioMaToggleControls() {
  const container = document.getElementById("portfolio-chart-ma-toggles");
  if (!container) return;
  const item = state.portfolioChartItem;
  const show = Boolean(item) && maOverlaysVisibleForMode(state.portfolioChartMode) && item.instrument_type !== "CFD";
  container.hidden = !show;
  if (!show) return;
  const visibility = readPortfolioMaOverlayVisibility();
  container.querySelectorAll("input[data-ma-overlay]").forEach((input) => {
    input.checked = visibility[input.dataset.maOverlay] !== false;
  });
}

function selectPortfolioChartInterval(interval) {
  if (!PORTFOLIO_INTRADAY_INTERVALS.includes(interval) || state.portfolioChartItem?.market === "FUND") return;
  if (state.portfolioChartItem?.instrument_type === "CFD" && interval !== "1m") return;
  if (state.portfolioChartMode === "intraday" && state.portfolioChartCandleInterval === interval) return;
  if (state.portfolioChartMode !== "intraday") state.portfolioChartPeriod = PORTFOLIO_CHART_CONFIG.intraday.defaultPeriod;
  state.portfolioChartMode = "intraday";
  state.portfolioChartCandleInterval = interval;
  return loadPortfolioChart();
}

function syncPortfolioChartPeriodControls() {
  const item = state.portfolioChartItem;
  const isPriceLine = item?.instrument_type === "CFD";
  const interval = document.getElementById("portfolio-chart-candle-interval");
  interval.value = state.portfolioChartMode === "intraday" ? state.portfolioChartCandleInterval : "";
  interval.disabled = item?.market === "FUND";
  interval.classList.toggle("active", state.portfolioChartMode === "intraday");
  interval.setAttribute("aria-label", isPriceLine ? "分时采样周期" : "分时K线周期");
  interval.title = isPriceLine ? "来源只提供分时采样，没有开高低收及成交量" : "选择每根K线的时长；当前未接入秒级行情";
  for (const option of interval.options || []) {
    option.disabled = !PORTFOLIO_INTRADAY_INTERVALS.includes(option.value) || (isPriceLine && option.value !== "1m");
    if (option.value === "1m") option.textContent = isPriceLine ? "1 分钟采样" : "1 分钟 K";
  }
  document.querySelectorAll("#portfolio-chart-modes button").forEach((button) => {
    const unavailable = (item?.market === "FUND" && button.dataset.chartMode === "intraday") || (isPriceLine && button.dataset.chartMode !== "intraday");
    const fundLabels = { intraday: "1 分钟 K", daily: "日净值", weekly: "周净值" };
    button.textContent = item?.market === "FUND" ? fundLabels[button.dataset.chartMode] : PORTFOLIO_CHART_CONFIG[button.dataset.chartMode].label;
    button.disabled = unavailable;
    button.classList.toggle("active", button.dataset.chartMode === state.portfolioChartMode);
  });
  const btcMinutes = item?.market === "ASSET" && item.symbol === "BTC" && state.portfolioChartMode === "intraday";
  const config = isPriceLine ? {periods:{"1d":"当日采样"}} : btcMinutes ? {periods:{"1d":"近 300 分钟"}} : PORTFOLIO_CHART_CONFIG[state.portfolioChartMode];
  const container = document.getElementById("portfolio-chart-periods");
  const expected = JSON.stringify(config.periods);
  if (container.dataset.periods !== expected) {
    container.dataset.periods = expected;
    container.replaceChildren();
    Object.entries(config.periods).forEach(([period, label]) => {
      const button = el("button", "", label);
      button.type = "button";
      button.dataset.chartPeriod = period;
      container.append(button);
    });
  }
  container.querySelectorAll("button").forEach((button) => {
    button.classList.toggle("active", button.dataset.chartPeriod === state.portfolioChartPeriod);
    button.disabled = state.portfolioChartLoading;
  });
  document.getElementById("portfolio-chart-retry").disabled = state.portfolioChartLoading;
  document.getElementById("portfolio-technical-panel").hidden = isPriceLine;
  document.getElementById("chart-oscillators").hidden = isPriceLine;
  document.getElementById("portfolio-chart-window").setAttribute("aria-label", isPriceLine ? "分时采样历史窗口" : "分钟 K 线历史窗口");
  syncPortfolioMaToggleControls();
  window.StockChartTools?.syncMode();
}

function resetPortfolioChartMetrics() {
  window.StockChartTools?.clear();
  document.getElementById("portfolio-chart-latest").textContent = "--";
  document.getElementById("portfolio-chart-change").textContent = "--";
  document.getElementById("portfolio-chart-change").className = "";
  document.getElementById("portfolio-chart-high").textContent = "--";
  document.getElementById("portfolio-chart-low").textContent = "--";
  document.getElementById("portfolio-chart-points").textContent = "--";
  document.getElementById("portfolio-chart-interval").textContent = "日线";
  document.getElementById("portfolio-chart-high-label").textContent = "区间最高";
  document.getElementById("portfolio-chart-low-label").textContent = "区间最低";
  renderPortfolioTechnicalAnalysis(null);
}

function setPortfolioChartStatus(message, type = "loading") {
  const status = document.getElementById("portfolio-chart-status");
  status.textContent = message;
  status.className = `portfolio-chart-status${type === "error" ? " error" : ""}`;
  status.hidden = false;
}

function portfolioChartLoadingMessage(item = state.portfolioChartItem) {
  if (item?.instrument_type === "CFD") return "正在载入分时采样…";
  if (item?.market === "FUND") return state.portfolioChartMode === "weekly" ? "正在载入周净值…" : "正在载入历史确认净值…";
  if (state.portfolioChartMode === "intraday") return `正在载入 ${PORTFOLIO_CHART_INTERVAL_LABELS[state.portfolioChartCandleInterval]} K 线…`;
  return state.portfolioChartMode === "weekly" ? "正在载入周 K 行情…" : "正在载入日 K 行情…";
}

function formatTechnicalIndicator(item) {
  if (item?.value == null || typeof item.value === "boolean" || (typeof item.value === "string" && !item.value.trim())) return "--";
  const value = Number(item?.value);
  if (!Number.isFinite(value)) return "--";
  if (item.format === "price") return formatPortfolioChartValue(value, state.portfolioChartItem);
  if (item.format === "ratio") return `${value.toFixed(2)}x`;
  if (item.format === "signed") {
    const digits = Math.abs(value) < 10 ? 4 : 2;
    return `${value >= 0 ? "+" : ""}${value.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
  }
  return value.toFixed(1);
}

function renderPortfolioTechnicalAnalysis(technical) {
  const title = document.getElementById("portfolio-technical-title");
  const badge = document.getElementById("portfolio-technical-badge");
  const summary = document.getElementById("portfolio-technical-summary");
  const indicators = document.getElementById("portfolio-indicator-strip");
  const signals = document.getElementById("portfolio-technical-signals");
  indicators.replaceChildren();
  signals.replaceChildren();
  if (!technical) {
    title.textContent = "正在计算技术指标";
    badge.textContent = "等待数据";
    badge.className = "portfolio-technical-badge";
    summary.textContent = "均线、动量、量能与关键位置将显示在这里。";
    document.getElementById("portfolio-technical-disclaimer").textContent = "技术指标用于观察趋势和风险，不构成买卖建议。";
    return;
  }
  title.textContent = technical.headline || "技术指标样本不足";
  const score = Number(technical.score || 0);
  badge.textContent = `${technical.stance || "中性"} · ${score >= 0 ? "+" : ""}${score} · ${technical.confidence || "低"}置信`;
  badge.className = `portfolio-technical-badge ${technical.stance === "偏多" ? "positive" : technical.stance === "偏空" ? "negative" : ""}`;
  summary.textContent = technical.summary || "等待更多行情数据。";
  (technical.indicators || []).forEach((item) => {
    const node = el("div", "portfolio-indicator");
    node.append(el("span", "", item.label), el("strong", item.tone || "", formatTechnicalIndicator(item)));
    indicators.append(node);
  });
  if (!(technical.indicators || []).length) indicators.append(el("div", "portfolio-indicator", "样本不足"));
  (technical.signals || []).forEach((item) => {
    const node = el("div", `portfolio-technical-signal ${item.tone || "neutral"}`);
    node.append(el("strong", "", item.label), el("span", "", item.text));
    signals.append(node);
  });
  document.getElementById("portfolio-technical-disclaimer").textContent = technical.disclaimer || "技术指标用于观察趋势和风险，不构成买卖建议。";
}

function syncPortfolioChartPolling() {
  window.clearInterval(state.portfolioChartPoller);
  state.portfolioChartPoller = null;
  if (state.portfolioChartMode !== "intraday" || !document.getElementById("portfolio-chart-dialog").open) return;
  state.portfolioChartPoller = window.setInterval(() => {
    if (document.visibilityState === "visible") loadPortfolioChart({ silent: true });
  }, Math.max(20, Number(state.portfolioChartData?.refresh_seconds || 20)) * 1000);
}

function openPortfolioChart(item, mode = "daily") {
  const isFund = item.market === "FUND";
  const isPriceLine = item.instrument_type === "CFD";
  const dialog = document.getElementById("portfolio-chart-dialog");
  state.portfolioChartRequestId += 1;
  state.portfolioChartLoading = false;
  window.clearInterval(state.portfolioChartPoller);
  state.portfolioChartPoller = null;
  state.portfolioChartItem = item;
  state.portfolioChartMode = isPriceLine ? "intraday" : PORTFOLIO_CHART_CONFIG[mode] ? mode : "daily";
  if (isPriceLine) state.portfolioChartCandleInterval = "1m";
  state.portfolioChartPeriod = PORTFOLIO_CHART_CONFIG[state.portfolioChartMode].defaultPeriod;
  state.portfolioChartData = null;
  state.portfolioChartHoverIndex = null;
  state.portfolioChartWindowStart = null;
  window.StockChartTools?.open(item);
  document.getElementById("portfolio-chart-market").textContent = item.instrument_type === "INDEX" ? "指数" : item.instrument_type === "FUTURE" ? "期货" : item.instrument_type === "CFD" ? "CFD" : item.market === "ASSET" ? "资产参考" : marketLabels[item.market] || item.market;
  document.getElementById("portfolio-chart-kind").textContent = isPriceLine ? "分时采样" : isFund ? "日净值" : state.portfolioChartMode === "intraday"
    ? `${PORTFOLIO_CHART_INTERVAL_LABELS[state.portfolioChartCandleInterval]} K` : PORTFOLIO_CHART_CONFIG[state.portfolioChartMode].label;
  document.getElementById("portfolio-chart-title").textContent = item.name;
  briefAfterTitle("portfolio-chart-title", item);
  if (item.chartBrief) {
    const brief = document.getElementById("portfolio-chart-title-brief");
    brief.textContent = item.chartBrief;
    brief.removeAttribute("data-instrument-brief");
  }
  document.getElementById("portfolio-chart-symbol").textContent = item.symbol;
  document.getElementById("portfolio-chart-price-label").textContent = isPriceLine ? "最新采样报价" : isFund ? "最新确认净值" : state.portfolioChartMode === "intraday" ? "最新分钟收" : "最新收盘";
  document.getElementById("portfolio-chart-note").textContent = item.chartBrief || (isFund
    ? "基金不提供盘中开高低收；这里展示历史确认单位净值，并非股票 K 线。"
    : "股票显示真实开、高、低、收与成交量。");
  const source = document.getElementById("portfolio-chart-source");
  const sourceUrls = {
    GOLD: "https://quote.eastmoney.com/unify/r/101.GC00Y", OIL: "https://quote.eastmoney.com/unify/r/102.CL00Y",
    US5Y: "https://quote.eastmoney.com/unify/r/171.US5Y", BTC: "https://www.coinbase.com/advanced-trade/spot/BTC-USD",
  };
  source.href = isPriceLine && item.symbol === "NQ.CFD" ? "https://finance.sina.com.cn/futures/quotes/NQ.shtml" : item.market === "ASSET" ? sourceUrls[item.symbol] || "" : item.market === "FUND"
    ? `https://fund.eastmoney.com/${encodeURIComponent(item.symbol)}.html`
    : `https://finance.yahoo.com/quote/${encodeURIComponent(item.symbol)}/chart/`;
  source.textContent = "查看原始行情 ↗";
  source.hidden = !source.href;
  resetPortfolioChartMetrics();
  syncPortfolioChartPeriodControls();
  setPortfolioChartStatus(portfolioChartLoadingMessage(item));
  const tooltip = document.getElementById("portfolio-chart-tooltip");
  tooltip.hidden = true;
  if (!dialog.open) dialog.showModal();
  window.requestAnimationFrame(() => loadPortfolioChart());
}

async function loadPortfolioChart({ silent = false } = {}) {
  const item = state.portfolioChartItem;
  if (!item || (silent && state.portfolioChartLoading)) return;
  if (item.instrument_type === "CFD" && (state.portfolioChartMode !== "intraday" || state.portfolioChartPeriod !== "1d" || state.portfolioChartCandleInterval !== "1m")) return;
  const chartKey = `${item.market}:${item.symbol}:${state.portfolioChartMode}:${state.portfolioChartPeriod}`
    + (state.portfolioChartMode === "intraday" ? `:${state.portfolioChartCandleInterval}` : "");
  const keepExisting = Boolean(state.portfolioChartData && state.portfolioChartLoadedKey === chartKey);
  const requestId = ++state.portfolioChartRequestId;
  if (state.portfolioChartRetryKey === chartKey && Date.now() < state.portfolioChartRetryAt) {
    state.portfolioChartLoading = false;
    if (!keepExisting) {
      state.portfolioChartData = null;
      state.portfolioChartWindowStart = null;
      resetPortfolioChartMetrics();
      renderPortfolioTechnicalAnalysis(null);
      const seconds = Math.ceil((state.portfolioChartRetryAt - Date.now()) / 1000);
      setPortfolioChartStatus(`行情源暂不可用，约 ${seconds} 秒后可重试。`, "error");
    }
    syncPortfolioChartPeriodControls();
    syncPortfolioChartPolling();
    return;
  }
  const isFund = item.market === "FUND";
  state.portfolioChartLoading = true;
  if (!keepExisting) {
    state.portfolioChartData = null;
    state.portfolioChartWindowStart = null;
    resetPortfolioChartMetrics();
    renderPortfolioTechnicalAnalysis(null);
  }
  state.portfolioChartHoverIndex = null;
  document.getElementById("portfolio-chart-tooltip").hidden = true;
  syncPortfolioChartPeriodControls();
  if (!keepExisting) setPortfolioChartStatus(portfolioChartLoadingMessage(item));
  try {
    const query = new URLSearchParams({ market: item.market, symbol: item.symbol, mode: state.portfolioChartMode, period: state.portfolioChartPeriod });
    if (state.portfolioChartMode === "intraday") query.set("interval", state.portfolioChartCandleInterval);
    const data = await api(`/api/portfolio/chart?${query.toString()}`);
    if (requestId !== state.portfolioChartRequestId) return;
    state.portfolioChartData = data;
    state.portfolioChartLoadedKey = chartKey;
    state.portfolioChartRetryKey = null;
    state.portfolioChartRetryAt = 0;
    const stats = data.stats || {};
    const isPriceLine = data.kind === "price_line";
    const displayItem = { ...item, currency: data.currency || item.currency };
    if (item.market === "ASSET") {
      briefAfterTitle("portfolio-chart-title", item);
      const brief = document.getElementById("portfolio-chart-title-brief");
      brief.textContent = data.instrument_note || item.chartBrief || brief.textContent;
      brief.removeAttribute("data-instrument-brief");
    }
    const latest = Number(stats.latest);
    document.getElementById("portfolio-chart-price-label").textContent = isPriceLine ? "最新采样报价" : isFund ? "最新净值" : data.mode === "intraday"
      ? data.session_status === "closed" ? "休市前分钟收" : data.retained_from_cache ? "已保存的分钟收" : "最新分钟收"
      : data.retained_from_cache ? "已保存的收盘" : "最新收盘";
    const change = Number(stats.change_pct || 0);
    document.getElementById("portfolio-chart-latest").textContent = formatPortfolioChartValue(latest, displayItem);
    const changeNode = document.getElementById("portfolio-chart-change");
    changeNode.textContent = signedPercent(change);
    changeNode.className = change > 0 ? "positive" : change < 0 ? "negative" : "neutral";
    changeNode.title = stats.baseline_label || "";
    changeNode.setAttribute("aria-label", `${changeNode.textContent}${stats.baseline_label ? `，${stats.baseline_label}` : ""}`);
    document.getElementById("portfolio-chart-high").textContent = formatPortfolioChartValue(stats.high, displayItem);
    document.getElementById("portfolio-chart-low").textContent = formatPortfolioChartValue(stats.low, displayItem);
    const pointsUnit = isPriceLine ? "个采样点" : data.mode === "intraday" ? "根" : data.mode === "weekly" ? "个交易周" : "个交易日";
    document.getElementById("portfolio-chart-points").textContent = `${Number(stats.points || 0)} ${pointsUnit}`;
    const periodLabel = item.market === "ASSET" && item.symbol === "BTC" && data.mode === "intraday" ? "近 300 分钟" : PORTFOLIO_CHART_CONFIG[data.mode]?.periods?.[data.period] || "区间";
    document.getElementById("portfolio-chart-interval").textContent = isPriceLine ? "当日 · 分时采样" : `${periodLabel} · ${PORTFOLIO_CHART_INTERVAL_LABELS[data.interval] || data.interval}`;
    const kindLabel = isPriceLine ? "分时采样" : isFund ? (data.mode === "weekly" ? "周净值" : "日净值")
      : data.mode === "intraday" ? `${PORTFOLIO_CHART_INTERVAL_LABELS[data.interval] || data.interval} K` : PORTFOLIO_CHART_CONFIG[data.mode]?.label || "行情";
    document.getElementById("portfolio-chart-kind").textContent = (data.extended_hours ? `${kindLabel} · 含盘前盘后` : kindLabel)
      + (data.session_status === "closed" ? " · 休市" : data.retained_from_cache ? " · 历史快照" : "");
    document.getElementById("portfolio-chart-high-label").textContent = isPriceLine ? "采样最高" : "区间最高";
    document.getElementById("portfolio-chart-low-label").textContent = isPriceLine ? "采样最低" : "区间最低";
    const cutoff = portfolioChartCutoff(data);
    const asOf = cutoff ? ` 数据截至 ${cutoff}。` : "";
    document.getElementById("portfolio-chart-note").textContent = (data.note || "股票显示真实日线开、高、低、收与成交量。") + asOf;
    const source = document.getElementById("portfolio-chart-source");
    source.href = data.source_url;
    source.textContent = `打开 ${data.source || "数据源"} ↗`;
    source.hidden = false;
    document.getElementById("portfolio-chart-canvas").setAttribute(
      "aria-label",
      data.kind === "nav" ? `${item.name} 历史单位净值走势` : isPriceLine ? `${item.name} 分时采样报价折线` : `${item.name} ${kindLabel}与成交量`,
    );
    renderPortfolioTechnicalAnalysis(data.technical);
    document.getElementById("portfolio-chart-status").hidden = true;
    window.requestAnimationFrame(() => drawPortfolioChart(document.getElementById("portfolio-chart-canvas"), data));
  } catch (error) {
    if (requestId !== state.portfolioChartRequestId) return;
    state.portfolioChartRetryKey = chartKey;
    const delay = Number(error.retryAfterSeconds);
    state.portfolioChartRetryAt = Date.now() + (Number.isFinite(delay) ? Math.max(0, delay) : 0) * 1000;
    if (keepExisting) {
      const lastLabel = portfolioChartCutoff(state.portfolioChartData) || "时间未知";
      const retryText = state.portfolioChartMode === "intraday" ? "将自动重试" : "稍后可重新打开";
      document.getElementById("portfolio-chart-note").textContent = `本次刷新失败，保留上一份图表（数据截至 ${lastLabel}），${retryText}。${error.message || ""}`;
    } else {
      setPortfolioChartStatus(error.message || "历史行情载入失败", "error");
    }
  } finally {
    if (requestId === state.portfolioChartRequestId) {
      state.portfolioChartLoading = false;
      syncPortfolioChartPeriodControls();
      syncPortfolioChartPolling();
    }
  }
}

function portfolioChartEntries(data) {
  return data?.kind === "nav" ? (data.points || []) : (data?.candles || []);
}

function portfolioChartCutoff(data) {
  const last = portfolioChartEntries(data).at(-1);
  if (data?.mode !== "intraday" && /^\d{4}-\d{2}-\d{2}$/.test(last?.date || "")) return last.date.replaceAll("-", "/");
  const stamp = Number(data?.stats?.latest_timestamp || 0);
  if (!Number.isFinite(stamp) || stamp <= 0) return "";
  const options = { year: "numeric", month: "2-digit", day: "2-digit", timeZone: data.exchange_timezone || "UTC" };
  if (data.mode === "intraday") Object.assign(options, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  let zone = options.timeZone, label;
  try { label = new Intl.DateTimeFormat("zh-CN", options).format(new Date(stamp * 1000)); }
  catch (_) { zone = "UTC"; label = new Intl.DateTimeFormat("zh-CN", { ...options, timeZone: zone }).format(new Date(stamp * 1000)); }
  const zoneLabel = { "Asia/Shanghai": "北京时间", "Asia/Hong_Kong": "香港时间", "Asia/Seoul": "首尔时间", "America/New_York": "美东时间" }[zone] || zone;
  return label + (data.mode === "intraday" ? `（${zoneLabel}）` : "");
}

function portfolioChartDateLabel(entry, detailed = false) {
  const date = String(entry?.date || "");
  if (!date) return "--";
  if (state.portfolioChartData?.mode === "intraday" && entry.timestamp) {
    const options = state.portfolioChartPeriod === "1d"
      ? { hour: "2-digit", minute: "2-digit", hour12: false }
      : { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false };
    if (detailed) Object.assign(options, { year: "numeric", month: "2-digit", day: "2-digit" });
    const timezone = state.portfolioChartData.exchange_timezone || "Asia/Shanghai";
    options.timeZone = timezone;
    try {
      const label=new Intl.DateTimeFormat("zh-CN", options).format(new Date(Number(entry.timestamp) * 1000));
      return detailed && entry.session ? `${label} · ${{pre:"盘前",regular:"常规",post:"盘后",reference:"公开参考",unknown:"时段未确认"}[entry.session] || ""}` : label;
    } catch (_) {
      return new Intl.DateTimeFormat("zh-CN", { ...options, timeZone: "Asia/Shanghai" }).format(new Date(Number(entry.timestamp) * 1000));
    }
  }
  if (detailed) return date;
  return state.portfolioChartPeriod === "1y" ? date.slice(2, 7) : date.slice(5);
}

function drawPortfolioChart(canvas, data, hoverIndex = null) {
  const allEntries = portfolioChartEntries(data);
  const context = canvas.getContext("2d");
  const width = Math.max(1, Math.round(canvas.clientWidth || 300));
  const height = Math.max(1, Math.round(canvas.clientHeight || 240));
  const pixelRatio = Math.min(2, Math.max(1, window.devicePixelRatio || 1));
  canvas.width = Math.round(width * pixelRatio);
  canvas.height = Math.round(height * pixelRatio);
  context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
  context.clearRect(0, 0, width, height);
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, width, height);
  if (!allEntries.length) return;

  const isNav = data.kind === "nav";
  const isIntraday = data.mode === "intraday";
  const isPriceLine = data.kind === "price_line";
  const hasVolume = !isNav && !isPriceLine;
  const isLineChart = isNav || isPriceLine;
  const left = width < 520 ? 64 : 78;
  const right = width - 16;
  const top = 29;
  const bottom = height - 32;
  const priceBottom = hasVolume ? top + (bottom - top) * 0.73 : bottom;
  const volumeTop = priceBottom + 18;
  const volumeBottom = bottom;
  const plotWidth = Math.max(1, right - left);
  const visibleCount = isIntraday ? Math.max(30, Math.floor(plotWidth / 6)) : allEntries.length;
  const maxStart = Math.max(0, allEntries.length - visibleCount);
  const offset = state.portfolioChartWindowStart === null ? maxStart : clamp(state.portfolioChartWindowStart, 0, maxStart);
  const entries = allEntries.slice(offset, offset + visibleCount);
  const range = document.getElementById("portfolio-chart-window");
  const navigator = document.getElementById("portfolio-chart-navigator");
  if (range && navigator) {
    navigator.hidden = !isIntraday || !maxStart;
    range.max = String(maxStart);
    range.value = String(offset);
    range.setAttribute("aria-valuetext", `${portfolioChartDateLabel(entries[0], true)} 至 ${portfolioChartDateLabel(entries.at(-1), true)}`);
  }
  const visibleOverlays = visiblePortfolioOverlays(data.technical?.overlays || [], data.mode);
  const overlays = visibleOverlays.map(overlay => ({...overlay, values:(overlay.values || []).slice(offset, offset + visibleCount)}));
  const overlayValues = overlays.flatMap((overlay) => overlay.values).filter((value) => value !== null && Number.isFinite(Number(value))).map(Number);
  const rawHigh = Math.max(...entries.map((entry) => Number(isNav ? entry.nav : isPriceLine ? entry.close : entry.high)), ...overlayValues);
  const rawLow = Math.min(...entries.map((entry) => Number(isNav ? entry.nav : isPriceLine ? entry.close : entry.low)), ...overlayValues);
  const rawSpan = Math.max(rawHigh - rawLow, Math.abs(rawHigh) * 0.008, 0.0001);
  const high = rawHigh + rawSpan * 0.08;
  const low = Math.max(0, rawLow - rawSpan * 0.08);
  const span = Math.max(high - low, 0.0001);
  const xAt = (index) => isLineChart && entries.length > 1
    ? left + (index / (entries.length - 1)) * plotWidth
    : left + ((index + 0.5) / entries.length) * plotWidth;
  const yAt = (value) => top + ((high - Number(value)) / span) * (priceBottom - top);

  context.font = `11px ${getComputedStyle(canvas).fontFamily}`;
  let legendX = left;
  overlays.forEach((overlay) => {
    if (!(overlay.values || []).some((value) => value !== null)) return;
    context.textAlign = "left";
    context.textBaseline = "middle";
    context.fillStyle = PORTFOLIO_OVERLAY_COLORS[overlay.key] || "#66737a";
    context.fillText(overlay.label, legendX, 13);
    legendX += context.measureText(overlay.label).width + 16;
  });
  context.textBaseline = "middle";
  context.textAlign = "right";
  for (let index = 0; index <= 4; index += 1) {
    const ratio = index / 4;
    const y = top + ratio * (priceBottom - top);
    const value = high - ratio * span;
    context.strokeStyle = index === 4 ? "#ccd4d7" : "#edf0f1";
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(left, Math.round(y) + 0.5);
    context.lineTo(right, Math.round(y) + 0.5);
    context.stroke();
    context.fillStyle = "#616977";
    context.fillText(formatPortfolioChartValue(value, state.portfolioChartItem, false), left - 8, y);
  }

  const tickCount = clamp(Math.floor(plotWidth / (isIntraday && data.period === "5d" ? 100 : 72)), 2, 5);
  const tickIndexes = [...new Set(Array.from({length:tickCount}, (_, index) => Math.round((entries.length - 1) * index / (tickCount - 1))))];
  context.textAlign = "center";
  context.textBaseline = "bottom";
  tickIndexes.forEach((index) => {
    const x = xAt(index);
    context.fillStyle = "#616977";
    context.fillText(portfolioChartDateLabel(entries[index]), x, height - 8);
  });

  const previousClose = Number(data.stats?.previous_close);
  if (isIntraday && Number.isFinite(previousClose) && previousClose >= low && previousClose <= high) {
    const baselineY = yAt(previousClose);
    context.save();
    context.setLineDash([4, 4]);
    context.strokeStyle = "#a8b1b5";
    context.beginPath();
    context.moveTo(left, baselineY);
    context.lineTo(right, baselineY);
    context.stroke();
    context.restore();
  }

  if (isLineChart) {
    const lineColor = isNav ? "#27738d" : Number(data.stats?.change_pct || 0) >= 0 ? "#b9384c" : "#167459";
    context.beginPath();
    entries.forEach((entry, index) => {
      const x = xAt(index);
      const y = yAt(isNav ? entry.nav : entry.close);
      if (index === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    });
    context.lineTo(xAt(entries.length - 1), priceBottom);
    context.lineTo(xAt(0), priceBottom);
    context.closePath();
    context.fillStyle = isNav ? "rgba(39, 115, 141, .10)" : Number(data.stats?.change_pct || 0) >= 0 ? "rgba(185, 56, 76, .08)" : "rgba(22, 116, 89, .08)";
    context.fill();
    context.beginPath();
    entries.forEach((entry, index) => {
      const x = xAt(index);
      const y = yAt(isNav ? entry.nav : entry.close);
      if (index === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    });
    context.strokeStyle = lineColor;
    context.lineWidth = 2;
    context.lineJoin = "round";
    context.stroke();
  } else {
    const step = plotWidth / Math.max(1, entries.length);
    const bodyWidth = clamp(step * 0.62, 1, 11);
    entries.forEach((entry, index) => {
      const x = xAt(index);
      const open = Number(entry.open);
      const close = Number(entry.close);
      const color = close >= open ? "#b9384c" : "#167459";
      context.strokeStyle = color;
      context.fillStyle = color;
      context.lineWidth = 1;
      context.beginPath();
      context.moveTo(Math.round(x) + 0.5, yAt(entry.high));
      context.lineTo(Math.round(x) + 0.5, yAt(entry.low));
      context.stroke();
      const bodyTop = yAt(Math.max(open, close));
      const bodyBottom = yAt(Math.min(open, close));
      context.fillRect(x - bodyWidth / 2, bodyTop, bodyWidth, Math.max(1, bodyBottom - bodyTop));
    });
  }

  if (hasVolume) {
    const step = plotWidth / Math.max(1, entries.length);
    const volumeWidth = clamp(step * 0.62, 1, 11);
    const maxVolume = Math.max(1, ...entries.map((entry) => Number(entry.volume || 0)));
    context.strokeStyle = "#edf0f1";
    context.beginPath();
    context.moveTo(left, Math.round(volumeTop) + 0.5);
    context.lineTo(right, Math.round(volumeTop) + 0.5);
    context.stroke();
    entries.forEach((entry, index) => {
      const x = xAt(index);
      const color = Number(entry.close) >= Number(entry.open) ? "#b9384c" : "#167459";
      const volumeHeight = (Number(entry.volume || 0) / maxVolume) * Math.max(1, volumeBottom - volumeTop);
      context.globalAlpha = 0.34;
      context.fillStyle = color;
      context.fillRect(x - volumeWidth / 2, volumeBottom - volumeHeight, volumeWidth, volumeHeight);
      context.globalAlpha = 1;
    });
  }

  overlays.forEach((overlay) => {
    const values = overlay.values || [];
    context.beginPath();
    let drawing = false;
    values.forEach((value, index) => {
      if (value === null || value === undefined || !Number.isFinite(Number(value)) || !entries[index]) {
        drawing = false;
        return;
      }
      const x = xAt(index);
      const y = yAt(value);
      if (!drawing) context.moveTo(x, y);
      else context.lineTo(x, y);
      drawing = true;
    });
    context.strokeStyle = PORTFOLIO_OVERLAY_COLORS[overlay.key] || "#66737a";
    context.lineWidth = overlay.key === "vwap" ? 1.4 : 1.15;
    context.globalAlpha = 0.9;
    context.stroke();
    context.globalAlpha = 1;
  });

  if (hoverIndex !== null && entries[hoverIndex]) {
    const entry = entries[hoverIndex];
    const x = xAt(hoverIndex);
    const value = Number(isNav ? entry.nav : entry.close);
    const y = yAt(value);
    context.save();
    context.setLineDash([4, 4]);
    context.strokeStyle = "rgba(39, 54, 61, .42)";
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(x, top);
    context.lineTo(x, bottom);
    context.moveTo(left, y);
    context.lineTo(right, y);
    context.stroke();
    context.restore();
    context.beginPath();
    context.arc(x, y, 3.5, 0, Math.PI * 2);
    context.fillStyle = isNav ? "#27738d" : (isPriceLine ? Number(data.stats?.change_pct || 0) >= 0 : Number(entry.close) >= Number(entry.open)) ? "#b9384c" : "#167459";
    context.fill();
    context.strokeStyle = "#ffffff";
    context.lineWidth = 1.5;
    context.stroke();
  }

  canvas._portfolioChartGeometry = { data, entries, offset, left, right, top, bottom, xAt, visibleOverlays };
  if (!isPriceLine) window.StockChartTools?.draw(canvas, data, hoverIndex);
}

function updatePortfolioChartTooltip(event) {
  const canvas = event.currentTarget;
  const geometry = canvas._portfolioChartGeometry;
  const tooltip = document.getElementById("portfolio-chart-tooltip");
  if (!geometry?.entries?.length) {
    tooltip.hidden = true;
    return;
  }
  const canvasRect = canvas.getBoundingClientRect();
  const stageRect = document.getElementById("portfolio-chart-stage").getBoundingClientRect();
  const localX = event.clientX - canvasRect.left;
  if (localX < geometry.left || localX > geometry.right) {
    tooltip.hidden = true;
    return;
  }
  const ratio = (localX - geometry.xAt(0)) / Math.max(1, geometry.xAt(geometry.entries.length - 1) - geometry.xAt(0));
  const index = clamp(Math.round(ratio * (geometry.entries.length - 1)), 0, geometry.entries.length - 1);
  const entry = geometry.entries[index];
  if (state.portfolioChartHoverIndex !== index) {
    state.portfolioChartHoverIndex = index;
    drawPortfolioChart(canvas, geometry.data, index);
  }
  tooltip.replaceChildren(el("strong", "", portfolioChartDateLabel(entry, true)));
  if (geometry.data.kind === "nav") {
    tooltip.append(
      el("span", "", `单位净值 ${formatPortfolioChartValue(entry.nav, state.portfolioChartItem)}`),
      el("span", scoreClass(entry.change_pct), `当日 ${entry.change_pct === null ? "--" : signedPercent(entry.change_pct)}`),
    );
  } else if (geometry.data.kind === "price_line") {
    tooltip.append(el("span", "", `采样报价 ${formatPortfolioChartValue(entry.close, state.portfolioChartItem)}`));
  } else {
    tooltip.append(
      el("span", "", `开 ${formatPortfolioChartValue(entry.open, state.portfolioChartItem)}  高 ${formatPortfolioChartValue(entry.high, state.portfolioChartItem)}`),
      el("span", "", `低 ${formatPortfolioChartValue(entry.low, state.portfolioChartItem)}  收 ${formatPortfolioChartValue(entry.close, state.portfolioChartItem)}`),
      el("span", "", `成交量 ${formatChartVolume(entry.volume)}`),
    );
    if (entry.partial) tooltip.append(el("span", "", `不完整周期 · 已有 ${entry.source_points} 根1分钟K线`));
  }
  const overlayText = (geometry.visibleOverlays || []).map((overlay) => {
    const value = overlay.values?.[index + geometry.offset];
    return value === null || value === undefined ? null : `${overlay.label} ${formatPortfolioChartValue(value, state.portfolioChartItem, false)}`;
  }).filter(Boolean).join("  ");
  if (overlayText) tooltip.append(el("span", "portfolio-chart-tooltip-overlays", overlayText));
  tooltip.hidden = false;
  const pointerX = event.clientX - stageRect.left;
  const pointerY = event.clientY - stageRect.top;
  const preferredLeft = pointerX + 14;
  const left = preferredLeft + tooltip.offsetWidth <= stageRect.width - 8
    ? preferredLeft
    : pointerX - tooltip.offsetWidth - 14;
  tooltip.style.left = `${clamp(left, 8, stageRect.width - tooltip.offsetWidth - 8)}px`;
  tooltip.style.top = `${clamp(pointerY - tooltip.offsetHeight / 2, 8, stageRect.height - tooltip.offsetHeight - 8)}px`;
}

function hidePortfolioChartTooltip(event) {
  document.getElementById("portfolio-chart-tooltip").hidden = true;
  state.portfolioChartHoverIndex = null;
  if (state.portfolioChartData) drawPortfolioChart(event.currentTarget, state.portfolioChartData);
}

