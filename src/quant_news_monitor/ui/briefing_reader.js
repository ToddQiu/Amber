"use strict";

// Modular 5-tab + 2nd-level slide-over drawer reader for 早报晚报 (briefings view).
window.BriefingReader = (() => {
  const TABS = [
    ["overview", "总览"],
    ["narrative", "主线与推演"],
    ["market", "市场与盘面"],
    ["holdings", "持仓与财报"],
    ["appendix", "新闻与附录"],
  ];

  let currentEdition = "";
  let activeTab = "overview";
  let drawerRefs = null;
  let lastTrigger = null;

  const node = (tag, className = "", textContent = "") => el(tag, className, textContent);

  function ensureDrawer() {
    if (drawerRefs) return drawerRefs;
    if (!document.body || typeof document.body.append !== "function") return null;
    const backdrop = node("div", "br-drawer-backdrop");
    backdrop.hidden = true;
    const panel = node("aside", "br-drawer");
    panel.id = "reader-drawer";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");
    panel.setAttribute("aria-labelledby", "br-drawer-title");
    panel.hidden = true;

    const head = node("div", "br-drawer-head");
    const titles = node("div");
    const kicker = node("div", "br-drawer-kicker");
    const title = node("h3", "br-drawer-title");
    title.id = "br-drawer-title";
    titles.append(kicker, title);

    const closeBtn = node("button", "secondary-button", "关闭");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", "关闭二级详情");
    head.append(titles, closeBtn);

    const body = node("div", "br-drawer-body");
    panel.append(head, body);
    document.body.append(backdrop, panel);

    const close = () => {
      backdrop.classList.remove("open");
      panel.classList.remove("open");
      backdrop.hidden = true;
      panel.hidden = true;
      if (lastTrigger && typeof lastTrigger.focus === "function") lastTrigger.focus();
      lastTrigger = null;
    };

    closeBtn.addEventListener("click", close);
    backdrop.addEventListener("click", close);
    window.addEventListener?.("keydown", event => {
      if (event.key === "Escape" && !panel.hidden) close();
    });

    drawerRefs = { backdrop, panel, kicker, title, body, closeBtn, close };
    return drawerRefs;
  }

  function openDrawer(kickerText, titleText, buildBody, trigger = null) {
    const drawer = ensureDrawer();
    if (!drawer) return;
    lastTrigger = trigger;
    drawer.kicker.textContent = kickerText || "二级详情";
    drawer.title.textContent = titleText || "";
    drawer.body.replaceChildren();
    buildBody(drawer.body);
    drawer.backdrop.hidden = false;
    drawer.panel.hidden = false;
    drawer.backdrop.classList.add("open");
    drawer.panel.classList.add("open");
    drawer.body.scrollTop = 0;
    drawer.closeBtn.focus?.();
  }

  function closeDrawer() {
    drawerRefs?.close();
  }

  function signalPill(signal, signals) {
    const cls = signal === "bullish" ? "positive" : signal === "bearish" ? "negative" : signal === "mixed" ? "warning" : "";
    const label = signal === "unknown" ? "观察" : signals[signal] || "观察";
    return node("span", `br-pill ${cls}`.trim(), label);
  }

  function portfolioDetailText(row, zone, stamp) {
    const amt = typeof row.daily_pnl === "number" && Number.isFinite(row.daily_pnl)
      ? `${row.daily_pnl > 0 ? "+" : ""}${row.daily_pnl.toLocaleString("zh-CN", { maximumFractionDigits: 2 })} ${row.currency || ""}`.trim()
      : "";
    const cov = Number.isFinite(row.total) && row.total > 0 ? `覆盖 ${row.covered ?? 0}/${row.total}` : "";
    return [amt, cov, row.quote_time && stamp(row.quote_time, zone), row.status === "partial" ? "部分估算" : "", !amt && !row.quote_time ? row.note || "待补行情" : ""].filter(Boolean).join(" · ");
  }

  function render(body, record, h) {
    const report = record?.report;
    if (!report) return false;
    const editionKey = `${record?.id || ""}:${report.session_date || ""}:${report.kind || ""}`;
    if (editionKey !== currentEdition) {
      currentEdition = editionKey;
      activeTab = "overview";
      closeDrawer();
    }

    const zone = report.window?.timezone || "Asia/Shanghai";
    const refs = h.evidenceById(report.narrative);
    const narrative = report.narrative || null;
    const front = report.front_page || null;
    const marketDetail = report.market_detail || null;
    const verifications = (report.reverse_verifications || []).filter(h.isExplainableVerification);
    const nonEmptySections = (report.sections || []).filter(sec => (sec.rows || []).length || sec.summary);
    const nonEmptyUs = (report.us_update || []).filter(sec => (sec.rows || []).length || sec.summary);
    const focusRows = report.focus || [];
    const earningRows = report.earnings || [];
    const newsRows = report.news || [];
    const quoteRows = report.quotes || [];
    const eventRows = report.events || [];

    const counts = {
      overview: 0,
      narrative: (narrative?.reasoning?.length || 0) + (narrative?.hypotheses?.length || 0) + nonEmptySections.length,
      market: (marketDetail?.sectors?.length || 0) + (marketDetail?.leaders?.length || 0) + verifications.length + nonEmptyUs.reduce((s, x) => s + (x.rows?.length || 0), 0),
      holdings: focusRows.length + earningRows.length,
      appendix: newsRows.length || quoteRows.length,
    };

    // Header meta bar + 5-module tab strip
    const headerBar = node("div", "br-header-bar");
    const metaStrip = node("div", "br-meta-strip");
    metaStrip.append(node("span", "", `${report.session_date || ""} · ${zone} · 窗口 ${h.stamp(report.window?.start, zone)} — ${h.stamp(report.window?.end, zone)} · 生成 ${h.stamp(report.generated_at, zone)}`));

    const metaPills = node("div", "br-meta-pills");
    if (report.sentiment_snapshot) {
      const snap = report.sentiment_snapshot;
      const moodScore = snap.market_mood?.score;
      const cnnScore = snap.cnn?.score;
      const label = [
        typeof moodScore === "number" ? `情绪 ${moodScore.toFixed(1)}` : "",
        typeof cnnScore === "number" ? `CNN ${Math.round(cnnScore)}` : "",
      ].filter(Boolean).join(" · ") || "情绪快照";
      const pill = node("button", "br-pill info", `${label} ▸`);
      pill.type = "button";
      pill.title = "点击查看生成时锁定的市场情绪明细";
      pill.addEventListener("click", () => openDrawer("生成时锁定情绪快照", snap.title || "市场情绪明细", box => {
        if (snap.summary) box.append(node("p", "br-drawer-box", snap.summary));
        for (const row of snap.rows || []) {
          const item = node("div", "br-drawer-block");
          item.append(node("strong", "", row.title || ""));
          if (row.detail) item.append(node("p", "", row.detail));
          if (row.url) item.append(h.link(row.source || "查看来源", row.url));
          box.append(item);
        }
      }, pill));
      metaPills.append(pill);
    }
    if (report.late) {
      metaPills.append(node("span", "br-pill warning", report.editorial_version === 2 ? "更新版 · 窗口截稿" : "补生成记录"));
    }
    if (metaPills.children.length) metaStrip.append(metaPills);
    headerBar.append(metaStrip);

    const tabList = node("div", "br-tabs");
    tabList.setAttribute("role", "tablist");
    tabList.setAttribute("aria-label", "早晚报模块导航");
    const tabButtons = new Map();
    const tabPanels = new Map();

    const activate = id => {
      activeTab = id;
      for (const [key, btn] of tabButtons) {
        const on = key === id;
        btn.classList.toggle("active", on);
        btn.setAttribute("aria-selected", String(on));
        btn.tabIndex = on ? 0 : -1;
      }
      for (const [key, panel] of tabPanels) {
        panel.hidden = key !== id;
      }
    };

    TABS.forEach(([id, label], idx) => {
      const btn = node("button", `br-tab${id === activeTab ? " active" : ""}`);
      btn.type = "button";
      btn.id = `br-tab-${id}`;
      btn.dataset.brTab = id;
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", String(id === activeTab));
      btn.setAttribute("aria-controls", `br-panel-${id}`);
      btn.tabIndex = id === activeTab ? 0 : -1;
      btn.append(node("span", "", label));
      if (counts[id] > 0) btn.append(node("span", "br-tab-count", String(counts[id])));
      btn.addEventListener("click", () => activate(id));
      btn.addEventListener("keydown", event => {
        const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
        const nextIdx = event.key === "Home" ? 0 : event.key === "End" ? TABS.length - 1 : step ? (idx + step + TABS.length) % TABS.length : -1;
        if (nextIdx < 0) return;
        event.preventDefault();
        const nextId = TABS[nextIdx][0];
        activate(nextId);
        tabButtons.get(nextId)?.focus?.();
      });
      tabButtons.set(id, btn);
      tabList.append(btn);
    });
    headerBar.append(tabList);

    const stage = node("div", "br-stage");
    const makePanel = id => {
      const panel = node("section", "br-panel");
      panel.id = `br-panel-${id}`;
      panel.dataset.brPanel = id;
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", `br-tab-${id}`);
      panel.hidden = id !== activeTab;
      tabPanels.set(id, panel);
      stage.append(panel);
      return panel;
    };

    const jumpLink = (label, targetTab) => {
      const btn = node("button", "text-button", label);
      btn.type = "button";
      btn.addEventListener("click", () => activate(targetTab));
      return btn;
    };

    // =========================================================================
    // TAB 1: 总览 (Executive 1-screen digest + module directory)
    // =========================================================================
    const overviewPanel = makePanel("overview");

    // 1.1 Executive Hero Card
    const hero = node("div", "br-hero");
    const heroMeta = node("div", "br-meta-pills");
    if (narrative) heroMeta.append(node("span", "br-pill info", h.narrativeMode(narrative)));
    if (report.coverage?.news_total != null) heroMeta.append(node("span", "br-pill", `窗口新闻 ${report.coverage.news_total} 条`));
    if (report.coverage?.quote_available != null && report.coverage?.quote_total != null) {
      heroMeta.append(node("span", "br-pill", `行情覆盖 ${report.coverage.quote_available}/${report.coverage.quote_total}`));
    }
    if (heroMeta.children.length) hero.append(heroMeta);
    hero.append(h.cited("h3", "br-hero-headline", narrative?.headline || report.summary || report.title || "本期总览", refs));
    const overviewCopy = narrative?.overview || (narrative?.headline && report.summary ? report.summary : "");
    if (overviewCopy) hero.append(h.cited("p", "br-hero-overview", overviewCopy, refs));
    overviewPanel.append(hero);

    // 1.2 Compact 4-col Market Index Grid
    if (front?.markets?.length) {
      const idxSec = node("div");
      const head = node("div", "br-sec-head");
      head.append(node("h3", "", "主要市场收盘速览"), jumpLink("板块与盘面详情 →", "market"));
      const grid = node("div", "br-index-grid");
      for (const row of front.markets) {
        const card = node("div", "br-index-card");
        const top = node("div", "br-index-top");
        const nameEl = node("span", "br-index-name", h.text(row.name || row.label));
        if (row.ref) nameEl.append(h.reference(row.ref, refs.get(row.ref)?.url));
        top.append(nameEl);
        if (row.market) top.append(node("span", "br-pill", row.market));
        const vals = node("div", "br-index-vals");
        vals.append(
          node("span", `br-index-pct ${h.direction(row.change_pct)}`.trim(), h.pct(row.change_pct)),
          node("span", "br-index-price", Number.isFinite(row.price) ? h.number(row.price) : ""),
        );
        const meta = [row.session_date, row.source].filter(Boolean).join(" · ") || row.reason || "待补收盘数据";
        card.append(top, vals, node("div", "br-index-meta", meta));
        grid.append(card);
      }
      idxSec.append(head, grid);
      overviewPanel.append(idxSec);
    }

    // 1.3 Two-column core: Major Events + Readings | Portfolios + Watchpoints
    const hasCoreLeft = Boolean(front?.events?.length || front?.market_analysis?.length);
    const hasCoreRight = Boolean(front?.portfolios?.length || narrative?.watchpoints?.length);
    if (hasCoreLeft || hasCoreRight) {
      const split = node("div", hasCoreLeft && hasCoreRight ? "br-split" : "br-stack");

      if (hasCoreLeft) {
        const leftCard = node("div", "br-card");
        const head = node("div", "br-sec-head");
        head.append(node("h3", "", "重大事件"), node("span", "br-sec-sub", front?.events?.length ? "点击展开二级详情" : ""));
        leftCard.append(head);
        if (front?.events?.length) {
          const stack = node("div", "br-stack");
          for (const ev of front.events) {
            const btn = node("button", "br-click-card");
            btn.type = "button";
            const top = node("div", "br-click-card-top");
            top.append(node("span", "", [ev.source, ev.published_at && h.stamp(ev.published_at, zone)].filter(Boolean).join(" · ")));
            if (ev.ref) top.append(node("span", "br-pill info", `[${ev.ref}]`));
            const titleEl = node("div", "br-click-card-title", h.text(ev.title));
            btn.append(top, titleEl);
            if (ev.summary) btn.append(h.cited("p", "br-click-card-desc", ev.summary, refs));
            const foot = node("div", "br-click-card-foot");
            foot.append(node("span", "", "查看详情与原文 →"));
            btn.append(foot);
            btn.addEventListener("click", () => openDrawer(
              [ev.source, ev.published_at && h.stamp(ev.published_at, zone)].filter(Boolean).join(" · ") || "重大事件",
              h.text(ev.title),
              box => {
                if (ev.summary) {
                  const b = node("div", "br-drawer-block");
                  b.append(node("div", "br-drawer-block-label", "事件摘要"), h.cited("p", "", ev.summary, refs));
                  box.append(b);
                }
                const refObj = ev.ref ? refs.get(ev.ref) : null;
                if (refObj) {
                  const b = node("div", "br-drawer-box");
                  b.append(node("div", "br-drawer-block-label", `冻结依据 [${refObj.id}]`), node("p", "", [refObj.label, refObj.as_of && h.stamp(refObj.as_of, zone)].filter(Boolean).join(" · ")));
                  box.append(b);
                }
                if (ev.url) {
                  const linkWrap = node("div", "br-drawer-block");
                  linkWrap.append(h.link("打开原始报道链接 ↗", ev.url));
                  box.append(linkWrap);
                }
              },
              btn,
            ));
            stack.append(btn);
          }
          leftCard.append(stack);
        } else {
          leftCard.append(node("p", "quiet-note", "本期暂无已核验的重大事件。"));
        }

        if (front?.market_analysis?.length) {
          const readings = node("div", "br-readings");
          readings.append(node("h4", "", "指数走势解读"));
          const ul = node("ul");
          for (const row of front.market_analysis) {
            const li = node("li");
            li.append(h.annotated("span", row.text, refs, row.refs));
            ul.append(li);
          }
          readings.append(ul);
          leftCard.append(readings);
        }
        split.append(leftCard);
      }

      if (hasCoreRight) {
        const rightCol = node("div", "br-stack");
        if (front?.portfolios?.length) {
          const pCard = node("div", "br-card");
          const head = node("div", "br-sec-head");
          head.append(node("h3", "", "持仓组合表现"), jumpLink("持仓与财报 →", "holdings"));
          pCard.append(head);
          const stack = node("div", "br-stack");
          for (const row of front.portfolios) {
            const line = node("div", "br-portfolio-row");
            const left = node("div");
            left.append(node("strong", "", h.text(row.name || row.label)), node("small", "", portfolioDetailText(row, zone, h.stamp)));
            const right = node("div", `br-portfolio-pct ${h.direction(row.change_pct)}`.trim(), h.pct(row.change_pct));
            line.append(left, right);
            stack.append(line);
          }
          pCard.append(stack);
          rightCol.append(pCard);
        }

        if (narrative?.watchpoints?.length) {
          const wCard = node("div", "br-card");
          const head = node("div", "br-sec-head");
          head.append(node("h3", "", report.kind === "morning" ? "今天验证什么" : "下一交易日观察"), jumpLink("完整推演 →", "narrative"));
          wCard.append(head);
          const stack = node("div", "br-stack");
          narrative.watchpoints.forEach((wp, i) => {
            const item = node("div", "br-watch-item");
            item.append(h.cited("strong", "", `${i + 1}. ${wp.condition || ""}`, refs));
            if (wp.confirms) {
              const p = node("p");
              p.append(node("span", "positive", "支持："), h.cited("span", "", wp.confirms, refs));
              item.append(p);
            }
            if (wp.weakens) {
              const p = node("p");
              p.append(node("span", "negative", "削弱："), h.cited("span", "", wp.weakens, refs));
              item.append(p);
            }
            stack.append(item);
          });
          wCard.append(stack);
          rightCol.append(wCard);
        }
        split.append(rightCol);
      }
      overviewPanel.append(split);
    }

    // 1.4 Quick Module Directory Cards
    const dirWrap = node("div");
    const dirHead = node("div", "br-sec-head");
    dirHead.append(node("h3", "", "二级模块导览"), node("span", "br-sec-sub", "按需切入深度内容，不拉长首屏"));
    const dirGrid = node("div", "br-dir-grid");
    const dirSpecs = [
      ["narrative", "主线与推演", `${narrative?.reasoning?.length || 0} 条推理 · ${narrative?.market_views?.length || 0} 地市场`, "传导逻辑、反向解释、四地主线与往期回看"],
      ["market", "市场与盘面", `${marketDetail?.sectors?.length || 0} 板块 · ${marketDetail?.leaders?.length || 0} 龙头${verifications.length ? ` · ${verifications.length} 反推` : ""}`, "分市场筛选板块排行、资金流、龙头与美股分时"],
      ["holdings", "持仓与财报", `${focusRows.length} 关注标的 · ${earningRows.length} 财报`, "默认持仓优先，按方向与关键词快速过滤"],
      ["appendix", "新闻与附录", `${newsRows.length} 条新闻 · ${quoteRows.length} 行情`, "按相关性筛选新闻流，原始表格折叠收纳"],
    ];
    for (const [id, title, countText, desc] of dirSpecs) {
      const card = node("button", "br-dir-card");
      card.type = "button";
      const top = node("div", "br-dir-head");
      top.append(node("span", "", title), node("span", "", "进入 →"));
      card.append(top, node("div", "br-dir-count", countText), node("div", "br-dir-desc", desc));
      card.addEventListener("click", () => activate(id));
      dirGrid.append(card);
    }
    dirWrap.append(dirHead, dirGrid);
    overviewPanel.append(dirWrap);

    // =========================================================================
    // TAB 2: 主线与推演 (Reasoning chains, 4-market 2x2, hypotheses, sections, review)
    // =========================================================================
    const narrativePanel = makePanel("narrative");
    const narHead = node("div", "br-sec-head");
    narHead.append(node("h3", "", "核心主线与推理链"), jumpLink("← 返回总览", "overview"));
    narrativePanel.append(narHead);

    if (narrative?.reasoning?.length) {
      const stack = node("div", "br-stack");
      narrative.reasoning.forEach((row, index) => {
        const card = node("button", "br-click-card");
        card.type = "button";
        const top = node("div", "br-click-card-top");
        top.append(node("span", "br-pill info", `推理 #${index + 1}`), node("span", "", "展开完整反证与引用 →"));
        card.append(top, h.cited("div", "br-click-card-title", row.hypothesis || "驱动假说", refs));
        const preview = node("div", "br-reason-preview");
        if (row.mechanism) {
          const b = node("div", "br-reason-box");
          b.append(node("span", "", "传导逻辑"), h.cited("div", "", row.mechanism, refs));
          preview.append(b);
        }
        if (row.validation) {
          const b = node("div", "br-reason-box");
          b.append(node("span", "", "如何验证"), h.cited("div", "", row.validation, refs));
          preview.append(b);
        }
        if (preview.children.length) card.append(preview);
        card.addEventListener("click", () => openDrawer(
          `主线推演 #${index + 1}`,
          row.hypothesis || "驱动假说",
          box => {
            if (row.phenomenon) {
              const b = node("div", "br-drawer-block");
              b.append(node("div", "br-drawer-block-label", "观察到的现象"), h.cited("p", "", row.phenomenon, refs));
              box.append(b);
            }
            if (row.mechanism) {
              const b = node("div", "br-drawer-block");
              b.append(node("div", "br-drawer-block-label", "传导逻辑"), h.cited("p", "", row.mechanism, refs));
              box.append(b);
            }
            const supRefs = h.narrativeRefs(narrative, row.supporting_refs, zone, "支持依据");
            if (supRefs.children.length) box.append(supRefs);
            if (row.alternative) {
              const b = node("div", "br-drawer-box");
              b.append(node("div", "br-drawer-block-label", "另一种解释 / 反向风险"), h.cited("p", "", row.alternative, refs));
              box.append(b);
            }
            const conRefs = h.narrativeRefs(narrative, row.contrary_refs, zone, "反向证据");
            if (conRefs.children.length) box.append(conRefs);
            if (row.validation) {
              const b = node("div", "br-drawer-block");
              b.append(node("div", "br-drawer-block-label", "如何验证"), h.cited("p", "", row.validation, refs));
              box.append(b);
            }
          },
          card,
        ));
        stack.append(card);
      });
      narrativePanel.append(stack);
    } else if (!narrative?.market_views?.length && !narrative?.hypotheses?.length && !nonEmptySections.length) {
      narrativePanel.append(node("p", "quiet-note", "本期未生成扩展叙事推演，可切换至「新闻与附录」查看原始摘要与依据。"));
    }

    if (narrative?.market_views?.length) {
      const wrap = node("div");
      const head = node("div", "br-sec-head");
      head.append(node("h3", "", "四地市场：各自在交易什么"));
      const grid = node("div", "br-market-grid");
      for (const row of narrative.market_views) {
        const card = node("article", "br-market-card");
        const title = node("h4");
        title.append(node("span", "br-pill info", row.market || ""), node("span", "", h.names[row.market] || row.market || ""));
        card.append(title, h.cited("p", "br-market-lead", row.summary, refs));
        if (row.drivers) card.append(h.cited("p", "", `驱动：${row.drivers}`, refs));
        if (row.watch) card.append(h.cited("p", "", `验证：${row.watch}`, refs));
        if (row.update) card.append(h.cited("p", "", `较上期：${row.update}`, refs));
        const r = h.narrativeRefs(narrative, row.refs, zone);
        if (r.children.length) card.append(r);
        grid.append(card);
      }
      wrap.append(head, grid);
      narrativePanel.append(wrap);
    }

    if (narrative?.hypotheses?.length) {
      const labels = { bullish: "利好", bearish: "利空", neutral: "中性" };
      const card = node("div", "br-card");
      const head = node("div", "br-sec-head");
      head.append(node("h3", "", "叙事逻辑与验证条件"));
      card.append(head, h.table(
        ["事件", "涉及板块", "信号", "影响说明", "观察标的 / 验证条件"],
        narrative.hypotheses.map(row => [
          h.annotated("span", row.event, refs, row.refs),
          row.sector,
          node("span", row.signal === "bullish" ? "positive" : row.signal === "bearish" ? "negative" : "", labels[row.signal] || "待核实"),
          h.cited("span", "", row.impact, refs),
          h.cited("span", "", [row.target, row.validation].filter(Boolean).join(" · "), refs),
        ]),
      ));
      narrativePanel.append(card);
    }

    if (nonEmptySections.length) {
      const secWrap = node("div", "br-stack");
      for (const sec of nonEmptySections) {
        const det = node("details", "br-accordion");
        det.open = nonEmptySections.length <= 3;
        det.append(node("summary", "", `${sec.title}${sec.rows?.length ? `（${sec.rows.length} 条）` : ""}`));
        const inner = node("div", "br-accordion-body br-list");
        if (sec.summary) inner.append(h.cited("p", "br-list-row-sub", sec.summary, refs));
        for (const row of sec.rows || []) {
          const item = node("article", "br-list-row");
          const line = node("div", "br-list-row-main");
          line.append(h.annotated("span", row.title, refs, row.refs, row.url));
          item.append(line);
          if (row.detail) item.append(h.cited("p", "br-list-row-sub", row.detail, refs));
          const meta = [row.source, row.phase ? h.stamp(row.as_of, zone, true) : h.sourceStamp(row.as_of, zone)].filter(Boolean).join(" · ");
          if (meta) item.append(node("span", "briefing-report-source", meta));
          inner.append(item);
        }
        det.append(inner);
        secWrap.append(det);
      }
      narrativePanel.append(secWrap);
    }

    if (report.narrative_review?.items?.length) {
      const revDet = node("details", "br-accordion");
      revDet.append(node("summary", "", `前一日推理验证与一周回看（${report.narrative_review.items.length} 项）`));
      const revBody = node("div", "br-accordion-body");
      h.renderNarrativeReview(revBody, report.narrative_review, zone);
      revDet.append(revBody);
      narrativePanel.append(revDet);
    }

    if (report.review?.items?.length) {
      const oldRev = node("details", "br-accordion");
      oldRev.append(node("summary", "", `${report.kind === "morning" ? "上个交易日观点回顾" : "当日盘前观点核对"}（${report.review.items.length} 项）`));
      const revBody = node("div", "br-accordion-body");
      revBody.append(h.table(
        ["标的", "盘前消息方向", "收盘涨跌", "核对"],
        report.review.items.map(row => [
          `${row.name || row.symbol} · ${row.symbol}`,
          h.signals[row.signal] || "证据不足",
          node("span", h.direction(row.change_pct), h.pct(row.change_pct)),
          row.matched === true ? "方向一致" : row.matched === false ? "方向不一致" : "未计分",
        ]),
      ));
      oldRev.append(revBody);
      narrativePanel.append(oldRev);
    }

    if (narrative?.limitations?.length) {
      const lim = node("ul", "briefing-report-list briefing-quality");
      narrative.limitations.forEach(item => lim.append(h.cited("li", "", item, refs)));
      narrativePanel.append(lim);
    }

    // =========================================================================
    // TAB 3: 市场与盘面 (Filterable sectors, leaders, activity, US update, explainable reverse checks)
    // =========================================================================
    const marketPanel = makePanel("market");
    let marketFilter = "ALL";
    const mToolbar = node("div", "br-toolbar");
    const mGroup = node("div", "br-toolbar-group");
    mGroup.append(node("span", "br-sec-sub", "市场筛选："));
    const mButtons = new Map();
    const mContent = node("div", "br-stack");

    const renderMarketTabBody = () => {
      mContent.replaceChildren();
      const matchMkt = row => marketFilter === "ALL" || row.market === marketFilter;

      // Explainable reverse verifications (hidden if none!)
      const visibleRv = verifications.filter(matchMkt);
      if (visibleRv.length) {
        const rvCard = node("div", "br-card");
        const head = node("div", "br-sec-head");
        head.append(
          node("h3", "", "异动反推验证"),
          node("span", "br-sec-sub", report.reverse_verifications_derived ? "依据本期截稿存档补算 · 已自动过滤不可反推项" : `${visibleRv.length} 条可核验`),
        );
        const grid = node("div", "br-rv-grid");
        for (const row of visibleRv) {
          const det = node("details", "br-rv-card reverse-check");
          const label = [row.name !== row.symbol && row.name, `${row.market} · ${row.symbol}`, h.pct(row.change_pct),
            h.stamp(row.detected_at, zone), `同向 ${row.support_count || 0} / 反向 ${row.contrary_count || 0} / 事后 ${row.followup_count || 0}`].filter(Boolean);
          det.append(node("summary", "", label.join(" · ")), verificationBody(row, zone));
          grid.append(det);
        }
        rvCard.append(head, grid);
        mContent.append(rvCard);
      }

      // Sectors & Leaders side by side
      const sectors = (marketDetail?.sectors || []).filter(matchMkt);
      const leaders = (marketDetail?.leaders || []).filter(matchMkt);
      if (marketDetail?.sectors?.length || marketDetail?.leaders?.length) {
        const cols = node("div", "br-split-even");

        const secCard = node("div", "br-card");
        secCard.append(node("div", "br-sec-head"));
        secCard.children[0].append(node("h3", "", "板块涨跌排行"), node("span", "br-sec-sub", `${sectors.length} 项`));
        if (sectors.length) {
          const list = node("div", "br-list");
          for (const row of sectors) {
            const item = node("div", "br-list-row");
            const top = node("div", "br-list-row-line");
            const main = node("div", "br-list-row-main");
            main.append(node("span", "br-pill", h.names[row.market] || row.market), node("strong", "", h.text(row.name)));
            top.append(main, node("span", `br-list-row-num ${h.direction(row.change_pct)}`.trim(), h.pct(row.change_pct)));
            const sub = [row.rank != null ? `排名第 ${row.rank}` : "", row.session_date, row.source, row.note].filter(Boolean).join(" · ");
            item.append(top);
            if (sub) item.append(node("div", "br-list-row-sub", sub));
            list.append(item);
          }
          secCard.append(list);
        } else {
          secCard.append(node("p", "quiet-note", "当前市场筛选下暂无板块记录。"));
        }

        const leadCard = node("div", "br-card");
        leadCard.append(node("div", "br-sec-head"));
        leadCard.children[0].append(node("h3", "", "代表龙头股"), node("span", "br-sec-sub", `${leaders.length} 项`));
        if (leaders.length) {
          const list = node("div", "br-list");
          for (const row of leaders) {
            const item = node("div", "br-list-row");
            const top = node("div", "br-list-row-line");
            const main = node("div", "br-list-row-main");
            main.append(
              node("span", "br-pill", h.names[row.market] || row.market),
              node("strong", "", [row.name, row.symbol].filter(Boolean).join(" · ")),
            );
            top.append(main, node("span", `br-list-row-num ${h.direction(row.change_pct)}`.trim(), h.pct(row.change_pct)));
            const sub = [row.sector, row.session_date, row.source].filter(Boolean).join(" · ");
            item.append(top);
            if (sub) item.append(node("div", "br-list-row-sub", sub));
            list.append(item);
          }
          leadCard.append(list);
        } else {
          leadCard.append(node("p", "quiet-note", "当前市场筛选下暂无龙头记录。"));
        }
        cols.append(secCard, leadCard);
        mContent.append(cols);
      }

      // Volume & Capital Flow table
      const activity = (marketDetail?.activity || []).filter(matchMkt);
      if (activity.length) {
        const actCard = node("div", "br-card");
        const head = node("div", "br-sec-head");
        head.append(node("h3", "", "成交量与主力资金流向"));
        actCard.append(head, h.table(
          ["市场 / 交易日", "成交量", "成交额", "主力净流入", "来源与覆盖"],
          activity.map(row => [
            [row.name || h.names[row.market] || row.market, row.session_date].filter(Boolean).join(" · "),
            h.amount(row.volume, row.volume_unit, row.volume_change_pct),
            h.amount(row.turnover, row.currency, row.turnover_change_pct),
            h.amount(row.main_net_flow, row.currency, null, true),
            h.sourceCell(row, zone),
          ]),
        ));
        for (const row of marketDetail.analysis || []) actCard.append(h.annotated("p", row.text, refs, row.refs));
        mContent.append(actCard);
      }

      // US intraday / published earnings update
      if (nonEmptyUs.length && (marketFilter === "ALL" || marketFilter === "US")) {
        for (const sec of nonEmptyUs) {
          const card = node("div", "br-card");
          const head = node("div", "br-sec-head");
          head.append(node("h3", "", sec.title), node("span", "br-sec-sub", `${sec.rows?.length || 0} 条`));
          card.append(head);
          if (sec.summary) card.append(h.cited("p", "br-list-row-sub", sec.summary, refs));
          const list = node("div", "br-list");
          for (const row of sec.rows || []) {
            const item = node("article", "br-list-row");
            const line = node("div", "br-list-row-main");
            line.append(h.annotated("span", row.title, refs, row.refs, row.url));
            item.append(line);
            if (row.detail) item.append(h.cited("p", "br-list-row-sub", row.detail, refs));
            const meta = [row.source, row.phase ? h.stamp(row.as_of, zone, true) : h.sourceStamp(row.as_of, zone)].filter(Boolean).join(" · ");
            if (meta) item.append(node("span", "briefing-report-source", meta));
            list.append(item);
          }
          card.append(list);
          mContent.append(card);
        }
      }

      if (!mContent.children.length) {
        mContent.append(node("p", "quiet-note", "当前市场筛选下暂无盘面明细记录。"));
      }
    };

    for (const [code, label] of [["ALL", "全部市场"], ["US", "美股"], ["CN", "A股"], ["HK", "港股"], ["KR", "韩股"]]) {
      const btn = node("button", `br-filter-btn${code === marketFilter ? " active" : ""}`, label);
      btn.type = "button";
      btn.addEventListener("click", () => {
        marketFilter = code;
        for (const [k, b] of mButtons) b.classList.toggle("active", k === code);
        renderMarketTabBody();
      });
      mButtons.set(code, btn);
      mGroup.append(btn);
    }
    mToolbar.append(mGroup, jumpLink("← 返回总览", "overview"));
    marketPanel.append(mToolbar, mContent);
    renderMarketTabBody();

    // =========================================================================
    // TAB 4: 持仓与财报 (Smart default: holdings-first, searchable, direction filter)
    // =========================================================================
    const holdingsPanel = makePanel("holdings");
    const hasHeldFocus = focusRows.some(r => r.role === "holding");
    let hScope = hasHeldFocus ? "holding" : "all";
    let hSignal = "all";
    let hQuery = "";
    let focusLimit = 24;
    let earningsLimit = 20;

    const hToolbar = node("div", "br-toolbar");
    const hGroup = node("div", "br-toolbar-group");
    const scopeBtns = new Map();
    const sigBtns = new Map();
    const hSearch = node("input", "br-search");
    hSearch.type = "search";
    hSearch.placeholder = "搜索代码、名称或依据…";
    hSearch.setAttribute("aria-label", "搜索持仓与财报");
    const hBody = node("div", "br-stack");

    const renderHoldingsTabBody = () => {
      hBody.replaceChildren();
      const q = hQuery.trim().toLowerCase();

      // Narrative portfolio implications
      if (narrative?.portfolio?.length && !q) {
        const impCard = node("div", "br-card");
        const head = node("div", "br-sec-head");
        head.append(node("h3", "", "对持仓与白名单的核心影响"), node("span", "br-sec-sub", `${narrative.portfolio.length} 条研判`));
        const list = node("div", "br-list");
        for (const row of narrative.portfolio) {
          const item = node("article", "br-list-row");
          item.append(h.cited("strong", "", row.target, refs), h.cited("p", "br-list-row-sub", row.implication, refs));
          if (row.watch) item.append(h.cited("p", "br-list-row-sub", `重点观察：${row.watch}`, refs));
          const r = h.narrativeRefs(narrative, row.refs, zone);
          if (r.children.length) item.append(r);
          list.append(item);
        }
        impCard.append(head, list);
        hBody.append(impCard);
      }

      const split = node("div", "br-split");

      // Focus holdings / watchlist
      const signalRank = s => (s === "bullish" || s === "bearish" || s === "mixed") ? 0 : s === "neutral" ? 1 : 2;
      const filteredFocus = focusRows
        .filter(row => {
          if (hScope === "holding" && row.role !== "holding") return false;
          if (hSignal === "directional" && !["bullish", "bearish", "mixed"].includes(row.signal)) return false;
          if (["bullish", "bearish", "mixed"].includes(hSignal) && row.signal !== hSignal) return false;
          if (q && !`${row.name || ""} ${row.symbol || ""} ${row.sector || ""} ${row.reason || ""}`.toLowerCase().includes(q)) return false;
          return true;
        })
        .sort((a, b) => signalRank(a.signal) - signalRank(b.signal) || (b.news_count || 0) - (a.news_count || 0));

      const fCard = node("div", "br-card");
      const fHead = node("div", "br-sec-head");
      fHead.append(node("h3", "", "关注标的与依据"), node("span", "br-sec-sub", `匹配 ${filteredFocus.length} / ${focusRows.length}`));
      fCard.append(fHead);
      if (filteredFocus.length) {
        const list = node("div", "br-list");
        for (const row of filteredFocus.slice(0, focusLimit)) {
          const item = node("div", "br-list-row");
          const top = node("div", "br-list-row-line");
          const main = node("div", "br-list-row-main");
          if (row.market) main.append(node("span", "br-pill", h.names[row.market] || row.market));
          main.append(node("strong", "", `${row.name || row.symbol} · ${row.symbol}`));
          if (row.role === "holding") main.append(node("span", "br-pill info", "持仓"));
          top.append(main, signalPill(row.signal, h.signals));
          item.append(top, node("div", "br-list-row-sub", row.reason || "窗口内暂无方向性新闻"));
          list.append(item);
        }
        fCard.append(list);
        if (filteredFocus.length > focusLimit) {
          const more = node("button", "br-load-more", `再展开 25 项（剩余 ${filteredFocus.length - focusLimit} 项）`);
          more.type = "button";
          more.addEventListener("click", () => { focusLimit += 25; renderHoldingsTabBody(); });
          fCard.append(more);
        }
      } else {
        fCard.append(node("p", "quiet-note", "当前筛选条件下无匹配关注标的。"));
      }

      // Upcoming earnings (prioritize held/watched; never blank when held==0!)
      const hasHeldEarnings = earningRows.some(e => e.held || e.watched);
      const filteredEarnings = [...earningRows]
        .filter(row => {
          if (hScope === "holding" && hasHeldEarnings && !row.held) return false;
          if (q && !`${row.name || ""} ${row.symbol || ""}`.toLowerCase().includes(q)) return false;
          return true;
        })
        .sort((a, b) => Number(Boolean(b.held)) - Number(Boolean(a.held)) || Number(Boolean(b.watched)) - Number(Boolean(a.watched)));

      const eCard = node("div", "br-card");
      const eHead = node("div", "br-sec-head");
      eHead.append(
        node("h3", "", "近期财报日程"),
        node("span", "br-sec-sub", `${filteredEarnings.length} 项${hScope === "holding" && !hasHeldEarnings && earningRows.length ? "（本期无持仓财报，显示近期市场日程）" : ""}`),
      );
      eCard.append(eHead);
      if (filteredEarnings.length) {
        const list = node("div", "br-list");
        for (const row of filteredEarnings.slice(0, earningsLimit)) {
          const item = node("div", "br-list-row");
          const top = node("div", "br-list-row-line");
          const main = node("div", "br-list-row-main");
          main.append(node("strong", "", row.name || row.symbol), node("span", "br-sec-sub", row.symbol || ""));
          if (row.held) main.append(node("span", "br-pill info", "持仓"));
          else if (row.watched) main.append(node("span", "br-pill", "自选"));
          top.append(main, node("span", "br-list-row-num", row.earnings_date || row.date || "待定"));
          const src = (row.sources || []).map(s => s.name).filter(Boolean).join(" / ") || row.date_status || "待核实";
          const sessionMap = { before_open: "盘前", after_close: "盘后", unknown: "时段未公布" };
          item.append(top, node("div", "br-list-row-sub", [sessionMap[row.session] || row.session, src].filter(Boolean).join(" · ")));
          list.append(item);
        }
        eCard.append(list);
        if (filteredEarnings.length > earningsLimit) {
          const more = node("button", "br-load-more", `再展开 25 项（剩余 ${filteredEarnings.length - earningsLimit} 项）`);
          more.type = "button";
          more.addEventListener("click", () => { earningsLimit += 25; renderHoldingsTabBody(); });
          eCard.append(more);
        }
      } else {
        eCard.append(node("p", "quiet-note", "本期窗口内无匹配财报日程。"));
      }

      split.append(fCard, eCard);
      hBody.append(split);
    };

    for (const [key, label] of [["holding", "仅看我的持仓"], ["all", "全部关注"]]) {
      const btn = node("button", `br-filter-btn${key === hScope ? " active" : ""}`, label);
      btn.type = "button";
      btn.addEventListener("click", () => {
        hScope = key;
        focusLimit = 24;
        for (const [k, b] of scopeBtns) b.classList.toggle("active", k === key);
        renderHoldingsTabBody();
      });
      scopeBtns.set(key, btn);
      hGroup.append(btn);
    }
    for (const [key, label] of [["all", "全部方向"], ["directional", "仅看有方向"], ["bullish", "偏多"], ["bearish", "偏空"], ["mixed", "分歧"]]) {
      const btn = node("button", `br-filter-btn${key === hSignal ? " active" : ""}`, label);
      btn.type = "button";
      btn.addEventListener("click", () => {
        hSignal = key;
        focusLimit = 24;
        for (const [k, b] of sigBtns) b.classList.toggle("active", k === key);
        renderHoldingsTabBody();
      });
      sigBtns.set(key, btn);
      hGroup.append(btn);
    }
    hSearch.addEventListener("input", event => {
      hQuery = event.target.value;
      focusLimit = 24;
      earningsLimit = 20;
      renderHoldingsTabBody();
    });
    hGroup.append(hSearch);
    hToolbar.append(hGroup, jumpLink("← 返回总览", "overview"));
    holdingsPanel.append(hToolbar, hBody);
    renderHoldingsTabBody();

    // =========================================================================
    // TAB 5: 新闻与附录 (Filterable news stream + collapsed raw archive tables)
    // =========================================================================
    const appendixPanel = makePanel("appendix");
    const hasRelatedNews = newsRows.some(n => n.related);
    let nRelated = hasRelatedNews;
    let nMarket = "ALL";
    let nQuery = "";
    let newsLimit = 25;

    const nToolbar = node("div", "br-toolbar");
    const nGroup = node("div", "br-toolbar-group");
    const nCheckLabel = node("label", "br-check-label");
    const nCheck = node("input");
    nCheck.type = "checkbox";
    nCheck.checked = nRelated;
    nCheckLabel.append(nCheck, node("span", "", "仅看持仓 / 白名单相关"));
    nGroup.append(nCheckLabel);

    const nMktBtns = new Map();
    const nSearch = node("input", "br-search");
    nSearch.type = "search";
    nSearch.placeholder = "搜索新闻标题、代码或来源…";
    nSearch.setAttribute("aria-label", "搜索窗口内新闻");
    const nNewsHost = node("div", "br-card");

    const renderNewsStream = () => {
      nNewsHost.replaceChildren();
      const q = nQuery.trim().toLowerCase();
      const filtered = newsRows.filter(row => {
        if (nRelated && !row.related) return false;
        if (nMarket !== "ALL" && row.market !== nMarket) return false;
        if (q && !`${row.title || ""} ${row.symbol || ""} ${row.source || ""} ${row.analysis || ""}`.toLowerCase().includes(q)) return false;
        return true;
      });
      const head = node("div", "br-sec-head");
      head.append(node("h3", "", "窗口内新闻与公告"), node("span", "br-sec-sub", `匹配 ${filtered.length} / ${newsRows.length} 条`));
      nNewsHost.append(head);
      if (filtered.length) {
        const list = node("div", "br-list");
        for (const row of filtered.slice(0, newsLimit)) {
          const item = node("article", "br-list-row");
          const top = node("div", "br-list-row-line");
          const tags = node("div", "br-list-row-main");
          if (row.market) tags.append(node("span", "br-pill", `${h.names[row.market] || row.market}${row.symbol ? ` · ${row.symbol}` : ""}`));
          if (row.related) tags.append(node("span", "br-pill info", "持仓/白名单"));
          tags.append(signalPill(row.signal, h.signals));
          top.append(tags, node("span", "briefing-report-source", `${row.source || "来源待确认"} · ${h.stamp(row.published_at, zone)}`));
          const titleRow = node("div", "br-list-row-main");
          titleRow.append(h.link(row.title, row.url));
          const analysisText = row.analysis || row.analysis_summary || "等待披露";
          item.append(top, titleRow, node("p", `br-list-row-sub ${row.signal === "bullish" ? "positive" : row.signal === "bearish" ? "negative" : ""}`.trim(), analysisText));
          list.append(item);
        }
        nNewsHost.append(list);
        if (filtered.length > newsLimit) {
          const more = node("button", "br-load-more", `再加载 25 条（剩余 ${filtered.length - newsLimit} 条）`);
          more.type = "button";
          more.addEventListener("click", () => { newsLimit += 25; renderNewsStream(); });
          nNewsHost.append(more);
        }
      } else {
        nNewsHost.append(node("p", "quiet-note", "当前筛选条件下无匹配新闻，可取消「仅看相关」或调整关键词。"));
      }
    };

    nCheck.addEventListener("change", () => { nRelated = nCheck.checked; newsLimit = 25; renderNewsStream(); });
    for (const [code, label] of [["ALL", "全部"], ["US", "美股"], ["CN", "A股"], ["HK", "港股"], ["KR", "韩股"]]) {
      const btn = node("button", `br-filter-btn${code === nMarket ? " active" : ""}`, label);
      btn.type = "button";
      btn.addEventListener("click", () => {
        nMarket = code;
        newsLimit = 25;
        for (const [k, b] of nMktBtns) b.classList.toggle("active", k === code);
        renderNewsStream();
      });
      nMktBtns.set(code, btn);
      nGroup.append(btn);
    }
    nSearch.addEventListener("input", event => { nQuery = event.target.value; newsLimit = 25; renderNewsStream(); });
    nGroup.append(nSearch);
    nToolbar.append(nGroup, jumpLink("← 返回总览", "overview"));
    appendixPanel.append(nToolbar, nNewsHost);
    renderNewsStream();

    // Collapsed Raw Archive Accordions (quotes, cutoff_quotes, events, sources, limitations)
    if (quoteRows.length) {
      const det = node("details", "br-accordion");
      det.append(node("summary", "", `${report.kind === "morning" || report.market === "GLOBAL" ? "各市场最近已完成交易日行情" : "本交易日收盘行情"}（${quoteRows.length} 项）`));
      const inner = node("div", "br-accordion-body");
      det.addEventListener("toggle", () => {
        if (!det.open || inner.children.length) return;
        inner.append(h.table(
          ["标的", "收盘日期", "收盘价", "涨跌", "来源 / 状态"],
          quoteRows.map(row => {
            const source = node("div");
            source.append(h.link(row.source || "来源待确认", row.source_url));
            if (row.reason) source.append(node("p", "briefing-report-source", row.reason));
            const asOf = row.as_of ? ` · ${h.stamp(row.as_of, zone)}` : "";
            source.append(node("small", "briefing-report-source", `${h.sourceStatuses[row.status] || row.status || ""}${asOf}`));
            return [
              `${row.name || row.symbol} · ${row.symbol}${row.role === "overseas" ? " · 外盘参考" : ""}`,
              h.text(row.session_date),
              `${h.number(row.close)}${row.role === "index" ? " 点" : row.currency ? ` ${row.currency}` : ""}`,
              node("span", h.direction(row.change_pct), h.pct(row.change_pct)),
              source,
            ];
          }),
        ));
      });
      det.append(inner);
      appendixPanel.append(det);
    }

    if (report.cutoff_quotes?.rows?.length || report.markets?.length) {
      const det = node("details", "br-accordion");
      const count = report.cutoff_quotes?.rows?.length || 0;
      det.append(node("summary", "", `截稿报价与市场时段状态${count ? `（${count} 项）` : ""}`));
      const inner = node("div", "br-accordion-body br-stack");
      if (report.markets?.length) {
        inner.append(h.table(["市场", "当前时段", "引用收盘日"], report.markets.map(r => [r.name, r.phase, r.quote_session_date || r.note])));
      }
      if (report.cutoff_quotes?.rows?.length) {
        const list = node("div", "br-list");
        for (const row of report.cutoff_quotes.rows) {
          const item = node("div", "br-list-row");
          item.append(h.annotated("strong", row.title, refs, row.refs, row.url));
          if (row.detail) item.append(node("div", "br-list-row-sub", row.detail));
          list.append(item);
        }
        inner.append(list);
      }
      det.append(inner);
      appendixPanel.append(det);
    }

    if (eventRows.length) {
      const det = node("details", "br-accordion");
      det.append(node("summary", "", `全部异动与事件原始记录（${eventRows.length} 条）`));
      const inner = node("div", "br-accordion-body br-list");
      det.addEventListener("toggle", () => {
        if (!det.open || inner.children.length) return;
        for (const row of eventRows) {
          const item = node("article", "br-list-row");
          const top = node("div", "br-list-row-line");
          top.append(
            node("strong", "", `${row.name || row.symbol || ""} ${row.symbol || ""}`.trim()),
            node("span", `br-list-row-num ${h.direction(row.change_pct)}`.trim(), h.pct(row.change_pct)),
          );
          item.append(top, node("div", "br-list-row-sub", row.reason || row.analysis || row.reason_summary || "异动原因待核实"));
          const srcLine = node("div", "briefing-report-source");
          srcLine.append(h.link(row.source || row.evidence_source || "查看原始来源", row.url || row.evidence_url), node("span", "", ` · ${h.stamp(row.detected_at || row.published_at, zone)}`));
          item.append(srcLine);
          inner.append(item);
        }
      });
      det.append(inner);
      appendixPanel.append(det);
    }

    if (report.sources?.length || report.limitations?.length || narrative?.evidence?.length) {
      const det = node("details", "br-accordion");
      det.append(node("summary", "", "数据来源质量、引用索引与口径说明"));
      const inner = node("div", "br-accordion-body br-stack");
      if (report.sources?.length) {
        inner.append(h.table(
          ["来源", "状态", "数据截至 / 说明"],
          report.sources.map(r => [r.name, h.sourceStatuses[r.status] || r.status, `${r.as_of ? `${h.stamp(r.as_of, zone)} · ` : ""}${r.note || ""}`]),
        ));
      }
      if (narrative?.evidence?.length) inner.append(h.narrativeRefs(narrative, narrative.evidence.map(r => r.id), zone, "冻结来源"));
      if (report.limitations?.length) {
        const ul = node("ul", "briefing-report-list briefing-quality");
        report.limitations.forEach(v => ul.append(node("li", "", String(v))));
        inner.append(ul);
      }
      det.append(inner);
      appendixPanel.append(det);
    }

    body.append(headerBar, stage);
    return true;
  }

  return { render, closeDrawer, getActiveTab: () => activeTab };
})();
