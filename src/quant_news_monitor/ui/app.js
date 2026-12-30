"use strict";

const ASSET_UI_POLL_MS = 10_000;
const NEWS_UI_POLL_MS = 15_000;
const ASSET_NAMES = { GOLD: "黄金", BTC: "BTC", OIL: "WTI 原油", US5Y: "美债（五年期）" };
const KOREA_STOCK_UI_POLL_MS = 5_000;
const PORTFOLIO_SORT_KEY_STORAGE = "quantify.portfolio.sortKey";
const PORTFOLIO_SORT_DIRECTION_STORAGE = "quantify.portfolio.sortDirection";
const PULSE_SORT_STORAGE_KEY = "quantify.overview.sentimentSort";
const PULSE_SORT_MODES = ["strength", "bullish", "bearish", "news", "watchlist"];
const PORTFOLIO_CHART_CONFIG = {
  intraday: { label: "1 分钟 K", defaultPeriod: "1d", periods: { "1d": "1 日", "5d": "5 日" } },
  daily: { label: "日 K", defaultPeriod: "3m", periods: { "1m": "1 月", "3m": "3 月", "6m": "6 月", "1y": "1 年" } },
  weekly: { label: "周 K", defaultPeriod: "1y", periods: { "6m": "6 月", "1y": "1 年" } },
};
const PORTFOLIO_CHART_INTERVAL_LABELS = { "1m": "1 分钟", "5m": "5 分钟", "10m": "10 分钟", "15m": "15 分钟", "30m": "30 分钟", "60m": "60 分钟", "1d": "日线", "1wk": "周线", trading_day: "日净值" };
const PORTFOLIO_INTRADAY_INTERVALS = ["1m", "5m", "10m", "15m", "30m", "60m"];
const PORTFOLIO_OVERLAY_COLORS = { ma5: "#8b5b0b", ma20: "#27738d", ma60: "#c05621", vwap: "#7c5ca8" };

// Identity is market + code, never an editable display name (e.g. PALU named PANW).
const instrumentBriefs = new Map([
  ["US:AAPL", "主营：iPhone、Mac 等消费电子，以及软件与数字服务。", "https://www.apple.com/business/"],
  ["US:MU", "主营：DRAM 内存与 NAND 闪存等存储芯片及存储解决方案。", "https://www.micron.com/about/company/corporate-profile"],
  ["US:MP", "主营：稀土开采、分离加工与永磁材料制造。", "https://www.mpmaterials.com/"],
  ["US:HOOD", "主营：面向个人的股票、期权与加密资产交易及金融服务。", "https://robinhood.com/us/en/support/articles/investments-you-can-make-on-robinhood/"],
  ["US:SPCX", "主营：SpaceX 火箭与航天发射、Starlink 卫星通信及 AI 相关业务。", "https://www.sec.gov/Archives/edgar/data/1924868/000199937126012604/spcu-497k_061126.htm"],
  ["US:CEG", "主营：美国发电与能源供应，覆盖核电、天然气等电源。", "https://www.constellationenergy.com/about/business-overview.html"],
  ["US:BRK-B", "主营：保险与再保险、铁路、能源及多元制造、服务和投资业务。", "https://www.berkshirehathaway.com/subs/sublinks.html"],
  ["US:MS", "主营：投资银行、证券交易、财富管理与投资管理。", "https://www.morganstanley.com/about-us"],
  ["US:GOOG", "主营：Google 搜索与广告、YouTube、云计算及其他科技业务。", "https://abc.xyz/investor/"],
  ["US:GOOGL", "主营：Google 搜索与广告、YouTube、云计算及其他科技业务。", "https://abc.xyz/investor/"],
  ["US:PALU", "产品：每日 2 倍做多 Palo Alto Networks 的杠杆 ETF，并非 PANW 公司股票。", "https://www.direxion.com/product/daily-panw-bull-and-bear-leveraged-single-stock-etfs"],
  ["US:CONL", "产品：每日 2 倍做多 Coinbase 的杠杆 ETF，并非 COIN 股票或直接持币。", "https://graniteshares.com/etfs/conl/"],
  ["US:AVGX", "产品：每日 2 倍做多博通 AVGO 的杠杆 ETF，并非博通公司股票。", "https://www.defianceetfs.com/avgx/"],
  ["US:GDXU", "产品：黄金矿企指数每日 3 倍做多 ETN，非现货黄金；有发行人信用风险。", "https://www.bmoetns.com/ETN/GDXU.P/"],
  ["US:SCO", "产品：WTI 原油期货指数每日反向 2 倍 ETF，非现货油价的长期反向 2 倍。", "https://www.proshares.com/our-etfs/leveraged-and-inverse/sco"],
  ["US:BUG", "产品：投资网络安全软件及相关基础设施企业的行业 ETF。", "https://www.globalxetfs.com/funds/bug"],
  ["US:OKTA", "主营：企业员工与客户的身份验证、访问管理及身份安全服务。", "https://www.okta.com/"],
  ["US:PANW", "主营：企业网络安全、云安全与安全运营平台及相关服务。", "https://www.paloaltonetworks.com/"],
  ["US:FTNT", "主营：面向企业的网络安全产品与服务。", "https://www.fortinet.com/"],
  ["US:RBRK", "主营：企业数据保护、备份恢复及身份与数据安全服务。", "https://www.rubrik.com/"],
  ["US:SOXX", "产品：投资美国上市半导体及设备企业的行业 ETF。", "https://www.ishares.com/us/products/239705/ishares-phlx-semiconductor-etf"],
  ["US:IGV", "产品：北美软件及部分互动媒体、服务企业的行业 ETF，采用修正市值加权。", "https://www.ishares.com/us/products/239771/ishares-north-american-techsoftware-etf"],
  ["US:XSW", "产品：美国软件与服务行业 ETF，采用修正等权配置。", "https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-software-services-etf-xsw"],
  ["US:WCLD", "产品：聚焦美国上市云软件与服务企业的 ETF，跟踪等权云计算指数。", "https://www.wisdomtree.com/us/products/megatrends/wcld"],
  ["US:SOXL", "产品：半导体指数每日 3 倍做多 ETF，长期收益不保证为指数的 3 倍。", "https://www.direxion.com/product/daily-semiconductor-bull-bear-3x-etfs"],
  ["US:RSP", "产品：标普 500 等权重 ETF，采用等权配置而非市值加权。", "https://www.invesco.com/us/financial-products/etfs/product-detail?audienceType=Investor&ticker=RSP"],
  ["US:MAGS", "产品：等权配置美国七大科技股的 ETF，非单一公司股票。", "https://www.roundhillinvestments.com/etf/mags/"],
  ["US:DRNZ", "产品：投资无人机及相关产业企业的主题 ETF。", "https://www.rexshares.com/drnz/"],
  ["KR:005930.KS", "主营：存储芯片、芯片代工，以及手机、电视与家电等电子产品。", "https://www.samsung.com/global/ir/ir-resources/our-business/"],
  ["KR:000660.KS", "主营：DRAM、HBM 与 NAND 闪存等存储芯片。", "https://research-user.skhynix.com/research-areas/future-memory-technologies/evolutionary-memory"],
  ["CN:601168.SS", "主营：铜、铅、锌等金属的采选、冶炼与相关资源开发。", "https://www.westmining.com/tzzgx/yjgg/202508/P020250826572372549202.pdf"],
  ["CN:515000.SS", "侧重：科技龙头企业。", "https://www.fsfund.com/fund/515000/fundDetail.shtml", "2026-10-29"],
  ["CN:512480.SS", "侧重：半导体产品与设备。", "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-24/512480_20260324_KW7A.pdf", "2026-10-29"],
  ["CN:515230.SS", "侧重：软件行业。", "https://e.gtfund.com/etrade/Jijin/view/id/515230", "2026-10-29"],
  ["CN:512890.SS", "策略：红利与低波动。", "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-17/515790_20260317_9RH6.pdf", "2026-10-29"],
  ["CN:513310.SS", "侧重：中国与韩国半导体。", "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-17/515790_20260317_9RH6.pdf", "2026-10-29"],
  ["CN:513010.SS", "侧重：港股科技（恒生科技指数）。", "https://cdn.efunds.com.cn/owch/data/bulletin/20260212/易方达恒生科技交易型开放式指数证券投资基金（QDII）基金产品资料概要更新.pdf?from=person", "2026-10-29"],
  ["FUND:016452", "产品：跟踪纳斯达克 100 指数的 QDII 指数基金。", "https://www.nffund.com/main/nffund/personal-financing/detail.shtml?fundCode=016452"],
  ["FUND:040046", "产品：通过目标 ETF 跟踪纳斯达克 100 指数的 QDII 联接基金。", "https://www.huaan.com.cn/funds/040046/index.shtml"],
  ["FUND:014978", "产品：通过目标 ETF 跟踪纳斯达克 100 指数的 QDII 联接基金（C 类）。", "https://www.huaan.com.cn/upload2010/2023/07/21/021707353_0_40b8433e-64fd-3886-8a04-49eeb95cf44b.pdf"],
  ["FUND:016470", "产品：跟踪纳斯达克生物科技指数的 QDII 指数基金（人民币 C 类）。", "https://www.gffunds.com.cn/funds/?fromSearch=1&fundcode=016470"],
  ["FUND:013328", "产品：全球价值投资方向的 QDII 股票基金。", "https://www.jsfund.cn/main/a/20211025/482884.shtml"],
  ["FUND:000043", "产品：美国成长股票方向的 QDII 基金。", "https://www.jsfund.cn/Services/cn/jsp/product/DetailList.jsp?type=7"],
  ["FUND:018147", "产品：新兴市场方向的 QDII 混合基金（C 类，按产品名称归类）。"],
  ["FUND:539002", "产品：新兴市场方向的 QDII 混合基金（A 类，按产品名称归类）。"],
  ["FUND:027170", "产品：环球精选价值方向的 QDII 混合基金（C 类，按产品名称归类）。"],
  ["FUND:028222", "产品：恒生生物科技 ETF 联接基金（C 类，按产品名称归类）。"],
  ["FUND:012752", "产品：纳斯达克 100 指数 QDII 基金（人民币 C 类，按产品名称归类）。"],
  ["FUND:539001", "产品：纳斯达克 100 指数 QDII 基金（人民币 A 类，按产品名称归类）。"],
  ["FUND:024974", "产品：科创板半导体材料设备主题 ETF 联接基金（A 类，按产品名称归类）。"],
  ["ASSET:GOLD", "资产：黄金；本页报价以 XAU/USD 现货为主，不是黄金矿企股票。", "https://www.gold.org/about-gold"],
  ["ASSET:BTC", "资产：比特币，去中心化数字资产；不是公司股票。", "https://bitcoin.org/zh_CN/"],
  ["ASSET:OIL", "资产：WTI 原油期货，反映特定合约价格；不是原油公司股票。", "https://www.cmegroup.com/markets/energy/crude-oil/light-sweet-crude.html"],
  ["ASSET:US5Y", "资产：美国五年期国债收益率；收益率上升不等于债券价格上涨。", "https://home.treasury.gov/resource-center-data-chart-center/interest-rates"],
].map(([key, text, source, reviewedAt = "2026-10-06"]) => [key, { text, source, reviewedAt: source ? reviewedAt : "", basis: source ? "官网业务 / 产品资料" : "当前产品名称分类，投资范围须核对基金合同" }]));

let companyBriefSignature = "";
const instrumentNames = new Map(Object.entries({
  "US:AAPL":"Apple Inc.", "US:MU":"Micron Technology, Inc.", "US:MP":"MP Materials", "US:HOOD":"Robinhood Markets",
  "US:CEG":"Constellation Energy", "US:BRK-B":"Berkshire Hathaway Class B", "US:MS":"Morgan Stanley",
  "US:GOOG":"Alphabet Class C", "US:GOOGL":"Alphabet Class A",
  "US:PALU":"PANW Daily 2x Long ETF", "US:CONL":"Coinbase Daily 2x Long ETF",
  "US:AVGX":"Defiance Daily Target 2X Long AVGO ETF", "US:GDXU":"MicroSectors Gold Miners 3X Leveraged ETN",
  "US:SCO":"ProShares UltraShort Bloomberg Crude Oil", "US:BUG":"Global X Cybersecurity ETF",
  "US:SOXX":"iShares Semiconductor ETF", "US:SOXL":"Semiconductor Daily 3x Long ETF",
  "US:RSP":"S&P 500 Equal Weight ETF", "US:MAGS":"Magnificent Seven ETF", "US:DRNZ":"REX Drone ETF",
  "KR:005930.KS":"三星电子", "KR:000660.KS":"SK 海力士",
}));
const instrumentEarningsState = {data:null, items:new Map(), signature:"", pending:false, readError:null};
const earningsDayFormatter = new Intl.DateTimeFormat("en-US", {timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"});

function earningsDateValue(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0,10) === value ? date : null;
}

function earningsToday() {
  const parts = earningsDayFormatter.formatToParts(new Date());
  const values = Object.fromEntries(parts.map(part => [part.type,part.value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function instrumentEarningsInfo(item, today = null) {
  const key = instrumentBriefKey(item);
  const target = key.startsWith("COMPANY:") ? instrumentBriefs.get(key)?.earningsKey : key;
  if (!target?.startsWith("US:")) return null;
  const event = instrumentEarningsState.items.get(target);
  if (!event) return null;
  const date = earningsDateValue(event.earnings_date), day = earningsDateValue(today || earningsToday());
  const runtime = instrumentEarningsState.data?.runtime || {};
  const age = Date.now() - Date.parse(runtime.collected_at);
  const stale = Boolean(instrumentEarningsState.data?._startup_cache || runtime.restored_from_cache || runtime.stale || runtime.error || instrumentEarningsState.readError)
    || !Number.isFinite(age) || age < -60_000 || age >= Number(runtime.interval_seconds || 21600) * 1000;
  const dates = [...new Set((event.sources || []).map(source => source.date).filter(earningsDateValue))];
  const conflict = event.date_status === "conflict" || dates.length > 1;
  const until = date && day ? Math.round((date-day)/86400_000) : null;
  const calendarDate = date ? `${event.earnings_date.replaceAll("-", "/")}（周${"日一二三四五六"[date.getUTCDay()]}）` : "";
  const session = {before_open:"盘前",after_close:"盘后",unknown:"时段未公布"}[event.session] || "时段未公布";
  let text = !date ? "财报日期待公布" : conflict ? `财报日期有分歧 · ${calendarDate} 等（美东）`
    : until === null || until < 0 ? `上次财报预告 ${calendarDate} · 待更新（美东）`
      : `预计财报 ${calendarDate} · ${until === 0 ? "今天" : `${until}天后`} · ${session}（美东）`;
  if (stale) text += instrumentEarningsState.readError ? " · 同步失败，待确认" : " · 旧目录待确认";
  const sources = (event.sources || []).map(source => `${source.name || "来源"}：${source.date || "日期未取得"}`).join("；");
  return {text, target, until:conflict ? null : until,
    status:conflict ? "conflict" : stale || !date || until < 0 ? "stale" : until <= 7 ? "soon" : "scheduled",
    title:["日期按美东日历，倒计时为自然日；公开来源预计，不等于公司确认。",sources,
      runtime.collected_at && `目录采集 ${formatDate(runtime.collected_at)}`,instrumentEarningsState.readError].filter(Boolean).join("\n")};
}

function updateInstrumentEarnings(node, item) {
  const info = instrumentEarningsInfo(item === undefined ? node.getAttribute("data-instrument-brief") : item);
  if (!info) { node.earningsNote?.remove(); node.earningsNote=null; return; }
  if (!node.earningsNote) {
    node.earningsNote = el("span", "instrument-earnings");
    node.append(node.earningsNote);
  }
  const note = node.earningsNote;
  note.textContent = info.text;
  note.title = info.title;
  note.setAttribute("data-instrument-earnings", info.target);
  note.setAttribute("data-status", info.status);
}

function repaintInstrumentEarnings() {
  document.querySelectorAll("[data-instrument-brief]").forEach(node => updateInstrumentEarnings(node));
}

function registerInstrumentEarnings(data) {
  if (!Array.isArray(data.items)) throw new Error("财报日期目录格式无效");
  const items = new Map();
  data.items.forEach(item => {
    if (item?.market !== "US" || typeof item.symbol !== "string") return;
    items.set(instrumentBriefKey(item), {...item, sources:Array.isArray(item.sources) ? item.sources.filter(source => source && typeof source === "object") : []});
  });
  const recovered = Boolean(instrumentEarningsState.readError);
  const signature = JSON.stringify([data,earningsToday()]);
  instrumentEarningsState.data = data;
  instrumentEarningsState.items = items;
  instrumentEarningsState.readError = null;
  if (signature === instrumentEarningsState.signature && !recovered) return;
  instrumentEarningsState.signature = signature;
  repaintInstrumentEarnings();
}

async function refreshInstrumentEarnings() {
  if (instrumentEarningsState.pending) return;
  instrumentEarningsState.pending = true;
  try { registerInstrumentEarnings(await api("/api/research/earnings/annotations")); }
  catch (error) {instrumentEarningsState.readError=error.message;repaintInstrumentEarnings();}
  finally {instrumentEarningsState.pending=false;}
}

function instrumentBriefKey(item = {}) {
  if (!item) return "";
  if (typeof item === "string") item = { target: item };
  let market = typeof item.market === "string" ? item.market.toUpperCase() : "";
  let symbol = String(item.symbol || item.code || "").trim().toUpperCase();
  const target = item.target || (!symbol && /^(US|CN|HK|KR|JP|GB|CA|FUND|ASSET|COMPANY):/i.test(item.key || "") ? item.key : "");
  if (target) {
    const match = /^(US|CN|HK|KR|JP|GB|CA|FUND|ASSET|COMPANY):(.+)$/i.exec(String(target).trim());
    if (match) { market = match[1].toUpperCase(); symbol = match[2].trim().toUpperCase(); }
  }
  if (!market && Object.hasOwn(ASSET_NAMES, item.asset || item.key || "")) {
    market = "ASSET"; symbol = item.asset || item.key;
  }
  if (market === "COMPANY") return `COMPANY:${symbol.toLowerCase()}`;
  if (market === "US" && /^BRK[.-][AB]$/.test(symbol)) symbol = symbol.replace(".", "-");
  if (market === "CN") {
    symbol = symbol.replace(/\.SH$/, ".SS");
    if (/^\d{6}$/.test(symbol)) symbol += /^[569]/.test(symbol) ? ".SS" : /^[48]/.test(symbol) ? ".BJ" : ".SZ";
  }
  if (market === "KR" && /^\d{6}$/.test(symbol)) symbol += ".KS";
  if (market === "HK" && /^\d{1,5}(?:\.HK)?$/.test(symbol)) symbol = `${String(Number(symbol.replace(/\.HK$/, ""))).padStart(4, "0")}.HK`;
  return market && symbol ? `${market}:${symbol}` : "";
}

function instrumentName(item = {}, dashboard = state.dashboard) {
  if (typeof item === "string") item = {target:item};
  const key = instrumentBriefKey(item);
  if (instrumentNames.has(key)) return instrumentNames.get(key);
  const related = key ? [...(dashboard?.watchlist || []), ...(dashboard?.stock_whitelist || []), ...(dashboard?.portfolio?.positions || []),
    ...(dashboard?.portfolio?.pending_positions || []), ...(dashboard?.portfolios || []).flatMap(book => book.positions || [])]
    .filter(row => instrumentBriefKey(row) === key) : [];
  const names = [item.name, item.quote?.name, ...related.map(row => row.name)].filter(name => typeof name === "string")
    .map(name => name.trim()).filter(name => name && name.toUpperCase() !== String(item.symbol || "").toUpperCase() && name.toUpperCase() !== key);
  if (key.startsWith("US:")) return names.find(name => /[A-Za-z]/.test(name) && !/[\u3400-\u9fff]/.test(name)) || key.slice(3);
  return names.find(name => /[\u3400-\u9fff]/.test(name) || /^(CN|HK|FUND):/.test(key) && /^\d+ETF$/i.test(name)) || names[0] || "名称待确认";
}

function instrumentLabel(item) {
  return `${instrumentName(item)}（${item.symbol || item.code || instrumentBriefKey(item).split(":")[1] || "--"}）`;
}

function instrumentBrief(item) {
  const key = instrumentBriefKey(item);
  return instrumentBriefs.get(key) || {
    text: key.startsWith("FUND:") ? "产品：公募基金，具体投资范围资料待核实。" : key.startsWith("ASSET:") ? "资产简介资料待核实。" : "主营业务资料待核实。",
    source: "", reviewedAt: "", basis: "尚无核实资料，不根据新闻、名称或情绪猜测业务",
  };
}

function updateInstrumentBrief(node, item) {
  const brief = instrumentBrief(item);
  node.textContent = node.hideUnknownBrief && !instrumentBriefs.has(instrumentBriefKey(item)) ? "" : brief.text;
  node.earningsNote = null;
  node.setAttribute("data-instrument-brief", instrumentBriefKey(item));
  node.hidden = !instrumentBriefKey(item);
  node.title = [brief.basis, brief.reviewedAt && `资料核验 ${brief.reviewedAt}`, brief.source].filter(Boolean).join(" · ");
  updateInstrumentEarnings(node, item);
}

function instrumentBriefNode(item, hideUnknown = false) {
  const node = el("small", "instrument-brief");
  node.hideUnknownBrief = hideUnknown;
  updateInstrumentBrief(node, item);
  return node;
}

function briefAfterTitle(id, item) {
  const title = document.getElementById(id);
  if (!title) return;
  const briefId = `${id}-brief`;
  let node = document.getElementById(briefId);
  if (!node) { node = instrumentBriefNode(item); node.id = briefId; title.after(node); }
  else updateInstrumentBrief(node, item);
}

function registerCompanyBriefs(data) {
  const signature = JSON.stringify([data.reviewed_at, (data.companies || []).map(company => [company.id, company.entity, company.ticker, company.business, company.sources])]);
  if (signature === companyBriefSignature) return;
  companyBriefSignature = signature;
  (data.companies || []).forEach(company => {
    if (!company.business || !company.id) return;
    const entry = { text: `${company.entity === "listed" ? "主营" : "业务"}：${company.business.split("。")[0]}。`, source: company.sources?.[0]?.url || "", reviewedAt: data.reviewed_at || "", basis: "研究库官网业务陈述（非研究推断）" };
    if (company.entity === "listed" && company.ticker) entry.earningsKey = instrumentBriefKey({market:"US",symbol:company.ticker});
    instrumentBriefs.set(`COMPANY:${company.id}`, entry);
    if (company.ticker) instrumentBriefs.set(instrumentBriefKey({market:"US",symbol:company.ticker}), entry);
  });
  document.querySelectorAll("[data-instrument-brief]").forEach(node => updateInstrumentBrief(node, node.getAttribute("data-instrument-brief")));
}

async function loadCompanyBriefs() {
  try { registerCompanyBriefs(await api("/api/research/companies")); }
  catch (_) { /* An unavailable research catalog must not block prices, news or holdings. */ }
}

function positionFormBrief() {
  const form = document.getElementById("position-form");
  briefAfterTitle("position-name", {market:form.elements.market.value,symbol:form.elements.symbol.value});
}

const state = {
  dashboard: null,
  liveNews: null,
  newsPending: false,
  newsSignature: null,
  newsLanguage: "all",
  newsSort: "latest",
  assets: null,
  currentView: "overview",
  sentimentFilter: "all",
  pulseSort: "strength",
  movementMarket: "all",
  movementSortDirection: "desc",
  analysisMode: "auto",
  scanPoller: null,
  movementPoller: null,
  assetPoller: null,
  trumpPoller: null,
  assetAlertsEnabled: true,
  koreaStockPoller: null,
  portfolioPoller: null,
  portfolioDeletePending: false,
  portfolioPrincipalDirty: false,
  portfolioPrincipalSaving: false,
  portfolioSortKey: "default",
  portfolioSortDirection: "desc",
  portfolioTypeFilter: "all",
  portfolioSearch: "",
  portfolioGroupModes: {},
  portfolioChartItem: null,
  portfolioChartMode: "daily",
  portfolioChartCandleInterval: "1m",
  portfolioChartPeriod: "3m",
  portfolioChartData: null,
  portfolioChartLoadedKey: null,
  portfolioChartRetryKey: null,
  portfolioChartRetryAt: 0,
  portfolioChartRequestId: 0,
  portfolioChartHoverIndex: null,
  portfolioChartWindowStart: null,
  portfolioChartResizeFrame: null,
  portfolioChartPoller: null,
  portfolioChartLoading: false,
  fundSearchTimer: null,
};

const KOREA_STOCK_DEFINITIONS = [
  {
    id: "samsung",
    market: "KR",
    symbol: "005930.KS",
    shortName: "三星电子",
    heading: "三星电子（005930）",
    alias: "SAMSUNG",
    label: "SAMSUNG",
  },
  {
    id: "hynix",
    market: "KR",
    symbol: "000660.KS",
    shortName: "SK 海力士",
    heading: "SK 海力士（000660）",
    alias: "SK HYNIX",
    label: "HYNIX",
  },
];

const eventLabels = {
  earnings: "财报",
  guidance: "业绩指引",
  regulation: "监管",
  order: "订单",
  capital_action: "资本动作",
  capacity: "扩产",
  legal: "法律",
  management: "管理层",
  m_and_a: "并购",
  analyst: "机构评级",
  product: "产品研发",
  unconfirmed: "待确认",
  other: "其他",
};

const movementTypeLabels = {
  extended_price: "盘前盘后价格异动",
  price_volume: "价量异动",
  price: "价格异动",
  volume: "放量异动",
};

const assetEventLabels = {
  macro: "宏观利率",
  fund_flows: "资金流向",
  tax_policy: "税费政策",
  regulation: "监管政策",
  market_structure: "市场结构",
  geopolitics: "地缘风险",
  supply_demand: "供需变化",
  market_news: "市场消息",
};

const marketLabels = { CN: "A股", HK: "港股", KR: "韩国", US: "美股", FUND: "中国基金" };
const pendingGetRequests = new Map();
const sharedBookId = document.documentElement?.dataset?.sharedBook || "";
const portfolioContext = {id: sharedBookId || "default", detail: Boolean(sharedBookId), writes: 0, switching: false};
if (!sharedBookId) {
  try { portfolioContext.id = localStorage.getItem("stock.portfolio.selected") || "default"; } catch {}
}
function portfolioRequestPath(path) {
  if (!/^\/api\/(?:(?:dashboard|runtime)(?:\?|$)|portfolio\/(?!chart)|investment(?:\/|\?|$))/.test(path)) return path;
  if ((sharedBookId || portfolioContext.id !== "default") && !/[?&]portfolio_id=/.test(path)) {
    path += (path.includes("?") ? "&" : "?") + "portfolio_id=" + encodeURIComponent(portfolioContext.id);
  }
  // The investment file link navigates directly and cannot carry fetch headers.
  if (sharedBookId && path.startsWith("/api/investment/export?")) {
    path += "&shared_book=" + encodeURIComponent(sharedBookId);
    const workspace = document.documentElement.dataset.bookWorkspace;
    if (workspace) path += "&book_workspace=" + encodeURIComponent(workspace);
  }
  return path;
}
let apiReadGeneration = 0;

async function api(path, options = {}) {
  const memoryPath = path;
  path = portfolioRequestPath(path);
  const isRead = String(options.method || "GET").toUpperCase() === "GET";
  // Scheduling analysis only updates its own results, never the portfolio or its settings.
  const analysisCheck = memoryPath === "/api/portfolio/instrument-analysis" && options.body?.action === "ensure";
  if (!isRead && typeof startupMemory !== "undefined" && !startupMemory.ready) throw new Error("正在确认当前配置，请等待总览同步后再修改");
  if (isRead && pendingGetRequests.has(path)) return pendingGetRequests.get(path);
  const generation = apiReadGeneration;
  if (!isRead) portfolioContext.writes += 1;
  const operation = (async () => {
    const request = { ...options, headers: { "Content-Type": "application/json", ...(options.headers || {}) } };
    if (request.body && typeof request.body !== "string") request.body = JSON.stringify(request.body);
    const controller = isRead ? new AbortController() : null;
    const timer = controller ? window.setTimeout(() => controller.abort(), 45_000) : null;
    if (controller) request.signal = controller.signal;
    try {
      const response = await fetch(path, request);
      let payload;
      try { payload = await response.json(); } catch (error) {
        if (error.name === "AbortError") throw error;
        throw new Error(`服务返回了无效数据 (${response.status})，请稍后重试`);
      }
      if (!response.ok) {
        const error = new Error(payload.error || `请求失败 (${response.status})`);
        error.status = response.status;
        error.retryAfterSeconds = Number(payload.retry_after_seconds) || 0;
        throw error;
      }
      if (isRead && generation !== apiReadGeneration) throw new StaleReadError();
      if (!isRead && !analysisCheck) {
        apiReadGeneration += 1;
        pendingGetRequests.clear();
        if (typeof invalidateStartupMemory === "function") invalidateStartupMemory();
      }
      if (isRead && typeof rememberStartupResponse === "function") rememberStartupResponse(memoryPath.split("?")[0] === "/api/dashboard" ? "/api/dashboard" : path, payload);
      return payload;
    } catch (error) {
      if (error.name === "AbortError") throw new Error("读取数据超时，稍后将重新尝试");
      throw error;
    } finally {
      if (!isRead) portfolioContext.writes -= 1;
      if (timer !== null) window.clearTimeout(timer);
    }
  })();
  if (isRead) pendingGetRequests.set(path, operation);
  try { return await operation; } finally {
    if (pendingGetRequests.get(path) === operation) pendingGetRequests.delete(path);
  }
}

class StaleReadError extends Error {
  constructor() {
    super("数据已变更，等待下一次刷新");
    this.name = "StaleReadError";
    this.stale = true;
  }
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function uiIcon(name) {
  const namespace = "http://www.w3.org/2000/svg";
  const icon = document.createElementNS(namespace, "svg");
  icon.setAttribute("class", "ui-icon");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(namespace, "use");
  use.setAttribute("href", `/icons.svg#${name}`);
  icon.append(use);
  return icon;
}

function scoreClass(score) {
  if (score > 0.04) return "positive";
  if (score < -0.04) return "negative";
  return "neutral";
}

function scoreLabel(score) {
  if (score > 0.04) return "利多";
  if (score < -0.04) return "利空";
  return "中性";
}

function formatScore(score) {
  const value = Number(score || 0);
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
}

function formatDate(value, compact = false, timeZone = "Asia/Shanghai") {
  if (!value) return "--";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "--";
  const options = compact
    ? { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false, timeZone }
    : { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false, timeZone };
  return new Intl.DateTimeFormat("zh-CN", options).format(date);
}

function formatPrice(value) {
  const number = Number(value || 0);
  const digits = Math.abs(number) < 1 ? 4 : 2;
  return number.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function formatAssetPrice(item) {
  if (item.price == null || typeof item.price === "boolean" || String(item.price).trim() === "") return "--";
  const number = Number(item.price);
  if (!Number.isFinite(number)) return "--";
  const digits = item.key === "US5Y" ? 3 : 2;
  return number.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function signedPercent(value, digits = 2) {
  if (value == null || typeof value === "boolean" || String(value).trim() === "") return "--";
  const number = Number(value);
  if (!Number.isFinite(number)) return "--";
  return `${number >= 0 ? "+" : ""}${number.toFixed(digits)}%`;
}

function pnlPercent(value) {
  const text = signedPercent(value);
  return text === "--" ? text : `（${text}）`;
}

function intervalLabel(value, fallback = 60) {
  const seconds = Math.max(1, Math.round(Number(value || fallback)));
  return seconds % 60 === 0 ? `${seconds / 60} 分钟` : `${seconds} 秒`;
}

function clamp(value, minimum, maximum) {
  return Math.max(minimum, Math.min(maximum, value));
}

function normalizeStockSymbol(value) {
  return String(value || "")
    .toUpperCase()
    .replace(/\.KS$/i, "")
    .replace(/\.KQ$/i, "")
    .trim();
}

function confidenceClass(value) {
  const confidence = Number(value || 0);
  if (confidence >= 0.7) return "high";
  if (confidence >= 0.45) return "medium";
  return "low";
}

function trumpDirectionLabel(factor) {
  const score = Number(factor?.score || 0);
  return score > 0.08 ? "偏多" : score < -0.08 ? "偏空" : "中性";
}

function trumpBadge(factor) {
  const score = Number(factor?.score || 0);
  return el("span", `trump-factor-badge ${scoreClass(score)}`, `X ${formatScore(score)}`);
}

function emptyState(title, copy = "等待新的数据进入监测器") {
  const box = el("div", "empty-state");
  const inner = el("div", "empty-state-card");
  inner.append(el("strong", "", title), el("span", "", copy));
  if (typeof document.createElementNS === "function") {
    const iconWrap = el("span", "empty-state-icon");
    iconWrap.setAttribute("aria-hidden", "true");
    iconWrap.append(uiIcon("activity"));
    inner.append(iconWrap);
  }
  box.append(inner);
  return box;
}

function marketBadge(item) {
  return el("span", "market-badge instrument-badge", `${instrumentLabel(item)} · ${marketLabels[item.market] || item.market}`);
}

function newsTitle(item) {
  return item.title || item.title_zh || "暂无标题";
}

function translationLabel(item, field = "title") {
  const original = String(item[field] || "").trim();
  if (!original || !/[A-Za-z]{3,}/.test(original)) return "";
  const translated = String(item[`${field}_zh`] || "").trim();
  if (translated && translated !== original && /[\u3400-\u9fff]/.test(translated)) return `中文译文（机器翻译）：${translated}`;
  const chinese = (original.match(/[\u3400-\u9fff]/g) || []).length;
  if (chinese && (original.match(/[A-Za-z]/g) || []).length <= chinese * 3) return "";
  const status = item[`${field}_translation_status`];
  const message = status === "disabled" ? "中文翻译未开启" : status === "too_long" ? "内容过长，暂未生成中文译文"
    : status === "unavailable" ? "中文译文暂不可用，保留原文并自动重试" : "中文译文生成中";
  const amount = item[`${field}_source_amount_zh`];
  return amount && ["unavailable","pending","waiting"].includes(status) ? `原文金额：${amount} · ${message}` : message;
}

function appendNewsTranslation(node, item, field = "title") {
  const text = translationLabel(item, field);
  if (text) node.append(el("span", "news-translation", text));
  return node;
}

function instrumentKey(item) {
  return positionWhitelistKey(item.market, item.symbol);
}

function newsDisplayKey(item) {
  // Preserve attribution even for news without a tradable security (e.g. macro events).
  const target = instrumentKey(item) || `${item.market || ""}:${item.symbol || ""}`;
  return `${target}:${item.fingerprint || item.news_id || item.url || item.id || item.title || ""}`;
}

const evidenceKinds = {supporting:"同向线索", contrary:"反向证据", followup:"事后跟进", neutral:"方向待定"};

let verificationCache = {};
function latestVerifications() {
  const dashboard = state.dashboard, feed = state.liveNews;
  const base = dashboard?.reverse_verifications || [];
  if (!feed?.reverse_verifications || feed._startup_cache || (base.length &&
      Date.parse(feed.generated_at) < Date.parse(dashboard.generated_at))) return base;
  // The feed lacks the extended-hours rows in the full dashboard.
  if (verificationCache.base !== base || verificationCache.news !== feed.reverse_verifications) {
    const updates = feed.reverse_verifications;
    const key = row => [instrumentKey(row),Date.parse(row.detected_at)].join("|");
    const seen = new Set(updates.map(key));
    verificationCache = {base,news:updates,rows:[...updates,...base.filter(row=>!seen.has(key(row)))]};
  }
  return verificationCache.rows;
}

function verificationFor(item) {
  const key = instrumentKey(item);
  if (!key) return;
  return latestVerifications().find(row => key === instrumentKey(row) &&
    (!item.detected_at || item.detected_at === row.detected_at || Date.parse(item.detected_at) === Date.parse(row.detected_at)));
}

function newsVerificationLabel(item) {
  const evidence = verificationFor(item)?.evidence?.find(source =>
    (item.fingerprint && source.fingerprint === item.fingerprint) || (item.url && source.url === item.url));
  return evidenceKinds[evidence?.kind] || "";
}

function verificationBody(row, zone = "Asia/Shanghai") {
  const body = el("div","verification-body");
  if (Number.isFinite(row.reference_price) && Number.isFinite(row.price)) {
    const recovery = Number.isFinite(row.recovery_pct) ? `，回到基准需变动 ${signedPercent(row.recovery_pct)}` : "";
    body.append(el("p","",`反推基准价 ${row.reference_price.toFixed(4)} → 采样价 ${row.price.toFixed(4)}${recovery}`));
  }
  body.append(el("p","",row.conclusion));
  for (const entry of row.evidence || []) {
    const line = el("div","verification-evidence");
    const label = [evidenceKinds[entry.kind],entry.source,entry.published_at && formatDate(entry.published_at,true,zone)].filter(Boolean).join(" · ");
    line.append(el("small","",label));
    const link = el(/^https?:\/\//i.test(entry.url || "") ? "a" : "span","",entry.title || "新闻来源");
    if (link.tagName === "A") {
      link.href=entry.url; link.target="_blank"; link.rel="noopener noreferrer";
    }
    line.append(link);
    if (entry.reason) line.append(el("small","",entry.reason));
    body.append(line);
  }
  if(row.missing?.length) body.append(el("small","quiet-note",row.missing.join(" · ")));
  return body;
}

function canReverseVerify(row) {
  if (!row || row.status === "insufficient" || row.reference_price === null) return false;
  if (["supporting", "contrary", "mixed"].includes(row.status)) return true;
  if (Number(row.support_count || 0) > 0 || Number(row.contrary_count || 0) > 0) return true;
  return Boolean((row.evidence || []).some(item => item && (item.kind === "supporting" || item.kind === "contrary")));
}

function appendVerification(container, item, {news=false, open=false}={}) {
  const row = verificationFor(item);
  if (!canReverseVerify(row)) return;
  const details = el("details","reverse-check");
  const match = news && newsVerificationLabel(item);
  const label = match ? "本条为" + match : news ? "同标的异动" : "反推验证";
  const summary = el("summary","",`${label} · 同向 ${row.support_count} / 反向 ${row.contrary_count} / 事后 ${row.followup_count}`);
  details.open = open;
  details.append(summary,el("small","quiet-note",`${row.symbol} · ${formatDate(row.detected_at,true)} 采样`),verificationBody(row));
  const action = el("button","text-button", news ? "查看对应异动" : "查看该标的新闻流");
  action.type = "button";
  const move = news && state.dashboard?.movements?.find(m => verificationFor(m) === row);
  if (!news || move) {
    action.addEventListener("click",()=>{
      action.closest("dialog")?.close();
      if (move) return openMovementDetail(move);
      document.getElementById("news-search").value = `${row.market}:${row.symbol}`;
      document.getElementById("market-filter").value = "all";
      state.sentimentFilter = "all";
      document.querySelectorAll("#sentiment-filter button").forEach(btn=>btn.classList.toggle("active",btn.dataset.value==="all"));
      setView("feed");
      applyNewsFilters();
    });
    details.append(action);
  }
  container.append(details);
}

function renderNewsDetailText(item) {
  const checks = document.getElementById("detail-verification");
  if (checks) {
    checks.replaceChildren();
    appendVerification(checks,item,{news:true,open:true});
  }
  const dialog = document.getElementById("detail-dialog");
  dialog.newsItem = item;
  document.getElementById("detail-title").textContent = newsTitle(item);
  const translated = document.getElementById("detail-original");
  translated.textContent = translationLabel(item);
  translated.hidden = !translated.textContent;
  const summary = document.getElementById("detail-news-summary");
  const field = item.news_summary ? "news_summary" : "summary";
  summary.textContent = item[field] ? `原文摘要：${item[field]}` : "";
  summary.hidden = !item[field];
  if (item[field]) appendNewsTranslation(summary, item, field);
  const judgment = newsJudgment(item), score = document.getElementById("detail-score");
  score.textContent = judgment.eligible ? `${judgment.label} ${formatScore(item.score)}` : judgment.label;
  score.className = judgment.tone;
  document.getElementById("detail-horizon").textContent = judgment.eligible ? item.horizon || "--" : "待确认";
  const analysis = document.getElementById("detail-analysis");
  analysis.replaceChildren(el("span", "", newsDetailSummary(item)));
  for (const [label, text] of newsEvidenceDetails(item)) {
    analysis.append(el("span", "news-translation", `${label}：${text}`));
  }
}

function newsJudgment(item) {
  const metadata = item.analysis_metadata || {}, status = item.evidence_status || metadata.evidence_status;
  const eligible = status === "supported" && item.direction_eligible !== false && metadata.direction_eligible !== false && Number.isFinite(item.score);
  const label = status === "price_only" ? "行情事实" : status === "mixed" ? "多空并存"
    : status === "neutral" ? "中性" : eligible ? scoreLabel(item.score) : "待核实";
  const polarity = eligible ? item.score > 0.04 ? "bullish" : item.score < -0.04 ? "bearish" : "neutral" : status === "neutral" ? "neutral" : "pending";
  return {status, eligible, label, polarity, tone:eligible ? scoreClass(item.score) : "neutral"};
}

function newsDetailSummary(item) {
  const metadata = item.analysis_metadata || {};
  return metadata.judgment_version === "evidence-v1" && item.analysis_summary
    ? item.analysis_summary : newsAnalysisPreview(item) || "证据不足，暂不判断方向。";
}

function newsEvidenceDetails(item) {
  const metadata = item.analysis_metadata || {};
  if (metadata.judgment_version !== "evidence-v1") return [];
  const details = [];
  for (const fact of metadata.facts || []) {
    if (typeof fact.quote === "string" && fact.quote.trim())
      details.push([fact.field === "title" ? "标题摘录" : "来源摘录", fact.quote]);
  }
  for (const [key, label] of [["positive_case", "有利因素"], ["negative_case", "不利因素"],
    ["transmission", "影响传导"], ["missing_information", "待核实信息"]]) {
    const value = metadata[key];
    const text = Array.isArray(value) ? value.filter(row => typeof row === "string").join("；") : typeof value === "string" ? value.trim() : "";
    if (text) details.push([label, text]);
  }
  return details;
}

function newsAnalysisPreview(item) {
  const status = item.evidence_status || item.analysis_metadata?.evidence_status;
  if (status === "insufficient") {
    const missing = item.analysis_metadata?.missing_information;
    if (Array.isArray(missing) && typeof missing[0] === "string" && missing[0].trim()) {
      return `待核实：${missing[0]}`;
    }
  }
  if (!status || status === "insufficient" || item.analysis_metadata?.direction_eligible === false && status === "supported") return "证据不足，暂不判断方向。";
  if (status === "mixed") return "正反证据并存，净影响待确认。";
  if (status === "legacy") return "旧规则记录，方向待复核。";
  if (status === "price_only") return "仅描述已发生的行情变化，暂不判断未来利多利空。";
  if (status === "neutral") return item.analysis_summary || "已评估现有材料，暂无明确方向影响。";
  return item.analysis_metadata?.impact_reason || item.analysis_metadata?.transmission || item.impact_reason || item.analysis_summary || "";
}

function renderNews(container, items, { expanded = false, limit = null, emptyTitle = null, emptyCopy = undefined } = {}) {
  const dialog = document.getElementById("detail-dialog");
  if (dialog?.open && dialog.newsItem) {
    const fresh = items.find(item => newsDisplayKey(item) === newsDisplayKey(dialog.newsItem));
    if (fresh) renderNewsDetailText(fresh);
  }
  const visible = limit ? items.slice(0, limit) : items;
  const signature = JSON.stringify([expanded, state.newsLanguage, visible, emptyTitle, emptyCopy, expanded && latestVerifications()]);
  if (container.newsRenderSignature === signature) return;
  container.newsRenderSignature = signature;
  const focusedKey = container.contains?.(document.activeElement)
    ? document.activeElement.getAttribute("data-news-key") : null;
  const scroll = container.scrollTop;
  if (!visible.length) {
    container.replaceChildren(emptyState(emptyTitle || (state.newsLanguage === "zh" ? "暂无已分析的中文新闻" : "暂无已分析新闻"), emptyCopy));
    return;
  }
  const fragment = document.createDocumentFragment();
  visible.forEach((item) => {
    const row = el("article", "news-row");
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-label", `查看 ${instrumentLabel(item)} 新闻详情`);
    row.setAttribute("data-news-key", newsDisplayKey(item));

    const main = el("div", "news-main");
    const top = el("div", "news-topline");
    top.append(marketBadge(item), el("span", "news-source", item.source || "未知来源"));
    {
      const published = el("time", "news-inline-time", formatDate(item.published_at, true));
      published.dateTime = item.published_at || "";
      published.title = `发布时间：${formatDate(item.published_at)}`;
      top.append(published);
    }
    if (Number(item.trump_factor?.post_count || 0) > 0) {
      const badge = trumpBadge(item.trump_factor);
      badge.title = item.trump_factor.reason || "Trump 动态因子";
      top.append(badge);
    }
    const judgment = newsJudgment(item);
    if (!judgment.eligible) top.append(el("small", "news-source", judgment.label));
    const match = expanded && newsVerificationLabel(item);
    if (match) top.append(el("small","verification-label","反推 · " + match));
    const headline = el("h3", "news-title", newsTitle(item));
    appendNewsTranslation(headline, item);
    headline.title = item.title || "";
    main.append(top, instrumentBriefNode(item), headline);
    if (item.impact_reason) {
      const impact = el("div", `news-impact-explainer ${judgment.tone}`);
      impact.title = newsDetailSummary(item);
      impact.append(
        el("span", "news-impact-label", judgment.eligible ? item.impact_label || "影响判断" : judgment.label),
        el("strong", "news-impact-area", judgment.eligible ? item.impact_area || "待确认" : ""),
        el("p", "news-impact-reason", newsAnalysisPreview(item)),
      );
      main.append(impact);
    } else if (item.analysis_summary) {
      main.append(el("p", "news-analysis", newsAnalysisPreview(item)));
    }

    const event = el("div", "news-event");
    event.append(el("strong", "", eventLabels[item.event_type] || "其他"), el("span", "", item.horizon || "--"));

    const score = el("div", "score-cell");
    const cls = judgment.tone;
    score.append(el("strong", `score-value ${cls}`, judgment.eligible ? formatScore(item.score) : "--"));
    const track = el("div", "score-track");
    const fill = el("span", cls);
    fill.style.width = `${judgment.eligible ? Math.max(3, Math.min(100, Math.abs(Number(item.score || 0)) * 100)) : 0}%`;
    track.append(fill);
    score.append(track);

    row.append(main, event, score);
    if (expanded) row.append(el("time", "news-time", formatDate(item.published_at, true)));
    row.addEventListener("click", () => openDetail(item));
    row.addEventListener("keydown", (eventKey) => {
      if (eventKey.key === "Enter" || eventKey.key === " ") {
        eventKey.preventDefault();
        openDetail(item);
      }
    });
    fragment.append(row);
  });
  container.replaceChildren(fragment);
  container.scrollTop = scroll;
  if (focusedKey) {
    const replacement = Array.from(container.querySelectorAll("[data-news-key]"))
      .find(node => node.getAttribute("data-news-key") === focusedKey);
    replacement?.focus({ preventScroll: true });
  }
}

function renderAlerts(container, alerts, { table = false, limit = null } = {}) {
  const visible = limit ? alerts.slice(0, limit) : alerts;
  const signature = JSON.stringify([table, state.newsLanguage, visible, visible.map(item => instrumentName(item))]);
  if (container.alertRenderSignature === signature) return;
  container.alertRenderSignature = signature;
  const scroll = container.scrollTop;
  if (!visible.length) {
    container.replaceChildren(emptyState("暂无重点告警", "达到阈值的事件会出现在这里"));
    return;
  }
  const fragment = document.createDocumentFragment();
  visible.forEach((item) => {
    if (item.is_portfolio_risk) {
      const row = el("article", table ? "alert-table-row" : "alert-item");
      const copy = el("div");
      const button = el("button", "event-title", item.title);
      button.type = "button";
      button.addEventListener("click", () => openPortfolioAlert(item));
      copy.append(button, el("p", "", item.reason_summary));
      row.append(el("span", "polarity-badge negative", "警戒线"), copy,
        el("span", "event-badge", portfolioRiskNames[item.kind] || "持仓"),
        el("time", "news-time", formatDate(item.created_at, true)));
      fragment.append(row);
      return;
    }
    const judgment = newsJudgment(item);
    if (table) {
      const row = el("article", "alert-table-row");
      const signal = el("div");
      signal.append(el("span", `polarity-badge ${judgment.polarity}`, judgment.label), el("strong", "alert-score", judgment.eligible ? formatScore(item.score) : "--"));
      const copy = el("div");
      copy.append(appendNewsTranslation(el("h3", "", `${instrumentLabel(item)} · ${newsTitle(item)}`), item), instrumentBriefNode(item), el("p", "", newsDetailSummary(item)));
      row.append(signal, copy, el("span", "event-badge", eventLabels[item.event_type] || "其他"), el("time", "news-time", formatDate(item.alert_created_at, true)));
      row.addEventListener("click", () => openDetail(item));
      fragment.append(row);
    } else {
      const card = el("article", "alert-item");
      const top = el("div", "alert-item-top");
      top.append(el("span", `polarity-badge ${judgment.polarity}`, `${judgment.label} · ${instrumentLabel(item)}`), el("span", "alert-score", judgment.eligible ? formatScore(item.score) : "--"));
      card.append(top, instrumentBriefNode(item), appendNewsTranslation(el("h3", "", newsTitle(item)), item), el("small", "", `${eventLabels[item.event_type] || "其他"} · ${item.horizon || "--"}`));
      card.addEventListener("click", () => openDetail(item));
      fragment.append(card);
    }
  });
  container.replaceChildren(fragment);
  container.scrollTop = scroll;
}

function sortedPulseRows(data, mode = state.pulseSort) {
  const values = new Map((data.sentiment_by_symbol || []).map((item) => [`${item.market}:${item.symbol}`, item]));
  const rows = (data.watchlist || []).map((watch) => ({
      watch,
      item: values.get(`${watch.market}:${watch.symbol}`) || {
        average_score: 0,
        news_count: 0,
        directional_count: 0,
        bullish_count: 0,
        bearish_count: 0,
      },
    }));
  if (mode === "watchlist") return rows;
  const number = value => Number.isFinite(Number(value)) ? Number(value) : 0;
  const score = item => item.average_score != null && Number.isFinite(Number(item.average_score)) &&
    (number(item.news_count) > 0 || number(item.trump_factor?.post_count) > 0 || number(item.average_score) !== 0)
    ? Number(item.average_score) : null;
  return rows.sort((left, right) => {
    const a = score(left.item), b = score(right.item);
    const newsDelta = number(right.item.news_count) - number(left.item.news_count);
    if (mode === "news" && newsDelta) return newsDelta;
    // Missing observations must not outrank an observed neutral or negative score.
    if (a == null || b == null) return (a == null) - (b == null) || newsDelta;
    const scoreDelta = mode === "bullish" ? b - a : mode === "bearish" ? a - b : Math.abs(b) - Math.abs(a);
    return scoreDelta || number(right.item.directional_count) - number(left.item.directional_count) || newsDelta;
  });
}

function bindPulseSortControl() {
  const control = document.getElementById("sentiment-sort");
  try {
    const saved = window.localStorage.getItem(PULSE_SORT_STORAGE_KEY);
    if (PULSE_SORT_MODES.includes(saved)) state.pulseSort = saved;
  } catch (_) { /* Keep session defaults when storage is unavailable. */ }
  control.value = state.pulseSort;
  control.addEventListener("change", () => {
    if (!PULSE_SORT_MODES.includes(control.value)) return;
    state.pulseSort = control.value;
    try { window.localStorage.setItem(PULSE_SORT_STORAGE_KEY, state.pulseSort); } catch (_) { /* Session-only preference. */ }
    if (state.dashboard) renderPulse(state.dashboard);
  });
}

function renderPulse(data) {
  const container = document.getElementById("sentiment-pulse");
  const ranked = sortedPulseRows(data).slice(0, 12);
  const signature = JSON.stringify(ranked.map(({watch, item}) => [watch, item, instrumentName(watch, data)]));
  if (container.pulseRenderSignature === signature) return;
  container.pulseRenderSignature = signature;
  const scroll = container.scrollTop;
  if (!ranked.length) {
    container.replaceChildren(emptyState("股票池为空"));
    return;
  }
  const fragment = document.createDocumentFragment();
  ranked.forEach(({ watch, item }) => {
    const score = Number(item.average_score || 0);
    const row = el("div", "sentiment-row");
    const identity = el("div", "sentiment-identity");
    const name = el("strong", "sentiment-name", instrumentName(watch, data));
    name.title = name.textContent;
    identity.append(
      name, el("small", "sentiment-symbol", watch.symbol),
      el("small", "sentiment-coverage", `${Number(item.directional_count || 0)}/${Number(item.news_count || 0)} 条有方向`),
    );
    row.append(identity);
    const track = el("div", "sentiment-track");
    const fill = el("span", `sentiment-fill ${scoreClass(score)}`);
    fill.style.width = `${Math.max(score === 0 ? 0 : 2, Math.min(50, Math.abs(score) * 50))}%`;
    track.append(fill);
    row.append(track, el("span", `sentiment-number ${scoreClass(score)}`, formatScore(score)));
    row.append(instrumentBriefNode(watch));
    const latest = item.latest_at ? ` · 更新 ${formatDate(item.latest_at, true)}` : "";
    row.title = `加权新闻 ${formatScore(item.base_average_score ?? item.average_score)} · 利多 ${Number(item.bullish_count || 0)} / 利空 ${Number(item.bearish_count || 0)}${latest}`;
    if (item.trump_factor) row.title += ` · Trump ${formatScore(item.trump_factor.score)} · 合成 ${formatScore(score)}`;
    fragment.append(row);
  });
  container.replaceChildren(fragment);
  container.scrollTop = scroll;
}

function renderWatchlist(data) {
  window.StockWatchlist?.render(data);
}

function formatPortfolioMoney(value, currency = "CNY", compact = false) {
  if (value === null || value === undefined || value === "") return "--";
  const number = Number(value);
  if (!Number.isFinite(number)) return "--";
  const symbols = { CNY: "¥", HKD: "HK$", USD: "$", KRW: "₩" };
  const prefix = symbols[currency] || `${currency} `;
  const absolute = Math.abs(number);
  const digits = 2;
  return `${number < 0 ? "-" : ""}${prefix}${absolute.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

function formatPositionQuantity(value) {
  return Number(value || 0).toLocaleString("zh-CN", { maximumFractionDigits: 6 });
}

function formatPortfolioUnitPrice(value, currency, market) {
  if (value === null || value === undefined || value === "") return "--";
  if (market !== "FUND") return formatPortfolioMoney(value, currency);
  const number = Number(value);
  return Number.isFinite(number) ? `¥${number.toFixed(4)}` : "--";
}

function sortedPortfolioPositions(positions) {
  if (state.portfolioSortKey === "default") return [...positions];
  const fields = {
    market_value: "market_value_base",
    extended_pnl: "extended_pnl_base",
    extended_pct: "extended_pnl_pct",
    daily_pnl: "daily_pnl_base",
    total_pnl: "pnl_base",
    daily_pct: "change_pct",
    total_pct: "pnl_pct",
  };
  const field = fields[state.portfolioSortKey];
  if (!field) return [...positions];
  const direction = state.portfolioSortDirection === "asc" ? 1 : -1;
  return [...positions].sort((left, right) => {
    const leftRaw = state.portfolioSortKey === 'daily_pct' && 'daily_change_pct' in left ? left.daily_change_pct : left[field];
    const rightRaw = state.portfolioSortKey === 'daily_pct' && 'daily_change_pct' in right ? right.daily_change_pct : right[field];
    const leftValue = Number(leftRaw);
    const rightValue = Number(rightRaw);
    const leftMissing = leftRaw === null || leftRaw === undefined || !Number.isFinite(leftValue)
      || (state.portfolioSortKey === 'daily_pct' && left.daily_pnl_base == null)
      || (state.portfolioSortKey === 'extended_pct' && left.extended_pnl_base == null);
    const rightMissing = rightRaw === null || rightRaw === undefined || !Number.isFinite(rightValue)
      || (state.portfolioSortKey === 'daily_pct' && right.daily_pnl_base == null)
      || (state.portfolioSortKey === 'extended_pct' && right.extended_pnl_base == null);
    if (leftMissing !== rightMissing) return leftMissing ? 1 : -1;
    if (leftMissing && rightMissing) return String(left.name || left.symbol).localeCompare(String(right.name || right.symbol), 'zh-CN');
    if (leftValue !== rightValue) return (leftValue - rightValue) * direction;
    return String(left.name || left.symbol).localeCompare(String(right.name || right.symbol), "zh-CN");
  });
}

function syncPortfolioSortControls() {
  const select = document.getElementById("portfolio-sort-key");
  const direction = document.getElementById("portfolio-sort-direction");
  select.value = state.portfolioSortKey;
  direction.replaceChildren(uiIcon(state.portfolioSortDirection === "asc" ? "arrow-up" : "arrow-down"));
  direction.disabled = state.portfolioSortKey === "default";
  direction.title = state.portfolioSortDirection === "asc" ? "当前升序，点击改为降序" : "当前降序，点击改为升序";
}

function portfolioStat(className, label, primary, secondary, tone = "") {
  const node = el("div", `portfolio-stat ${className}`);
  node.title = `${label}：${primary}${secondary ? `；${secondary}` : ""}`;
  node.append(
    el("span", "portfolio-cell-label", label),
    el("strong", tone, primary),
    el("small", tone, secondary),
  );
  return node;
}

function setPortfolioMetric(id, value, tone = "neutral") {
  const node = document.getElementById(id);
  node.textContent = value;
  node.classList.remove("positive", "negative");
  node.parentElement.classList.remove("positive", "negative");
  if (tone !== "neutral") node.classList.add(tone);
  if (tone !== "neutral") node.parentElement.classList.add(tone);
}

const EXTENDED_SESSION_LABELS = { pre: "盘前", post: "盘后", overnight: "夜盘", closed: "休市", regular: "常规盘中" };

function portfolioExtendedPositionStat(item, summary = {}, baseCurrency = "CNY") {
  const isUS = item.market === "US";
  const backendReady = summary?.extended_pnl_us_count != null || item.extended_pnl_base != null || item.extended_pnl_note != null;
  const sessionCode = summary?.extended_pnl_session || item.market_session || "";
  const inRegular = sessionCode === "regular";
  let primary = "--";
  let secondary = "";
  let tone = "";
  let chip = "";
  let detail = "";

  if (!isUS) {
    detail = "非美股持仓，不计算美股盘前盈亏";
  } else if (!backendReady) {
    secondary = "需重启加载";
    detail = "当前后台服务尚未重载新版盘前计算模块，请彻底关闭并重新打开 STock 桌面端";
  } else if (inRegular) {
    secondary = "常规盘中";
    detail = "美股当前处于常规开盘时段，整体盈亏请查看右侧「今日盈亏」";
  } else if (item.extended_pnl_base != null) {
    const value = Number(item.extended_pnl_base);
    const traded = Boolean(item.extended_pnl_traded);
    primary = (traded && value > 0 ? "+" : "") + formatPortfolioMoney(value, baseCurrency, true);
    secondary = traded ? pnlPercent(item.extended_pnl_pct) : "（0.00%）";
    tone = traded ? (value > 0 ? "positive" : value < 0 ? "negative" : "") : "";
    chip = traded
      ? (EXTENDED_SESSION_LABELS[item.quote_session] || EXTENDED_SESSION_LABELS[sessionCode] || "盘外")
      : "无盘外成交";
    detail = [
      traded ? `盘前盈亏（${chip}）：${primary} ${secondary}` : "尚无盘外成交，按最近常规收盘基准计 0",
      item.extended_pnl_note,
      "口径：持仓数量 ×（最新盘外价 − 最近常规收盘价）",
    ].filter(Boolean).join(" · ");
  } else {
    secondary = /待更新/.test(item.extended_pnl_note || "") ? "待更新" : "待确认";
    detail = item.extended_pnl_note || "等待有效盘外报价或常规收盘基准";
  }

  const node = portfolioStat("portfolio-extended-pnl", "盘前盈亏", primary, secondary, tone);
  if (chip && chip !== "盘前") {
    const label = node.querySelector(".portfolio-cell-label");
    if (label) label.append(el("span", "portfolio-extended-session", chip));
  }
  node.title = detail;
  return node;
}

function renderPortfolioExtendedPnl(summary, baseCurrency, positions = []) {
  const valueNode = document.getElementById("portfolio-extended-pnl");
  const pctNode = document.getElementById("portfolio-extended-pnl-pct");
  const metaNode = document.getElementById("portfolio-extended-meta");
  if (!valueNode || !pctNode || !metaNode) return;
  const sessionLabels = EXTENDED_SESSION_LABELS;
  const extPnl = summary.extended_pnl_base;
  const extPct = summary.extended_pnl_pct;
  const active = Boolean(summary.extended_pnl_active);
  const backendReady = summary.extended_pnl_us_count != null;
  const usCount = backendReady ? summary.extended_pnl_us_count : (positions || []).filter(row => row.market === "US").length;
  const extCount = summary.extended_pnl_count ?? 0;
  const tradedCount = summary.extended_pnl_traded_count ?? 0;
  const sessionCode = summary.extended_pnl_session || "";
  const sessionText = sessionLabels[sessionCode] || "盘外";
  const usedSessions = (summary.extended_pnl_sessions || []).map(code => sessionLabels[code] || code);
  setPortfolioMetric(
    "portfolio-extended-pnl",
    extPnl == null ? "--" : (extPnl > 0 ? "+" : "") + formatPortfolioMoney(extPnl, baseCurrency, true),
    extPnl > 0 ? "positive" : extPnl < 0 ? "negative" : "neutral",
  );
  if (extPnl != null) {
    pctNode.textContent = pnlPercent(extPct);
    pctNode.className = extPct > 0 ? "positive" : extPct < 0 ? "negative" : "";
    metaNode.hidden = sessionCode === "pre" && summary.extended_pnl_complete !== false && extCount === usCount;
    metaNode.textContent = `${sessionText} · ${extCount}/${usCount}${summary.extended_pnl_complete === false ? " 部分" : ""}`;
  } else {
    pctNode.className = "";
    pctNode.textContent = !usCount ? "无美股持仓"
      : !backendReady ? "需重启加载"
      : sessionCode === "regular" ? "美股常规盘中"
      : active && extCount && !tradedCount ? "暂无盘外成交"
      : "等待盘外报价";
    metaNode.hidden = true;
    metaNode.textContent = "";
  }
  const detailParts = [
    !usCount ? "当前组合无美股持仓"
      : !backendReady ? "当前后台服务尚未重载新版盘前计算模块，请彻底关闭并重新打开 STock 桌面端"
      : sessionCode === "regular" ? "美股当前处于常规开盘时段，整体盈亏请查看右侧「当日盈亏估算」"
      : `美股盘外（当前${sessionText}${usedSessions.length ? "；含" + usedSessions.join("/") + "成交" : ""}）`,
    backendReady && usCount && sessionCode !== "regular" ? `可计 ${extCount}/${usCount} 只美股（${tradedCount} 只有盘外成交）` : "",
    summary.extended_pnl_quote_time ? `最新 ${formatDate(summary.extended_pnl_quote_time, true)}` : "",
    summary.extended_pnl_fx_reference_count ? "按最近有效参考汇率折算" : "",
    "口径：当前美股持仓 ×（最新盘外价 − 最近常规收盘价）÷ 最近常规收盘市值；常规开盘外所有时段（盘后/夜盘/盘前/休市）均计入，不含汇兑损益。",
  ].filter(Boolean).join(" · ");
  valueNode.title = pctNode.title = metaNode.title = detailParts;
}

function portfolioDailyQuoteNotes(summary) {
  const notes = [];
  if (summary.daily_pnl_delayed_count) notes.push(`${summary.daily_pnl_delayed_count} 项延迟`);
  if (summary.daily_pnl_prior_session_count) notes.push('含上一交易日');
  if (summary.daily_pnl_quote_time) notes.push(`最早 ${formatDate(summary.daily_pnl_quote_time, true)}`);
  if (summary.daily_pnl_fx_reference_count) notes.push('按最近有效参考汇率折算');
  for (const period of summary.daily_pnl_periods || []) {
    const market = {US:'美股',CN:'A股',HK:'港股',KR:'韩股'}[period.market] || period.market;
    notes.push(`${market} ${formatDate(period.start, true)}—${formatDate(period.end, true)} UTC+8${period.closed ? '（收盘）' : '（盘中）'}`);
  }
  return notes;
}

function portfolioReferenceValuation(portfolio, cached = false) {
  const s = portfolio.summary || {}, runtime = portfolio.runtime || {};
  return !cached && !runtime.restored_from_cache && ['live', 'partial'].includes(runtime.status)
    && (s.base_valuation_complete ?? s.valuation_complete) === true;
}

function portfolioRecordedValuationNote(summary) {
  return summary.recorded_valued_count
    ? `含 ${summary.recorded_valued_count} 项登记估值（${(summary.recorded_valuation_dates || []).join('、')}），非全部实时` : '';
}

function portfolioCapitalMetrics(portfolio, cached = false) {
  const s = portfolio.summary || {}, runtime = portfolio.runtime || {};
  const number = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
  const principal = number(s.principal_base), assets = number(s.net_assets_base);
  const blocked = cached || runtime.restored_from_cache || ['stale', 'error', 'waiting'].includes(runtime.status);
  const confirmed = !blocked && s.valuation_current !== false && !(s.stale_valued_count > 0)
    && s.principal_status === 'available' ? number(s.principal_return_pct) : null;
  const reference = confirmed == null && principal > 0 && assets != null && portfolioReferenceValuation(portfolio, cached);
  const rate = confirmed ?? (reference ? (assets / principal - 1) * 100 : null);
  const estimated = s.cash_status === 'estimated';
  const note = estimated ? '估算：库存现金＝本金－持仓成本＋已记录已实现净盈亏＋已到账净分红；总资产＝持仓市值＋库存现金＋应收账款－应付账款。未录入的出入金及费用未计入。'
    : s.cash_status === 'unavailable' ? '请设置本金以估算现金，或填写实际库存现金；缺少成本、已实现盈亏或汇率时暂不计算。'
    : reference ? '参考值：按已有持仓报价、已记录现金及汇率计算；行情或汇率尚待确认。'
    : blocked ? '上次估值，等待行情确认'
    : ({unset:'请先填写并保存实际本金',empty:'暂无持仓，不计算盈亏率',incomplete:'缺少行情或汇率，暂不计算',unavailable:'行情或汇率不可用，暂不计算',available:'按有效持仓估值计算'})[s.principal_status] || '请先填写并保存实际本金';
  return {rate, reference: reference || (estimated && rate != null), estimated,
    note: [note, portfolioRecordedValuationNote(s)].filter(Boolean).join('；')};
}

function portfolioPrincipalValue(value) {
  const text = String(value).trim();
  if (!/^(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{0,2})?|\.\d{1,2})$/.test(text)) return null;
  const amount = Number(text.replaceAll(',', ''));
  return Number.isFinite(amount) && amount >= 0 && amount <= 1000000000000 ? amount : null;
}

function formatPortfolioPrincipal(value) {
  return Number(value).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});
}

function portfolioClassification(item) {
  const plan = item.plan || {}, profile = item.whitelist_source?.profile || {};
  const strategies = [...new Set(String(plan.strategy || '').split(/[；;]/).map(s => s.trim()).filter(Boolean))];
  const strategy = strategies.length && strategies.some(s => s !== '实盘持仓')
    ? strategies.filter(s => s !== '实盘持仓').sort((a, b) => a.localeCompare(b, 'zh-CN')).join(' / ') : '其他实盘';
  const recordedIndustry = item.record_type === 'receivable' ? '现金管理' : item.record_type && item.name?.includes('黄金') ? '贵金属' : '';
  const rawIndustry = plan.sector || profile.industry || profile.sector || item.industry || item.workspace?.sector || item.sector || plan.asset_class || recordedIndustry;
  const industry = window.STockPortfolioResearch?.classificationName(rawIndustry) || rawIndustry || '待分类';
  return {strategy, industry};
}

function groupPortfolioPositions(positions, mode) {
  if (mode === 'none') return [{name: '', positions}];
  const groups = new Map();
  for (const item of positions) {
    const name = portfolioClassification(item)[mode === 'industry' ? 'industry' : 'strategy'];
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(item);
  }
  const tail = name => ['其他实盘', '待分类'].includes(name) ? 1 : 0;
  return [...groups].sort(([a], [b]) => tail(a) - tail(b) || a.localeCompare(b, 'zh-CN'))
    .map(([name, items]) => ({name, positions: items}));
}

function appendPortfolioGroups(fragment, positions, mode) {
  for (const group of groupPortfolioPositions(positions, mode)) {
    if (group.name) {
      const heading = el('div', 'portfolio-classification-heading');
      heading.append(el('h3', '', group.name), el('span', '', `${group.positions.length} 项持仓`));
      fragment.append(heading);
    }
    group.positions.forEach(item => fragment.append(item.record_type ? renderPortfolioRecordedAsset(item) : renderPortfolioPosition(item)));
  }
}

function renderPortfolioRecordedAsset(item) {
  const row = el('article', 'portfolio-position-row portfolio-position-compact portfolio-recorded-asset');
  row.dataset.recordedAssetId = item.id;
  const receivable = item.record_type === 'receivable';
  const baseCurrency = state.dashboard?.portfolio?.base_currency || 'CNY';
  const asset = el('div', 'portfolio-asset');
  const heading = el('div', 'portfolio-asset-heading');
  heading.append(el('span', 'market-badge', receivable ? '回购' : '登记'), el('strong', '', item.name));
  const code = [item.symbol, item.broker_code ? `券商代码 ${item.broker_code}` : ''].filter(Boolean).join(' · ');
  const classification = portfolioClassification(item);
  asset.append(heading, el('span', 'portfolio-asset-meta', code),
    el('small', 'portfolio-classification-label', `${classification.strategy} · ${classification.industry}`),
    el('small', 'portfolio-recorded-note', receivable ? '按登记本金估值' : '按截图市值估值 · 行情标的待核实'));
  const core = el('section', 'pw-content');
  const metrics = el('div', 'pw-metrics');
  const cost = Number.isFinite(item.average_cost) ? `¥${item.average_cost.toFixed(4)}` : '--';
  const extended = portfolioStat('portfolio-extended-pnl', '盘前盈亏', '--', '');
  extended.title = '登记记录不计算美股盘前盈亏';
  const daily = portfolioStat('portfolio-daily-pnl', '今日盈亏', '--', '');
  daily.title = '登记记录没有当日可比行情，不计算当日盈亏';
  const pnl = portfolioStat('portfolio-pnl pw-inline-result', '浮动盈亏 · 参考',
    formatPortfolioMoney(item.pnl_base, baseCurrency, true), pnlPercent(item.pnl_pct),
    item.pnl_base > 0 ? 'positive' : item.pnl_base < 0 ? 'negative' : '');
  const weight = portfolioStat('portfolio-weight', '仓位', item.weight_pct == null ? '--' : `${item.weight_pct.toFixed(1)}%`, '');
  const track = el('div', 'portfolio-weight-track'), fill = el('i');
  fill.style.width = `${clamp(item.weight_pct || 0, 0, 100)}%`; track.append(fill); weight.append(track);
  metrics.append(
    portfolioStat('portfolio-quantity', '持仓数量', `${formatPositionQuantity(item.quantity)} 份`, ''),
    portfolioStat('portfolio-unit-cost', '成本价 · 人民币', cost, ''),
    portfolioStat('portfolio-value', '折合市值', formatPortfolioMoney(item.market_value_base, baseCurrency, true), ''),
    extended, daily, pnl, weight,
  );
  const note = el('small', 'portfolio-recorded-note', [
    item.as_of ? `${item.as_of} 券商截图` : '券商截图 · 日期待补',
    item.included_in_market_value
      ? receivable ? '本金已计入组合市值，总资产不再重复加上这笔应收款。' : '按截图市值计入组合市值及总资产；行情标的待核实，不代表实时价格。'
      : receivable ? '本金已列入应收账款；此处展示原始记录。' : '保留原始数量与成本，行情确认前不计入实时估值。',
  ].join(' · '));
  core.append(metrics, note);
  const status = el('div', 'portfolio-actions');
  status.append(el('small', 'portfolio-recorded-note', '登记估值'));
  row.append(asset, core, status);
  return row;
}

function renderPortfolio(data) {
  window.Investment?.renderFx();
  window.Investment?.syncPortfolio?.();
  const portfolio = data.portfolio || {};
  const summary = portfolio.summary || {};
  const runtime = portfolio.runtime || {};
  const positions = portfolio.positions || [];
  const recordedAssets = (portfolio.recorded_assets || []).map(item => ({...item,
    pnl_pct: item.cost_value_base > 0 && Number.isFinite(item.pnl_base) ? item.pnl_base / item.cost_value_base * 100 : null,
    weight_pct: summary.base_valuation_complete && summary.total_market_value_base > 0 && Number.isFinite(item.market_value_base)
      ? item.market_value_base / summary.total_market_value_base * 100 : null,
  }));
  const groupMode = state.portfolioGroupModes[portfolio.id || portfolioContext.id]
    || (portfolio.account?.owner === '温州' ? 'strategy' : 'none');
  document.getElementById('portfolio-group-by').value = groupMode;
  renderPortfolioAlerts(portfolio);
  const principalInput = document.getElementById("portfolio-principal-input");
  const principal = portfolio.account?.principal ?? summary.principal_cny;
  document.querySelector('label[for="portfolio-principal-input"]').textContent = `本金（${portfolio.account?.principal_currency || "CNY"}）`;
  if (!state.portfolioPrincipalDirty && !state.portfolioPrincipalSaving && document.activeElement !== principalInput) {
    principalInput.value = principal == null ? "" : formatPortfolioPrincipal(principal);
    principalInput.setCustomValidity('');
  }
  const capital = portfolioCapitalMetrics(portfolio, Boolean(data._startup_cache));
  const principalReturn = capital.rate;
  const loss = principalReturn != null && principalReturn < 0;
  document.getElementById("portfolio-capital-rate-label").textContent = loss ? "总资产相对本金亏损率" : principalReturn > 0 ? "总资产相对本金收益率" : "总资产相对本金盈亏率";
  setPortfolioMetric("portfolio-capital-rate", principalReturn == null ? (summary.principal_status === 'unset' ? '请设置本金' : '--') : `${principalReturn > 0 ? '+' : ''}${principalReturn.toFixed(2)}%`, loss ? "negative" : principalReturn > 0 ? "positive" : "neutral");
  document.getElementById("portfolio-capital-rate").title = capital.note;
  document.getElementById("portfolio-capital-status").textContent = capital.note;
  document.getElementById("portfolio-clear-button").disabled = !positions.length || state.portfolioDeletePending;
  document.getElementById("add-position-button").disabled = state.portfolioDeletePending;
  const query = state.portfolioSearch.trim().toLocaleLowerCase();
  const matchesHoldingFilter = (item) => {
    const typeMatches = state.portfolioTypeFilter === "all"
      || (state.portfolioTypeFilter === "fund" && item.market === "FUND")
      || (state.portfolioTypeFilter === "stock" && item.market !== "FUND");
    const classification = portfolioClassification(item);
    const haystack = `${item.name || ""} ${item.symbol || ""} ${item.broker_code || ""} ${item.fund_type || ""} ${classification.strategy} ${classification.industry}`.toLocaleLowerCase();
    return typeMatches && (!query || haystack.includes(query));
  };
  const filteredPositions = positions.filter(matchesHoldingFilter);
  const filteredRecorded = recordedAssets.filter(matchesHoldingFilter);
  const pending = portfolio.pending_positions || [];
  const filteredPending = pending.filter(matchesHoldingFilter);
  const displayPositions = sortedPortfolioPositions([...filteredPositions, ...filteredRecorded]);
  syncPortfolioSortControls();
  const baseCurrency = portfolio.base_currency || "CNY";
  setPortfolioMetric("portfolio-net-assets", formatPortfolioMoney(summary.net_assets_base, baseCurrency, true));
  const assetFormula = summary.receivable_in_market_value_base
    ? '组合市值＋库存现金＋未计入市值的应收账款－应付账款' : '组合市值＋库存现金＋应收账款－应付账款';
  document.getElementById('portfolio-net-assets').title = `总资产＝${assetFormula}，折算 ${baseCurrency}。${capital.note}`;
  document.getElementById('portfolio-net-assets').parentElement.querySelector('small').textContent = assetFormula;
  setPortfolioMetric("portfolio-cash-value", formatPortfolioMoney(summary.cash_base, baseCurrency, true));
  const cashNote = document.getElementById('portfolio-cash-status');
  cashNote.textContent = `${summary.cash_status === 'estimated' ? '自动估算' : summary.cash_status === 'manual' ? '手动录入' : '待设置'} · ${baseCurrency}`;
  const cashDetails = (summary.cash_details || []).map(row => `${row.currency} ${formatPortfolioPrincipal(row.amount)}`).join('；');
  document.getElementById('portfolio-cash-open').title = `${cashDetails ? cashDetails + '。' : capital.note} 汇总折算 ${baseCurrency}；点击修改实际余额和币种。`;
  document.getElementById("portfolio-base-currency").value = baseCurrency;
  for (const id of ["portfolio-market-value", "portfolio-cost-value"]) {
    document.getElementById(id).parentElement.querySelector("small").textContent = `折算 ${baseCurrency}`;
    document.getElementById(id).title = `折算 ${baseCurrency}`;
  }
  const recordedNote = portfolioRecordedValuationNote(summary);
  const marketTile = document.getElementById('portfolio-market-value').parentElement;
  marketTile.querySelector('span').textContent = recordedNote ? '组合市值 · 参考' : '组合市值';
  document.getElementById('portfolio-net-assets').parentElement.querySelector('span').textContent = recordedNote ? '总资产 · 参考' : '总资产';
  marketTile.querySelector('small').classList.toggle('portfolio-recorded-valuation', Boolean(recordedNote));
  if (recordedNote) {
    document.getElementById('portfolio-market-value').parentElement.querySelector('small').textContent = recordedNote;
    document.getElementById('portfolio-market-value').title += `；${recordedNote}`;
    document.getElementById('portfolio-cost-value').parentElement.querySelector('small').textContent = '含其他账户记录的登记成本';
  }
  setPortfolioMetric("portfolio-market-value", formatPortfolioMoney(summary.total_market_value_base, baseCurrency, true));
  setPortfolioMetric("portfolio-cost-value", formatPortfolioMoney(summary.total_cost_base, baseCurrency, true));
  const pnl = summary.total_pnl_base;
  const dailyPnl = summary.daily_pnl_base;
  renderPortfolioExtendedPnl(summary, baseCurrency, positions);
  setPortfolioMetric("portfolio-total-pnl", formatPortfolioMoney(pnl, baseCurrency, true), pnl > 0 ? "positive" : pnl < 0 ? "negative" : "neutral");
  setPortfolioMetric("portfolio-daily-pnl", formatPortfolioMoney(dailyPnl, baseCurrency, true), dailyPnl > 0 ? "positive" : dailyPnl < 0 ? "negative" : "neutral");
  const dailyCoverage = document.getElementById("portfolio-daily-coverage");
  const dailyCount = summary.daily_pnl_count ?? 0;
  const dailyNotes = portfolioDailyQuoteNotes(summary);
  const dailyTotal = summary.daily_pnl_total_count ?? summary.position_count ?? 0;
  const closedRows = portfolio.daily_closed || [];
  const missingExits = closedRows.filter(row => row.daily_pnl_base == null).length;
  const exits = closedRows.map(row =>
    `${row.symbol} ${row.daily_pnl_base == null ? '待核对' : (row.daily_pnl > 0 ? '+' : '') + formatPortfolioMoney(row.daily_pnl, row.currency)}`);
  const coverage = [`可计 ${dailyCount}/${dailyTotal}`,
    !dailyCount && dailyTotal ? '等待有效报价' : summary.daily_pnl_complete === false ? '部分汇总' : '',
    ...exits.map(text => '清仓 ' + text), ...dailyNotes].filter(Boolean).join(' · ');
  dailyCoverage.hidden = !exits.length;
  dailyCoverage.textContent = missingExits
    ? `${dailyCount ? '部分汇总 · ' : ''}清仓待核对 ${missingExits} 项`
    : exits.length === 1 ? '清仓 ' + exits[0] : exits.length ? `含清仓 ${exits.length} 项` : '';
  dailyCoverage.title = coverage;
  document.getElementById('portfolio-daily-pnl').title = coverage;
  const dailyPctNode = document.getElementById('portfolio-daily-pnl-pct');
  dailyPctNode.textContent = pnlPercent(summary.daily_pnl_pct);
  dailyPctNode.className = summary.daily_pnl_pct > 0 ? 'positive' : summary.daily_pnl_pct < 0 ? 'negative' : '';
  dailyPctNode.title = `当日盈亏 ÷（昨收市值＋当日买入额）。计入当日卖出及已登记交易费用，不含汇兑损益。${coverage}`;
  const pnlPct = summary.total_pnl_pct;
  const pnlPctNode = document.getElementById("portfolio-total-pnl-pct");
  pnlPctNode.textContent = pnlPercent(pnlPct);
  pnlPctNode.className = pnlPct > 0 ? "positive" : pnlPct < 0 ? "negative" : "";
  document.getElementById('portfolio-market-value').title += ` · 已估值 ${summary.valued_count ?? summary.priced_count ?? 0}/${summary.position_count || 0}${summary.valuation_complete === false ? ' · 部分汇总' : ''}${summary.stale_valued_count ? ` · ${summary.stale_valued_count} 项报价或汇率待确认` : ''}`;

  const dot = document.getElementById("portfolio-live-dot");
  const statusText = document.getElementById("portfolio-live-text");
  dot.className = runtime.restored_from_cache ? "warning" : runtime.refresh_in_progress ? "running" : (runtime.errors || []).length ? "warning" : "";
  statusText.textContent = !positions.length
    ? "等待持仓"
    : runtime.restored_from_cache ? "上次行情快照 · 待确认" : runtime.refresh_in_progress ? "正在更新行情" : summary.valuation_current === false ? "参考估值 · 行情或汇率待确认" : (runtime.errors || []).length ? `${runtime.errors.length} 项行情警告` : "持仓行情已同步";
  if (recordedNote) statusText.textContent = recordedNote;
  if (summary.unresolved_position_count && !summary.base_valuation_complete)
    statusText.textContent = `${summary.unresolved_position_count} 项资产待补资料 · 总资产暂不汇总${recordedNote ? ' · ' + recordedNote : ''}`;
  const hasFunds = positions.some((item) => item.market === "FUND");
  document.getElementById("portfolio-update-caption").textContent = runtime.updated_at
    ? `${hasFunds ? `股票行情 ${intervalLabel(runtime.interval_seconds, 20)}更新 · 基金净值按交易日确认` : `行情 ${intervalLabel(runtime.interval_seconds, 20)}更新`} · ${formatDate(runtime.updated_at, true)}`
    : "所有持仓数据保存在本机";

  const list = document.getElementById("portfolio-position-list");
  list.replaceChildren();
  if (!positions.length && !pending.length && !recordedAssets.length) {
    list.append(emptyState("还没有持仓", "点击“新增持仓”录入第一笔仓位"));
  } else if (!displayPositions.length && !filteredPending.length && !filteredRecorded.length) {
    list.append(emptyState("没有匹配的标的", "调整筛选条件或搜索关键词"));
  } else {
    const fragment = document.createDocumentFragment();
    appendPortfolioGroups(fragment, displayPositions, groupMode);
    if (displayPositions.length && filteredPending.length) {
      const heading = el('div', 'portfolio-classification-heading');
      heading.append(el('h3', '', '待建仓'), el('span', '', `${filteredPending.length} 项候选`));
      fragment.append(heading);
    }
    if (window.PortfolioPending) filteredPending.forEach((item) => fragment.append(window.PortfolioPending.render(item)));
    list.append(fragment);
  }

  const analysis = portfolio.analysis || {};
  document.getElementById("portfolio-analysis-title").textContent = analysis.title || "等待组合分析";
  document.getElementById("portfolio-analysis-method").textContent = `${analysis.method || "价格与消息综合分析"} · ${analysis.disclaimer || "仅供研究参考"}`;
  const risk = document.getElementById("portfolio-risk-level");
  risk.textContent = analysis.risk_level ? `${analysis.risk_level}风险${summary.valuation_complete === false ? " · 估值不全" : ""}` : "待分析";
  risk.className = `portfolio-risk-badge ${analysis.risk_level === "高" ? "high" : analysis.risk_level === "中" ? "medium" : ""}`;
  const suggestions = document.getElementById("portfolio-suggestions");
  suggestions.replaceChildren();
  (analysis.suggestions || ["添加持仓后生成组合建议。"]).forEach((text) => suggestions.append(el("p", "portfolio-suggestion", text)));

  const allocationList = document.getElementById("portfolio-allocations");
  allocationList.replaceChildren();
  const allocations = portfolio.allocations || [];
  if (!allocations.length) {
    allocationList.append(emptyState("暂无配置数据", "获得有效行情后显示市场占比"));
  } else {
    allocations.forEach((item) => {
      const row = el("div", "portfolio-allocation-row");
      const track = el("div", "portfolio-allocation-track");
      const fill = el("i");
      fill.style.width = `${clamp(Number(item.weight_pct || 0), 2, 100)}%`;
      track.append(fill);
      row.append(el("span", "", marketLabels[item.market] || item.market), track, el("strong", "", item.weight_pct == null ? "--" : `${Number(item.weight_pct).toFixed(1)}%`));
      allocationList.append(row);
    });
  }
  window.PortfolioResearch?.update(portfolio);
  window.PortfolioDividends?.update(portfolio);
  window.PortfolioTrades?.update(portfolio);
  window.PortfolioWorkspace?.syncAnalysis();
}

function renderPortfolioPosition(item) {
  const isFund = item.market === "FUND";
  const isRepo = item.asset_type === "reverse_repo";
  const unit = isFund || isRepo || item.asset_type === "etf" ? "份" : "股";
  const priceMarket = item.market === "CN" && item.asset_type === "etf" ? "FUND" : item.market;
  const baseCurrency = state.dashboard?.portfolio?.base_currency || "CNY";
  const row = el("article", "portfolio-position-row");
  row.classList.toggle("portfolio-position-compact", Boolean(window.PortfolioWorkspace));
  row.classList.toggle("fund-position", isFund);
  row.tabIndex = 0;
  row.title = isRepo ? `双击查看 ${item.name} 年化利率走势` : isFund ? `双击查看 ${item.name} 历史净值` : `双击查看 ${item.name} K 线`;
  row.setAttribute("aria-label", `${item.name} 持仓，${row.title}`);
  row.addEventListener("dblclick", (event) => {
    if (event.target instanceof Element && event.target.closest("button, a, input, select, textarea, summary, details")) return;
    event.preventDefault();
    openPortfolioChart(item);
  });
  row.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target === row) openPortfolioChart(item);
  });
  const asset = el("div", "portfolio-asset");
  const assetTop = el("div", "portfolio-asset-heading");
  assetTop.append(el("span", "market-badge", isRepo ? "回购" : item.asset_type === "etf" ? "ETF" : marketLabels[item.market] || item.market), el("strong", "", instrumentName(item)));
  assetTop.title = instrumentLabel(item);
  const assetMeta = el("span", "portfolio-asset-meta", [item.symbol, item.holding_status || "已建仓", isFund ? item.fund_type : ""].filter(Boolean).join(" · "));
  assetMeta.title = assetMeta.textContent;
  const quoteLine = el("div", "portfolio-asset-quote");
  const hasQuote = isFund || ["live", "closed", "break"].includes(item.quote_status);
  const hasPrice = item.price != null && Number.isFinite(Number(item.price));
  const quoteLink = el("a", "portfolio-quote-link", hasQuote || hasPrice ? formatPortfolioUnitPrice(item.price, item.currency, priceMarket) : "实时源缺失");
  quoteLink.href = item.source_url;
  quoteLink.target = "_blank";
  quoteLink.rel = "noopener noreferrer";
  quoteLink.title = isFund ? `${item.price_label || "已确认净值"} · ${item.quote_source || "基金数据源"}` : `打开 ${item.name} 行情页`;
  if (isRepo) quoteLink.textContent = hasQuote && item.repo_rate_pct != null ? `年化利率 ${Number(item.repo_rate_pct).toFixed(3)}%` : "年化利率待更新";
  const quoteCaption = isFund
    ? `${signedPercent(item.change_pct)} · ${item.nav_date ? item.nav_date.slice(5) : "等待净值"}`
    : hasQuote ? signedPercent(item.change_pct) : "";
  quoteLine.append(quoteLink, el("span", scoreClass(item.change_pct), isRepo ? "" : quoteCaption));
  asset.append(assetTop, instrumentBriefNode(item, true), assetMeta, quoteLine);
  const classification = portfolioClassification(item);
  const classificationLine = el('small', 'portfolio-classification-label', `${classification.strategy} · ${classification.industry}`);
  classificationLine.title = `策略：${classification.strategy}；行业：${classification.industry}`;
  asset.append(classificationLine);
  if (isRepo) asset.append(el("small", "portfolio-session-note", `本金计价 · 利息以实际结算为准${item.quote_time ? ' · ' + formatDate(item.quote_time, true) : ''}`));
  if(item.market === "US") {
    const sessionLine=el("small","portfolio-session-note",`${item.price_label || "最新价"} · ${item.quote_time ? formatDate(item.quote_time,true) : "等待报价"}`);
    sessionLine.title=[item.source_note,item.quote_error,item.extended_pnl_note].filter(Boolean).join(" · ");
    if(item.quote_status !== "live")sessionLine.append(el("span","",item.quote_status === "closed" ? " · 休市" : item.quote_status === "delayed" ? " · 延迟" : item.market_session === "overnight" ? " · 夜盘待更新" : " · 待更新"));
    asset.append(sessionLine);
  }

  const quantity = portfolioStat(
    "portfolio-quantity",
    isFund ? "持有份额" : "持仓数量",
    `${formatPositionQuantity(item.quantity)} ${unit}`,
    window.PortfolioWorkspace ? '' : `均价 ${formatPortfolioUnitPrice(item.average_cost, item.currency, item.market)}`,
  );
  const displayBaseCost = item.cost_display_currency === baseCurrency;
  const costCurrency = displayBaseCost ? baseCurrency : item.currency;
  const unitCost = displayBaseCost
    ? (Number.isFinite(item.cost_value_base) && item.quantity > 0 ? item.cost_value_base / item.quantity : null)
    : item.average_cost;
  const cost = portfolioStat('portfolio-unit-cost', displayBaseCost && item.currency !== baseCurrency ? '折算成本价' : '成本价',
    formatPortfolioUnitPrice(unitCost, costCurrency, priceMarket), '');
  cost.title = `每${unit}持仓成本 · ${costCurrency}`;
  if (displayBaseCost && item.currency !== baseCurrency) cost.title += `；原币账面成本 ${formatPortfolioUnitPrice(item.average_cost, item.currency, item.market)}`;
  const value = portfolioStat(
    "portfolio-value",
    "折合市值",
    formatPortfolioMoney(item.market_value_base, baseCurrency, true),
    item.currency === baseCurrency ? '' : formatPortfolioMoney(item.market_value, item.currency, true),
  );
  const extended = portfolioExtendedPositionStat(item, state.dashboard?.portfolio?.summary || {}, baseCurrency);
  const dailyValue = Number(item.daily_pnl_base || 0);
  const dailyTone = dailyValue > 0 ? "positive" : dailyValue < 0 ? "negative" : "";
  const daily = portfolioStat(
    "portfolio-daily-pnl",
    "今日盈亏",
    formatPortfolioMoney(item.daily_pnl_base, baseCurrency, true),
    isFund && item.nav_date
      ? `${item.nav_date.slice(5)} 净值日 ${formatPortfolioMoney(item.latest_nav_pnl_cny, "CNY", true)}`
      : item.daily_pnl_base == null ? (item.daily_pnl_note || '--')
      : pnlPercent('daily_change_pct' in item ? item.daily_change_pct : item.change_pct) + (item.daily_pnl_note ? ` · ${item.daily_pnl_note.replace(/^\d{2}\/\d{2} 收盘口径( · )?/, '')}`.replace(/ · $/, '') : ''),
    dailyTone,
  );
  const pnlValue = Number(item.pnl || 0);
  const pnlTone = pnlValue > 0 ? "positive" : pnlValue < 0 ? "negative" : "";
  const pnl = portfolioStat(
    "portfolio-pnl",
    isRepo ? "本金盈亏" : "浮动盈亏",
    formatPortfolioMoney(item.pnl_base, baseCurrency, true),
    pnlPercent(item.pnl_pct),
    pnlTone,
  );
  const weight = el("div", "portfolio-stat portfolio-weight");
  if (item.dividends?.received_count) {
    const income = el("small", "portfolio-dividend-income", `已收股息 ${formatPortfolioMoney(item.dividends.received_net_base, baseCurrency, true)}`);
    income.title = "已登记净股息，独立于浮动盈亏；原始均价不变";
    pnl.append(income);
  }
  weight.append(
    el("span", "portfolio-cell-label", "仓位"),
    el("strong", "", item.weight_pct === null ? "--" : `${Number(item.weight_pct).toFixed(1)}%`),
  );
  const weightTrack = el("div", "portfolio-weight-track");
  const weightFill = el("i");
  weightFill.style.width = `${clamp(Number(item.weight_pct || 0), 0, 100)}%`;
  weightTrack.append(weightFill);
  weight.append(weightTrack);
  const analysis = item.analysis || {};
  const signal = el("div", "portfolio-signal");
  signal.append(
    el("strong", analysis.direction === "偏多" ? "positive" : analysis.direction === "偏空" ? "negative" : "", `${analysis.action || "继续观察"} · ${analysis.direction || "中性"}`),
    el("span", "", analysis.reason || "等待行情与新闻"),
    el("small", "", `${Number(item.news_count || 0)} 条相关消息 · 综合信号 ${item.signal_available === false ? "--" : formatScore(item.signal_score)}`),
  );
  signal.title = [`${analysis.action || '继续观察'} · ${analysis.direction || '中性'}`, analysis.reason || '等待行情与新闻', (analysis.risks || []).join('；')].filter(Boolean).join('\n');
  signal.setAttribute("aria-label", "分析与行动");
  const research = el("button", "icon-button portfolio-research-control");
  research.type = "button";
  research.append(uiIcon("notebook-pen"));
  research.title = `标的资料 · ${instrumentName(item)}`;
  research.setAttribute("aria-label", research.title);
  research.setAttribute("aria-controls", "pw-profile-actions");
  research.addEventListener("click", () => window.PortfolioWorkspace ? window.PortfolioWorkspace.openProfileActions(item, research)
    : openStrategyEditor({name:item.name,target:`${item.market}:${item.symbol}`,kind:"stock",risks:(analysis.risks || []).join("\n")}));

  const riskButton = el("button", "icon-button portfolio-risk-control");
  riskButton.type = "button";
  riskButton.append(uiIcon("bell"));
  riskButton.title = `设置 ${instrumentName(item)} 的止盈止损与仓位警戒线\n${portfolioRiskLabel(item)}`;
  riskButton.setAttribute("aria-label", `设置 ${instrumentName(item)} 的止盈止损与仓位警戒线`);
  riskButton.classList.toggle("has-rules", item.risk_settings?.enabled !== false && portfolioRiskFields.some(key => item.risk_settings?.[key] != null));
  riskButton.addEventListener("click", () => openPositionRisk(item));

  const actions = el("div", "portfolio-actions");
  const buy = el("button", "icon-button");
  buy.append(uiIcon("plus"));
  buy.type = "button";
  buy.title = `加仓 ${item.name}`;
  buy.setAttribute("aria-label", buy.title);
  buy.addEventListener("click", () => openPositionAdjust(item, "buy"));
  const sell = el("button", "icon-button");
  sell.append(uiIcon("minus"));
  sell.type = "button";
  sell.title = `减仓 ${item.name}`;
  sell.setAttribute("aria-label", sell.title);
  sell.addEventListener("click", () => openPositionAdjust(item, "sell"));
  const clear = el("button", "icon-button danger-button delete-position-button");
  const trash = el("span", "trash-icon");trash.setAttribute("aria-hidden", "true");clear.append(trash);
  clear.type = "button";
  clear.title = `删除 ${item.name} 的持仓记录`;
  clear.setAttribute("aria-label", clear.title);
  clear.addEventListener("click", () => removePortfolioPosition(item));
  [buy, sell, clear, research, riskButton].forEach(button => button.disabled = state.portfolioDeletePending);
  actions.append(buy, sell, clear, research, riskButton);
  if (window.PortfolioWorkspace) {
    for (const metric of isFund ? [extended, pnl] : [extended, daily, pnl]) {
      const amount = metric.querySelector('strong'), percent = metric.querySelector('small');
      if (amount && percent) {
        const result = el('div', 'pw-inline-result');
        result.append(amount, percent); metric.append(result);
      }
    }
    const profile = el("button", "icon-button"); profile.type = "button"; profile.append(uiIcon("settings"));
    profile.title = `编辑 ${instrumentName(item)} 的持仓资料`; profile.setAttribute("aria-label", profile.title);
    profile.disabled = state.portfolioDeletePending;
    profile.addEventListener("click", () => window.PortfolioWorkspace.editPlan(item)); actions.append(profile);
    actions.append(window.PortfolioWorkspace.analysisExportButton(item));
    signal.classList.add('pw-position-signal');
    const direction = signal.querySelector('strong');
    direction.textContent = analysis.direction || '中性';
    direction.classList.add('pw-quote-direction');
    if (!isRepo) quoteLine.append(direction);
    const reason = signal.querySelector('span');
    reason.textContent = reason.textContent.replace(/当日\s*[+−-]?\d+(?:\.\d+)?%[，,。]?\s*/g, '').trim();
    const signalTone = text => {
      const value = Number(text.match(/[+−-]?\d+(?:\.\d+)?/)?.[0].replace('−', '-'));
      return value > 0 ? 'positive' : value < 0 ? 'negative' : '';
    };
    const pieces = reason.textContent.split(/((?:当日|新闻|Trump)\s*[+−-]?\d+(?:\.\d+)?%?[，,。]?)/);
    reason.replaceChildren(...pieces.map((text, index) => index % 2
      ? el('span', `pw-signal-factor ${signalTone(text)}`, text) : document.createTextNode(text)));
    const signalSummary = signal.querySelector('small');
    signalSummary.classList.add('pw-asset-summary');
    const scoreText = item.signal_available === false ? '--' : formatScore(item.signal_score);
    const newsLink = el('a', 'pw-news-link', `${Number(item.news_count || 0)} 条相关消息`);
    newsLink.href = '#signals';
    newsLink.title = `查看${instrumentName(item)}在事件中心的新闻`;
    newsLink.addEventListener('click', event => {
      event.preventDefault();
      openPortfolioNews(item);
    });
    signalSummary.replaceChildren(
      newsLink, document.createTextNode(' · 综合信号 '),
      el('span', signalTone(scoreText), scoreText)
    );
    assetTop.append(assetMeta);
    if (!isRepo) asset.append(signalSummary, signal);
    row.append(asset, window.PortfolioWorkspace.render(item, {quantity, cost, value, extended, daily, pnl, weight}), actions);
  } else row.append(asset, quantity, value, extended, daily, pnl, weight, actions, signal);
  return row;
}

const portfolioRiskNames = {take_profit_price:"止盈价格", stop_price:"止损价格", take_profit_pct:"止盈涨幅", stop_loss_pct:"止损跌幅",
  take_profit_amount:"止盈金额", stop_loss_amount:"止损金额", weight_min_pct:"仓位下限", weight_max_pct:"仓位上限"};
const portfolioRiskFields = Object.keys(portfolioRiskNames);
const portfolioRiskModes = [["take_profit_price", "take_profit_pct", "take_profit_amount"], ["stop_price", "stop_loss_pct", "stop_loss_amount"]];
const portfolioRiskAmountCurrency = rules => rules.amount_currency || state.dashboard?.portfolio?.base_currency || "CNY";

function portfolioRiskLabel(item) {
  const rules = item.risk_settings || {};
  const configured = portfolioRiskFields.filter(key => rules[key] != null);
  if (!configured.length) return "设置止盈止损 / 仓位线";
  const states = state.dashboard?.portfolio?.risk?.states || {};
  const notes = configured.map(key => {
    const status = states[`${item.market}:${item.symbol}:${key}`];
    const amount = key.endsWith("_amount"), currency = portfolioRiskAmountCurrency(rules);
    const matched = status?.signature?.[0] === (item.created_at || null) && status?.signature?.[2] === (item.risk_revision || null) && status?.threshold === rules[key]
      && (!(amount || ["take_profit_pct", "stop_loss_pct"].includes(key)) || status.signature[3] === item.average_cost)
      && (!amount || status.signature[4] === currency);
    const label = !rules.enabled ? "已暂停" : state.dashboard?.portfolio?.runtime?.restored_from_cache ? "等待行情确认" : !matched ? "待检测" : ({triggered:"已触线", recovering:"恢复确认中", watching:"监测中", paused:status.reason || "待更新"})[status.status];
    const value = amount ? formatPortfolioMoney(rules[key], currency) : `${rules[key]}${key.endsWith("_price") ? ` ${item.currency}` : "%"}`;
    return `${portfolioRiskNames[key]} ${value} · ${label}`;
  });
  return notes.join("；");
}

function openPositionRisk(item) {
  const form = document.getElementById("position-risk-form");
  const rules = item.risk_settings || {};
  form.reset();
  form.elements.market.value = item.market;
  form.elements.symbol.value = item.symbol;
  form.elements.enabled.checked = rules.enabled !== false;
  form.elements.desktop_notify.checked = rules.desktop_notify !== false;
  portfolioRiskFields.forEach(key => form.elements[key].value = rules[key] ?? "");
  const amountCurrency = portfolioRiskAmountCurrency(rules);
  document.getElementById("position-risk-profit-amount-label").textContent = `止盈金额（${amountCurrency}）`;
  document.getElementById("position-risk-loss-amount-label").textContent = `止损金额（${amountCurrency}）`;
  const available = Boolean(state.dashboard?.portfolio?.risk?.system_notifications_available);
  form.elements.desktop_notify.disabled = !available;
  document.getElementById("position-risk-channel").textContent = available
    ? "后台运行时检测；系统勿扰或通知权限可能影响弹窗。同一轮越线只提醒一次，恢复后可再次触发，间隔至少 5 分钟。"
    : "当前环境使用站内提醒与事件中心记录，不提供手机后台推送。后台须持续运行。";
  document.getElementById("position-risk-title").textContent = `${instrumentName(item)} · 警戒线`;
  const cost = Number.isFinite(item.average_cost) && item.average_cost > 0 ? formatPortfolioUnitPrice(item.average_cost, item.currency, item.market) : "未设置，百分比和金额提醒暂停";
  const floating = formatPortfolioMoney(item.pnl_base, state.dashboard?.portfolio?.base_currency || "CNY", true);
  document.getElementById("position-risk-quote").textContent = `平均成本 ${cost} · 当前 ${formatPortfolioUnitPrice(item.price, item.currency, item.market)} · 浮动盈亏 ${floating} · 仓位 ${item.weight_pct == null ? "--" : `${Number(item.weight_pct).toFixed(2)}%`} · 报价 ${formatDate(item.quote_time, true)}`;
  document.getElementById("position-risk-error").textContent = "";
  document.getElementById("position-risk-dialog").showModal();
}

function openPortfolioAlert(item) {
  setView("portfolio");
  const position = state.dashboard?.portfolio?.positions.find(p => p.market === item.market && p.symbol === item.symbol);
  if (position) openPositionRisk(position);
  else showToast("该持仓已删除，保留历史触线记录");
}

function renderPortfolioAlerts(portfolio) {
  const risk = portfolio.risk || {};
  const enabled = (portfolio.positions || []).filter(p => p.risk_settings?.enabled && portfolioRiskFields.some(key => p.risk_settings[key] != null)).length;
  document.getElementById("portfolio-alert-count").textContent = `${enabled} 个持仓已设线`;
  document.getElementById("portfolio-alert-runtime").textContent = risk.storage_error || risk.notification_error || (enabled
    ? `${portfolio.runtime?.restored_from_cache ? "上次检测" : "最近检测"} ${formatDate(risk.checked_at, true)} · 随持仓行情更新`
    : "暂无已启用的警戒线");
  const container = document.getElementById("portfolio-alert-list");
  const events = (risk.events || []).slice(0, 8);
  const allEvents = risk.events || [];
  if (state.portfolioAlertIds) {
    const fresh = allEvents.filter(event => !state.portfolioAlertIds.has(event.id));
    if (fresh.length) showToast(fresh.length === 1 ? fresh[0].title : `${fresh.length} 项持仓触及警戒线，详见持仓组合`, "error");
  }
  state.portfolioAlertIds = new Set(allEvents.map(event => event.id));
  const signature = JSON.stringify(events);
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  container.replaceChildren();
  if (!events.length) { container.append(el("p", "quiet-note", "暂无触线记录")); return; }
  events.forEach(event => {
    const row = el("article", "portfolio-alert-record");
    row.append(el("strong", "negative", event.title), el("p", "", event.reason_summary),
      el("small", "quiet-note", `检测 ${formatDate(event.created_at, true)} · 报价 ${formatDate(event.quote_time, true)}${event.notification === "failed" ? " · 系统弹窗失败" : ""}`));
    container.append(row);
  });
}

const headerStatus = {runtime: {}, portfolioErrors: [], cached: true, error: null};

function renderHeaderStatus() {
  const runtime = headerStatus.runtime;
  const lastRun = runtime.last_run;
  const sideDot = document.getElementById("sidebar-status-dot");
  if (!sideDot) return;
  sideDot.className = "status-dot";
  let status;
  const errors = [...(lastRun?.errors || []), ...(runtime.last_movement_run?.errors || []), ...headerStatus.portfolioErrors];
  if (headerStatus.error) {
    sideDot.className += " warning";
    status = `数据未同步，保留上次数据 · ${headerStatus.error.message} · 点击重试`;
  } else if (headerStatus.newsError) {
    sideDot.className += " warning";
    status = `新闻同步失败，保留上次数据 · ${headerStatus.newsError.message} · 点击重试`;
  } else if (headerStatus.cached || headerStatus.resuming) {
    sideDot.className += " warning";
    status = "数据未同步，等待本次同步 · 点击重试";
  } else if (errors.length) {
    sideDot.className += " error";
    status = `数据源有问题，${errors.length} 项 · ${errors.join("；")}`;
  } else if (runtime.scan_in_progress || runtime.movement_scan_in_progress) {
    sideDot.className += " running";
    status = "正常运行，检测进行中";
  } else if (lastRun) {
    status = `正常运行，${formatDate(lastRun.finished_at, true)}`;
  } else {
    status = "正常运行，等待检测";
  }
  sideDot.title = status;
  sideDot.setAttribute("aria-label", status);
  const mobileStatus = document.getElementById("mobile-status-bar");
  if (mobileStatus) {
    const issue = headerStatus.error || headerStatus.newsError;
    if (issue) {
      mobileStatus.hidden = false;
      mobileStatus.className = "mobile-status-bar warning";
      mobileStatus.textContent = `${headerStatus.error ? "数据未同步" : "新闻同步失败"}：${issue.message} · 点击重试`;
    } else if (errors.length) {
      mobileStatus.hidden = false;
      mobileStatus.className = "mobile-status-bar error";
      mobileStatus.textContent = `数据源异常（${errors.length} 项）· 点击重试`;
    } else {
      mobileStatus.hidden = true;
      mobileStatus.className = "mobile-status-bar";
      mobileStatus.textContent = "";
    }
  }
}

function renderRuntime(data) {
  const runtime = data.runtime || {};
  headerStatus.runtime = runtime;
  if (data._startup_cache) headerStatus.cached = true;
  if (data.portfolio) headerStatus.portfolioErrors = data.portfolio.runtime?.errors || [];
  renderHeaderStatus();
  updateScanButton(Boolean(runtime.scan_in_progress));
  updateMovementButton(Boolean(runtime.movement_scan_in_progress));
}

function renderMovements(data) {
  const extended=data.extended_monitor || {rows:[],eligible_count:0,triggered_count:0,threshold_pct:2};
  const extendedRows=extended.rows || [];
  const sessionCounts={pre:0,regular:0,post:0,overnight:0,closed:0,unknown:0};
  extendedRows.forEach(row=>{sessionCounts[row.market_session]=(sessionCounts[row.market_session] || 0)+1;});
  document.getElementById("us-extended-status").textContent=extendedRows.length
    ? `美股 ${extendedRows.length} 只 · 盘前 ${sessionCounts.pre} / 常规 ${sessionCounts.regular} / 盘后 ${sessionCounts.post} / 夜盘 ${sessionCounts.overnight} / 休市 ${sessionCounts.closed} / 时段待确认 ${sessionCounts.unknown} · 延长时段有效报价 ${extended.eligible_count} · 触发 ${extended.triggered_count} · 阈值 ±${extended.threshold_pct}%（对常规收盘）`
    : "美股盘前、盘后及夜盘：暂无美股持仓";
  const stats = data.movement_stats || {};
  const scope = data.movement_scope || {};
  const scopeMarkets = new Set(scope.markets || []);
  if (state.movementMarket !== "all" && !scopeMarkets.has(state.movementMarket)) {
    state.movementMarket = "all";
  }
  document.querySelectorAll("#movement-market-filter button").forEach((button) => {
    const market = button.dataset.value;
    button.hidden = market !== "all" && !scopeMarkets.has(market);
    button.classList.toggle("active", market === state.movementMarket);
  });
  document.getElementById("movement-scope-note").textContent = scope.mode === "all" ? "A股 / 港股 / 美股公开异动扫描 · 韩国仅三星与海力士 · 有流动性门槛，非逐笔全量行情" : scope.count
    ? `监测 ${scope.count} 只股票 · ${scope.portfolio_count || 0} 只持仓 · 固定包含三星电子与 SK 海力士`
    : "固定监测三星电子与 SK 海力士";
  document.getElementById("movement-count").textContent = scope.mode === "all" ? "全市场" : stats.monitored_count ?? scope.count ?? 0;
  document.getElementById("movement-up").textContent = stats.up || 0;
  document.getElementById("movement-down").textContent = stats.down || 0;
  document.getElementById("movement-evidence").textContent = stats.direct_evidence || 0;
  const runtime = data.runtime || {};
  const finishedAt = runtime.last_movement_run?.finished_at || stats.scan_id;
  const staleMarkets = (stats.stale_markets || []).map((market) => marketLabels[market] || market);
  document.getElementById("movement-scan-time").textContent = finishedAt
    ? `更新于 ${formatDate(finishedAt, true)}${staleMarkets.length ? ` · ${staleMarkets.join("、")}沿用上次` : ""}`
    : "尚未扫描";
  applyMovementFilters();
}

function movementChangePercent(item) {
  const value = item.change_pct;
  if (typeof value !== "number" && (typeof value !== "string" || !value.trim())) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function updateMovementSortControls() {
  const ascending = state.movementSortDirection === "asc";
  document.querySelectorAll("[data-movement-sort]").forEach(button => {
    button.replaceChildren(el("span", "", "时段涨跌"), uiIcon(ascending ? "arrow-up" : "arrow-down"));
    button.dataset.direction = ascending ? "asc" : "desc";
    button.title = `当前${ascending ? "升序（从低到高）" : "降序（从高到低）"}，点击切换为${ascending ? "降序" : "升序"}`;
    button.setAttribute("aria-label", `时段涨跌：${button.title}`);
  });
}

function bindMovementSort() {
  document.querySelectorAll("[data-movement-sort]").forEach(button => button.addEventListener("click", () => {
    state.movementSortDirection = state.movementSortDirection === "asc" ? "desc" : "asc";
    applyMovementFilters();
    if (typeof saveStartupPreferences === "function") saveStartupPreferences();
  }));
  updateMovementSortControls();
}

function applyMovementFilters() {
  updateMovementSortControls();
  if (!state.dashboard) return;
  const items = (state.dashboard.movements || []).filter((item) => state.movementMarket === "all" || item.market === state.movementMarket);
  const direction = state.movementSortDirection === "asc" ? 1 : -1;
  items.sort((a, b) => {
    const left = movementChangePercent(a), right = movementChangePercent(b);
    if (left === null) return right === null ? 0 : 1;
    if (right === null) return -1;
    return (left - right) * direction;
  });
  document.getElementById("movement-result-count").textContent = `${items.length} 个异动`;
  renderMovementTable(items);
}

function renderMovementTable(items) {
  const container = document.getElementById("movement-table");
  container.replaceChildren();
  if (!items.length) {
    container.append(emptyState("当前未发现持仓异动", "系统仍在监测全部股票持仓以及三星、海力士"));
    return;
  }
  const fragment = document.createDocumentFragment();
  items.forEach((item) => {
    const primaryLabel = instrumentName(item);
    const row = el("article", "movement-row");

    const asset = el("div", "movement-asset");
    const assetTop = el("div");
    const primary = el("button", "movement-symbol movement-company-name", primaryLabel);
    primary.type = "button";
    primary.setAttribute("aria-label", `查看 ${primaryLabel}（${item.symbol}）异动详情`);
    primary.addEventListener("click", event => { event.stopPropagation(); openMovementDetail(item); });
    primary.title = primaryLabel;
    assetTop.append(primary);
    const metadata = el("div", "movement-meta");
    const secondary = el("span", "movement-name", item.symbol);
    secondary.title = secondary.textContent;
    metadata.append(
      secondary,
      el("span", "market-badge", marketLabels[item.market] || item.market),
      el("span", `movement-source-badge ${item.monitor_source || "portfolio"}`, item.monitor_source_label || "持仓"),
    );
    asset.append(assetTop, metadata, instrumentBriefNode(item));
    if(item.market === "US")asset.append(el("small","",item.session_label || `常规扫描 · ${formatDate(item.detected_at,true)}`));

    const changePct = movementChangePercent(item);
    const change = el("strong", `movement-change ${changePct === null ? "neutral" : changePct >= 0 ? "positive" : "negative"}`,
      changePct === null ? "--" : `${changePct >= 0 ? "+" : ""}${changePct.toFixed(2)}%`);
    const relative = el("div", "movement-relative");
    relative.append(el("strong", "", item.relative_volume == null ? "--" : `${Number(item.relative_volume).toFixed(1)}x`), el("span", "", item.live_extended ? "暂无时段量比" : "10日均量"));

    const intensity = el("div", "intensity-cell");
    intensity.append(el("strong", "", Number(item.intensity_score || 0).toFixed(0)));
    const track = el("div", "intensity-track");
    const fill = el("span");
    fill.style.width = `${Math.max(4, Math.min(100, Number(item.intensity_score || 0)))}%`;
    track.append(fill);
    intensity.append(track);

    const cause = el("div", "movement-cause");
    const causeTop = el("div");
    const explanation = movementExplanation(item);
    causeTop.append(
      el("span", "cause-category unconfirmed", explanation.ready ? eventLabels[item.reason_category] || "公开消息" : "行情事实"),
      el("span", "confidence-badge", explanation.label),
    );
    if (Number(item.trump_factor?.post_count || 0) > 0) {
      const badge = trumpBadge(item.trump_factor);
      badge.title = item.trump_factor.reason || "Trump 动态因子";
      causeTop.append(badge);
    }
    cause.append(causeTop);
    appendMovementExplanation(cause,item);

    const price=el("div","movement-price");price.append(el("strong","",formatPrice(item.price)));
    if(item.quote_time)price.append(el("small","",formatDate(item.quote_time,true)));
    row.append(asset, price, change, relative, intensity, cause);
    row.addEventListener("click", () => openMovementDetail(item));
    fragment.append(row);
  });
  container.append(fragment);
}


function renderConnection(error = null) {
  headerStatus.error = error;
  headerStatus.cached = Boolean(startupMemory.previewAt);
  renderHeaderStatus();
}

const dashboardViewSignatures = new Map();
function renderDashboardView(data = state.dashboard, {force = false} = {}) {
  if (!data || (data.portfolio?.id || "default") !== portfolioContext.id) return;
  const view = state.currentView;
  const combinedAlerts = () => [...(data.alerts || []), ...(data.portfolio_risk_events || data.portfolio?.risk?.events || []).map(item => ({...item, is_portfolio_risk:true}))]
    .sort((a, b) => (Date.parse(b.created_at || b.alert_created_at) || 0) - (Date.parse(a.created_at || a.alert_created_at) || 0));
  const movement = [latestVerifications(), data.movements, data.movement_stats, data.movement_scope, data.extended_monitor, data.runtime?.last_movement_run];
  const news = ["overview", "signals", "feed"].includes(view) ? currentNews() : null;
  const inputs = {
    overview: [data.stats, data.portfolio, data.portfolios, data.shared_portfolios, news, data.alerts, data.portfolio_risk_events, data.sentiment_by_symbol, data.watchlist, state.newsLanguage, Boolean(state.liveNews?._startup_cache)],
    portfolio: [data.portfolio, data.portfolios, data.shared_portfolios, data.watchlist, data.settings],
    settings: [data.settings, data.runtime?.auto_enabled, data.translation, data.trump?.runtime],
    watchlist: [data.watchlist, data.stock_whitelist, data.sentiment_by_symbol, data.portfolio],
    feed: [news, data.watchlist, latestVerifications()],
    alerts: [data.alerts, data.portfolio_risk_events, data.portfolio?.risk?.events],
    movements: movement,
    signals: [news, data.alerts, data.portfolio_risk_events, data.portfolio, data.sentiment_by_symbol, data.watchlist, data.trump, ...movement],
    "korea-stocks": [data.korea_quotes, data.news, data.portfolio, data.sentiment_by_symbol, data.watchlist],
    social: data.trump,
    research: data.settings,
  };
  if (!(view in inputs)) return;
  // Generation time alone is not a content change; quote/source timestamps remain part of the signature.
  const signature = JSON.stringify([portfolioContext.id, data._startup_cache, inputs[view]], (key, value) => key === "generated_at" ? undefined : value);
  const last = dashboardViewSignatures.get(view);
  if (!force && last?.signature === signature) {
    last.generation = apiReadGeneration;
    return;
  }
  if (view === "overview") {
    const overviewAlerts = overviewAlertsForBook(combinedAlerts(), data.portfolio);
    const focusName = isToddPortfolio(data.portfolio) && overviewPortfolioVisible(data.portfolio) ? " · " + data.portfolio.name : "";
    for (const [id, label] of [["holdings-events-title","持仓重点变化"], ["overview-alerts-title","重点告警"]]) {
      const title = document.getElementById(id);
      if (title) title.textContent = label + focusName;
    }
    renderOverview(); renderAlerts(document.getElementById("overview-alerts"), overviewAlerts, {limit:4});
    renderPulse(data);
  } else if (view === "portfolio") {
    renderPortfolio(data); window.PortfolioBooks?.render(data);
  } else if (view === "settings") renderSettings(data);
  else if (view === "watchlist") renderWatchlist(data);
  else if (view === "feed") applyNewsFilters();
  else if (view === "alerts") {
    const alerts = combinedAlerts();
    renderAlerts(document.getElementById("all-alerts"), alerts, {table:true});
    document.getElementById("alert-summary").textContent = `${alerts.length} 条告警记录`;
  } else if (view === "movements") renderMovements(data);
  else if (view === "signals" && typeof renderEventCenter === "function") renderEventCenter();
  else if (view === "korea-stocks") renderKoreaStocks(data);
  else if (view === "social") renderTrump(data);
  else if (view === "research" && typeof updateResearchSourceSites === "function") updateResearchSourceSites();
  dashboardViewSignatures.set(view, {signature, book:portfolioContext.id, generation:apiReadGeneration});
}

function renderDashboard(data) {
  if ((data.portfolio?.id || "default") !== portfolioContext.id) return;
  if (state.dashboard === data) return;
  state.dashboard = data;
  if (state.currentView === "overlay") window.MarketOverlay?.sync?.();
  state.dashboardGeneration = apiReadGeneration;
  const stats = data.stats;
  document.getElementById("threshold-label").textContent = `${stats.window_hours || 72}H 加权`;

  const autoToggle = document.getElementById("auto-toggle");
  autoToggle.checked = Boolean(data.runtime.auto_enabled);
  document.getElementById("auto-caption").textContent = data.runtime.auto_enabled ? `每轮后等待 ${data.settings.poll_interval_seconds || data.settings.poll_interval_minutes * 60} 秒` : "已关闭";

  renderRuntime(data);
  renderDashboardView(data);
}

let dashboardRequest = 0, dashboardApplied = 0;
const dashboardLoads = new Map();
async function refreshDashboard({silent = false, full = false} = {}) {
  const book = portfolioContext.id, generation = apiReadGeneration;
  const snapshot = !full && state.currentView === "portfolio" && state.dashboard && !state.dashboard._startup_cache;
  const path = snapshot ? "/api/portfolio/snapshot" : "/api/dashboard?details=0";
  // Returning to a pending request must not make that older response the newest one.
  const pending = dashboardLoads.get(path);
  if (pending && pending.book === book && pending.generation === generation) return pending.task;
  const entry = {book, generation, task:load()};
  dashboardLoads.set(path, entry);
  try { return await entry.task; } finally {
    if (dashboardLoads.get(path) === entry) dashboardLoads.delete(path);
  }

  async function load() {
    const request = ++dashboardRequest;
    const obsolete = () => book !== portfolioContext.id || generation !== apiReadGeneration || request < dashboardApplied;
    try {
      const payload = await api(path);
      if (obsolete()) return;
      const data = snapshot ? {...state.dashboard, ...payload} : payload;
      if ((data.portfolio?.id || "default") !== book) return;
      dashboardApplied = request;
      if (!snapshot) state.fullDashboardAt = Date.now();
      headerStatus.resuming = false;
      renderDashboard(data);
      renderConnection();
      return data;
    } catch (error) {
      if (obsolete()) return;
      if (snapshot && error.status === 404) return refreshDashboard({silent, full:true});
      headerStatus.resuming = false;
      if (error?.stale) return;
      if (error.status === 400 && window.PortfolioBooks) return window.PortfolioBooks.recoverMissing();
      renderConnection(error);
      if (!silent) showToast(error.message, "error");
    }
  }
}

function currentNews() {
  const matchesLanguage = item => {
    if (state.newsLanguage !== "zh") return true;
    if (item.title_translation_status === "translated" && /[\u3400-\u9fff]/.test(item.title_zh || "")) return true;
    let title = item.title || "";
    const suffix = ` - ${item.source}`;
    if (item.source && title.endsWith(suffix)) title = title.slice(0, -suffix.length);
    const count = (title.match(/[\u3400-\u9fff]/g) || []).length;
    return count >= 3 && count * 3 >= (title.match(/[A-Za-z]/g) || []).length;
  };
  return state.liveNews && (!state.liveNews.language || state.liveNews.language === state.newsLanguage)
    ? state.liveNews.news : (state.dashboard?.news || []).filter(matchesLanguage);
}

function isToddPortfolio(book) {
  return /^todd(?:\s*持仓)?$/i.test(String(book?.name || "").trim());
}

function overviewPortfolioVisible(book) {
  const local = !document.documentElement?.dataset?.hostedUser && !book?.role && !book?.owner_workspace;
  return local || !isToddPortfolio(book);
}

function holdingMatcher(positions) {
  const keys = new Set(positions.map(instrumentKey).filter(Boolean));
  return item => keys.has(instrumentKey(item));
}

function riskBelongsToBook(item, book) {
  return item.portfolio_id ? item.portfolio_id === book?.id : !item.portfolio_name || item.portfolio_name === book?.name;
}

function overviewAlertsForBook(alerts, book) {
  if (!isToddPortfolio(book) || !overviewPortfolioVisible(book)) {
    return alerts.filter(item => !item.is_portfolio_risk || overviewPortfolioVisible({name:item.portfolio_name}));
  }
  const held = holdingMatcher(book.positions || []);
  return alerts.filter(item => held(item) && (!item.is_portfolio_risk || riskBelongsToBook(item, book)));
}

function overviewEvents(items, positions) {
  const held = holdingMatcher(positions);
  const priority=[...items].sort((a,b)=>Number(held(b))-Number(held(a)) || Math.abs(Number(b.score) || 0)-Math.abs(Number(a.score) || 0) || (Date.parse(b.published_at) || 0)-(Date.parse(a.published_at) || 0));
  return {priority,holdings:priority.filter(held)};
}

function renderOverview() {
  if(!state.dashboard)return;
  window.Briefings?.refresh();
  const portfolio=state.dashboard.portfolio;
  const positions=overviewPortfolioVisible(portfolio) ? portfolio?.positions || [] : [];
  const events=overviewEvents(currentNews(),positions);
  renderNews(document.getElementById("overview-news"),events.priority,{limit:8});
  renderHoldingFocus(events.holdings);
  renderFreshnessStatus();
  renderCompass();
}

async function refreshNews({ silent = false } = {}) {
  if (state.newsPending) return;
  if (silent && state.newsBackoffUntil && Date.now() < state.newsBackoffUntil) return;
  state.newsPending = true;
  try {
    const language = state.newsLanguage;
    const data = await api(`/api/news?language=${language}&cached=1`);
    if (language !== state.newsLanguage) return;
    if (state.liveNews && data.generated_at < state.liveNews.generated_at) return;
    state.liveNews = data;
    state.newsFetchedAt = Date.now();
    state.newsBackoffUntil = 0;
    state.newsErrorNotified = "";
    if (headerStatus.newsError) {
      headerStatus.newsError = null;
      renderHeaderStatus();
    }
    const caption = document.getElementById("auto-caption");
    const runtime = data.runtime || {};
    caption.textContent = runtime.auto_enabled ? `${runtime.scan_in_progress ? "采集中" : "等待下一轮"} · 间隔 ${runtime.poll_interval_seconds} 秒` : "已关闭";
    caption.title = runtime.source_note || "";
    const signature = JSON.stringify([state.newsLanguage, currentNews(), latestVerifications(), Boolean(data._startup_cache)]);
    if (signature !== state.newsSignature) {
      state.newsSignature = signature;
      if (["overview", "signals", "feed", "movements"].includes(state.currentView)) renderDashboardView();
    }
  } catch (error) {
    if (error?.stale) return;
    const caption = document.getElementById("auto-caption");
    if (caption) {
      caption.textContent = "新闻同步失败";
      caption.title = error.message;
    }
    headerStatus.newsError = error;
    renderHeaderStatus();
    const waitSeconds = Math.max(Number(error.retryAfterSeconds) || 5, 3);
    state.newsBackoffUntil = Date.now() + waitSeconds * 1000;
    if (!silent || state.newsErrorNotified !== error.message) {
      state.newsErrorNotified = error.message;
      showToast(error.message, "error");
    }
  } finally {
    state.newsPending = false;
  }
}

function applyNewsFilters() {
  if (!state.dashboard) return;
  const query = document.getElementById("news-search").value.trim().toLocaleLowerCase();
  const market = document.getElementById("market-filter").value;
  const target = query.match(/^(cn|hk|us|kr|fund):(.+)$/i);
  const targetKey = target && positionWhitelistKey(target[1],target[2]);
  const items = currentNews().filter((item) => {
    const judgment = newsJudgment(item);
    const sentimentMatch = state.sentimentFilter === "all" || judgment.polarity === state.sentimentFilter;
    const marketMatch = market === "all" || item.market === market;
    const text = `${instrumentLabel(item)} ${item.title} ${item.title_zh || ""} ${item.source || ""} ${item.analysis_summary} ${eventLabels[item.event_type] || ""}`.toLocaleLowerCase();
    const matches = target ? targetKey && targetKey === positionWhitelistKey(item.market,item.symbol) : !query || text.includes(query);
    return sentimentMatch && marketMatch && matches;
  });
  items.sort((a, b) => {
    const strength = state.newsSort === "strength" ? Math.abs(Number(b.score) || 0) - Math.abs(Number(a.score) || 0) : 0;
    return strength || (Date.parse(b.published_at) || 0) - (Date.parse(a.published_at) || 0);
  });
  document.getElementById("news-result-count").textContent = `${items.length} 条记录`;
  renderNews(document.getElementById("all-news"), items, { expanded: true });
}

function openDetail(item) {
  const dialog = document.getElementById("detail-dialog");
  const market = document.getElementById("detail-market");
  market.textContent = `${instrumentLabel(item)} · ${marketLabels[item.market] || item.market}`;
  briefAfterTitle("detail-market", item);
  document.getElementById("detail-event").textContent = eventLabels[item.event_type] || "其他";
  renderNewsDetailText(item);
  document.getElementById("detail-source").textContent = `${item.source || "未知来源"} · ${formatDate(item.published_at)}`;

  const factors = document.getElementById("detail-factors");
  factors.replaceChildren();
  [
    ["重要性", item.importance],
    ["预期差线索", item.analysis_metadata?.expected_baseline_available ? item.surprise : null],
    ["相关性", item.relevance],
    ["置信度", item.confidence],
  ].forEach(([label, value]) => {
    const box = el("div", "factor");
    box.append(el("span", "", label), el("strong", "", value == null ? "基准缺失" : Number(value).toFixed(2)));
    const bar = el("div", "factor-bar");
    const fill = el("i");
    fill.style.width = `${Math.max(0, Math.min(100, Number(value || 0) * 100))}%`;
    bar.append(fill);
    box.append(bar);
    factors.append(box);
  });
  if (item.trump_factor) {
    const trump = item.trump_factor;
    const box = el("div", "factor");
    box.title = trump.reason || "Trump 动态因子";
    box.append(el("span", "", "Trump因子"), el("strong", scoreClass(trump.score), formatScore(trump.score)));
    const bar = el("div", "factor-bar");
    const fill = el("i", scoreClass(trump.score));
    fill.style.width = `${Math.max(0, Math.min(100, Math.abs(Number(trump.score || 0)) * 100))}%`;
    bar.append(fill);
    box.append(bar);
    factors.append(box);
  }

  const risks = document.getElementById("detail-risks");
  risks.replaceChildren();
  (item.risk_flags || []).forEach((risk) => risks.append(el("span", "risk-tag", risk)));
  const researchButton = document.getElementById("detail-research");
  researchButton.onclick = () => {
    dialog.close();
    const target = instrumentKey(item);
    const watch = target && state.dashboard?.watchlist?.find(row => instrumentKey(row) === target);
    openStrategyEditor({name:watch?.name || item.symbol,target:`${item.market}:${item.symbol}`,kind:"stock",horizon:item.horizon,
      data_as_of:(item.published_at || "").slice(0,10),fundamentals:newsDetailSummary(item),risks:(item.risk_flags || []).join("\n"),
      evidence:/^https?:\/\//i.test(item.url || "") ? [{url:item.url,excerpt:item.analysis_metadata?.evidence_text || item.news_summary || item.title,role:Number(item.score)<0 ? "counter":"support",as_of:(item.published_at || "").slice(0,10)}] : []});
  };
  const link = document.getElementById("detail-link");
  if (/^https?:\/\//i.test(item.url || "")) {
    link.href = item.url;
    link.title = `打开 ${item.source || "新闻来源"} 原文`;
    link.hidden = false;
  } else {
    link.removeAttribute("href");
    link.removeAttribute("title");
    link.hidden = true;
  }
  dialog.showModal();
}

function movementExplanation(item) {
  const detail = item.reason_details || {};
  const linked = detail.version === 2 && detail.status === "linked" && /^https?:\/\//i.test(item.evidence_url || "");
  const chinese = text => typeof text === "string" && /[\u3400-\u9fff]{2}/.test(text);
  const translatedFacts = (detail.facts || []).map(row => chinese(row.text_zh) ? row.text_zh : chinese(row.text) ? row.text : "");
  const needAllFacts = detail.relation === "mixed" || translatedFacts.length > 1 || !detail.fact_summary;
  const complete = translatedFacts.length > 0 && translatedFacts.every(Boolean);
  const facts = linked && (!needAllFacts || complete)
    ? [detail.fact_summary, ...(needAllFacts ? translatedFacts : [])].filter(Boolean).join("；") : "";
  const ready = Boolean(linked && chinese(facts));
  const label = ready ? detail.relation === "opposed" ? "反向证据 · 非充分解释" : detail.relation === "mixed" ? "正反证据并存" : "关联线索 · 非确认原因"
    : linked ? "中文证据整理中" : "原因未核实";
  return {ready, label, facts, interpretation:ready ? detail.summary || "" : "",
    relation:ready ? detail.relation_text || "" : "", limitation:detail.limitation || "现有证据不足，暂不提供归因。",
    translated:ready && needAllFacts && (detail.facts || []).some(row=>row.text_zh && row.text_zh!==row.text)};
}

function appendMovementExplanation(container, item) {
  const note = movementExplanation(item);
  if (note.ready) {
    container.append(el("p","movement-fact",`${note.translated ? "报道要点（机器翻译）" : "报道要点"}：${note.facts}`),
      el("p","movement-interpretation",`影响解读：${note.interpretation}`),
      el("p","movement-validation",note.relation));
  }
  appendVerification(container,item);
  window.MovementInvestigation?.append(container, item);
  return note;
}

function openMovementDetail(item) {
  const dialog = document.getElementById("movement-dialog");
  document.getElementById("movement-detail-market").textContent = `${instrumentLabel(item)} · ${marketLabels[item.market] || item.market}`;
  document.getElementById("movement-detail-type").textContent = movementTypeLabels[item.movement_type] || "异动";
  document.getElementById("movement-detail-title").textContent = item.name;
  briefAfterTitle("movement-detail-title", item);
  document.getElementById("movement-detail-meta").textContent = `${item.exchange}${item.sector ? ` · ${item.sector}` : ""}${item.session_label ? ` · ${item.session_label}` : ""} · ${formatDate(item.quote_time || item.detected_at)}`;
  document.getElementById("movement-detail-price").textContent = `${formatPrice(item.price)} ${item.currency || ""}`.trim();
  const change = document.getElementById("movement-detail-change");
  change.textContent = `${item.change_pct >= 0 ? "+" : ""}${Number(item.change_pct).toFixed(2)}%`;
  change.className = item.change_pct >= 0 ? "positive" : "negative";
  document.getElementById("movement-detail-volume").textContent = item.relative_volume == null ? "--" : `${Number(item.relative_volume).toFixed(2)}x`;
  document.getElementById("movement-detail-intensity").textContent = `${Number(item.intensity_score || 0).toFixed(0)} / 100`;
  const explanation = movementExplanation(item);
  document.getElementById("movement-detail-confidence").textContent = explanation.label;
  document.getElementById("movement-detail-reason").textContent = explanation.ready
    ? [`报道要点${explanation.translated ? "（机器翻译）" : ""}：${explanation.facts}`, `影响解读：${explanation.interpretation}`, explanation.relation, explanation.limitation].filter(Boolean).join("\n\n")
    : `${explanation.label}。${explanation.limitation}`;
  const investigation = document.getElementById("movement-detail-investigation");
  if (investigation) {
    investigation.replaceChildren();
    appendVerification(investigation,item,{open:true});
    window.MovementInvestigation?.append(investigation, item);
  }

  const trump = item.trump_factor || {};
  const trumpScore = document.getElementById("movement-trump-score");
  trumpScore.textContent = formatScore(trump.score);
  trumpScore.className = scoreClass(trump.score);
  document.getElementById("movement-trump-reason").textContent = trump.reason || "暂无相关动态";
  const trumpLink = document.getElementById("movement-trump-link");
  if (/^https?:\/\//i.test(trump.latest_post_url || "")) {
    trumpLink.href = trump.latest_post_url;
    trumpLink.hidden = false;
  } else {
    trumpLink.removeAttribute("href");
    trumpLink.hidden = true;
  }

  const evidenceBlock = document.getElementById("movement-evidence-block");
  const link = document.getElementById("movement-detail-link");
  const hasLink = /^https?:\/\//i.test(item.evidence_url || "");
  evidenceBlock.hidden = !hasLink;
  link.hidden = !hasLink;
  if (hasLink) {
    document.getElementById("movement-detail-evidence").textContent = item.evidence_title;
    appendNewsTranslation(document.getElementById("movement-detail-evidence"), item, "evidence_title");
    document.getElementById("movement-detail-source").textContent = `${item.evidence_source || "新闻来源"} · ${formatDate(item.evidence_published_at)}`;
    link.href = item.evidence_url;
    link.title = `打开 ${item.evidence_source || "新闻来源"} 原文`;
  } else {
    link.removeAttribute("href");
    link.removeAttribute("title");
  }
  dialog.showModal();
}

function updateScanButton(running) {
  const button = document.getElementById("scan-button");
  button.disabled = running;
  button.lastChild.textContent = running ? " 检测中" : " 立即检测";
  button.querySelector(".scan-symbol").classList.toggle("spinning", running);
}

function updateMovementButton(running) {
  const button = document.getElementById("movement-scan-button");
  if (!button) return;
  button.disabled = running;
  button.lastChild.textContent = running ? " 扫描中" : " 扫描全部标的";
  button.querySelector(".scan-symbol").classList.toggle("spinning", running);
}

async function runScan() {
  updateScanButton(true);
  try {
    await api("/api/scan", { method: "POST", body: { offline: false } });
    showToast("检测任务已开始", "success");
    pollScanStatus();
  } catch (error) {
    if (error.status === 409) {
      showToast("检测已经在进行中");
      pollScanStatus();
    } else {
      updateScanButton(false);
      showToast(error.message, "error");
    }
  }
}

function pollScanStatus() {
  window.clearInterval(state.scanPoller);
  state.scanPoller = window.setInterval(async () => {
    try {
      const data = await api("/api/runtime");
      renderRuntime(data);
      if (!data.runtime.scan_in_progress && !data.runtime.movement_scan_in_progress) {
        window.clearInterval(state.scanPoller);
        state.scanPoller = null;
        await refreshDashboard({silent:true});
        const errors = data.runtime.last_run?.errors || [];
        showToast(errors.length ? `检测完成，${errors.length} 项警告` : "检测完成", errors.length ? "error" : "success");
      }
    } catch (_) { /* regular refresh will recover */ }
  }, 1000);
}

async function runMovementScan() {
  updateMovementButton(true);
  try {
    await api("/api/movements/scan", { method: "POST", body: {} });
    showToast("全部持仓股与韩国核心股异动扫描已开始", "success");
    pollMovementStatus();
  } catch (error) {
    if (error.status === 409) {
      showToast("持仓异动扫描已经在进行中");
      pollMovementStatus();
    } else {
      updateMovementButton(false);
      showToast(error.message, "error");
    }
  }
}

function pollMovementStatus() {
  window.clearInterval(state.movementPoller);
  state.movementPoller = window.setInterval(async () => {
    try {
      const data = await api("/api/runtime");
      renderRuntime(data);
      if (!data.runtime.movement_scan_in_progress) {
        window.clearInterval(state.movementPoller);
        state.movementPoller = null;
        await refreshDashboard({silent:true});
        const run = data.runtime.last_movement_run;
        const errors = run?.errors || [];
        const message = errors.length
          ? `扫描完成：${run?.found || 0} 个异动，${errors.length} 项待核查`
          : `扫描完成：发现 ${run?.found || 0} 个异动`;
        showToast(message, errors.length ? "error" : "success");
      }
    } catch (_) { /* regular refresh will recover */ }
  }, 1000);
}

async function toggleAuto(enabled) {
  try {
    await api("/api/auto", { method: "POST", body: { enabled } });
    showToast(enabled ? "自动监测已开启" : "自动监测已关闭", "success");
    await refreshDashboard({ silent: true });
    if (enabled) pollScanStatus();
  } catch (error) {
    document.getElementById("auto-toggle").checked = !enabled;
    showToast(error.message, "error");
  }
}

async function removeWatchItem(item) {
  if (!window.confirm(`从股票池移除 ${item.market}:${item.symbol}？`)) return;
  try {
    await api(`/api/watchlist/${encodeURIComponent(item.market)}/${encodeURIComponent(item.symbol)}`, { method: "DELETE" });
    showToast(`${item.symbol} 已移除`, "success");
    await refreshDashboard({ silent: true });
    return true;
  } catch (error) {
    showToast(error.message, "error");
    return false;
  }
}

function setPositionAction(action) {
  const form = document.getElementById("position-adjust-form");
  const isFund = form.elements.market.value === "FUND";
  form.elements.action.value = action;
  const sell = action === "sell";
  form.elements.quantity.max = sell ? form.dataset.quantity || "" : "";
  form.elements.extra_buy_fee.disabled = !sell;
  form.elements.cost_fees_confirmed.disabled = !sell;
  form.elements.cost_fees_confirmed.required = sell;
  document.getElementById("position-sell-fees").hidden = !sell;
  document.getElementById("position-sell-all").hidden = !sell;
  for (const [direction, analysis, reason] of [["buy", "entry_analysis", "buy_reason"], ["sell", "exit_analysis", "sell_reason"]]) {
    const active = direction === action;
    document.getElementById(`position-${direction}-rationale`).hidden = !active;
    form.elements[analysis].disabled = form.elements[reason].disabled = !active;
    form.elements[reason].required = active;
  }
  document.querySelectorAll("#position-action-control button").forEach((button) => {
    button.classList.toggle("active", button.dataset.positionAction === action);
  });
  document.getElementById("position-adjust-submit").textContent = action === "buy" ? "确认加仓" : "确认减仓";
  document.getElementById("position-adjust-note").textContent = action === "buy"
    ? "加仓按成交金额加本次费用重新计算平均成本，买入费用不会在卖出时重复扣除。"
    : `减仓不改变剩余${isFund ? "份额" : "持仓"}均价；卖完会清仓，成交及扣费后的已实现盈亏永久保留。删除持仓记录不等于卖出。`;
  if (form.dataset.assetType === "reverse_repo") document.getElementById("position-adjust-note").textContent += " 逆回购请填写每份实际收付金额（本金100元），不要填写年化利率；利息以实际结算为准。";
}

function positionRationale(form, action) {
  const buy = action === "buy", analysis = buy ? "entry_analysis" : "exit_analysis", reason = buy ? "buy_reason" : "sell_reason";
  const result = {};
  for (const [key, label, required] of [[analysis, buy ? "买入分析" : "卖出分析", false], [reason, buy ? "买入原因" : "卖出原因", true]]) {
    const raw = form.get(key) ?? "";
    if (typeof raw !== "string" || raw.length > 2000) throw new Error(`${label}须为不超过2000字的文字`);
    const text = raw.trim();
    if (required && !text) throw new Error(`请填写${label}`);
    result[key] = text;
  }
  return result;
}

function buildNewPositionPayload(form) {
  const payload = {market:form.get("market"), symbol:form.get("symbol"), name:form.get("name"),
    quantity:Number(form.get("quantity")), average_cost:Number(form.get("average_cost")),
    currency:form.get("currency"), fund_type:form.get("fund_type"), cost_currency:form.get("cost_currency"),
    cost_fx_rate:form.get("cost_fx_rate"), cost_fx_date:form.get("cost_fx_date"),
    plan:positionRationale(form, "buy")};
  if (form.get("registration_mode") === "opening") {
    const rawFee = form.get("opening_fee"), fee = Number(rawFee);
    if (!String(rawFee ?? "").trim() || !Number.isFinite(fee) || fee < 0 || fee > 1e12) throw new Error("请填写实际成交费用，无费用请填0");
    const tradeDate = form.get("opening_date");
    if (!tradeDate) throw new Error("请填写实际成交日期");
    payload.opening_trade = {trade_date:tradeDate, fee, request_id:form.get("request_id") || undefined};
  }
  return payload;
}

function buildPositionAdjustmentPayload(form) {
  const number = (key, label, minimum = 0) => {
    const raw = form.get(key);
    if (raw == null || typeof raw === "boolean" || String(raw).trim() === "") throw new Error(`请填写${label}，无费用请明确填0`);
    const value = Number(raw);
    if (!Number.isFinite(value) || value < minimum || value > 1e12) throw new Error(`${label}须为有效${minimum ? "正" : "非负"}数`);
    return value;
  };
  const action = form.get("action");
  if (!["buy", "sell"].includes(action)) throw new Error("请选择加仓或减仓");
  const confirmed = [true, "on", "true"].includes(form.get("cost_fees_confirmed"));
  if (action === "sell" && !confirmed) throw new Error("请先核对买入费用是否已计入成本或分摊费用");
  const tradeDate = form.get("trade_date");
  if (!tradeDate) throw new Error("请填写成交日期");
  return {market:form.get("market"), symbol:form.get("symbol"), action,
    quantity:number("quantity", "数量", 0.000001), execution_price:number("execution_price", "成交价格", 0.000001),
    fee:number("fee", "本次费用"), extra_buy_fee:action === "sell" ? number("extra_buy_fee", "分摊买入费用") : 0,
    cost_fees_confirmed:confirmed, trade_date:tradeDate, request_id:form.get("request_id") || undefined,
    ...positionRationale(form, action)};
}

function openPositionAdjust(item, action) {
  const dialog = document.getElementById("position-adjust-dialog");
  const form = document.getElementById("position-adjust-form");
  form.reset();
  form.elements.market.value = item.market;
  form.elements.symbol.value = item.symbol;
  form.dataset.quantity = item.quantity;
  form.dataset.assetType = item.asset_type || "stock";
  form.dataset.portfolioId = portfolioContext.id;
  form.dataset.saving = "";
  form.elements.request_id.value = window.crypto?.randomUUID?.() || `trade-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  const local = new Date();
  form.elements.trade_date.value = item.market === "US" ? local.toLocaleDateString("sv-SE", {timeZone:"America/New_York"})
    : `${local.getFullYear()}-${String(local.getMonth()+1).padStart(2,"0")}-${String(local.getDate()).padStart(2,"0")}`;
  form.elements.fee.value = "";
  form.elements.extra_buy_fee.value = "0";
  form.elements.cost_fees_confirmed.checked = false;
  document.getElementById("position-trade-fee-label").textContent = `本次交易费用合计（${item.currency}）`;
  const priceDigits = item.market === "FUND" ? 4 : item.currency === "KRW" ? 0 : 2;
  form.elements.execution_price.value = Number(item.price || item.average_cost || 0).toFixed(item.asset_type === "etf" ? 4 : priceDigits);
  form.elements.execution_price.title = item.asset_type === "reverse_repo" ? "填写每份实际收付金额（本金100元），不要填写年化利率；利息按实际结算填入" : "成交价格";
  form.elements.execution_price.closest('label').querySelector('span').textContent = item.asset_type === "reverse_repo" ? "每份收付金额（本金100元）" : "成交价格";
  form.elements.quantity.max = action === "sell" ? String(item.quantity) : "";
  document.getElementById("position-adjust-title").textContent = `${item.name} · ${formatPositionQuantity(item.quantity)} ${item.market === "FUND" || ["etf", "reverse_repo"].includes(item.asset_type) ? "份" : "股"}`;
  const whitelist = item.whitelist_source || positionWhitelistItem(item.market, item.symbol);
  form.elements.entry_analysis.value = item.plan?.entry_analysis ?? whitelist?.analysis ?? "";
  form.elements.buy_reason.value = item.plan?.buy_reason ?? whitelist?.reason ?? "";
  positionWhitelistNote(form, whitelist, Boolean(item.whitelist_source));
  briefAfterTitle("position-adjust-title", item);
  setPositionAction(action);
  dialog.showModal();
}

function updatePositionRegistration() {
  const form = document.getElementById("position-form");
  const opening = form.elements.registration_mode.value === "opening";
  const isFund = form.elements.market.value === "FUND";
  document.getElementById("position-opening-fields").hidden = !opening;
  document.getElementById("position-balance-cost").hidden = opening;
  for (const name of ["opening_date", "opening_fee"]) form.elements[name].disabled = !opening;
  for (const name of ["cost_currency", "cost_fx_rate", "cost_fx_date"]) form.elements[name].disabled = opening;
  document.getElementById("position-quantity-label").textContent = opening ? (isFund ? "成交份额" : "成交数量") : (isFund ? "持有份额" : "持仓数量");
  document.getElementById("position-cost-label").textContent = opening ? (isFund ? "成交净值（未含费用）" : "成交价格（未含费用，填实际买入价）") : (isFund ? "每份平均成本" : "平均成本");
}

function updatePositionFormMarket(market) {
  const form = document.getElementById("position-form");
  const isFund = market === "FUND";
  const currencies = { CN: "CNY", HK: "HKD", US: "USD", KR: "KRW", FUND: "CNY" };
  const currency = document.getElementById("position-currency");
  currency.value = currencies[market] || "CNY";
  currency.disabled = isFund;
  document.getElementById("fund-search-section").hidden = !isFund;
  document.getElementById("position-symbol-label").textContent = isFund ? "基金代码" : "股票代码";
  document.getElementById("position-name-label").textContent = isFund ? "基金名称" : "公司名称";
  updatePositionRegistration();
  form.elements.symbol.placeholder = isFund ? "例如 110022" : "例如 MU / 0700.HK";
  form.elements.name.placeholder = isFund ? "可通过上方检索自动填写" : "例如 Micron Technology";
  document.getElementById("position-form-note").textContent = isFund
    ? "基金市值按份额和最近确认净值估算；实际份额、成本与到账金额以支付宝为准。"
    : "纯数字代码会按市场自动补全后缀；新增持仓也会自动加入新闻监测池。";
  if (!isFund) {
    form.elements.fund_type.value = "";
    document.getElementById("fund-search-query").value = "";
    document.getElementById("fund-search-results").replaceChildren();
  }
}

function positionWhitelistKey(market, rawSymbol) {
  market = String(market || "").trim().toUpperCase();
  let symbol = String(rawSymbol || "").trim().toUpperCase();
  if (market === "CN" && (symbol === "GC007" || symbol === "204007")) return "CN:204007.SS";
  if (market === "US") return /^[A-Z][A-Z0-9.-]{0,23}$/.test(symbol) ? `${market}:${symbol}` : "";
  const match = symbol.match(/^(\d{1,6})(?:\.([A-Z]{2}))?$/);
  if (!match || !Number(match[1])) return "";
  const allowed = {CN:["SS","SZ","BJ"],HK:["HK"],KR:["KS","KQ"],FUND:[]}[market];
  if (!allowed || match[2] && !allowed.includes(match[2])) return "";
  if (["CN","FUND"].includes(market) && match[1].length !== 6 || market === "HK" && match[1].length > 5) return "";
  if (market !== "FUND") {
    const code = String(Number(match[1])).padStart(market === "HK" ? 4 : 6, "0");
    const suffix = match[2] || (market === "HK" ? "HK" : market === "KR" ? "KS" : /^[569]/.test(code) ? "SS" : /^[48]/.test(code) ? "BJ" : "SZ");
    symbol = `${code}.${suffix}`;
  }
  return `${market}:${symbol}`;
}

function positionWhitelistItem(market, symbol) {
  const key = positionWhitelistKey(market, symbol);
  return key ? (state.dashboard?.stock_whitelist || []).find(item => positionWhitelistKey(item.market, item.symbol) === key) : undefined;
}

function positionWhitelistNote(form, item, frozen = false) {
  const adding = form.id === "position-form", id = adding ? "position-whitelist-source" : "position-adjust-whitelist-source";
  let note = document.getElementById(id);
  if (!note) {
    note = el("p", "form-note"); note.id = id; note.setAttribute("role", "status");
    document.getElementById(adding ? "position-form-note" : "position-adjust-note").before(note);
  }
  const book = (state.dashboard?.portfolios || []).find(row => row.id === portfolioContext.id);
  const bookName = book?.name || (state.dashboard?.portfolio?.id === portfolioContext.id ? state.dashboard.portfolio.name : "") || "当前组合";
  note.textContent = `登记到“${bookName}”${item ? ` · 关联白名单 ${item.market}:${item.symbol}；${frozen ? "建仓时的白名单资料已留存" : "分析和理由已带入空白项"}，本次买入内容可修改后保存。` : "。"}`;
}

function syncPositionWhitelist(event) {
  const form = document.getElementById("position-form");
  const draft = form._whitelistPrefill || (form._whitelistPrefill = {key:"", inherited:{}, touched:new Set()});
  const edited = event?.target?.name;
  if (["entry_analysis","buy_reason"].includes(edited)) {
    draft.touched.add(edited); delete draft.inherited[edited];
  }
  const key = positionWhitelistKey(form.elements.market.value, form.elements.symbol.value);
  if (draft.key !== key) {
    for (const [field, value] of Object.entries(draft.inherited)) {
      if (form.elements[field].value === value) form.elements[field].value = "";
    }
    form.elements.name.value = "";
    draft.inherited = {}; draft.key = key;
  }
  const book = state.dashboard?.portfolio;
  const pending = book?.id === portfolioContext.id
    ? (book.pending_positions || []).find(item => positionWhitelistKey(item.market, item.symbol) === key) : null;
  const item = pending?.whitelist_source || positionWhitelistItem(form.elements.market.value, form.elements.symbol.value);
  if (item) {
    for (const [field, source] of [["name","name"],["entry_analysis","analysis"],["buy_reason","reason"]]) {
      if (!form.elements[field].value && !draft.touched.has(field)) {
        form.elements[field].value = item[source] || ""; draft.inherited[field] = form.elements[field].value;
      }
    }
  }
  positionWhitelistNote(form, item);
  return item;
}

function openPositionDialog(item = null) {
  if (portfolioContext.switching || portfolioContext.writes) { showToast("正在切换或保存组合，请稍后再登记", "error"); return; }
  const form = document.getElementById("position-form");
  form.reset();
  // Default the trade date to today: an empty <input type="date"> used to
  // render as 0/0/0 and the required field then blocked saving.
  if (form.elements.opening_date) {
    const local = new Date();
    form.elements.opening_date.value = `${local.getFullYear()}-${String(local.getMonth() + 1).padStart(2, "0")}-${String(local.getDate()).padStart(2, "0")}`;
  }
  if (form.elements.request_id) form.elements.request_id.value = window.crypto?.randomUUID?.() || `opening-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  form.dataset.openSequence = String(Number(form.dataset.openSequence || 0) + 1);
  form._whitelistPrefill = {key:"", inherited:{}, touched:new Set()};
  form.dataset.portfolioId = portfolioContext.id;
  const fromWhitelist = item?.whitelist_source || (item?.market && item?.symbol ? positionWhitelistItem(item.market, item.symbol) : null);
  form.elements.market.value = fromWhitelist?.market || "CN";
  form.elements.symbol.value = fromWhitelist?.symbol || "";
  updatePositionFormMarket(form.elements.market.value);
  syncPositionWhitelist();
  document.getElementById("position-identity-status").textContent = fromWhitelist ? "已匹配白名单；保存时核验证券身份。" : "";
  positionFormBrief();
  document.getElementById("fund-search-results").replaceChildren();
  document.getElementById("position-dialog").showModal();
}

async function searchFunds() {
  const query = document.getElementById("fund-search-query").value.trim();
  const results = document.getElementById("fund-search-results");
  const button = document.getElementById("fund-search-button");
  results.replaceChildren();
  if (query.length < 2) {
    results.append(el("p", "fund-search-status", "请输入至少 2 个字符或完整六位代码。"));
    return;
  }
  button.disabled = true;
  results.append(el("p", "fund-search-status", "正在检索基金…"));
  try {
    const data = await api(`/api/funds/search?q=${encodeURIComponent(query)}`);
    results.replaceChildren();
    if (!(data.items || []).length) {
      results.append(el("p", "fund-search-status", "没有找到匹配的公募基金。"));
      return;
    }
    data.items.forEach((item) => {
      const result = el("button", "fund-search-result");
      result.type = "button";
      const identity = el("div");
      identity.append(
        el("strong", "", item.name),
        instrumentBriefNode({market:"FUND",symbol:item.code}),
        el("span", "", `${item.code} · ${item.fund_type || "公募基金"}${item.fund_company ? ` · ${item.fund_company}` : ""}`),
      );
      const nav = el("em", "", item.latest_nav === null ? "净值 --" : `¥${Number(item.latest_nav).toFixed(4)}`);
      result.append(identity, nav);
      result.title = `选择 ${item.name}${item.nav_date ? ` · 净值日期 ${item.nav_date}` : ""}`;
      result.addEventListener("click", () => {
        const form = document.getElementById("position-form");
        form.elements.symbol.value = item.code;
        form.elements.name.value = item.name;
        form.elements.fund_type.value = item.fund_type || "公募基金";
        positionFormBrief();
        document.querySelectorAll(".fund-search-result").forEach((node) => node.classList.toggle("selected", node === result));
      });
      results.append(result);
    });
  } catch (error) {
    results.replaceChildren(el("p", "fund-search-status negative", error.message));
  } finally {
    button.disabled = false;
  }
}

function loadPortfolioSortPreferences() {
  try {
    const key = window.localStorage.getItem(PORTFOLIO_SORT_KEY_STORAGE);
    const direction = window.localStorage.getItem(PORTFOLIO_SORT_DIRECTION_STORAGE);
    if (["default", "market_value", "extended_pnl", "extended_pct", "daily_pnl", "total_pnl", "daily_pct", "total_pct"].includes(key)) state.portfolioSortKey = key;
    if (["asc", "desc"].includes(direction)) state.portfolioSortDirection = direction;
  } catch (_) {
    // The in-memory defaults remain available when browser storage is blocked.
  }
  syncPortfolioSortControls();
}

function savePortfolioSortPreferences() {
  try {
    window.localStorage.setItem(PORTFOLIO_SORT_KEY_STORAGE, state.portfolioSortKey);
    window.localStorage.setItem(PORTFOLIO_SORT_DIRECTION_STORAGE, state.portfolioSortDirection);
  } catch (_) {
    // Sorting still works for the current session.
  }
}

async function removePortfolioPosition(item = null) {
  if (state.portfolioDeletePending) return;
  const count = state.dashboard?.portfolio?.positions?.length || 0;
  if (!item && !count) return;
  const message = item
    ? `确认删除 ${item.name}（${item.symbol}）的持仓记录？股票池和研究记录保留，不会执行卖出。`
    : `确认清空全部 ${count} 项持仓（包括股票和基金）？组合市值和盈亏将归零。原持仓将先备份，股票池与研究记录保留，不会执行卖出。`;
  if (!window.confirm(message)) return;
  state.portfolioDeletePending = true;
  document.getElementById("portfolio-clear-button").disabled = true;
  document.getElementById("add-position-button").disabled = true;
  document.querySelectorAll(".portfolio-actions button").forEach(button => button.disabled = true);
  try {
    const result = await api(item ? `/api/portfolio/positions/${encodeURIComponent(item.market)}/${encodeURIComponent(item.symbol)}` : "/api/portfolio/positions", {
      method: "DELETE", ...(item ? {} : {body: {confirmed: true}}),
    });
    showToast(item ? `${item.name} 已从持仓移除` : `已清空 ${result.removed_count} 项持仓，原记录已备份`, "success");
    await refreshDashboard({ silent: true });
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    state.portfolioDeletePending = false;
    if (state.dashboard) renderPortfolio(state.dashboard);
  }
}

async function downloadAttachment(response, fallbackName) {
  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") || "";
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = encodedName ? decodeURIComponent(encodedName) : fallbackName;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function exportPortfolioSnapshot() {
  const button = document.getElementById("portfolio-export-button");
  if (button.disabled) return;
  if (portfolioContext.switching || portfolioContext.writes || state.portfolioDeletePending) {
    showToast("正在读取或保存组合，请稍后导出", "info");
    return;
  }
  if (state.portfolioPrincipalDirty || document.getElementById("pr-account")?.dataset.dirty === "1") {
    showToast("请先保存账户设置和本金，再导出复盘", "info");
    return;
  }
  const identifier = portfolioContext.id;
  const originalLabel = button.innerHTML;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  button.textContent = "正在生成复盘…";
  try {
    const response = await fetch(`/api/portfolio/export.xlsx?portfolio_id=${encodeURIComponent(identifier)}`, {cache: "no-store"});
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.error || "复盘导出失败，请稍后重试");
    }
    await downloadAttachment(response, "STock-组合复盘.xlsx");
    showToast("复盘快照已生成，请在下载中保存 Excel", "success");
  } catch (error) {
    showToast(error.message || "复盘导出失败，请稍后重试", "error");
  } finally {
    button.innerHTML = originalLabel;
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}

async function refreshPortfolioQuotes() {
  const button = document.getElementById("portfolio-refresh-button");
  button.disabled = true;
  try {
    await api("/api/portfolio/refresh", { method: "POST", body: {} });
    showToast("正在刷新持仓行情", "success");
    pollPortfolioStatus();
  } catch (error) {
    button.disabled = false;
    showToast(error.message, "error");
  }
}

function pollPortfolioStatus() {
  window.clearInterval(state.portfolioPoller);
  const initialUpdatedAt = state.dashboard?.portfolio?.runtime?.updated_at || null;
  refreshDashboard({silent:true});
  let sawRefreshing = false;
  let attempts = 0;
  state.portfolioPoller = window.setInterval(async () => {
    attempts += 1;
    try {
      const data = await api("/api/runtime");
      if (data.portfolio?.id !== portfolioContext.id) return;
      renderRuntime(data);
      const runtime = data.portfolio?.runtime || {};
      const refreshing = Boolean(runtime.refresh_in_progress);
      sawRefreshing ||= refreshing;
      const receivedNewSnapshot = Boolean(runtime.updated_at && runtime.updated_at !== initialUpdatedAt);
      if ((!refreshing && (sawRefreshing || receivedNewSnapshot || attempts >= 5)) || attempts >= 20) {
        window.clearInterval(state.portfolioPoller);
        state.portfolioPoller = null;
        document.getElementById("portfolio-refresh-button").disabled = false;
        await refreshDashboard({silent:true});
      }
    } catch (_) {
      if (attempts >= 20) {
        window.clearInterval(state.portfolioPoller);
        state.portfolioPoller = null;
        document.getElementById("portfolio-refresh-button").disabled = false;
      }
    }
  }, 1000);
}

function setView(view, { refresh = true } = {}) {
  if(view === "trump") { view="social";setSocialView("trump"); }
  if (sharedBookId && view !== "portfolio") {
    window.PortfolioBooks.leaveShared(view);
    return;
  }
  const previousView = state.currentView;
  if (!document.querySelector(`.view[data-view="${view}"]`)) view = "overview";
  const inEvents = ["signals", "feed", "movements", "alerts", "social"].includes(view);
  const inValidation = view === "research" && ["forecasts", "inputs", "stats"].includes(researchState.tab);
  const inEtf = view === "research" && researchState.tab === "etf";
  const inBacktest = view === "backtest" || inValidation;
  state.currentView = view;
  window.PortfolioWorkspace?.syncAnalysis();
  document.querySelector(".topbar").classList.toggle("social-header", !["overview","signals","feed","alerts","watchlist"].includes(view));
  document.querySelector(".topbar").classList.toggle("indices-header", view === "indices");
  document.getElementById("indices-caption").hidden = view !== "indices";
  document.querySelectorAll(".view").forEach((node) => node.classList.toggle("active", node.dataset.view === view));
  document.querySelectorAll(".nav-item").forEach((node) => {
    const active = node.dataset.viewTarget === view || (node.dataset.viewTarget === "signals" && inEvents) || (node.dataset.viewTarget === "indices" && view === "korea-stocks") || (view === "research" && node.dataset.tab === (["landscape", "peers", "allocation"].includes(researchState.tab) ? "cards" : researchState.tab === "stats" ? "inputs" : researchState.tab));
    node.classList.toggle("active", active);
    if (active) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  const marketGroup = document.getElementById("nav-market");
  const inMarket = inEvents || view === "korea-stocks" || Boolean(marketGroup.querySelector(`[data-view-target="${view}"]`));
  marketGroup.querySelector("summary").classList.toggle("has-current",inMarket);
  marketGroup.open = inMarket && window.innerWidth > 760;
  const researchGroup = document.getElementById("nav-research");
  if (researchGroup) {
    researchGroup.querySelector("summary").classList.toggle("has-current", view === "research" && !inValidation);
    researchGroup.open = view === "research" && !inValidation && window.innerWidth > 760;
  }
  const backtestGroup = document.getElementById("nav-backtest");
  if (backtestGroup) {
    backtestGroup.querySelector("summary").classList.toggle("has-current", inBacktest || view === "short-term");
    backtestGroup.open = (inBacktest || view === "short-term") && window.innerWidth > 760;
    if (view === "backtest") window.BacktestWorkspace?.select(window.BacktestWorkspace.tab);
  }
  const eventTabs = document.getElementById("event-center-tabs");
  if (eventTabs) {
    eventTabs.hidden = !inEvents;
    document.querySelector(".view-stack").classList.toggle("event-center-active", inEvents);
    eventTabs.querySelectorAll("button").forEach(button => {
      button.classList.toggle("active", button.dataset.viewTarget === view);
      button.setAttribute("aria-current", button.dataset.viewTarget === view ? "page" : "false");
    });
  }
  const titles = {
    overview: ["市场情报", "监测总览"],
    social: ["社交讨论 · Trump 政策因子", "事件中心"],
    research: ["公司研究 · 条件判断 · 版本留痕", "研究复盘"],
    etf: ["研究复盘", "ETF 对比"],
    backtest: ["历史模拟 · 费用后评估", "回测系统"],
    options: ["理解权利与义务 · 虚拟资金练习", "期权学习与模拟"],
    "short-term": ["量价观察 · 滚动验证", "短线研判"],
    signals: ["市场情报", "事件中心"],
    feed: ["事件数据库", "事件中心"],
    alerts: ["重点信号", "事件中心"],
    movements: ["持仓雷达", "事件中心"],
    assets: ["黄金 · Bitcoin · 原油 · 五年期美债", "跨资产监测"],
    "korea-stocks": ["韩国核心股", "三星 / 海力士"],
    indices: ["自选指数 · 全球市场", "指数监测"],
    overlay: ["市场监测", "走势对比"],
    briefings: ["市场监测", "早报晚报"],
    sentimentrader: ["日频资金情绪", "SentimenTrader"],
    portfolio: ["组合列表", "持仓组合"],
    trump: ["政策事件雷达", "Trump X 动态"],
    watchlist: ["监测范围", "股票池"],
    settings: ["本地配置", "系统设置"],
  };
  const heading = titles[inBacktest ? "backtest" : inEtf ? "etf" : view];
  document.getElementById("page-eyebrow").textContent = heading[0];
  document.getElementById("page-title").textContent = heading[1];
  document.getElementById("page-title").hidden = view === "overview";
  window.PortfolioBooks?.syncHeader();
  if (typeof saveStartupPreferences === "function") saveStartupPreferences();
  // Show the existing page before comparing large snapshots or rebuilding lists.
  const retained = refresh && previousView !== view && typeof window.requestAnimationFrame === "function"
    && dashboardViewSignatures.get(view);
  if (retained && retained.book === portfolioContext.id && retained.generation === apiReadGeneration) {
    window.requestAnimationFrame(() => window.setTimeout(() => {
      if (state.currentView === view && retained.book === portfolioContext.id &&
          retained.generation === apiReadGeneration) renderDashboardView();
    }, 0));
  } else {
    renderDashboardView(undefined, {force: !refresh && view === "research"});
  }
  if (view === "sentimentrader") window.SentimenTrader?.refreshDaily();
  if (view === "overlay") window.MarketOverlay?.open();
  if (view === "briefings") window.Briefings?.openReader?.();
  if (!refresh) return;
  if (view !== "portfolio" && (previousView === "portfolio" ||
      (state.fullDashboardAt && Date.now() - state.fullDashboardAt >= 10000))) {
    refreshDashboard({silent:true});
  }
  if (state.dashboard && ["overview", "signals", "feed"].includes(view) &&
      Date.now() - (state.newsFetchedAt || 0) >= NEWS_UI_POLL_MS) refreshNews();
  if (view === "assets") refreshAssets({silent:true});
  if (["overview", "indices"].includes(view) && typeof refreshIndices === "function") refreshIndices({silent:true});
  if (view === "korea-stocks") {
    window.setTimeout(() => { if (state.currentView === view) refreshKoreaStocks({ silent: true }); }, 0);
  }
  if (view === "portfolio") {
    window.setTimeout(() => { if (state.currentView === view) refreshDashboard({ silent: true }); }, 0);
  }
  if (view === "social") refreshSocial({silent:true});
  if (view === "settings") refreshFeatureHealth();
  if (view === "research") refreshResearch({silent:true});
  if (view === "backtest" && window.BacktestWorkspace?.tab === "workbench") window.refreshBacktest?.();
}

function showToast(message, type = "info") {
  const toast = el("div", `toast ${type}`, message);
  document.getElementById("toast-region").append(toast);
  window.setTimeout(() => toast.remove(), 4200);
}

function bindDialogs() {
  if (typeof HTMLDialogElement !== "undefined" && HTMLDialogElement.prototype?.showModal && !HTMLDialogElement.prototype._stockFocusPatched) {
    const originalShowModal = HTMLDialogElement.prototype.showModal;
    HTMLDialogElement.prototype._stockFocusPatched = true;
    HTMLDialogElement.prototype.showModal = function () {
      const opener = document.activeElement;
      if (opener && opener !== document.body && opener !== document.documentElement && opener !== this) {
        this._stockReturnFocus = opener;
      }
      if (!this._stockReturnFocusBound) {
        this._stockReturnFocusBound = true;
        this.addEventListener("close", () => {
          const target = this._stockReturnFocus;
          this._stockReturnFocus = null;
          if (target && target.isConnected && typeof target.focus === "function") {
            const active = document.activeElement;
            if (!active || active === document.body || active === document.documentElement || this.contains(active)) {
              target.focus({ preventScroll: true });
            }
          }
        });
      }
      return originalShowModal.apply(this, arguments);
    };
  }
  document.querySelectorAll(".close-dialog").forEach((button) => {
    button.addEventListener("click", () => button.closest("dialog").close());
  });
  document.querySelectorAll("dialog").forEach((dialog) => {
    dialog.addEventListener("click", (event) => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      const outside = event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom;
      if (outside) dialog.close();
    });
  });
}

async function savePortfolioCurrency(event) {
  const select = event.currentTarget;
  if (select.disabled) return;
  const currency = select.value;
  const previous = state.dashboard?.portfolio?.base_currency || "CNY";
  const selected = portfolioContext.id;
  // Keep the control aligned with the displayed amounts until refreshed values arrive.
  select.value = previous;
  if (currency === previous) return;
  if (portfolioContext.writes || portfolioContext.switching) {
    showToast("正在保存或读取组合，请稍后切换计价币种", "info");
    return;
  }
  if (document.getElementById("pr-account")?.dataset.dirty === "1") {
    showToast("账户设置有未保存的修改，请先保存账户设置", "error");
    return;
  }
  select.disabled = true;
  try {
    await api("/api/portfolio/account", {method: "POST", body: {base_currency: currency}});
    const data = await refreshDashboard({silent: true});
    if (selected !== portfolioContext.id) return;
    if (!data || data.portfolio?.base_currency !== currency) {
      showToast("计价币种已保存，金额等待刷新", "info");
      return;
    }
    showToast(`持仓计价已切换为${select.selectedOptions[0].textContent}`, "success");
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    select.value = state.dashboard?.portfolio?.base_currency || "CNY";
    select.disabled = false;
  }
}

function openPortfolioCash() {
  if (portfolioContext.writes || portfolioContext.switching) { showToast('正在保存或读取组合，请稍后修改现金', 'info'); return; }
  if (document.getElementById('pr-account')?.dataset.dirty === '1') { showToast('账户设置有未保存的修改，请先保存账户设置', 'error'); return; }
  const portfolio = state.dashboard?.portfolio;
  if (!portfolio?.account) { showToast('组合尚未加载，请稍后重试', 'info'); return; }
  const account = portfolio.account;
  const balances = account.cash_balances || (account.cash != null ? {[account.cash_currency || 'CNY']: account.cash} : {});
  const dialog = document.getElementById('portfolio-cash-dialog');
  if (dialog.open) return;
  dialog.dataset.portfolioId = portfolioContext.id;
  dialog.dataset.cashMode = account.cash_mode;
  document.getElementById('portfolio-cash-book').textContent = portfolio.name || '当前组合';
  for (const [kind, amounts, label] of [['cash', balances, '库存现金'], ['receivable', account.receivable_balances || {}, '应收账款'], ['payable', account.payable_balances || {}, '应付账款']]) {
    document.getElementById(`portfolio-${kind}-rows`).innerHTML = Object.entries({CNY:'人民币', HKD:'港币', USD:'美元', KRW:'韩元'}).map(([currency, name]) => {
      const selected = Object.hasOwn(amounts, currency);
      return `<div class="portfolio-cash-row"><label><input type="checkbox" data-${kind}-currency="${currency}" ${selected ? 'checked' : ''}>${name} ${currency}</label><input type="text" inputmode="decimal" data-${kind}-amount="${currency}" aria-label="${name}${label}余额" value="${selected ? formatPortfolioPrincipal(amounts[currency]) : ''}" placeholder="0.00" ${selected ? '' : 'disabled'}></div>`;
    }).join('');
  }
  document.getElementById('portfolio-cash-conversion').textContent = `按组合计价币种 ${portfolio.base_currency || 'CNY'} 折算汇总。${account.cash_mode === 'auto' ? '当前为自动估算；请核对实际余额。' : ''}`;
  document.getElementById('portfolio-cash-error').textContent = '';
  dialog.showModal();
}

async function savePortfolioCash(event) {
  event.preventDefault();
  const dialog = document.getElementById('portfolio-cash-dialog');
  const button = document.getElementById('portfolio-cash-save');
  const errorBox = document.getElementById('portfolio-cash-error');
  if (button.disabled) return;
  errorBox.textContent = '';
  if (dialog.dataset.portfolioId !== portfolioContext.id) { dialog.close(); return; }
  if (portfolioContext.writes || portfolioContext.switching) { errorBox.textContent = '组合正在保存或切换，请稍后重试。'; return; }
  const balances = {};
  for (const check of dialog.querySelectorAll('[data-cash-currency]:checked')) {
    const currency = check.dataset.cashCurrency;
    const input = dialog.querySelector(`[data-cash-amount="${currency}"]`);
    const amount = portfolioPrincipalValue(input.value);
    if (amount === null) { errorBox.textContent = `${currency} 请输入 0 至 1,000,000,000,000 的金额，最多两位小数。`; input.focus(); return; }
    balances[currency] = amount;
  }
  if (!Object.keys(balances).length && dialog.dataset.cashMode !== 'auto') { errorBox.textContent = '请至少选择一个币种；无现金时可填写 0.00。'; return; }
  const debts = {receivable_balances:{}, payable_balances:{}};
  for (const [kind, label] of [['receivable', '应收账款'], ['payable', '应付账款']]) {
    for (const check of dialog.querySelectorAll(`[data-${kind}-currency]:checked`)) {
      const currency = check.getAttribute(`data-${kind}-currency`);
      const input = dialog.querySelector(`[data-${kind}-amount="${currency}"]`);
      const amount = portfolioPrincipalValue(input.value);
      if (amount === null) { errorBox.textContent = `${currency} ${label}请输入有效金额，最多两位小数。`; input.focus(); return; }
      debts[`${kind}_balances`][currency] = amount;
    }
  }
  const controls = [...dialog.querySelectorAll('input, button')];
  const disabled = controls.map(control => control.disabled);
  controls.forEach(control => { control.disabled = true; });
  let saved = false;
  try {
    await api('/api/portfolio/account', {method:'POST', body:{...(Object.keys(balances).length ? {cash_mode:'manual', cash_balances:balances} : {}), ...debts}});
    saved = true;
    dialog.close();
    const data = await refreshDashboard({silent:true});
    showToast(data ? '现金与往来账款已保存，本金未改变' : '现金与往来账款已保存，汇总等待刷新', data ? 'success' : 'info');
  } catch (error) {
    if (saved) showToast('现金与往来账款已保存，汇总等待刷新', 'info');
    else errorBox.textContent = error.message;
  } finally {
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
  }
}

function bindForms() {
  document.getElementById('portfolio-cash-open').addEventListener('click', openPortfolioCash);
  document.getElementById('portfolio-cash-form').addEventListener('submit', savePortfolioCash);
  document.getElementById('portfolio-cash-cancel').addEventListener('click', () => document.getElementById('portfolio-cash-dialog').close());
  for (const kind of ['cash', 'receivable', 'payable']) {
    const rows = document.getElementById(`portfolio-${kind}-rows`);
    rows.addEventListener('change', event => {
      const currency = event.target.getAttribute(`data-${kind}-currency`);
      if (currency) rows.querySelector(`[data-${kind}-amount="${currency}"]`).disabled = !event.target.checked;
    });
    rows.addEventListener('focusout', event => {
      if (!event.target.hasAttribute(`data-${kind}-amount`)) return;
      const value = portfolioPrincipalValue(event.target.value);
      if (value !== null) event.target.value = formatPortfolioPrincipal(value);
    });
  }
  window.addEventListener('portfolio-change', () => document.getElementById('portfolio-cash-dialog').close());
  document.getElementById("portfolio-base-currency").addEventListener("change", savePortfolioCurrency);
  document.querySelectorAll("#settings-form input, #settings-form select, #analysis-mode-control button, #settings-save, #x-token-save-button, #x-token-clear-button, #analysis-key-save, #analysis-key-clear").forEach(control=>{control.disabled=true;});
  const principalField = document.getElementById("portfolio-principal-input");
  const principalErrorMessage = "请输入 0 至 1,000,000,000,000 之间的金额，最多两位小数。";
  const validatePrincipal = () => {
    const value = portfolioPrincipalValue(principalField.value);
    const invalid = value === null;
    principalField.setCustomValidity(invalid ? principalErrorMessage : "");
    principalField.setAttribute("aria-invalid", invalid ? "true" : "false");
    return value;
  };
  principalField.addEventListener('focus', () => {
    if (portfolioPrincipalValue(principalField.value) !== null) principalField.value = principalField.value.replaceAll(',', '');
  });
  principalField.addEventListener('blur', () => {
    const value = validatePrincipal();
    if (value !== null) principalField.value = formatPortfolioPrincipal(value);
  });
  principalField.addEventListener("input", () => {
    state.portfolioPrincipalDirty = true;
    validatePrincipal();
    document.getElementById("portfolio-principal-error").textContent = "";
  });
  document.getElementById("portfolio-principal-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (state.portfolioPrincipalSaving) return;
    if (document.getElementById("pr-account")?.dataset.dirty === "1") {
      document.getElementById("portfolio-principal-error").textContent = "账户设置有未保存的修改，请先保存账户设置。";
      return;
    }
    const input = document.getElementById("portfolio-principal-input");
    const button = document.getElementById("portfolio-principal-save");
    const principal = validatePrincipal();
    if (principal === null) {
      document.getElementById("portfolio-principal-error").textContent = principalErrorMessage;
      input.reportValidity?.();
      return;
    }
    const savedPrincipal = state.dashboard?.portfolio?.account?.principal;
    if (savedPrincipal != null && Number(savedPrincipal) > 0 && Number(savedPrincipal) !== principal
        && typeof window.confirm === "function"
        && !window.confirm(`确认把本金从 ${formatPortfolioPrincipal(savedPrincipal)} 改为 ${formatPortfolioPrincipal(principal)} 吗？`)) return;
    state.portfolioPrincipalSaving = true;
    input.disabled = button.disabled = true;
    try {
      const result = await api("/api/portfolio/account", { method: "POST", body: {
        principal, principal_currency: state.dashboard?.portfolio?.account?.principal_currency || "CNY",
      } });
      input.value = formatPortfolioPrincipal(result.principal);
      state.portfolioPrincipalDirty = false;
      document.getElementById("portfolio-principal-error").textContent = "";
      showToast("本金已保存", "success");
      await refreshDashboard({ silent: true });
    } catch (error) {
      document.getElementById("portfolio-principal-error").textContent = error.message;
    } finally {
      state.portfolioPrincipalSaving = false;
      input.disabled = button.disabled = false;
    }
  });
  document.getElementById("position-risk-clear").addEventListener("click", () => {
    const form = document.getElementById("position-risk-form");
    portfolioRiskFields.forEach(key => form.elements[key].value = "");
    form.elements.enabled.checked = false;
    document.getElementById("position-risk-error").textContent = "警戒线已清空，保存后生效。";
  });
  document.getElementById("position-risk-form").addEventListener("input", (event) => {
    const {name, value} = event.target;
    const modes = portfolioRiskModes.find(group => group.includes(name));
    if (modes && value !== "") {
      for (const alternate of modes) if (alternate !== name) event.currentTarget.elements[alternate].value = "";
    }
  });
  document.getElementById("position-risk-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget, button = document.getElementById("position-risk-save");
    if (button.disabled) return;
    const rules = {enabled: form.elements.enabled.checked, desktop_notify: form.elements.desktop_notify.checked};
    portfolioRiskFields.forEach(key => rules[key] = form.elements[key].value === "" ? null : Number(form.elements[key].value));
    button.disabled = true;
    document.getElementById("position-risk-clear").disabled = true;
    try {
      await api("/api/portfolio/risk", {method:"POST", body:{market:form.elements.market.value, symbol:form.elements.symbol.value, risk_settings:rules}});
      document.getElementById("position-risk-dialog").close();
      showToast("警戒线已保存，下一轮有效行情开始检测", "success");
      await refreshDashboard({silent:true});
      pollPortfolioStatus();
    } catch (error) {
      document.getElementById("position-risk-error").textContent = error.message;
    } finally {
      button.disabled = false;
      document.getElementById("position-risk-clear").disabled = false;
    }
  });
  document.getElementById("position-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    if (formElement.dataset.saving === '1') return;
    const form = new FormData(formElement);
    const submit = formElement.querySelector('[type="submit"]');
    const submitText = submit.textContent;
    try {
      if (formElement.dataset.portfolioId !== portfolioContext.id) throw new Error("组合已切换，请重新打开新增持仓");
      formElement.dataset.saving = '1'; submit.disabled = true; submit.textContent = '保存中…';
      await api("/api/portfolio/positions", {
        method: "POST",
        body: {...buildNewPositionPayload(form), portfolio_id:formElement.dataset.portfolioId},
      });
      document.getElementById("position-dialog").close();
      formElement.reset();
      updatePositionFormMarket("CN");
      showToast("持仓已保存，正在获取行情", "success");
      setView("portfolio", {refresh:false});
      pollPortfolioStatus();
    } catch (error) {
      showToast(error.message, "error");
    } finally {
      formElement.dataset.saving = ''; submit.disabled = false; submit.textContent = submitText;
    }
  });

  document.getElementById("position-adjust-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const element = event.currentTarget;
    if (element.dataset.saving === "1") return;
    const form = new FormData(element);
    const buttons = [...element.querySelectorAll("button")];
    try {
      const body = buildPositionAdjustmentPayload(form);
      if (element.dataset.portfolioId !== portfolioContext.id) throw new Error("组合已切换，请重新打开调整窗口");
      element.dataset.saving = "1"; buttons.forEach(button => { button.disabled = true; });
      const result = await api("/api/portfolio/adjust", {
        method: "POST",
        body,
      });
      document.getElementById("position-adjust-dialog").close();
      showToast(result.closed ? "持仓已减至零并清仓" : form.get("action") === "buy" ? "加仓已记录" : "减仓已记录", "success");
      pollPortfolioStatus();
      try { await refreshDashboard(); } catch (error) { showToast(`成交已保存，界面暂未刷新：${error.message}`, "error"); }
    } catch (error) {
      showToast(error.message, "error");
    } finally {
      element.dataset.saving = ""; buttons.forEach(button => { button.disabled = false; });
    }
  });
  document.getElementById("position-sell-all").addEventListener("click", () => {
    const form = document.getElementById("position-adjust-form");
    form.elements.quantity.value = form.dataset.quantity;
  });
  document.getElementById("position-adjust-dialog").addEventListener("cancel", event => {
    if (document.getElementById("position-adjust-form").dataset.saving === "1") event.preventDefault();
  });

  window.StockWatchlist?.bind();

  document.getElementById("manual-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const [market, symbol] = String(form.get("watch_key")).split(":");
    try {
      await api("/api/inbox", {
        method: "POST",
        body: { market, symbol, title: form.get("title"), summary: form.get("summary"), url: form.get("url") },
      });
      document.getElementById("manual-dialog").close();
      formElement.reset();
      showToast("消息已保存，正在分析", "success");
      pollScanStatus();
    } catch (error) { showToast(error.message, "error"); }
  });

  document.getElementById("settings-form").addEventListener("input",event=>{
    if (["setting-interval","setting-lookback","setting-candidates","setting-asset-news-interval","setting-threshold","setting-rss","setting-yahoo-rss","setting-bing-rss","setting-translation","setting-fundamentals","setting-movement-scope"].includes(event.target.id)) {
      state.settingsDirty=true;
      document.getElementById("settings-state").textContent="有未保存更改";
    }
  });
  document.getElementById("settings-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      if (analysisCredentialDirty && !await saveAnalysisCredential(false, false)) return;
      await api("/api/settings", {
        method: "POST",
        body: {
          poll_interval_seconds: Number(document.getElementById("setting-interval").value),
          lookback_hours: Number(document.getElementById("setting-lookback").value),
          max_items_per_asset:Number(document.getElementById("setting-candidates").value),
          asset_news_interval_seconds:Number(document.getElementById("setting-asset-news-interval").value),
          alert_threshold: Number(document.getElementById("setting-threshold").value),
          news_translation_enabled: document.getElementById("setting-translation").checked,
          fundamentals_enabled: document.getElementById("setting-fundamentals").checked,
          movement_scope: document.getElementById("setting-movement-scope").value,
          analysis_mode: state.analysisMode,
          google_news_rss: document.getElementById("setting-rss").checked,
          yahoo_finance_rss: document.getElementById("setting-yahoo-rss").checked,
          bing_news_rss: document.getElementById("setting-bing-rss").checked,
        },
      });
      document.getElementById("settings-state").textContent = "刚刚保存";
      state.settingsDirty=false;
      showToast("设置已保存", "success");
      await refreshDashboard({ silent: true });
    } catch (error) { showToast(error.message, "error"); }
  });
}

function bindControls() {
  document.getElementById("settings-health-refresh").addEventListener("click", refreshFeatureHealth);
  document.getElementById("settings-diagnostics").addEventListener("click",()=>openSettingsDiagnostics());
  document.querySelectorAll("[data-settings-target]").forEach(button=>button.addEventListener("click",()=>{
    const target=button.dataset.settingsTarget;
    if (target === "social") return openSocialWebSettings();
    if (target === "indices") {
      setView("indices");
      const manage=document.getElementById("indices-manage");
      if(manage.getAttribute("aria-expanded") !== "true")manage.click();
      return;
    }
    const selector={backtest:"#research-backtest-nav",valuation:'#research-tabs [data-tab="valuation"]',forward:'#backtest-tabs [data-tab="forecasts"]'}[target];
    if (selector) document.querySelector(selector).click();
  }));
  document.querySelectorAll("[data-ui-icon]").forEach(node => node.replaceChildren(uiIcon(node.dataset.uiIcon)));
  document.querySelectorAll(".close-dialog").forEach(button => {
    button.replaceChildren(uiIcon("x"));
    if (!button.hasAttribute("aria-label")) button.setAttribute("aria-label", button.title || "关闭");
  });
  document.querySelectorAll("[data-view-target]").forEach((button) => button.addEventListener("click", () => setView(button.dataset.viewTarget)));
  document.getElementById("scan-button").addEventListener("click", runScan);
  document.getElementById("movement-scan-button").addEventListener("click", runMovementScan);
  document.getElementById("asset-refresh-button").addEventListener("click", runAssetRefresh);
  document.getElementById("korea-stock-refresh-button").addEventListener("click", runMovementScan);
  loadPortfolioSortPreferences();
  bindPulseSortControl();
  document.getElementById("add-position-button").addEventListener("click", openPositionDialog);
  document.getElementById("position-form").elements.registration_mode.addEventListener("change", updatePositionRegistration);
  document.getElementById("portfolio-refresh-button").addEventListener("click", refreshPortfolioQuotes);
  document.getElementById("portfolio-export-button").addEventListener("click", exportPortfolioSnapshot);
  document.getElementById("portfolio-clear-button").addEventListener("click", () => removePortfolioPosition());
  document.getElementById("position-market").addEventListener("change", (event) => {
    const form = document.getElementById("position-form");
    form.elements.symbol.value = "";
    form.elements.name.value = "";
    form.elements.fund_type.value = "";
    updatePositionFormMarket(event.target.value);
    syncPositionWhitelist();
  });
  document.getElementById("fund-search-button").addEventListener("click", searchFunds);
  document.getElementById("fund-search-query").addEventListener("input", (event) => {
    window.clearTimeout(state.fundSearchTimer);
    const results = document.getElementById("fund-search-results");
    if (event.target.value.trim().length < 2) {
      results.replaceChildren();
      return;
    }
    state.fundSearchTimer = window.setTimeout(searchFunds, 450);
  });
  document.getElementById("fund-search-query").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      window.clearTimeout(state.fundSearchTimer);
      searchFunds();
    }
  });
  document.getElementById('portfolio-group-by').addEventListener('change', (event) => {
    if (!['none', 'strategy', 'industry'].includes(event.target.value)) return;
    const id = state.dashboard?.portfolio?.id || portfolioContext.id;
    state.portfolioGroupModes[id] = event.target.value;
    if (state.dashboard) renderPortfolio(state.dashboard);
  });
  document.getElementById("portfolio-sort-key").addEventListener("change", (event) => {
    state.portfolioSortKey = event.target.value;
    savePortfolioSortPreferences();
    if (state.dashboard) renderPortfolio(state.dashboard);
  });
  document.getElementById("portfolio-sort-direction").addEventListener("click", () => {
    state.portfolioSortDirection = state.portfolioSortDirection === "asc" ? "desc" : "asc";
    savePortfolioSortPreferences();
    if (state.dashboard) renderPortfolio(state.dashboard);
  });
  document.querySelectorAll("#portfolio-type-filter button").forEach((button) => {
    button.addEventListener("click", () => {
      state.portfolioTypeFilter = button.dataset.portfolioType;
      document.querySelectorAll("#portfolio-type-filter button").forEach((item) => item.classList.toggle("active", item === button));
      if (state.dashboard) renderPortfolio(state.dashboard);
    });
  });
  document.getElementById("portfolio-search").addEventListener("input", (event) => {
    state.portfolioSearch = event.target.value;
    if (state.dashboard) renderPortfolio(state.dashboard);
  });
  document.querySelectorAll("#portfolio-chart-modes button").forEach((button) => {
    button.addEventListener("click", () => {
      const mode = button.dataset.chartMode;
      if (!PORTFOLIO_CHART_CONFIG[mode] || mode === state.portfolioChartMode || button.disabled) return;
      state.portfolioChartMode = mode;
      state.portfolioChartPeriod = PORTFOLIO_CHART_CONFIG[mode].defaultPeriod;
      syncPortfolioChartPolling();
      syncPortfolioChartPeriodControls();
      loadPortfolioChart();
    });
  });
  document.getElementById("portfolio-chart-candle-interval").addEventListener("change", (event) => {
    selectPortfolioChartInterval(event.target.value);
  });
  document.getElementById("portfolio-chart-retry").addEventListener("click", () => loadPortfolioChart());
  document.getElementById("portfolio-chart-periods").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-chart-period]");
    if (!button || button.disabled) return;
    const period = button.dataset.chartPeriod;
    if (!PORTFOLIO_CHART_CONFIG[state.portfolioChartMode].periods[period] || period === state.portfolioChartPeriod) return;
      state.portfolioChartPeriod = period;
      syncPortfolioChartPeriodControls();
      loadPortfolioChart();
  });
  const portfolioChartCanvas = document.getElementById("portfolio-chart-canvas");
  document.querySelectorAll("#portfolio-chart-ma-toggles input[data-ma-overlay]").forEach((input) => {
    input.addEventListener("change", () => {
      setPortfolioMaOverlayVisibility(input.dataset.maOverlay, input.checked);
      if (state.portfolioChartData) drawPortfolioChart(portfolioChartCanvas, state.portfolioChartData);
    });
  });
  document.getElementById("portfolio-chart-window").addEventListener("input", (event) => {
    state.portfolioChartWindowStart = Number(event.target.value) === Number(event.target.max) ? null : Number(event.target.value);
    state.portfolioChartHoverIndex = null;
    document.getElementById("portfolio-chart-tooltip").hidden = true;
    if (state.portfolioChartData) drawPortfolioChart(portfolioChartCanvas, state.portfolioChartData);
  });
  document.getElementById("portfolio-chart-latest-window").addEventListener("click", () => {
    state.portfolioChartWindowStart = null;
    state.portfolioChartHoverIndex = null;
    document.getElementById("portfolio-chart-tooltip").hidden = true;
    if (state.portfolioChartData) drawPortfolioChart(portfolioChartCanvas, state.portfolioChartData);
  });
  portfolioChartCanvas.addEventListener("mousemove", updatePortfolioChartTooltip);
  portfolioChartCanvas.addEventListener("mouseleave", hidePortfolioChartTooltip);
  document.getElementById("portfolio-chart-dialog").addEventListener("close", () => {
    if (document.getElementById("portfolio-chart-dialog").open) return;
    state.portfolioChartRequestId += 1;
    state.portfolioChartLoading = false;
    state.portfolioChartItem = null;
    state.portfolioChartData = null;
    state.portfolioChartHoverIndex = null;
    window.clearInterval(state.portfolioChartPoller);
    state.portfolioChartPoller = null;
    document.getElementById("portfolio-chart-tooltip").hidden = true;
  });
  window.addEventListener("resize", () => {
    if (!document.getElementById("portfolio-chart-dialog").open || !state.portfolioChartData) return;
    window.cancelAnimationFrame(state.portfolioChartResizeFrame);
    state.portfolioChartResizeFrame = window.requestAnimationFrame(() => {
      drawPortfolioChart(portfolioChartCanvas, state.portfolioChartData);
    });
  });
  document.querySelectorAll("#position-action-control button").forEach((button) => {
    button.addEventListener("click", () => setPositionAction(button.dataset.positionAction));
  });
  document.getElementById("asset-alert-toggle").addEventListener("change", (event) => toggleAssetAlerts(event.target.checked));
  document.getElementById("asset-alert-test-button").addEventListener("click", testAssetAlerts);
  document.getElementById("trump-refresh-button").addEventListener("click", runTrumpRefresh);
  document.getElementById("x-token-save-button").addEventListener("click", saveXToken);
  document.getElementById("x-token-clear-button").addEventListener("click", clearXToken);
  analysisField("provider").addEventListener("change", () => editAnalysisCredential("provider"));
  for (const field of ["model", "url", "key-input"]) analysisField(field).addEventListener("input", () => editAnalysisCredential(field));
  analysisField("key-test").addEventListener("click", testAnalysisConnection);
  document.getElementById("analysis-key-save").addEventListener("click", () => saveAnalysisCredential());
  document.getElementById("analysis-key-clear").addEventListener("click", () => saveAnalysisCredential(true));
  document.getElementById("auto-toggle").addEventListener("change", (event) => toggleAuto(event.target.checked));
  document.getElementById("manual-news-button").addEventListener("click", () => {
    if (state.dashboard) renderManualWatchlist(state.dashboard);
    document.getElementById("manual-dialog").showModal();
  });
  document.getElementById("add-stock-button").addEventListener("click", () => window.StockWatchlist?.open());
  document.getElementById("news-search").addEventListener("input", applyNewsFilters);
  document.getElementById("news-sort").addEventListener("change", event => {
    state.newsSort = event.target.value;
    applyNewsFilters();
  });
  document.querySelectorAll("button[title]:not([aria-label])").forEach(button => {
    if (!button.textContent.trim()) button.setAttribute("aria-label", button.title);
  });
  const statusDot = document.getElementById("sidebar-status-dot");
  const retrySync = () => {
    refreshDashboard({ silent: false });
    if (headerStatus.newsError) refreshNews({ silent: false });
  };
  statusDot.addEventListener("click", retrySync);
  statusDot.addEventListener("keydown", event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      retrySync();
    }
  });
  document.getElementById("mobile-status-bar")?.addEventListener("click", retrySync);
  document.getElementById("refresh-version-button").addEventListener("click", () => window.location.reload());
  document.getElementById("news-language").addEventListener("change", event => {
    state.newsLanguage = event.target.value;
    state.liveNews = null;
    state.newsSignature = null;
    renderOverview();
    applyNewsFilters();
    refreshNews();
  });
  document.getElementById("market-filter").addEventListener("change", applyNewsFilters);
  document.querySelectorAll("#sentiment-filter button").forEach((button) => button.addEventListener("click", () => {
    state.sentimentFilter = button.dataset.value;
    document.querySelectorAll("#sentiment-filter button").forEach((item) => item.classList.toggle("active", item === button));
    applyNewsFilters();
  }));
  bindMovementSort();
  document.querySelectorAll("#movement-market-filter button").forEach((button) => button.addEventListener("click", () => {
    state.movementMarket = button.dataset.value;
    document.querySelectorAll("#movement-market-filter button").forEach((item) => item.classList.toggle("active", item === button));
    applyMovementFilters();
  }));
  document.querySelectorAll("#analysis-mode-control button").forEach((button) => button.addEventListener("click", () => {
    state.analysisMode = button.dataset.value;
    state.settingsDirty=true;
    document.getElementById("settings-state").textContent="有未保存更改";
    document.querySelectorAll("#analysis-mode-control button").forEach((item) => item.classList.toggle("active", item === button));
  }));
  document.getElementById("setting-threshold").addEventListener("input", (event) => {
    document.getElementById("threshold-output").value = Number(event.target.value).toFixed(2);
  });
}

const clockFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Shanghai", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});

let lastClockHm = "", lastClockSec = "";
function updateClock() {
  if (document.visibilityState === "hidden") return;
  if (window.matchMedia?.("(max-width: 760px)")?.matches) return;
  const now = new Date();
  const time = clockFormatter.format(now);
  const hm = time.slice(0, 5), sec = time.slice(5);
  if (hm === lastClockHm && sec === lastClockSec) return;
  const [hour, minute, second] = time.split(":").map(Number);
  const headerClock = document.getElementById("header-clock");
  if (!headerClock) return;
  if (hm !== lastClockHm) {
    lastClockHm = hm;
    document.getElementById("clock-hm").textContent = hm;
    document.getElementById("clock-hour-hand").setAttribute("transform", `rotate(${(hour % 12) * 30 + minute / 2 + second / 120})`);
    document.getElementById("clock-minute-hand").setAttribute("transform", `rotate(${minute * 6 + second / 10})`);
    headerClock.dateTime = now.toISOString();
  }
  lastClockSec = sec;
  document.getElementById("clock-seconds").textContent = sec;
  document.getElementById("clock-second-hand").setAttribute("transform", `rotate(${second * 6})`);
  headerClock.setAttribute("aria-label", `北京时间 ${time} UTC+8`);
}

async function init() {
  bindDialogs();
  bindForms();
  bindControls();
  if (typeof initWorkbench === "function") initWorkbench();
  window.Briefings?.init();
  if (typeof initIndexMonitor === "function") initIndexMonitor();
  document.querySelectorAll("[data-instrument-target]").forEach(title => title.after(instrumentBriefNode(title.dataset.instrumentTarget)));
  const positionForm = document.getElementById("position-form");
  positionForm.addEventListener("input", positionFormBrief);
  positionForm.addEventListener("change", positionFormBrief);
  positionForm.addEventListener("input", syncPositionWhitelist);
  positionForm.addEventListener("change", syncPositionWhitelist);
  document.getElementById("manual-watch-select").addEventListener("change", event => briefAfterTitle("manual-watch-select", event.target.value));
  updateClock();
  window.setInterval(updateClock, 1000);
  if (typeof restoreStartupMemory === "function") await restoreStartupMemory();
  if (!sharedBookId && document.documentElement.dataset.hostedUser) {
    const requested = new URLSearchParams(location.search).get('view');
    if (requested && [...document.querySelectorAll('.view')].some(node => node.dataset.view === requested)) {
      setView(requested, {refresh:false});
    }
  }
  loadCompanyBriefs();
  refreshInstrumentEarnings();
  refreshDashboard();
  refreshAssets();
  refreshNews();
  refreshMarketMood();
  if (state.currentView === "research") refreshResearch({silent:true});
  if (state.currentView === "backtest") window.refreshBacktest?.();
  if (state.currentView === "social") refreshSocial({silent:true});
  if (state.currentView === "settings") refreshFeatureHealth();
  if (["overview", "indices"].includes(state.currentView) && typeof refreshIndices === "function") refreshIndices();
  window.setInterval(() => {
    if (document.visibilityState === "visible") refreshInstrumentEarnings();
  }, 60000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") return;
    refreshInstrumentEarnings();
    if (Date.now() - (state.fullDashboardAt || 0) < 10000) return;
    headerStatus.resuming = true;
    renderHeaderStatus();
    refreshDashboard({silent:true});
    if (["overview", "signals", "feed", "movements"].includes(state.currentView)) refreshNews();
    if (["overview", "assets"].includes(state.currentView)) refreshAssets({silent:true});
    if (["overview", "indices"].includes(state.currentView)) refreshIndices({silent:true});
    if (state.currentView === "research") refreshResearch({silent:true});
    if (state.currentView === "social") refreshSocial({silent:true});
  });
  window.setInterval(() => {
    if (document.visibilityState === "visible" && ["overview", "signals", "feed", "movements", "alerts"].includes(state.currentView)) refreshNews({ silent: true });
  }, NEWS_UI_POLL_MS);
  window.setInterval(() => {
    if (document.visibilityState === "visible" && !state.scanPoller) refreshDashboard({ silent: true });
    if (document.visibilityState === "visible") refreshMarketMood();
    if (document.visibilityState === "visible" && ["overview", "indices"].includes(state.currentView) && typeof refreshIndices === "function") refreshIndices({silent: true});
  }, 15_000);
  window.setInterval(() => {
    if (document.visibilityState === "visible" && ["overview", "assets"].includes(state.currentView) && !state.assetPoller) refreshAssets({ silent: true });
  }, ASSET_UI_POLL_MS);
  state.koreaStockPoller = window.setInterval(() => {
    if (document.visibilityState === "visible" && state.currentView === "korea-stocks") {
      refreshKoreaStocks({ silent: true });
    }
  }, KOREA_STOCK_UI_POLL_MS);
}

document.addEventListener("DOMContentLoaded", init);
