function normalizeNewsScore(value) {
  const raw = Number(value || 0);
  if (!Number.isFinite(raw)) return 0;
  return clamp(raw, -1, 1);
}

function collectKoreaStockNews(data, definition) {
  return (data.news || []).filter((item) => {
    const itemSymbol = normalizeStockSymbol(item.symbol);
    const targetSymbol = normalizeStockSymbol(definition.symbol);
    return String(item.market || "").toUpperCase() === definition.market && itemSymbol === targetSymbol;
  });
}

function directionalNewsEvents(rows) {
  const seenKeys = new Set(), seenTitles = new Set();
  return rows.filter(row => newsJudgment(row).eligible)
    .sort((a, b) => Date.parse(a.published_at) - Date.parse(b.published_at))
    .filter(row => {
      let title = (row.title || "").normalize("NFKC").trim().toLowerCase();
      const sourceSuffix = ` - ${(row.source || "").trim().toLowerCase()}`;
      if (row.source && title.endsWith(sourceSuffix)) title = title.slice(0, -sourceSuffix.length);
      const duplicate = (row.event_key && seenKeys.has(row.event_key)) || (title && seenTitles.has(title));
      if (row.event_key) seenKeys.add(row.event_key);
      if (title) seenTitles.add(title);
      return !duplicate;
    });
}

function collectKoreaStockMovement(data, definition) {
  const target = normalizeStockSymbol(definition.symbol);
  const candidates = (data.movements || []).filter((item) =>
    String(item.market || "").toUpperCase() === definition.market && normalizeStockSymbol(item.symbol) === target,
  );
  if (!candidates.length) return null;
  return candidates.sort((a, b) =>
    Number(new Date(b.detected_at || 0)) - Number(new Date(a.detected_at || 0))
  )[0];
}

function collectKoreaStockQuote(data, definition) {
  const target = normalizeStockSymbol(definition.symbol);
  return ((data.korea_quotes || {}).quotes || []).find((item) =>
    normalizeStockSymbol(item.symbol) === target,
  ) || null;
}

function calculateKoreaProbability(item, definition) {
  const now = Date.now();
  const quote = collectKoreaStockQuote(item, definition);
  const news = directionalNewsEvents(collectKoreaStockNews(item, definition).filter(row => Date.parse(row.published_at) <= now && now - Date.parse(row.published_at) <= 24 * 3600_000));
  const quoteAge = now - Date.parse(String(quote?.quote_time || ""));
  const price = Number(quote?.price);
  const marketOpen = item.korea_quotes?.market_open === true;
  const available = marketOpen && quote?.status === "live"
    && Number.isFinite(quoteAge) && quoteAge >= -60_000 && quoteAge <= 120_000
    && Number.isFinite(price) && price > 0
    && quote.change_pct != null && Number.isFinite(Number(quote.change_pct));
  const unavailableReason = !marketOpen ? "休市或交易状态未确认，暂停预测"
    : "缺少新鲜有效行情，暂停预测";
  const horizons = [
    { key: "15m", label: "15m", hours: 0.25 },
    { key: "1h", label: "1h", hours: 1 },
    { key: "24h", label: "24h", hours: 24 },
  ];

  return horizons.map((horizon) => {
    const windowItems = news.filter((newsItem) => {
      const publishedAt = Date.parse(String(newsItem.published_at || ""));
      return Number.isFinite(publishedAt) && publishedAt <= now && (now - publishedAt) <= horizon.hours * 3600_000;
    });
    if (!available) return {
      horizon: horizon.label, available: false, up_probability: null, down_probability: null,
      confidence: null, direction: "待确认", story_count: windowItems.length,
      headlines: [], reason: unavailableReason,
    };
    let weightedScore = 0;
    let totalWeight = 0;
    let signalStrength = 0;
    for (const row of windowItems) {
      const direction = normalizeNewsScore(row.score);
      const ageHours = (now - Date.parse(String(row.published_at))) / 3600000;
      const recency = Math.exp(-ageHours / 12);
      weightedScore += direction * recency;
      totalWeight += recency;
      signalStrength += Math.abs(direction) * recency;
    }

    const sentimentScore = weightedScore / Math.max(1, totalWeight);
    const liveChangePct = quote.change_pct;
    const movementBoost = clamp(Number(liveChangePct || 0), -1.5, 1.5) * 4;
    const upProbability = clamp(50 + sentimentScore * 36 + movementBoost, 8, 92);
    const downProbability = 100 - upProbability;
    const confidence = Math.round(clamp(
      (signalStrength / 8) * 35 + Math.abs(Number(liveChangePct || 0)) * 8,
      8,
      92,
    ));
    const directionText = upProbability >= 58 ? "偏多" : upProbability <= 42 ? "偏空" : "震荡";
    return {
      horizon: horizon.label,
      available: true,
      up_probability: Number(upProbability.toFixed(1)),
      down_probability: Number(downProbability.toFixed(1)),
      confidence,
      direction: directionText,
      story_count: windowItems.length,
      headlines: windowItems.slice(-2).reverse().map((entry) => String(entry.title || "")),
    };
  });
}

function getKoreaWatchItem(data, definition) {
  return (data.watchlist || []).find((item) =>
    String(item.market || "").toUpperCase() === definition.market
    && normalizeStockSymbol(item.symbol) === normalizeStockSymbol(definition.symbol)
  );
}

function collectKoreaStockMovementHistory(data, definition, limit = 14) {
  const target = normalizeStockSymbol(definition.symbol);
  return (data.movements || [])
    .filter((item) =>
      String(item.market || "").toUpperCase() === definition.market
      && normalizeStockSymbol(item.symbol) === target,
    )
    .sort((left, right) => Date.parse(String(left.detected_at || "")) - Date.parse(String(right.detected_at || "")))
    .slice(-limit);
}

function buildKoreaStockOutlook(definition, data, movement, quote, probabilities) {
  const now = Date.now();
  const cutoff = now - 24 * 3600_000;
  const recentNews = collectKoreaStockNews(data, definition)
    .map((row) => {
      const publishedAt = Date.parse(String(row.published_at || ""));
      return { row, publishedAt };
    })
    .filter((record) => Number.isFinite(record.publishedAt) && record.publishedAt >= cutoff && record.publishedAt <= now)
    .map((record) => record.row);

  let weightedScore = 0;
  let totalWeight = 0;
  const themeRank = new Map();
  const channelSet = new Set();
  const directionalEvents = directionalNewsEvents(recentNews);
  directionalEvents.forEach((item) => {
    const score = normalizeNewsScore(item.score);
    const publishedAt = Date.parse(String(item.published_at || ""));
    const ageHours = Number.isFinite(publishedAt) ? (now - publishedAt) / 3600_000 : 12;
    const weight = Math.exp(-ageHours / 14) * (0.65 + Math.min(0.35, Number(item.source_count || 1) * 0.05));
    weightedScore += score * weight;
    totalWeight += weight;
    const eventType = String(item.event_type || "market_news");
    themeRank.set(eventType, (themeRank.get(eventType) || 0) + Math.abs(score) * (1 + Math.exp(-ageHours / 20)));
    (item.channels || (item.source ? [item.source] : [])).forEach((channel) => {
      if (channel) channelSet.add(String(channel));
    });
  });

  const aggregateScore = totalWeight === 0 ? 0 : weightedScore / totalWeight;
  const positive = directionalEvents.filter(row => newsJudgment(row).polarity === "bullish").length;
  const negative = directionalEvents.filter(row => newsJudgment(row).polarity === "bearish").length;
  const neutral = recentNews.filter(row => newsJudgment(row).polarity === "neutral").length;
  const pending = recentNews.filter(row => newsJudgment(row).polarity === "pending").length;
  const trendScore = Number(quote?.change_pct ?? movement?.change_pct ?? 0);
  const tone = !directionalEvents.length && !neutral ? "样本不足" : aggregateScore > 0.08 ? "偏多" : aggregateScore < -0.08 ? "偏空" : "中性";
  const themes = [...themeRank.entries()]
    .sort((left, right) => right[1] - left[1])
    .slice(0, 2)
    .map(([item]) => eventLabels[item] || item);
  const topForecast = probabilities.find((item) => item.horizon === "24h")
    || probabilities[probabilities.length - 1]
    || null;
  const available = topForecast?.available === true;
  const up = topForecast ? topForecast.up_probability : 50;
  const down = topForecast ? topForecast.down_probability : 50;
  const basePrice = Number(quote?.price ?? movement?.price ?? 0);
  const quotePrices = (quote?.chart || []).map((record) => Number(record[1])).filter(Number.isFinite);
  const historyPrices = quotePrices.length > 2
    ? quotePrices
    : collectKoreaStockMovementHistory(data, definition, 14)
      .map((record) => Number(record.price || 0))
      .filter(Number.isFinite);
  const rangePct = historyPrices.length > 2
    ? (Math.max(...historyPrices) - Math.min(...historyPrices)) / Math.max(...historyPrices) * 100
    : 0;
  const baseMovePct = Math.max(0.4, Math.min(6.8, Math.abs(aggregateScore) * 100));
  const rangeBoost = clamp(rangePct, 0.2, 1.4);
  const trendBoost = clamp(Math.abs(trendScore) * 1.1, 0.25, 2);
  const forecastMove = clamp(baseMovePct + rangeBoost + trendBoost, 0.5, 9.5);
  const expectedLow = basePrice > 0 ? basePrice * (1 - forecastMove / 100) : null;
  const expectedHigh = basePrice > 0 ? basePrice * (1 + forecastMove / 100) : null;
  const confidence = clamp(
    Math.round((topForecast?.confidence || 45) * 0.75 + Math.min(20, directionalEvents.length * 2.8) + Math.abs(trendScore) * 0.7),
    10,
    95,
  );
  const forecastDirection = topForecast ? topForecast.direction : tone;

  const topEvents = directionalEvents
    .map((item) => {
      const publishedAt = Date.parse(String(item.published_at || ""));
      const ageHours = Number.isFinite(publishedAt) ? Math.max(0, (now - publishedAt) / 3600_000) : 999;
      const score = normalizeNewsScore(item.score);
      const weight = Math.exp(-ageHours / 10) * (0.9 + Math.abs(score));
      return { item, weight };
    })
    .sort((left, right) => right.weight - left.weight)
    .slice(0, 3)
    .map((entry) => ({
      title: String(entry.item.title || ""),
      title_zh: entry.item.title_zh,
      title_translation_status: entry.item.title_translation_status,
      url: String(entry.item.url || ""),
      source: String(entry.item.source || "新闻来源"),
      direction: normalizeNewsScore(entry.item.score) > 0 ? "bullish" : normalizeNewsScore(entry.item.score) < 0 ? "bearish" : "neutral",
      event_type: String(entry.item.event_type || "market_news"),
    }));

  const riskOpposite = forecastDirection === "偏多" ? "bearish" : "bullish";
  const opposingEvent = topEvents.find((event) => event.direction === riskOpposite);
  const riskText = opposingEvent
    ? `反向风险：${opposingEvent.title || "最新反向事件"}`
    : "反向风险：突发宏观波动与资金行为切换";

  return {
    summary: {
      tone,
      story_count: recentNews.length,
      channel_count: channelSet.size,
      bullish_count: positive,
      bearish_count: negative,
      neutral_count: neutral,
      pending_count: pending,
      text: `过去24小时收录 ${recentNews.length} 条消息。去重后利多事件 ${positive} 项，利空事件 ${negative} 项。中性消息 ${neutral} 条，待判断 ${pending} 条。${themes.length ? ` 重点方向：${themes.join("、")}` : ""}`,
      key_events: topEvents,
    },
    forecast: available ? {
      available: true,
      tone: forecastDirection,
      up_probability: up,
      down_probability: down,
      confidence,
      expected_move_pct: forecastMove,
      text: `未来24小时研究信号${forecastDirection}，启发式波动范围约 ±${forecastMove.toFixed(2)}%，尚未校准。`,
      expected_low: expectedLow,
      expected_high: expectedHigh,
      base_price: basePrice,
      currency: String(quote?.currency || movement?.currency || "KRW"),
      risk_text: `${riskText}，置信度 ${confidence}%`,
      drivers: topEvents.map((event) => `${event.event_type ? (eventLabels[event.event_type] || "市场消息") : "市场消息"}（${event.direction === "bullish" ? "利多" : event.direction === "bearish" ? "利空" : "中性"}）`),
    } : {
      available: false, tone: "待确认", up_probability: null, down_probability: null,
      confidence: null, expected_move_pct: null, expected_low: null, expected_high: null,
      base_price: null, currency: "KRW", drivers: [],
      text: topForecast?.reason || "输入不足，暂停预测", risk_text: "暂无有效预测区间",
    },
  };
}

function renderKoreaStockProbability(definition, rows) {
  const container = document.getElementById(`kr-stock-probability-${definition.id}`);
  container.replaceChildren();
  if (!rows.length) {
    container.append(emptyState("暂无三星/海力士研究信号", "等待新闻与异动输入"));
    return;
  }
  const fragment = document.createDocumentFragment();
  rows.forEach((row) => {
    const probabilityRow = el("article", "probability-row");
    const identity = el("div", "probability-identity");
    const horizonLabel = row.horizon === "15m" ? "15 分钟" : row.horizon === "1h" ? "1 小时" : "24 小时";
    identity.append(el("strong", "", horizonLabel), el("span", "", row.horizon));
    const up = probabilityCell(row.up_probability, "up");
    const down = probabilityCell(row.down_probability, "down");
    const signalClass = row.direction === "偏多" ? "bullish" : row.direction === "偏空" ? "bearish" : "neutral";
    const signal = el("span", `probability-signal ${signalClass}`, row.direction);
    const confidence = el("div", "probability-confidence");
    confidence.append(el("strong", "", row.confidence == null ? "--" : `${Number(row.confidence).toFixed(0)} 点`), el("span", "", `${row.story_count || 0} 条消息`));
    const drivers = el("div", "probability-drivers");
    (row.headlines || []).forEach((headline) => drivers.append(el("span", "", headline)));
    drivers.append(el("span", "", row.reason || "未校准研究信号"));
    probabilityRow.append(identity, up, down, signal, confidence, drivers);
    fragment.append(probabilityRow);
  });
  container.append(fragment);
}

function collectKoreaStockPriceSeries(data, definition) {
  return collectKoreaStockMovementHistory(data, definition, 14)
    .map((item) => [Number(item.detected_at || 0), Number(item.price || 0)])
    .filter((item) => Number.isFinite(item[1]));
}

function renderKoreaStockPrice(data, definition, movement, quoteData) {
  const container = document.getElementById(`kr-stock-price-${definition.id}`);
  container.replaceChildren();
  const watchItem = getKoreaWatchItem(data, definition);
  const premium = watchItem ? watchItem.adr_premium : null;
  const sourceUrl = quoteData?.source_url || `https://finance.yahoo.com/quote/${encodeURIComponent(definition.symbol)}/`;
  const item = quoteData || movement || {};
  const changePct = Number(item.change_pct || 0);
  const hasChange = item.change_pct != null && Number.isFinite(Number(item.change_pct));
  const hasQuote = ["live","closed"].includes(quoteData?.status) && Number.isFinite(Number(item.price)) && Number(item.price) > 0;
  const changeClass = !hasQuote ? "neutral" : changePct >= 0 ? "positive" : "negative";
  const quoteChart = (quoteData?.chart || []).filter((point) =>
    Array.isArray(point) && Number.isFinite(Number(point[1])),
  );
  const history = collectKoreaStockMovementHistory(data, definition, 14);
  const priceHistory = quoteChart.length
    ? quoteChart.map((record) => Number(record[1]))
    : history.map((record) => Number(record.price || 0)).filter(Number.isFinite);
  const historyHigh = Number(quoteData?.day_high) || (priceHistory.length ? Math.max(...priceHistory) : null);
  const historyLow = Number(quoteData?.day_low) || (priceHistory.length ? Math.min(...priceHistory) : null);
  const identity = el("div", "asset-identity");
  identity.append(
    el("span", "asset-key", definition.symbol.split(".")[0]),
    el("strong", "", definition.shortName),
    instrumentBriefNode(definition),
    el("small", "", `${definition.alias} · ${definition.symbol}`),
  );
  const header = el("div", "asset-card-header");
  const marketOpen = Boolean(data.korea_quotes?.market_open);
  const sourceLabel = quoteData?.status === "stale"
    ? "实时源缺失 ↗"
    : marketOpen ? "最新报价 ↗" : "最近收盘 ↗";
  const source = el("a", "asset-source-link", sourceLabel);
  source.href = sourceUrl;
  source.target = "_blank";
  source.rel = "noopener noreferrer";
  source.title = `打开 ${definition.heading} 行情页；以页面显示的报价时间为准`;
  header.append(identity, source);

  const quote = el("div", "asset-quote-row");
  const current = el("div", "asset-current-price");
  current.append(
    el("strong", "", hasQuote ? formatPrice(item.price) : "--"),
    el("span", "", String(item.currency || "KRW")),
  );
  const change = el("div", `asset-change ${changeClass}`);
  change.append(
    el("strong", "", hasQuote ? hasChange ? `${changePct >= 0 ? "+" : ""}${changePct.toFixed(2)}%` : "--" : "正在连接"),
    el("span", "", "较前收盘"),
  );
  quote.append(current, change);
  const canvas = document.createElement("canvas");
  canvas.className = "asset-sparkline";
  canvas.width = 640;
  canvas.height = 92;
  canvas.setAttribute("aria-label", `${definition.shortName} 当日分钟价格轨迹`);
  const chartSeries = quoteChart.length ? quoteChart : collectKoreaStockPriceSeries(data, definition);
  window.requestAnimationFrame(() => drawAssetSparkline(canvas, chartSeries, changePct >= 0));
  const metrics = el("div", "asset-mini-metrics");
  metrics.append(
    koreaStockMetric("日内高点", historyHigh === null ? "--" : formatPrice(historyHigh)),
    koreaStockMetric("日内低点", historyLow === null ? "--" : formatPrice(historyLow)),
    koreaStockMetric("报价时间", hasQuote ? formatDate(item.quote_time || item.detected_at, true) : "正在连接"),
  );

  const card = el("article", `asset-price-card asset-${definition.id}`);
  card.append(header, quote, canvas, metrics, minuteChartButton({...definition, market:"KR", currency:"KRW"}));
  card.append(definition.id === "hynix" ? renderKoreaPremiumStrip(premium) : renderKoreaPrimaryStrip(definition));
  container.append(card);
}

function renderKoreaPrimaryStrip(definition) {
  const strip = el("div", "korea-premium-strip korea-primary-strip");
  const copy = el("div", "korea-premium-copy");
  copy.append(el("span", "", "KOREA PRIMARY QUOTE"), el("strong", "", "韩国原股基准"));
  const result = el("div", "korea-premium-result");
  result.append(el("strong", "neutral", "KRX 原股"), el("span", "", `${definition.symbol} · 无 ADR 溢价换算`));
  strip.append(copy, result);
  return strip;
}

function renderKoreaPremiumStrip(premium) {
  const strip = el("div", "korea-premium-strip");
  const copy = el("div", "korea-premium-copy");
  copy.append(el("span", "", "SKHY ADR PREMIUM"), el("strong", "", "海力士 ADR 溢价"));
  const available = Boolean(premium?.available) && premium?.premium_pct !== null && premium?.premium_pct !== undefined;
  const value = available ? Number(premium.premium_pct) : null;
  const result = el("div", "korea-premium-result");
  result.append(
    el("strong", value === null ? "neutral" : value >= 0 ? "positive" : "negative", value === null ? "等待报价" : `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`),
    el("span", "", value === null ? (premium?.error || "正在连接韩美行情") : `SKHY $${Number(premium.adr_price_usd || 0).toFixed(2)} · 韩股等值 $${Number(premium.local_equivalent_usd || 0).toFixed(2)}`),
  );
  strip.append(copy, result);
  strip.title = premium?.note || "韩美交易时段不同，溢价仅供参考";
  return strip;
}

function koreaStockMetric(label, value) {
  const metric = el("div");
  metric.append(el("span", "", label), el("strong", "", value));
  return metric;
}

function renderKoreaStockNews(definition, newsItems) {
  const container = document.getElementById(`kr-stock-news-${definition.id}`);
  const countElement = document.getElementById(`kr-stock-news-count-${definition.id}`);
  container.replaceChildren();
  if (!newsItems.length) {
    container.append(emptyState(`暂无${definition.shortName}最新新闻`, "等检测跑完并触发后会自动补齐"));
    if (countElement) countElement.textContent = "0 条";
    return;
  }
  const channelCount = new Set(
    newsItems.flatMap((item) => {
      const channels = item.channels || [];
      if (channels.length) return channels;
      return [item.source || "新闻来源"];
    }),
  ).size;
  countElement.textContent = `${newsItems.length} 条 · ${channelCount} 渠道`;
  const fragment = document.createDocumentFragment();
  newsItems
    .slice(0, 8)
    .forEach((item) => {
      const row = el("article", "asset-news-row");
      const badge = el("span", `asset-news-badge asset-news-${definition.id}`, definition.label);
      const direction = normalizeNewsScore(item.score);
      const directionText = direction > 0 ? "利多" : direction < 0 ? "利空" : "中性";
      const meta = el("div", "asset-news-meta");
      meta.append(
        badge,
        el("span", "event-badge", `${eventLabels[item.event_type] || "市场消息"} · ${directionText}`),
        marketBadge(item),
        el("span", "asset-news-provenance", String(item.source || "新闻来源")),
      );
      if (Number(item.source_count || 1) > 1) {
        meta.append(el("span", "source-confirmation-badge", `${Number(item.source_count)} 源确认`));
      }
      const time = el("time", "news-time", formatDate(item.published_at, true));
      meta.append(time);
      const title = el("h3", "", newsTitle(item));
      appendNewsTranslation(title, item);
      const summary = el("p", "", String(item.summary || ""));
      appendNewsTranslation(summary, item, "summary");
      const impact = el("article", "asset-news-impact");
      impact.append(
        el("strong", `score-value ${confidenceClass(item.score)}`, formatScore(item.score)),
        el("time", "", `发布时间：${formatDate(item.published_at, true)}`),
      );
      const openLink = item.url && /^https?:\/\//i.test(String(item.url))
        ? el("a", "asset-news-link", "查看原文 ↗")
        : null;
      if (openLink) {
        openLink.href = String(item.url);
        openLink.target = "_blank";
        openLink.rel = "noopener noreferrer";
      }
      const copy = el("div", "asset-news-main");
      copy.append(meta, instrumentBriefNode(definition), title, summary, impact);
      if (openLink) copy.append(openLink);
      row.append(copy);
      row.addEventListener("click", () => openDetail(item));
      row.tabIndex = 0;
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") openDetail(item);
      });
      fragment.append(row);
    });
  container.append(fragment);
}

function renderOutlookSummary(summary, keyEvents) {
  const summarySection = el("article", "asset-outlook-section");
  const summaryHeader = el("div", "asset-outlook-header");
  const summaryTitle = el("div", "asset-outlook-title");
  summaryTitle.append(el("span", "", "LAST 24H"), el("strong", "", "过去24小时新闻总结"));
  const summaryTone = summary.tone === "偏多" ? "positive" : summary.tone === "偏空" ? "negative" : "neutral";
  summaryHeader.append(summaryTitle, el("span", `asset-outlook-state ${summaryTone}`, summary.tone || "中性"));
  summarySection.append(summaryHeader, el("p", "asset-outlook-text", summary.text || "正在汇总过去24小时消息"));

  const summaryMetrics = el("div", "asset-outlook-metrics");
  summaryMetrics.append(
    el("span", "", `${Number(summary.story_count || 0)} 条消息`),
    el("span", "positive", `利多 ${Number(summary.bullish_count || 0)}`),
    el("span", "negative", `利空 ${Number(summary.bearish_count || 0)}`),
    el("span", "", `${Number(summary.channel_count || 0)} 渠道`),
  );
  summarySection.append(summaryMetrics);

  const events = el("div", "asset-outlook-events");
  keyEvents.forEach((event) => {
    const link = el("a", "asset-outlook-event", `${newsTitle(event)} ↗`);
    appendNewsTranslation(link, event);
    link.href = String(event.url);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.title = `打开 ${event.source || "新闻来源"} 原文`;
    events.append(link);
  });
  summarySection.append(events);
  return summarySection;
}

function renderKoreaStockOutlook(definition, outlook) {
  const container = document.getElementById(`kr-stock-outlook-${definition.id}`);
  container.replaceChildren();
  if (!outlook || typeof outlook !== "object") {
    container.append(emptyState("暂无可用预测", "请先触发一次标的扫描"));
    return;
  }

  const summary = outlook.summary || {};
  const forecast = outlook.forecast || {};
  const summarySection = renderOutlookSummary(summary, (summary.key_events || []).filter(event => event.url));

  const forecastSection = el("article", "asset-outlook-section");
  const forecastHeader = el("div", "asset-outlook-header");
  const forecastTitle = el("div", "asset-outlook-title");
  forecastTitle.append(el("span", "", "NEXT 24H"), el("strong", "", "未来24小时预测"));
  const forecastTone = forecast.tone === "偏多" ? "positive" : forecast.tone === "偏空" ? "negative" : "neutral";
  forecastHeader.append(forecastTitle, el("span", `asset-outlook-state ${forecastTone}`, forecast.tone || "震荡"));
  forecastSection.append(forecastHeader, el("p", "asset-outlook-text", forecast.text || "正在生成未来24小时研究信号"));

  if (forecast.available !== true) {
    container.append(summarySection, forecastSection);
    return;
  }

  const forecastMetrics = el("div", "asset-outlook-metrics");
  forecastMetrics.append(
    el("span", "positive", `多向 ${Number(forecast.up_probability).toFixed(1)} 点`),
    el("span", "negative", `空向 ${Number(forecast.down_probability).toFixed(1)} 点`),
    el("span", "", `信号强度 ${Number(forecast.confidence || 0).toFixed(0)} 点`),
    el("span", "", `波动 ±${Number(forecast.expected_move_pct || 0).toFixed(2)}%`),
  );
  const low = Number.isFinite(Number(forecast.expected_low)) && Number(forecast.expected_low) > 0
    ? formatPrice(Number(forecast.expected_low))
    : "--";
  const high = Number.isFinite(Number(forecast.expected_high)) && Number(forecast.expected_high) > 0
    ? formatPrice(Number(forecast.expected_high))
    : "--";
  const rangeText = low === "--" || high === "--" ? "--" : `${low}–${high}`;
  const riskText = `基准区间 ${rangeText} ${forecast.currency || "KRW"} · ${forecast.risk_text || ""}`;
  const range = el("div", "asset-outlook-risk", riskText);
  forecastSection.append(forecastMetrics, range);
  container.append(summarySection, forecastSection);
}

function renderKoreaStocks(data) {
  const allNews = KOREA_STOCK_DEFINITIONS.flatMap((definition) => collectKoreaStockNews(data, definition));
  const quoteSnapshot = data.korea_quotes || {};
  const quoteItems = quoteSnapshot.quotes || [];
  const latestQuoteAt = quoteItems
    .map((item) => Date.parse(String(item.quote_time || "")))
    .filter(Number.isFinite)
    .sort((left, right) => right - left)[0];
  const latestNewsAt = allNews
    .map((item) => Date.parse(String(item.published_at || "")))
    .filter(Number.isFinite)
    .sort((left, right) => right - left)[0];
  const channelCount = new Set(allNews.flatMap((item) => item.channels || (item.source ? [item.source] : []))).size;
  const caption = document.getElementById("korea-stock-update-caption");
  const liveDot = document.getElementById("korea-stock-live-dot");
  const liveText = document.getElementById("korea-stock-live-text");
  const newsSync = document.getElementById("korea-stock-news-sync");
  const marketOpen = Boolean(quoteSnapshot.market_open);
  const refreshSeconds = Number(quoteSnapshot.interval_seconds || 5);
  if (caption) caption.textContent = latestQuoteAt
    ? `三星 / 海力士 · 交易时段每 ${refreshSeconds} 秒更新 · 报价于 ${formatDate(latestQuoteAt, true)}`
    : "正在连接三星电子（005930）与 SK 海力士（000660）行情";
  if (liveDot) liveDot.className = quoteSnapshot.restored_from_cache || quoteSnapshot.status === "stale" || quoteSnapshot.status === "error" || quoteItems.length < 2 ? "warning" : marketOpen ? "" : "closed";
  if (liveText) liveText.textContent = quoteSnapshot.restored_from_cache || quoteSnapshot.status === "stale"
    ? "上次行情快照 · 待确认" : quoteItems.length < 2
    ? "行情连接中"
    : marketOpen ? "两只股票行情监控中" : "韩国市场已收盘";
  if (newsSync) newsSync.textContent = latestNewsAt
    ? `新闻同步 ${formatDate(latestNewsAt, true)} · ${channelCount} 渠道`
    : "新闻等待同步";
  KOREA_STOCK_DEFINITIONS.forEach((definition) => {
    const movement = collectKoreaStockMovement(data, definition);
    const quote = collectKoreaStockQuote(data, definition);
    const newsItems = collectKoreaStockNews(data, definition);
    const probabilities = calculateKoreaProbability(data, definition);
    const outlook = buildKoreaStockOutlook(definition, data, movement, quote, probabilities);
    renderKoreaStockPrice(data, definition, movement, quote);
    renderKoreaStockProbability(definition, probabilities);
    renderKoreaStockNews(definition, newsItems);
    renderKoreaStockOutlook(definition, outlook);
  });
}

function refreshKoreaStocks({ silent = false } = {}) {
  return refreshDashboard({ silent })
    .then((data) => {
      if (data && !silent) showToast("三星/海力士监控已更新", "success");
      return data;
    });
}

function renderAdrPremium(premium) {
  const cell = el("div", "watch-premium");
  if (!premium) {
    cell.append(el("strong", "", "--"), el("span", "", "仅海力士计算"));
    return cell;
  }
  if (!premium.available) {
    cell.append(el("strong", "", "等待报价"), el("span", "", premium.error || "正在连接 SKHY 与韩股行情"));
    return cell;
  }
  const value = Number(premium.premium_pct || 0);
  const label = value >= 0 ? "溢价" : "折价";
  const stateClass = value >= 0 ? "premium-positive" : "premium-negative";
  cell.append(
    el("strong", stateClass, `${value >= 0 ? "+" : ""}${value.toFixed(2)}% ${label}`),
    el("span", "", `SKHY $${Number(premium.adr_price_usd).toFixed(2)} · 韩股等值 $${Number(premium.local_equivalent_usd).toFixed(2)}`),
    el("small", "", `₩${Number(premium.local_price_krw).toLocaleString("zh-CN")} · USD/KRW ${Number(premium.krw_per_usd).toFixed(2)} · 10 ADR = 1 股`),
  );
  cell.title = premium.note || "韩美交易时段不同，溢价仅供参考";
  return cell;
}

