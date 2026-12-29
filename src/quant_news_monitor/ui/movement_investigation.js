(function () {
  "use strict";

  const jobs = new Map();
  const queue = [], queued = new Set();
  let active = 0;
  const number = value => value == null || value === "" || typeof value === "boolean" ? null : Number.isFinite(Number(value)) ? Number(value) : null;
  const pct = value => `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
  const snapshotKey = item => JSON.stringify([item.market, item.symbol, item.detected_at, item.quote_time, item.price, item.change_pct, item.relative_volume, item.movement_type,
    typeof verificationFor === "function" && verificationFor(item)?.evidence?.map(row => [row.fingerprint, row.kind])]);
  const targetKey = item => `${item.market}:${String(item.symbol).toUpperCase()}`;

  function assessment(item) {
    const change = number(item.change_pct), price = number(item.price), volume = item.live_extended ? null : number(item.relative_volume);
    const fund = /ETF|ETN|基金|交易所交易|倍做|倍反向/i.test(`${item.name || ""} ${item.asset_type || ""}`);
    const fact = [change === null ? "涨跌幅缺失，暂不判断方向" : `${item.session_label || "本次扫描"} ${pct(change)}`,
      volume === null ? "缺少可比量比" : `成交量为10日均量 ${volume.toFixed(1)} 倍`].join("；") + "。";
    const checks = [];
    let reverse = "有效价格或涨跌基准尚未取得，无法反推比较价；后台正在核对来源。";
    if (price !== null && price > 0 && change !== null && change > -100) {
      const multiple = 1 + change / 100, base = price / multiple;
      reverse = `按本次涨跌幅反推，比较基准约 ${base.toFixed(4)}，每单位变动 ${(price-base).toFixed(4)}；由当前价回到该基准需变动 ${pct((1/multiple-1)*100)}。这是算术反推，不是目标价。`;
      if (fund) checks.push(["产品口径", "该标的按基金／ETN处理；正在核对底层指数、杠杆与溢折价，不使用公司盈利倍数解释。"]);
    }
    if (volume !== null && volume > 0) checks.push(["量能测算", `相对10日均量增减 ${pct((volume-1)*100)}。成交量不区分买卖双方，不能据此计算资金净流入或确认参与者身份。`]);
    return {fact, reverse, checks};
  }

  function sameSnapshot(item, response) {
    const other = response?.movement;
    if (!other) return false;
    const normalized = value => String(value || "").toUpperCase().replace(/\.(SS|SZ|HK|KS|KQ)$/, "").replace(/^0+(?=\d)/, "");
    return response.market === item.market && normalized(response.symbol) === normalized(item.symbol)
      && ["price", "change_pct", "relative_volume"].every(key => number(other[key]) === number(item[key]))
      && String(other.detected_at || "") === String(item.detected_at || "");
  }

  function paragraph(label, value, className = "") {
    const p = el("p", className);
    p.append(el("strong", "mi-label", `${label} `), document.createTextNode(value));
    return p;
  }

  function renderAnalysis(parent, result) {
    const analysis = result.analysis;
    parent.append(paragraph(analysis.method === "automatic" ? "自动核对" : "核实结论", analysis.conclusion));
    const details = el("details", "mi-deep-details");
    details.open = analysis.method === "automatic";
    details.append(el("summary", "", "测算、核对结果与来源"));
    (analysis.facts || []).forEach(text => details.append(paragraph("事实", text)));
    (analysis.calculations || []).forEach(row => details.append(paragraph(row.label || row.title || "测算", row.text || row.detail || "")));
    (analysis.checks || []).forEach(row => details.append(paragraph(row.label || row.title || "核对", row.text || row.detail || "")));
    (analysis.hypotheses || []).forEach(hypothesis => {
      const section = el("section", "mi-hypothesis");
      section.append(el("h4", "", `待验证 · ${hypothesis.cause}`), paragraph("传导逻辑", hypothesis.mechanism));
      if (hypothesis.evidence?.length) section.append(paragraph("支持线索", hypothesis.evidence.join("；")));
      section.append(paragraph("反证／缺口", hypothesis.against), paragraph("如何验证", hypothesis.verify), paragraph("何时推翻", hypothesis.invalidate));
      details.append(section);
    });
    const sources = el("ol", "mi-sources");
    (analysis.sources || []).forEach(source => {
      const safeLink = /^https?:\/\//i.test(source.url || "");
      if (!safeLink && source.scope !== "scanner_snapshot") return;
      const li = el("li"), link = el(safeLink ? "a" : "span", "", `[${source.id}] ${source.title}`);
      if (safeLink) { link.href = source.url; link.target = "_blank"; link.rel = "noopener noreferrer"; }
      const scope = source.scope === "title_only" ? "仅标题" : source.scope === "title_summary" ? "标题与摘要" : source.scope === "scanner_snapshot" ? "行情快照" : "公开资料";
      li.append(link, el("small", "", [source.source, source.published_at ? formatDate(source.published_at) : "发布时间待核实", scope,
        source.timing === "after_detection" ? "晚于异动采样" : ""].filter(Boolean).join(" · ")));
      sources.append(li);
    });
    details.append(sources, el("small", "mi-asof", `分析时间 ${formatDate(analysis.as_of || result.as_of)} · 对应本次异动快照`));
    parent.append(details);
  }

  function paint(node, item, entry) {
    const content = node.querySelector(".mi-ai-content"), button = node.querySelector(".mi-run"), status = node.querySelector(".mi-status");
    content.replaceChildren();
    const busy = entry?.status === "running";
    button.disabled = busy;
    button.textContent = busy ? "自动核对中…" : entry?.status === "error" ? "重试核对" : "更新核对";
    const changed = entry && entry.key !== snapshotKey(item);
    const snapshotNote = changed ? `对应 ${formatDate(entry.item.detected_at)} 采样价 ${entry.item.price}；当前行情已变化。` : "";
    status.textContent = busy ? `${snapshotNote}正在自动核对消息、报价与市场对照` : entry?.error || "";
    status.classList.toggle("mi-error", entry?.status === "error");
    if (entry?.result?.analysis) {
      if (changed) content.append(paragraph("较早快照", snapshotNote));
      renderAnalysis(content, entry.result);
    }
    node.querySelector(".mi-local").hidden = Boolean(entry?.result?.analysis);
  }

  function update(entry) {
    document.querySelectorAll(".movement-investigation").forEach(node => {
      if (node.dataset.target === targetKey(entry.item)) paint(node, node.movementItem, entry);
    });
  }

  async function run(item, force = false) {
    const key = snapshotKey(item);
    if (jobs.get(targetKey(item))?.status === "running") return;
    const entry = {key, item, status:"running", result:null, error:null};
    jobs.set(targetKey(item), entry); update(entry);
    try {
      let response = await api(`/api/movements/investigation?automatic=1${force ? "&force=1" : ""}&market=${encodeURIComponent(item.market)}&symbol=${encodeURIComponent(item.symbol)}`);
      accept(entry, response);
      while (entry.status === "running") {
        await new Promise(resolve => window.setTimeout(resolve, 2500));
        response = await api(`/api/movements/investigation?market=${encodeURIComponent(item.market)}&symbol=${encodeURIComponent(item.symbol)}&movement_signature=${encodeURIComponent(entry.result?.movement_signature || "")}`);
        accept(entry, response);
      }
    } catch (error) { entry.status = "error"; entry.error = error.message; update(entry); }
  }

  function accept(entry, response) {
    if (response.status === "error" && !response.movement?.detected_at) {
      entry.status = "error"; entry.error = response.error || "核实记录不可用，请重试。";
    } else if (!sameSnapshot(entry.item, response)) {
      entry.status = "error"; entry.error = "行情快照已变化，请刷新异动列表后重新核实。";
    } else {
      entry.result = response; entry.status = response.status;
      entry.error = response.error || (response.status === "idle" ? "本次核实已失效，请重新核实。" : "");
    }
    update(entry);
  }

  function queueAutomatic(item, retry = false) {
    const key = snapshotKey(item), previous = jobs.get(targetKey(item));
    if (queued.has(key) || previous?.status === "running" || (!retry && previous?.key === key)) return;
    queued.add(key); queue.push({item, key, force:retry}); drain();
  }

  function drain() {
    while (active < 2 && queue.length) {
      const {item, key, force} = queue.shift(); active++;
      run(item, force).finally(() => {
        active--; queued.delete(key);
        const latest = [...document.querySelectorAll(".movement-investigation")].filter(node => node.dataset.target === targetKey(item)).at(-1);
        if (latest && latest.dataset.snapshot !== key) queueAutomatic(latest.movementItem);
        drain();
      });
    }
  }

  const observed = new Set();
  let cleanupScheduled = false;
  const observer = typeof window.IntersectionObserver === "function" ? new window.IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        observer.unobserve(entry.target); observed.delete(entry.target);
        queueAutomatic(entry.target.movementItem);
      }
    });
  }, {rootMargin: "120px"}) : null;

  function append(parent, item) {
    const node = el("div", "movement-investigation"), local = el("div", "mi-local");
    node.dataset.snapshot = snapshotKey(item);
    node.dataset.target = targetKey(item);
    node.movementItem = item;
    const reasoning = assessment(item);
    local.append(paragraph("量价", reasoning.fact), paragraph("价格反推", reasoning.reverse));
    const details = el("details", "mi-checks");
    details.append(el("summary", "", "自动测算"));
    reasoning.checks.forEach(([label, text]) => details.append(paragraph(label, text)));
    local.append(details);
    const content = el("div", "mi-ai-content"), actions = el("div", "mi-actions");
    const button = el("button", "mi-run", "更新核对");
    button.type = "button";
    button.setAttribute("aria-label", `更新 ${item.name || item.symbol} 的自动核对`);
    button.addEventListener("click", () => queueAutomatic(item, true));
    const status = el("span", "mi-status"); status.setAttribute("role", "status");
    actions.append(button, status);
    node.append(local, content, actions);
    node.addEventListener("click", event => event.stopPropagation());
    node.addEventListener("keydown", event => event.stopPropagation());
    parent.append(node);
    paint(node, item, jobs.get(node.dataset.target));
    if (observer) {
      observed.add(node); observer.observe(node);
      // Rows are assembled in a detached DocumentFragment. Prune only after the
      // synchronous render has attached the whole batch to the document.
      if (!cleanupScheduled) {
        cleanupScheduled = true;
        Promise.resolve().then(() => {
          cleanupScheduled = false;
          for (const old of observed) if (!old.isConnected) { observer.unobserve(old); observed.delete(old); }
        });
      }
    } else queueAutomatic(item);
  }

  window.MovementInvestigation = {append, assessment, sameSnapshot};
})();
