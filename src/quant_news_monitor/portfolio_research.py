"""Automatic quantitative inputs and on-demand research in the existing research ledger."""
from __future__ import annotations

import copy
import json
import math
import re
import threading
import uuid
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen

from .security_master import catalog, normalize, cached_identity, preferred_name
from .market_sessions import CalendarUnavailable, SessionCalendar
from .company_financials import FINANCIAL_FIELDS, supplement_company_financials

_PERFORMANCE_CALENDAR = SessionCalendar()

METRIC_COLUMNS = ["name", "description", "sector", "industry", "market_cap_basic", "price_earnings_ttm", "dividends_yield_current", "debt_to_equity_fq", "net_income_ttm", "earnings_release_next_date", "earnings_per_share_forecast_next_fq",
                  "price_book_fq", "price_sales_current", "return_on_equity", "net_margin_ttm", "total_revenue_yoy_growth_ttm", "free_cash_flow_margin_ttm", "currency", "type", "typespecs", "is_primary", "dividend_payout_ratio_ttm"]


def fetch_consensus(target):
    market, symbol = normalize_target(target)
    if market != "US":
        raise ValueError("自动年度一致预期目前覆盖美股，其他市场不套用美股数据")
    request = Request(f"https://api.nasdaq.com/api/analyst/{symbol}/earnings-forecast", headers={
        "User-Agent": "Mozilla/5.0", "Accept": "application/json", "Origin": "https://www.nasdaq.com"})
    with urlopen(request, timeout=8) as response:
        body = response.read(100001)
    if len(body) > 100000:
        raise ValueError("一致预期响应过大")
    payload = json.loads(body)
    data = payload.get("data") if isinstance(payload, dict) else None
    annual = data.get("yearlyForecast") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or str(data.get("symbol", "")).upper() != symbol
            or not isinstance(annual, dict) or not isinstance(annual.get("rows"), list)
            or not 1 <= len(annual["rows"]) <= 8
            or not all(isinstance(r, dict) for r in annual["rows"])):
        raise ValueError("未取得匹配标的的年度一致预期，保留旧快照")
    def valid_row(row):
        value = row.get("consensusEPSForecast")
        if isinstance(value, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", value.strip()):
            value = float(value)
        return (bool(re.fullmatch(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) 20\d{2}", str(row.get("fiscalEnd", ""))))
                and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value))
    if not any(valid_row(row) for row in annual["rows"]):
        raise ValueError("年度一致预期没有有效期间与EPS，保留旧快照")
    return {"target": target, "annual": annual, "observed_at": datetime.now(timezone.utc).isoformat(),
            "source": "Nasdaq", "source_url": f"https://www.nasdaq.com/market-activity/stocks/{symbol.lower()}/earnings"}


def normalize_target(value):
    parts = str(value).split(":", 1)
    if len(parts) != 2:
        raise ValueError("请输入市场:代码，例如 US:AAPL")
    return normalize(*parts)


def _peer_identities(market, symbol, directory=()):
    if market == "US":
        known = cached_identity(market, symbol) or {}
        listed = next((r for r in directory if r.get("symbol") == symbol and r.get("market", "US") == "US"), {})
        identity = {**known, **{k: v for k, v in listed.items() if v is not None and v != ""}, "symbol": symbol}
        if identity.get("exchange") in {"NASDAQ", "NYSE", "AMEX"}:
            return [identity]
        # Ask the provider to resolve an unknown listing; never choose an exchange
        # by guessing. fetch_peers validates returned ticker, name and currency.
        return [{"provider_ticker": exchange + ":" + symbol} for exchange in ("NASDAQ", "NYSE", "AMEX")]
    exchange = {"CN": {"SS": "SSE", "SZ": "SZSE", "BJ": "BSE"}.get(symbol[-2:]), "HK": "HKEX", "KR": "KRX"}.get(market)
    if not exchange:
        return []
    code = str(int(symbol.split(".")[0])) if market == "HK" else symbol.split(".")[0]
    return [{"provider_ticker": exchange + ":" + code}]


def _company_exclusion(target, known=None):
    market, symbol = normalize_target(target)
    identity = {**(known or {}), **(cached_identity(market, symbol) or {})}
    kind = str(identity.get("asset_type", "")).lower()
    if market == "FUND" or kind in {"etf", "etn", "fund", "leveraged_etf", "inverse_etf", "reverse_repo"} or (market == "CN" and (symbol == "204007.SS" or symbol.startswith(("15", "180", "50", "51", "52", "56", "58")))):
        return "该标的是基金或逆回购，不适用普通公司同行排名；可在 ETF 研究或持仓分析中查看。"
    return None


def _merge_company_metrics(previous, fresh):
    """Keep dated source facts when a later scanner response omits a field."""
    result = dict(fresh)
    financial_pair = set(FINANCIAL_FIELDS)
    failed_supplement = (isinstance(fresh.get("financial_supplement"), dict)
                         and fresh["financial_supplement"].get("status") == "unavailable"
                         and previous.get("financial_supplement"))
    keep_supplement = (not fresh.get("financial_supplement") and previous.get("financial_supplement")
                       and any(fresh.get(field) is None for field in financial_pair))
    fields = ("market_cap", "pe", "dividend_yield", "payout_ratio", "leverage", "net_income",
              "pb", "ps", "roe", "net_margin", "revenue_growth", "fcf_margin")
    for field in fields:
        # A supplemented cohort deliberately replaces both growth/margin bases,
        # including explicit gaps. Do not fill those gaps with old TTM values.
        old = previous.get(field)
        if fresh.get("financial_supplement") and field in financial_pair:
            if failed_supplement and isinstance(old, dict) and old.get("date_kind") == "financial_statement":
                result[field] = copy.deepcopy(old)
            continue
        if keep_supplement and field in financial_pair:
            result[field] = copy.deepcopy(old)
        elif result.get(field) is None and isinstance(old, dict) and isinstance(old.get("value"), (int, float)) and not isinstance(old.get("value"), bool) and math.isfinite(old["value"]):
            result[field] = copy.deepcopy(old)
        else:
            continue
        if isinstance(result.get(field), dict):
            result[field].setdefault("source", previous.get("source"))
            result[field].setdefault("source_url", previous.get("source_url"))
    if keep_supplement:
        result["financial_supplement"] = copy.deepcopy(previous["financial_supplement"])
    elif failed_supplement and any(result.get(field) for field in financial_pair):
        result["financial_supplement"] = {**fresh["financial_supplement"],
                                          "retained_snapshot": copy.deepcopy(previous["financial_supplement"].get("retained_snapshot") or previous["financial_supplement"])}
    return result


def _verify_history_session_gaps(history, market, *, now=None):
    """Identify long calendar closures without accepting missing trading days."""
    now = now or datetime.now(timezone.utc)
    days = set()
    for point in history.get("points", []):
        if not isinstance(point, dict):
            continue
        value = point.get("close")
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
            continue
        try:
            day = date.fromisoformat(str(point.get("time") or point.get("datetime") or point.get("date"))[:10])
        except ValueError:
            continue
        if day <= now.date():
            days.add(day)
    dates = sorted(days)
    gaps, sources = [], set()
    for previous, current in zip(dates, dates[1:]):
        if (current - previous).days <= 7:
            continue
        try:
            session = _PERFORMANCE_CALENDAR.session(market, current)
            before = _PERFORMANCE_CALENDAR.previous(market, current)
        except (CalendarUnavailable, ValueError):
            continue
        if session is not None and session.close <= now and before.date == previous:
            gaps.append(previous.isoformat() + "/" + current.isoformat())
            sources.add(session.source)
    return {**history, "verified_session_gaps": gaps,
            "verified_session_gap_source": " / ".join(sorted(sources))}


def fetch_performance_history(target, year, *, now=None, recent=False):
    """A selected calendar year plus its entry close, preserving provider adjustment."""
    now = now or datetime.now(timezone.utc)
    market, symbol = normalize_target(target)
    if not isinstance(year, int) or isinstance(year, bool) or not 2000 <= year <= now.year:
        raise ValueError("年份须在2000年至当前年之间")
    if market == "CN" and symbol == "204007.SS":
        # The quoted rate is not a security price or earned interest. The model
        # holds current repo principal constant; do not manufacture price bars.
        return {"points": [], "currency": "CNY", "valuation_kind": "repo_principal",
                "source": "GC007 逆回购本金（不计未确认利息）",
                "source_url": "https://www.sse.com.cn/assortment/bonds/repo/repoinfo/basic/index.shtml?BOND_CODE=204007",
                "observed_at": now.isoformat(), "year": year}
    start = now - timedelta(days=270) if recent else datetime(year - 1, 12, 15, tzinfo=timezone.utc)
    end = min(datetime(year + 1, 1, 1, tzinfo=timezone.utc), now + timedelta(days=1))
    from .portfolio_chart import _request_json, YAHOO_CHART_ENDPOINT
    if market == "FUND":
        # The fund adapter exposes recent confirmed NAV, not an invented backfilled series.
        from .portfolio_chart import fetch_portfolio_chart
        chart = fetch_portfolio_chart(market, symbol, "1y", mode="daily", timeout_seconds=10)
        points = [{"time": row.get("datetime") or row.get("date"), "close": row["close"],
                   "adjusted_close": row.get("adjusted_close")} for row in chart.get("candles", [])]
        return {"points": points, "currency": chart.get("currency"), "source": chart.get("source"),
                "source_url": chart.get("source_url"), "observed_at": now.isoformat(), "year": year}
    url = YAHOO_CHART_ENDPOINT + "/" + urllib.parse.quote(symbol, safe="") + "?" + urllib.parse.urlencode({
        "interval": "1d", "period1": int(start.timestamp()), "period2": int(end.timestamp()),
        "events": "div,splits", "includePrePost": "false"})
    payload = _request_json(url, timeout_seconds=10)
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise ValueError(str(chart["error"].get("description") or "年度行情暂不可用"))
    result = (chart.get("result") or [None])[0]
    if not isinstance(result, dict):
        raise ValueError("没有取得所选年度行情")
    meta = result.get("meta") or {}
    currency = {"US":"USD", "CN":"CNY", "HK":"HKD", "KR":"KRW"}.get(market)
    if str(meta.get("symbol", "")).upper() != symbol or meta.get("currency") != currency or meta.get("dataGranularity") != "1d":
        raise ValueError("年度行情的证券、币种或周期与请求不一致")
    zone = ZoneInfo({"US":"America/New_York", "CN":"Asia/Shanghai", "HK":"Asia/Hong_Kong", "KR":"Asia/Seoul"}[market])
    local_now = now.astimezone(zone)
    quote_stamp = meta.get("regularMarketTime")
    quote_time = datetime.fromtimestamp(quote_stamp, timezone.utc).astimezone(zone) if isinstance(quote_stamp, (int, float)) and not isinstance(quote_stamp, bool) and math.isfinite(quote_stamp) and 0 < quote_stamp <= now.timestamp() else None
    completed = None
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quote.get("close") or []
    adjusted = ((((result.get("indicators") or {}).get("adjclose") or [{}])[0]).get("adjclose") or [])
    points = []
    for index, stamp in enumerate(result.get("timestamp") or []):
        if not isinstance(stamp, (int, float)) or isinstance(stamp, bool) or not math.isfinite(stamp):
            continue
        when = datetime.fromtimestamp(stamp, timezone.utc).astimezone(zone)
        if not start.date() <= when.date() <= local_now.date() or when.year > year:
            continue
        if when.date() == local_now.date():
            if completed is None:
                try:
                    session = _PERFORMANCE_CALENDAR.session(market, local_now.date())
                    completed = (session is not None and now >= session.close + timedelta(minutes=15)
                                 and quote_time is not None and quote_time.date() == local_now.date()
                                 and quote_time >= session.close)
                except CalendarUnavailable:
                    completed = False
            if not completed:
                continue
        close = closes[index] if index < len(closes) else None
        adjusted_close = adjusted[index] if index < len(adjusted) else None
        valid = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
        if not valid(close):
            continue
        points.append({"time": when.date().isoformat(), "close": close,
                       "adjusted_close": adjusted_close if valid(adjusted_close) else None})
    if not points:
        raise ValueError("没有已完成且有效的年度日线")
    splits = [datetime.fromtimestamp(event["date"], timezone.utc).astimezone(zone).date().isoformat()
              for event in ((result.get("events") or {}).get("splits") or {}).values()
              if isinstance(event.get("date"), (int, float))]
    return {"points": points, "currency": currency, "source": "Yahoo Finance · 来源复权收盘", "splits": splits,
            "source_url": "https://finance.yahoo.com/quote/" + urllib.parse.quote(symbol, safe="") + "/history/",
            "observed_at": now.isoformat(), "source_quote_at": quote_time.isoformat() if quote_time else None, "year": year}


def sample_attention(posts, target, now):
    """Observed share of a disclosed sample, not platform-wide popularity."""
    cutoff = datetime.fromisoformat(now) - timedelta(days=1)
    groups, seen, matched = {}, set(), set()
    for post in posts:
        published = post.get("published_at") or post.get("as_of")
        try:
            when = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
            if when.tzinfo is None or not cutoff <= when <= datetime.fromisoformat(now):
                continue
        except (ValueError, TypeError):
            continue
        platform = post.get("platform") or "新闻"
        platform = {"xiaohongshu": "小红书", "douyin": "抖音", "x": "X", "threads": "Threads"}.get(platform, platform)
        fingerprint = (platform, re.sub(r"\s+", "", str(post.get("title") or post.get("excerpt") or post.get("url") or post.get("id") or "")).casefold())
        if not fingerprint[1]:
            continue
        row = groups.setdefault(platform, {"target": target, "platform": platform, "date": now[:10], "count": 0, "total": 0,
            "source": "STock 已入库公开样本", "source_url": post.get("url"), "coverage": "近24小时已入库新闻/社交各最近200条中的去重样本，非全平台热度", "observed_at": now})
        if fingerprint not in seen:
            row["total"] += 1
            seen.add(fingerprint)
        if fingerprint not in matched and (post.get("target") == target or target in post.get("targets", []) or f"{post.get('market')}:{post.get('symbol')}" == target):
            row["count"] += 1
            matched.add(fingerprint)
    return list(groups.values())


def news_events(posts, target, now):
    result = []
    start = datetime.fromisoformat(now)
    for post in posts:
        targets = set(post.get("targets", [])) | {post.get("target")}
        targets.update(a.get("target") for a in post.get("assessments", []))
        if post.get("market") and post.get("symbol"):
            targets.add(f"{post['market']}:{post['symbol']}")
        targets.discard(None)
        if targets != {target} or not str(post.get("url", "")).startswith("https://"):
            continue
        try:
            published = datetime.fromisoformat(str(post.get("published_at") or post.get("as_of")).replace("Z", "+00:00"))
            observed = datetime.fromisoformat(str(post.get("observed_at") or post.get("collected_at")).replace("Z", "+00:00"))
            published = published.replace(tzinfo=timezone.utc) if published.tzinfo is None else published
            observed = observed.replace(tzinfo=timezone.utc) if observed.tzinfo is None else observed
            if not start-timedelta(days=30) <= published <= start or observed > start:
                continue
        except (ValueError, TypeError):
            continue
        text = str(post.get("title", "")) + " " + str(post.get("summary", ""))
        for sentence in re.split(r"[。！？!?;；\n]", text):
            if not re.search(r"会议|峰会|财报|发布|政策|conference|summit|earnings|launch", sentence, re.I) or re.search(r"取消|延期|推迟|未定|否认|cancel|postpon|denied|not scheduled", sentence, re.I):
                continue
            for match in re.finditer(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})日?", sentence):
                try:
                    date = datetime(*map(int, match.groups()), tzinfo=timezone.utc)
                except ValueError:
                    continue
                if start.date() <= date.date() <= (start + timedelta(days=14)).date():
                    result.append({"target": target, "title": post.get("title"), "date": date.date().isoformat(), "status": "estimated",
                        "source": "新闻日期线索，待核对最终公告", "source_url": post.get("url"), "observed_at": observed.isoformat(),
                        "published_at": published.isoformat(), "type": "news_lead", "event_id": "news:"+post["url"]+"|"+date.date().isoformat()})
    return list({event_key(e): e for e in result}.values())


def event_key(event):
    return json.dumps([event.get("target"), event.get("event_id") or "", "" if event.get("event_id") else event.get("title"),
                       "" if event.get("event_id") else event.get("source_url") or ""], ensure_ascii=False, separators=(",", ":"))


def remember_events(events, previous):
    old = {event_key(e): e for e in previous}
    for event in events:
        prior = old.get(event_key(event), {})
        event["first_observed_at"] = (prior.get("first_observed_at") or prior.get("observed_at")) if prior and prior.get("date") == event.get("date") and prior.get("status") == event.get("status") else event.get("observed_at")
    return events


def fetch_peers(identities, market="US", industry=None):
    regions = {"US": "america", "CN": "china", "HK": "hongkong", "KR": "korea"}
    currencies = {"US": "USD", "CN": "CNY", "HK": "HKD", "KR": "KRW"}
    if market not in regions:
        return []
    tickers = [row.get("provider_ticker") or row["exchange"] + ":" + row["symbol"] for row in identities if row.get("exchange") or row.get("provider_ticker")]
    if not tickers and not industry:
        return []
    body = {"symbols": {"tickers": tickers, "query": {"types": []}}, "columns": METRIC_COLUMNS}
    if industry:
        body = {"filter": [{"left": "industry", "operation": "equal", "right": industry}, {"left": "type", "operation": "equal", "right": "stock"},
                           {"left": "typespecs", "operation": "has", "right": ["common"]}, {"left": "is_primary", "operation": "equal", "right": True}],
                "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"}, "range": [0, 16], "columns": METRIC_COLUMNS}
    body['options'] = {'lang': 'zh' if market == 'CN' else 'en'}
    request = Request(f"https://scanner.tradingview.com/{regions[market]}/scan", data=json.dumps(body).encode(), headers={
        "User-Agent": "Mozilla/5.0", "Content-Type": "application/json", "Origin": "https://www.tradingview.com"})
    with urlopen(request, timeout=8) as response:
        data = response.read(200001)
    if len(data) > 200000:
        raise ValueError("同行响应过大")
    payload = json.loads(data)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("同行来源响应无效")
    now = datetime.now(timezone.utc).isoformat()
    hk_names = {}
    if market == 'HK' and payload['data']:
        from .market_scanner import _hk_company_names
        hk_names = _hk_company_names(int(datetime.now(timezone.utc).timestamp()) // 86400, 8)
    result = []
    for row in payload.get("data", []):
        if not isinstance(row, dict) or not isinstance(row.get("s"), str) or ":" not in row["s"] or not isinstance(row.get("d"), list):
            continue
        if (not industry and row.get("s") not in tickers) or len(row["d"]) != len(METRIC_COLUMNS):
            continue
        fields = dict(zip(METRIC_COLUMNS, row["d"]))
        if fields["currency"] != currencies[market]:
            continue
        common = fields["type"] == "stock" and isinstance(fields["typespecs"], list) and "common" in fields["typespecs"]
        if industry and (not common or fields["is_primary"] is not True):
            continue
        exchange, symbol = row["s"].split(":", 1)
        if fields["name"] != symbol or (industry and fields["industry"] != industry):
            continue
        if market == "CN":
            if exchange not in {"SSE", "SZSE", "BSE"}:
                continue
            symbol += {"SSE": ".SS", "SZSE": ".SZ", "BSE": ".BJ"}[exchange]
        elif market == "HK" and exchange != "HKEX" or market == "KR" and exchange != "KRX":
            continue
        try:
            _, symbol = normalize(market, symbol)
        except ValueError:
            continue
        known = cached_identity(market, symbol) or {}
        noncompany = _company_exclusion(market + ":" + symbol, known)
        if industry and noncompany:
            continue
        name = preferred_name(market, hk_names.get(str(int(symbol.split('.')[0]))) if market == 'HK' else None,
                              fields['description'], known.get('name'))
        item = {"target": market + ":" + symbol, "symbol": symbol, "market": market, "name": name,
                "sector": fields["sector"], "industry": fields["industry"], "currency": fields["currency"],
                "asset_type": "reverse_repo" if symbol == "204007.SS" and market == "CN" else "fund" if noncompany or fields["type"] == "fund" else "stock" if common else "other", "source": "TradingView", "observed_at": now,
                "source_url": "https://www.tradingview.com/symbols/" + row["s"].replace(":", "-") + "/financials-overview/"}
        for dest, source, basis, currency in [
            ("market_cap", "market_cap_basic", "来源当前总市值", currencies[market]),
            ("pe", "price_earnings_ttm", "来源TTM市盈率", "ratio"),
            ("dividend_yield", "dividends_yield_current", "来源当前股息率(%)，非派息率", "percent"),
            ("payout_ratio", "dividend_payout_ratio_ttm", "来源TTM派息率(%)：已宣告每股股息/同期EPS，含特别股息", "percent"),
            ("leverage", "debt_to_equity_fq", "来源最近季度债务/权益", "ratio"),
            ("net_income", "net_income_ttm", "来源TTM净利润，报告币种未核验", "unverified"),
            ("pb", "price_book_fq", "来源最近季度市净率", "ratio"),
            ("ps", "price_sales_current", "来源当前市销率", "ratio"),
            ("roe", "return_on_equity", "来源最新ROE(%)", "percent"),
            ("net_margin", "net_margin_ttm", "来源TTM净利率(%)", "percent"),
            ("revenue_growth", "total_revenue_yoy_growth_ttm", "来源TTM收入同比增长(%)", "percent"),
            ("fcf_margin", "free_cash_flow_margin_ttm", "来源TTM自由现金流率(%)", "percent"),
        ]:
            value = fields[source]
            item[dest] = {"value": value, "basis": basis, "currency": currency, "as_of": now, "date_kind": "provider_snapshot", "provider_field": source} if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None
        result.append(item)
        stamp = fields.get("earnings_release_next_date")
        if isinstance(stamp, (int, float)) and math.isfinite(stamp) and 0 < stamp < 4102444800:
            item["earnings_date"] = datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()
            value = fields.get("earnings_per_share_forecast_next_fq")
            item["eps_forecast"] = value if isinstance(value, (int, float)) and math.isfinite(value) else None
            item["eps_basis"] = "下一财季EPS，具体财季及会计口径未取得"
    return result


class PortfolioResearch:
    def __init__(self, app, portfolio_id="default"):
        self.app, self.ledger = app, app.research_ledger
        self.portfolio_id = portfolio_id
        self.lock = threading.RLock()
        self.busy, self.thread, self.error = False, None, None
        self.performance_busy, self.performance_thread = False, None
        self._daily_targets = {}
        self._performance_targets = None
        self._performance_signature = None
        rows = self.ledger.inputs(self.kind("portfolio_research"), limit=1)["items"]
        self.data = rows[0]["payload"] if rows else {"histories": {}, "events": [], "peers": [], "posts": [], "attention": [], "errors": []}
        statuses = self.ledger.inputs(self.kind("portfolio_company_status"), limit=1)["items"]
        self.company_status = copy.deepcopy(statuses[0]["payload"] if statuses else self.data.get("company_status", {}))
        for row in self.company_status.values():
            if row.get("state") in {"refreshing", "queued"}:
                row.update(state="error", attempted_at=None, error="上次采集中断，将自动重试")
        self._company_queue, self._company_worker_running, self._closing = [], False, False
        self.collecting_target = None
        performance = self.ledger.inputs(self.kind("portfolio_performance"), limit=1)["items"]
        self.performance = performance[0]["payload"] if performance else {"histories": {}, "errors": []}
        self.performances = {self.performance["year"]: self.performance} if "year" in self.performance else {}
        analysis = self.ledger.inputs(self.kind("portfolio_analysis_inputs"), limit=1)["items"]
        self.analysis = analysis[0]["payload"] if analysis else {}

    def kind(self, name):
        return name if self.portfolio_id == "default" else name + ":" + self.portfolio_id

    def snapshot(self, year=None, *, target=None):
        current_targets = self._current_targets()
        current_signature = self._current_signature()
        with self.lock:
            data = copy.deepcopy(self.data)
            data.update(busy=self.busy, error=self.error)
            performance = self.performance if year is None or self.performance.get("year") == year else self.performances.get(year, {"year": year, "histories": {}, "errors": []})
            data["performance"] = {**copy.deepcopy({key: value for key, value in performance.items()
                                                     if not key.startswith("daily_")}), "busy": self.performance_busy}
            data["performance"].update(current_targets=current_targets,
                                       stale=sorted(performance.get("targets", [])) != current_targets
                                       or performance.get("input_signature", current_signature) != current_signature)
            data["performance"]["histories"] = {key: row for key, row in data["performance"].get("histories", {}).items()
                                                if key in current_targets}
            for field in ("histories", "funds"):
                for history_target, row in self.analysis.get(field, {}).items():
                    old = data.setdefault(field, {}).get(history_target, {})
                    if (row.get("observed_at") or row.get("as_of") or "") >= (old.get("observed_at") or old.get("as_of") or ""):
                        data[field][history_target] = copy.deepcopy(row)
            data["histories"] = {identifier: _verify_history_session_gaps(history, identifier.split(":", 1)[0])
                                 for identifier, history in data.get("histories", {}).items()}
            data["analysis_updated_at"] = self.analysis.get("observed_at")
            data["analysis_errors"] = list(self.analysis.get("errors", []))
            data["requested_target"] = self.company_target(target)
            data["collecting_target"] = self.collecting_target
            data["company_status"] = copy.deepcopy(self.company_status)
        # Imported disclosures are independently versioned. Read them immediately
        # for the current book instead of waiting for another price-history fetch.
        if current_targets:
            from .etf_research import latest_holdings
            saved_funds = latest_holdings(self.ledger)["payload"]["funds"]
            funds = data.setdefault("funds", {})
            for identifier in current_targets:
                market, symbol = identifier.split(":", 1)
                aliases = [identifier, symbol, *([symbol.split(".")[0]] if market in {"CN", "FUND"} else [])]
                candidates = [saved_funds[key] for key in aliases if key in saved_funds]
                if not candidates:
                    continue
                date = lambda row: row.get("as_of") or row.get("holdings_date") or ""
                latest = max(candidates, key=date)
                previous = max((funds[key] for key in aliases if key in funds), key=date, default={})
                if date(latest) and date(latest) >= date(previous):
                    funds[identifier] = copy.deepcopy(latest)
        data["portfolio_id"] = self.portfolio_id
        data["imports"] = [r["payload"] for r in self.ledger.inputs(self.kind("portfolio_research_import"), limit=50)["items"]]
        data["records"] = [r["payload"] for r in self.ledger.inputs(self.kind("portfolio_event_record"), limit=200)["items"]]
        sampler = getattr(getattr(self.app, "social_monitor", None), "attention_sampler", None)
        if sampler and data["requested_target"]:
            live = sampler.snapshot(data["requested_target"])
            platforms = {r["platform"] for r in live["rows"]}
            data["attention"] = [r for r in data.get("attention", []) if r.get("platform") not in platforms] + live.pop("rows")
            data["attention_sampling"] = live
        return data

    def company_target(self, target=None):
        if target is not None:
            return ":".join(normalize_target(target))
        from .portfolio_book import get_portfolio
        store = getattr(self.app, "config_store", None)
        positions = get_portfolio(store.read(), self.portfolio_id).get("positions", []) if store else []
        held = {":".join(normalize(row["market"], row["symbol"])) for row in positions}
        if self.data.get("target") in held:
            return self.data["target"]
        for row in positions:
            key = ":".join(normalize(row["market"], row["symbol"]))
            if not _company_exclusion(key, row):
                return key
        return None

    def ensure_company(self, target=None, *, now=None):
        target = self.company_target(target)
        if target is None:
            return False
        now = now or datetime.now(timezone.utc)
        with self.lock:
            if self._closing or target == self.collecting_target or target in self._company_queue:
                return False
            reason = _company_exclusion(target, next((r for r in self.data.get("peers", []) if r["target"] == target), None))
            if reason:
                self.company_status[target] = {"state": "unsupported", "error": reason, "peer_count": 0}
                return False
            previous = self.company_status.get(target, {})
            stamp = previous.get("attempted_at") if previous.get("state") == "error" else previous.get("observed_at")
            try:
                age = (now - datetime.fromisoformat(stamp or "")).total_seconds()
            except (TypeError, ValueError):
                age = float("inf")
            interval = 300 if previous.get("state") == "error" else 21600
            rows = self.data.get("peers", [])
            own = next((r for r in rows if r["target"] == target and r.get("asset_type") == "stock" and r.get("industry")), None)
            cached = own is not None and (previous.get("peer_count") == 0 or any(
                r["target"] != target and r.get("asset_type") == "stock" and r.get("industry") == own["industry"] and r.get("market") == own.get("market") for r in rows))
            # A numerically complete legacy scanner snapshot still lacks dated
            # statements. Upgrade it once without waiting out the six-hour TTL.
            if cached and own.get("market") == "CN":
                supplement = own.get("financial_supplement")
                cached = isinstance(supplement, dict) and bool(supplement.get("status") or supplement.get("fields"))
            if 0 <= age < interval and (previous.get("state") == "error" or cached and previous.get("state") == "ready"):
                return False
        return self.refresh(target)

    def _remember_company_status(self, target, *, error=None, peer_count=0, unsupported=False, coverage_reason=None):
        now = datetime.now(timezone.utc).isoformat()
        with self.lock:
            previous = self.company_status.get(target, {})
            self.company_status[target] = {**previous, "state": "unsupported" if unsupported else "error" if error else "ready",
                                           "attempted_at": now, "error": error, "peer_count": peer_count, "coverage_reason": coverage_reason}
            if not error:
                self.company_status[target]["observed_at"] = now
            self.company_status = dict(sorted(self.company_status.items(), key=lambda item: item[1].get("attempted_at") or "")[-200:])
            self.ledger.observe(self.kind("portfolio_company_status"), "workspace", copy.deepcopy(self.company_status))

    def daily_snapshot(self, year, *, simulate=False):
        from .portfolio_book import get_portfolio
        from .portfolio_daily import daily_pnl, extra_targets, read_settlement

        book = get_portfolio(self.app.config_store.read(), self.portfolio_id)
        _, extra = extra_targets(book, year)
        with self.lock:
            self._daily_targets[year] = extra
            self.ensure_analysis(year)
            annual = self.performance if self.performance.get("year") == year else self.performances.get(year, {})
            busy = self.performance_busy
            histories = {**annual.get("daily_history", {}), **annual.get("histories", {})}
        snapshot = self.app.portfolio_monitor.snapshot(self.portfolio_id)
        statement = None if simulate else read_settlement(self.ledger.path.parent, self.portfolio_id, year)
        result = daily_pnl(book, histories, year, snapshot.get("fx_rates") or {},
                           simulate=simulate, statement=statement)
        if annual.get("daily_failed") or annual.get("errors"):
            result["notes"].append("部分行情未能更新，保留有日期的历史收盘记录")
        return {**result, "portfolio_id": self.portfolio_id, "busy": busy,
                "observed_at": annual.get("observed_at")}

    def ensure_analysis(self, year=None, *, now=None):
        """Fetch missing/stale inputs; quotes and quantities are recalculated locally by the view."""
        now = now or datetime.now(timezone.utc)
        year = now.year if year is None else year
        if not isinstance(year, int) or isinstance(year, bool) or not 2000 <= year <= now.year:
            raise ValueError("年份须在2000年至当前年之间")
        targets = self._current_targets()
        signature = self._current_signature()
        with self.lock:
            extra = self._daily_targets.get(year, [])
            if self._closing or not (targets or extra) or self.performance_busy:
                return False
            previous = self.performance if self.performance.get("year") == year else self.performances.get(year, {})
            try:
                age = (now - datetime.fromisoformat(previous.get("observed_at", ""))).total_seconds()
            except (TypeError, ValueError):
                age = float("inf")
            interval = 300 if previous.get("errors") or self.analysis.get("errors") or previous.get("daily_failed") else 1800
            if (previous.get("year") == year and sorted(previous.get("targets", [])) == targets
                    and (not extra or previous.get("daily_targets") == extra)
                    and previous.get("input_signature", signature) == signature
                    and 0 <= age < interval):
                return False
            return self.refresh_performance(year)

    def _current_targets(self):
        from .portfolio_book import get_portfolio
        store = getattr(self.app, "config_store", None)
        positions = get_portfolio(store.read(), self.portfolio_id).get("positions", []) if store else []
        return sorted({":".join(normalize(row["market"], row["symbol"])) for row in positions})

    @staticmethod
    def _input_signature(positions):
        # Names and product classifications affect which public adapters are used.
        # Quantities, prices and cash only affect calculations in the current view.
        return json.dumps(sorted((":".join(normalize(row["market"], row["symbol"])),
                                  str(row.get("asset_type") or ""), bool(row.get("is_etf")),
                                  str(row.get("name") or "")) for row in positions), ensure_ascii=False)

    def _current_signature(self):
        from .portfolio_book import get_portfolio
        store = getattr(self.app, "config_store", None)
        positions = get_portfolio(store.read(), self.portfolio_id).get("positions", []) if store else []
        return self._input_signature(positions)

    def refresh_performance(self, year):
        if not isinstance(year, int) or isinstance(year, bool) or not 2000 <= year <= datetime.now(timezone.utc).year:
            raise ValueError("年份须在2000年至当前年之间")
        with self.lock:
            if self._closing or self.performance_busy:
                return False
            self.performance_busy = True
            self._performance_targets = self._current_targets()
            self._performance_signature = self._current_signature()
            self.performance_thread = threading.Thread(target=self._collect_performance, args=(year,), daemon=True, name="portfolio-performance")
            self.performance_thread.start()
        return True

    def prepare_analysis_export(self, year):
        """Collect the selected year and the latest rolling window without changing saved research."""
        from .etf_research import latest_holdings
        from .etf_sources import ensure_etf_holdings
        from .portfolio_book import get_portfolio

        now = datetime.now(timezone.utc)
        if not isinstance(year, int) or isinstance(year, bool) or not 2000 <= year <= now.year:
            raise ValueError("年份须在2000年至当前年之间")
        account = get_portfolio(self.app.config_store.read(), self.portfolio_id)
        positions = {":".join(normalize(row["market"], row["symbol"])): row for row in account.get("positions", [])}
        targets = list(positions)
        if len(targets) > 60:
            raise ValueError("组合分析最多支持60个标的")
        with self.lock:
            annual = self.performance if self.performance.get("year") == year else self.performances.get(year, {})
            annual_cache = annual.get("histories", {})
            rolling_cache = {**self.data.get("histories", {}), **self.analysis.get("histories", {})}
            disclosure_cache = self.analysis.get("funds", {})
            product_cache = self.analysis.get("products", {})
            peers = self.data.get("peers", [])
        # The same background source cache feeds ETF pages and portfolio look-through.
        # It coalesces requests across books and keeps dated disclosures on failure.
        fund_reads = ensure_etf_holdings(self.ledger, list(positions.values()))
        saved_funds = latest_holdings(self.ledger)["payload"]["funds"]
        funds = {target: saved_funds.get(target) or saved_funds.get(row["symbol"])
                 or (saved_funds.get(row["symbol"].split(".")[0]) if row["market"] in {"CN", "FUND"} else None)
                 for target, row in positions.items()}

        def collect(target):
            def read(request_year, cached, *, recent=False):
                try:
                    return fetch_performance_history(target, request_year, now=now, recent=recent), None
                except (OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError) as exc:
                    old = cached.get(target)
                    return old, f"{target}：{exc}" + ("，本轮沿用上次可用记录" if old else "")

            annual, annual_error = read(year, annual_cache)
            tail = (annual or {}).get("points", [])[-160:]
            if year == now.year and not annual_error and len(tail) >= 121 and all(row.get("adjusted_close") for row in tail):
                short, short_error = {**annual, "points": tail}, None
            else:
                short, short_error = read(now.year, rolling_cache, recent=True)
            position = positions[target]
            source = fund_reads.get(position["symbol"], {})
            is_fund = position["symbol"] in fund_reads
            product = (source.get("product") or product_cache.get(target, {})) if is_fund else {}
            disclosure = (funds[target] or source.get("fund") or disclosure_cache.get(target)) if is_fund else None
            warnings = source.get("warnings", [])
            disclosure_error = f"{target}：" + "；".join(warnings) if warnings else None
            if disclosure_error and (disclosure or {}).get("holdings"):
                disclosure_error += "，本轮沿用上次可用记录"
            return annual, annual_error, short, short_error, product, disclosure, disclosure_error

        observed = now.isoformat()
        performance = {"year": year, "observed_at": observed, "targets": targets,
                       "input_signature": self._input_signature(positions.values()), "histories": {}, "errors": []}
        histories, errors, products, disclosures = {}, [], {}, {}
        with ThreadPoolExecutor(max_workers=4) as executor:
            for target, (annual, annual_error, short, short_error, product, disclosure, disclosure_error) in zip(targets, executor.map(collect, targets)):
                if annual:
                    performance["histories"][target] = annual
                if annual_error:
                    performance["errors"].append(annual_error)
                histories[target] = short or {"points": []}
                if short_error:
                    errors.append(short_error)
                if disclosure_error:
                    errors.append(disclosure_error)
                if product:
                    products[target] = product
                if disclosure:
                    disclosures[target] = disclosure
        imports = self.ledger.inputs(self.kind("portfolio_research_import"), limit=50)["items"]
        return {"portfolio_id": self.portfolio_id, "performance": performance, "histories": histories,
                "observed_at": observed, "errors": errors, "peers": [*peers, *(peer for row in imports for peer in row["payload"].get("peers", []))],
                "funds": disclosures, "products": products}

    def _collect_performance(self, year):
        started_targets = self._performance_targets
        started_signature = self._performance_signature
        try:
            collected = self.prepare_analysis_export(year)
            result = collected.pop("performance")
            with self.lock:
                extra = self._daily_targets.get(year, [])
                previous = self.performances.get(year, {}).get("daily_history", {})
            if extra:
                # Cleared positions and the benchmark must not enter the current-weight simulation.
                result.update(daily_targets=extra, daily_history={})
                with ThreadPoolExecutor(max_workers=4) as executor:
                    requests = {executor.submit(fetch_performance_history, target, year): target for target in extra}
                    for future in as_completed(requests):
                        target = requests[future]
                        try:
                            result["daily_history"][target] = future.result()
                        except (OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError):
                            result["daily_failed"] = True
                            if target in previous:
                                result["daily_history"][target] = previous[target]
            inputs = {key: collected[key] for key in ("histories", "funds", "products", "observed_at", "errors")}
            self.ledger.observe(self.kind("portfolio_performance"), str(year), result)
            self.ledger.observe(self.kind("portfolio_analysis_inputs"), "workspace", inputs)
            with self.lock:
                self.performance = result
                self.performances[year] = result
                self.analysis = inputs
        except Exception as exc:
            with self.lock:
                previous = self.performances.get(year, {})
                self.performance = {**previous, "year": year, "histories": previous.get("histories", {}),
                                    "daily_targets": self._daily_targets.get(year, []),
                                    "errors": [str(exc)], "observed_at": datetime.now(timezone.utc).isoformat()}
                self.performances[year] = self.performance
        finally:
            with self.lock:
                self.performance_busy = False
                self._performance_targets = None
                self._performance_signature = None
                closing = self._closing
            # A save can change membership while an older collection is in flight.
            # Finish that request, then collect the current book without a second click.
            if not closing and started_targets is not None:
                try:
                    current = self._current_targets()
                    signature = self._current_signature()
                except ValueError:  # The entire book was removed while collecting.
                    current = []
                if current and (current != started_targets or signature != started_signature):
                    self.ensure_analysis(year)

    def refresh(self, target):
        market, symbol = normalize_target(target)
        target = market + ":" + symbol
        with self.lock:
            if self._closing or target == self.collecting_target or target in self._company_queue:
                return False
            reason = _company_exclusion(target, next((r for r in self.data.get("peers", []) if r["target"] == target), None))
            if reason:
                self._remember_company_status(target, error=reason, unsupported=True)
                return False
            if len(self._company_queue) >= 60:
                raise ValueError("研究更新队列已满，请稍后重试")
            self._company_queue.append(target)
            self.company_status[target] = {**self.company_status.get(target, {}), "state": "queued", "error": None}
            self.busy, self.error = True, None
            if not self._company_worker_running:
                self._company_worker_running = True
                self.thread = threading.Thread(target=self._run_company_queue, daemon=True, name="portfolio-research")
                self.thread.start()
        return True

    def _run_company_queue(self):
        while True:
            with self.lock:
                if not self._company_queue or self._closing:
                    self._company_worker_running = self.busy = False
                    self.collecting_target = None
                    return
                target = self._company_queue.pop(0)
                self.collecting_target = target
                self.company_status[target].update(state="refreshing", attempted_at=datetime.now(timezone.utc).isoformat())
            try:
                self._collect(target)
            except Exception as exc:
                self._remember_company_status(target, error=str(exc))

    def _collect(self, target):
        try:
            now = datetime.now(timezone.utc).isoformat()
            raw = self.app.config_store.read()
            from .portfolio_book import get_portfolio
            account = get_portfolio(raw, self.portfolio_id)
            positions = account.get("positions", [])
            benchmark = account.get("benchmark") or {"US":"US:SPY", "CN":"CN:510300.SS", "HK":"HK:2800.HK", "KR":"KR:069500.KS"}.get(target.split(":")[0], "US:SPY")
            targets = list(dict.fromkeys([target] + [":".join(normalize(r["market"], r["symbol"])) for r in positions]))
            if len(targets) > 60:
                raise ValueError("单次组合历史分析最多60个标的；当前持仓超过上限，未截断组合结果")
            errors, company_errors = [], []
            try:
                directory = self.app.earnings_calendar.query(days="all", scope="all", include_unknown=True, limit=10000)
            except (ValueError, OSError, RuntimeError) as exc:
                directory = {"items": [], "runtime": {}}
                errors.append("财报日历未更新：" + str(exc))
            rows = directory["items"] or catalog()
            unsupported, coverage_reason = False, None
            try:
                market, symbol = target.split(":", 1)
                metrics = fetch_peers(_peer_identities(market, symbol, rows), market)
                primary = next((r for r in metrics if r.get("target") == target), None)
                if not primary:
                    company_errors.append("未取得当前公司的可核验资料，来源返回空结果；将自动重试。")
                elif primary.get("asset_type") not in {None, "stock"}:
                    unsupported = True
                    company_errors.append("该标的不是普通公司股票，不适用公司同行排名。")
                elif not primary.get("industry"):
                    company_errors.append("当前公司细分行业未取得，暂不能选择可比同行；将自动重试。")
                else:
                    if primary.get("asset_type") == "stock":
                        try:
                            universe = fetch_peers([], market, primary["industry"])
                            candidates = [r for r in universe if r["target"] != target]
                            metrics += candidates
                            if not candidates and any(r["target"] == target for r in universe):
                                coverage_reason = "同市场、同细分行业的公开目录仅有当前公司，暂无可比同行。"
                            elif not candidates:
                                company_errors.append("来源未返回同市场、同细分行业的普通股候选；将自动重试。")
                        except (ValueError, OSError) as exc:
                            company_errors.append("同行候选未更新，保留当前公司资料：" + str(exc))
            except (ValueError, OSError) as exc:
                metrics = []
                company_errors.append("同行指标未更新：" + str(exc))
            errors.extend(company_errors)
            # Batch the remaining holdings by market so sector coverage is not just the selected company.
            collected = {r["target"] for r in metrics}
            for held_market in ("US", "CN", "HK", "KR"):
                identities = []
                for identifier in targets:
                    if identifier in collected or not identifier.startswith(held_market + ":"):
                        continue
                    _, held_symbol = identifier.split(":", 1)
                    if not _company_exclusion(identifier):
                        identities.extend(_peer_identities(held_market, held_symbol, rows))
                if identities:
                    try:
                        metrics.extend(fetch_peers(identities, held_market))
                    except (ValueError, OSError) as exc:
                        errors.append(held_market + " 持仓行业资料未更新：" + str(exc))
            try:
                metrics, financial_errors = supplement_company_financials(metrics, target, now=datetime.now(timezone.utc))
                errors.extend(financial_errors)
                company_errors.extend(error for error in financial_errors if error.startswith(target + " "))
            except (ValueError, OSError, RuntimeError) as exc:
                message = target + " 财务补源未更新，保留旧来源事实：" + str(exc)
                errors.append(message)
                company_errors.append(message)
            fresh_targets = [r["target"] for r in metrics]
            merged = {r["target"]: r for r in self.data.get("peers", [])}
            merged.update({r["target"]: _merge_company_metrics(merged.get(r["target"], {}), r) for r in metrics})
            for identifier, row in list(merged.items()):
                if _company_exclusion(identifier, row) and row.get("asset_type") == "stock":
                    merged[identifier] = {**row, "asset_type": "reverse_repo" if identifier == "CN:204007.SS" else "fund"}
            # Retain every held/selected company's identity when peer universes grow.
            pinned = set(targets)
            metrics = [r for r in merged.values() if r["target"] in pinned] + sorted(
                (r for r in merged.values() if r["target"] not in pinned), key=lambda r: r.get("observed_at", ""))[-120:]
            consensus = copy.deepcopy(self.data.get("consensus", {}))
            current = next((r for r in metrics if r["target"] == target), {})
            if target.startswith("US:") and current.get("asset_type") not in {"fund", "etf", "etn"}:
                try:
                    consensus[target] = fetch_consensus(target)
                except (ValueError, OSError) as exc:
                    errors.append("年度一致预期未更新，保留旧快照：" + str(exc))
            consensus = dict(sorted(consensus.items(), key=lambda r: r[1].get("observed_at", ""))[-60:])
            targets = list(dict.fromkeys(targets + fresh_targets + [benchmark]))
            records = self.snapshot()["records"]
            review_targets = list(dict.fromkeys(r.get(key) for r in records for key in ("target", "benchmark") if r.get(key)))
            missing_targets = [identifier for identifier in review_targets if identifier not in targets]
            if len(missing_targets) > 40:
                errors.append("历史复盘额外标的超过40个，本轮仅更新最近记录涉及的40个，其余保留旧行情")
            targets += missing_targets[:40]
            histories = copy.deepcopy(self.data.get("histories", {}))
            from .portfolio_chart import fetch_portfolio_chart
            def fetch(identifier):
                if identifier == "CN:204007.SS":
                    return fetch_performance_history(identifier, datetime.now(timezone.utc).year)
                old = histories.get(identifier, {})
                try:
                    age = (datetime.now(timezone.utc) - datetime.fromisoformat(old.get("observed_at", ""))).total_seconds()
                except (TypeError, ValueError):
                    age = float("inf")
                if 0 <= age < 1800 and len(old.get("points", [])) >= 20:
                    return old
                market, symbol = identifier.split(":", 1)
                # shortcut: six-month public history; archive settled results before offering multi-year review.
                chart = fetch_portfolio_chart(market, symbol, "6m", mode="daily", timeout_seconds=8)
                # Today's still-forming daily candle is not an already completed return.
                today = datetime.now(timezone.utc).date().isoformat()
                points = [{"time": row.get("datetime") or row.get("date"), "close": row["close"], "adjusted_close": row.get("adjusted_close"), "volume": row.get("volume")}
                          for row in chart.get("candles", []) if str(row.get("date") or row.get("datetime", ""))[:10] < today]
                return {"points": points[-150:], "currency": chart.get("currency"), "source": chart.get("source"), "source_url": chart.get("source_url"), "observed_at": now}
            with ThreadPoolExecutor(max_workers=4) as executor:
                jobs = {executor.submit(fetch, identifier): identifier for identifier in targets}
                for job in as_completed(jobs):
                    identifier = jobs[job]
                    try:
                        histories[identifier] = job.result()
                    except (ValueError, OSError, RuntimeError) as exc:
                        errors.append(identifier + " 历史未更新：" + str(exc))
            histories = {k: v for k, v in histories.items() if k in targets or k in review_targets or k in {r["target"] for r in metrics}}
            events = [{"target": "US:" + row["symbol"], "title": row["name"] + " 财报", "date": row["earnings_date"],
                       "status": "estimated", "kind": "earnings", "session": row.get("session"), "eps_forecast": row.get("eps_forecast"),
                       "eps_basis": "财季截至 " + str(row.get("fiscal_quarter") or "未核验") + "；会计口径待核验", "eps_currency": row.get("eps_currency"),
                       "date_conflict": row.get("date_conflict"), "source_url": next((s.get("url") for s in row.get("sources", []) if s.get("name") == "Nasdaq"), (row.get("sources") or [{}])[0].get("url")),
                       "source": " / ".join(s.get("name", "") for s in row.get("sources", [])),
                       "observed_at": now, "data_as_of": directory.get("runtime", {}).get("collected_at")}
                      for row in rows if "US:" + row["symbol"] in targets and row.get("earnings_date")]
            for metric in metrics:
                if metric.get("earnings_date"):
                    events.append({"target": metric["target"], "title": metric["name"] + " 财报", "date": metric["earnings_date"],
                        "status": "estimated", "source": "TradingView 最新目录", "source_url": metric["source_url"],
                        "kind": "earnings", "eps_basis": metric.get("eps_basis"), "eps_forecast": metric.get("eps_forecast"), "observed_at": metric["observed_at"]})
            posts = []
            for kind in ("news", "social"):
                records = self.ledger.inputs(kind, limit=200)["items"]
                targets_by_input = {}
                if records:
                    with self.ledger.session() as db:
                        ids = [record["id"] for record in records]
                        for row in db.execute("SELECT DISTINCT input_id,target FROM analysis_records WHERE input_id IN (" + ",".join("?" for _ in ids) + ")", ids):
                            targets_by_input.setdefault(row["input_id"], []).append(row["target"])
                for record in records:
                    payload = record["payload"]
                    if isinstance(payload, dict):
                        posts.append({**payload, "targets": sorted(set(payload.get("targets", [])) | set(targets_by_input.get(record["id"], []))), "observed_at": record["first_received_at"]})
            funds = {}
            for record in reversed(self.ledger.inputs("etf_holdings", limit=50)["items"]):
                payload = record["payload"]
                if isinstance(payload, dict):
                    funds.update(payload.get("funds") or {})
            observations = sample_attention(posts, target, now)
            diary = {(r["target"], r["platform"], r["date"]): r for r in self.data.get("attention", [])}
            diary.update({(r["target"], r["platform"], r["date"]): r for r in observations})
            attention = sorted(diary.values(), key=lambda r: r["observed_at"])[-1200:]
            events.extend(news_events(posts, target, now))
            events = remember_events(events, self.data.get("events", []))
            data = {"target": target, "benchmark": benchmark, "histories": histories, "events": events, "peers": metrics, "consensus": consensus,
                    "posts": posts, "funds": funds, "attention": attention, "errors": errors, "observed_at": now,
                    "coverage": "同行使用美股、A股、港股或韩股同市场行业分类；财务缺项不估填。事件接入财报库与有日期的新闻线索，其余资料可导入。未取得的平台不记为零。"}
            self.ledger.observe(self.kind("portfolio_research"), "workspace", data)
            with self.lock:
                self.data = data
            own = next((row for row in metrics if row["target"] == target), {})
            peer_count = sum(row["target"] != target and row.get("market") == own.get("market")
                             and row.get("industry") == own.get("industry") and row.get("asset_type") == "stock" for row in metrics) if own.get("industry") else 0
            self._remember_company_status(target, error="；".join(company_errors) or None, peer_count=peer_count, unsupported=unsupported, coverage_reason=coverage_reason)
        except Exception as exc:
            with self.lock:
                self.error = str(exc)
            self._remember_company_status(target, error=str(exc))
        finally:
            with self.lock:
                if not self._company_worker_running:
                    self.busy = False

    def import_data(self, value):
        if not isinstance(value, dict) or len(json.dumps(value, ensure_ascii=False)) > 500000:
            raise ValueError("研究导入须为小于500KB的对象")
        now = datetime.now(timezone.utc).isoformat()
        clean = {}
        for kind in ("events", "attention", "peers"):
            rows = value.get(kind, [])
            if not isinstance(rows, list) or len(rows) > 1000:
                raise ValueError("每类研究资料最多1000条")
            clean[kind] = []
            for row in rows:
                if not isinstance(row, dict) or not re.fullmatch(r"https://[^\s/@]+(?:/[^\s]*)?", str(row.get("source_url", ""))):
                    raise ValueError("研究资料须有有效HTTPS来源")
                market, symbol = normalize_target(row.get("target", ""))
                row = {**row, "target": market + ":" + symbol}
                if kind in {"events", "attention"}:
                    datetime.strptime(str(row.get("date", "")), "%Y-%m-%d")
                if kind == "events" and (not row.get("title") or row.get("status") not in {"confirmed", "estimated", "cancelled"}):
                    raise ValueError("事件标题或状态无效")
                if kind == "attention" and (not row.get("platform") or not row.get("coverage") or not row.get("source") or
                        not all(isinstance(row.get(k), (int, float)) and not isinstance(row[k], bool) and math.isfinite(row[k]) for k in ("count", "total")) or
                        not 0 <= row["count"] <= row["total"] or row["total"] <= 0 or row["date"] > now[:10]):
                    raise ValueError("热度样本数或覆盖口径无效")
                if kind == "peers":
                    if row.get("market") != market or not row.get("name") or not row.get("industry"):
                        raise ValueError("同行须注明正式名称、市场及细分行业")
                    for key in ("pe", "market_cap", "dividend_yield", "payout_ratio", "leverage", "volatility", "net_income", "pb", "ps", "net_margin", "roe", "npl", "revenue_growth", "fcf_margin", "retention"):
                        metric = row.get(key)
                        if metric is None:
                            continue
                        if not isinstance(metric, dict) or not isinstance(metric.get("value"), (int, float)) or isinstance(metric["value"], bool) or not math.isfinite(metric["value"]) or not metric.get("basis") or not metric.get("currency"):
                            raise ValueError("同行指标须填写有限数值、币种及计算口径")
                        when = datetime.fromisoformat(str(metric.get("as_of", "")).replace("Z", "+00:00"))
                        if (when.replace(tzinfo=timezone.utc) if when.tzinfo is None else when) > datetime.fromisoformat(now):
                            raise ValueError("指标日期不能在未来")
                clean[kind].append({**row, "observed_at": now, "first_observed_at": now, "imported": True})
        return self.ledger.observe(self.kind("portfolio_research_import"), uuid.uuid4().hex, clean)["id"]

    def freeze(self, payload):
        now = datetime.now(timezone.utc)
        target = ":".join(normalize_target(payload.get("target", "")))
        if not isinstance(payload.get("direction"), int) or isinstance(payload["direction"], bool) or payload["direction"] not in {-1, 0, 1}:
            raise ValueError("判断方向无效")
        if not isinstance(payload.get("note"), str) or not payload["note"].strip():
            raise ValueError("请填写依据、成立及失效条件")
        data = self.snapshot()
        history = data.get("histories", {}).get(target, {})
        valid_points = {}
        for point in history.get("points", []):
            try:
                when = datetime.fromisoformat(str(point.get("time", "")).replace("Z", "+00:00"))
                when = when.replace(tzinfo=timezone.utc) if when.tzinfo is None else when
                close = point.get("close")
                if when <= now and isinstance(close, (float, int)) and not isinstance(close, bool) and math.isfinite(close) and close > 0:
                    valid_points[when.date().isoformat()] = point
            except (ValueError, TypeError):
                continue
        history = {**history, "points": sorted(valid_points.values(), key=lambda r: r["time"])}
        events = data.get("events", []) + [event for imported in data["imports"] for event in imported.get("events", [])]
        latest = {}
        for event in events:
            try:
                observed = datetime.fromisoformat(str(event.get("observed_at", "")).replace("Z", "+00:00"))
                observed = observed.replace(tzinfo=timezone.utc) if observed.tzinfo is None else observed
                if observed > now or not str(event.get("source_url", "")).startswith("https://"):
                    continue
            except (ValueError, TypeError):
                continue
            key = event_key(event)
            if key not in latest or str(latest[key].get("observed_at", "")) <= str(event.get("observed_at", "")):
                latest[key] = event
        events = list(latest.values())
        dated_events = [event for event in events if event.get("target") == target and now.date().isoformat() <= event.get("date", "") <= (now + timedelta(days=14)).date().isoformat()]
        events = [event for event in dated_events if event.get("status") != "cancelled"]
        event_candidates = copy.deepcopy(dated_events[:30])
        selected_key = payload.get("event_key", "")
        if selected_key:
            selected = next((e for e in events if event_key(e) == selected_key), None)
            if not selected:
                raise ValueError("关联事件已失效或移出14日窗口，请重新核对")
            if payload.get("event_date") and payload["event_date"] != selected["date"]:
                raise ValueError("事件日期已变更，请重新生成研究草稿")
            earnings = lambda e: e.get("type") != "news_lead" and (e.get("kind") == "earnings" or re.search(r"财报|业绩|earnings", e.get("title", ""), re.I))
            conflict = selected.get("date_conflict") or earnings(selected) and any(earnings(e) and (e.get("date_conflict") or e.get("status") == "cancelled" or e["date"] != selected["date"]) and abs((datetime.fromisoformat(e["date"])-datetime.fromisoformat(selected["date"])).days) <= 14 for e in dated_events)
            stamp = datetime.fromisoformat(str(selected.get("data_as_of") or selected["observed_at"]).replace("Z", "+00:00"))
            stamp = stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp
            recent = sorted(valid_points.values(), key=lambda p: p["time"])[-8:]
            dates = [datetime.fromisoformat(p["time"].replace("Z", "+00:00")) for p in recent]
            dates = [d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d for d in dates]
            stale = not dates or now-dates[-1] > timedelta(days=7) or any(b-a > timedelta(days=7) for a, b in zip(dates, dates[1:]))
            if conflict or not now-timedelta(days=14) <= stamp <= now or stale:
                raise ValueError("事件日期冲突或资料过期，请更新核对后冻结")
            events = [selected]
        if len(history.get("points", [])) < 8 or not events:
            raise ValueError("需要8根日线及未来14日有效事件，不能冻结缺证判断")
        row = {"target": target, "created_at": now.isoformat(), "due_at": (now + timedelta(days=14)).isoformat(),
               "direction": payload["direction"], "note": str(payload.get("note", ""))[:4000],
               "event_key": selected_key, "event_date": payload.get("event_date", ""), "inputs": {"history": history, "events": events, "event_candidates": event_candidates}, "method": "event-forward-v1"}
        posts = []
        for p in data.get("posts", []):
            if p.get("target") != target and target not in p.get("targets", []):
                continue
            try:
                times = [datetime.fromisoformat(str(p.get(k)).replace("Z", "+00:00")) for k in ("published_at", "observed_at")]
                if any((t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t) > now for t in times):
                    continue
            except (ValueError, TypeError):
                continue
            posts.append(p)
        row["inputs"]["posts"] = copy.deepcopy(posts[:40])
        for key in ("fee_bps", "slippage_bps"):
            try:
                if isinstance(payload.get(key), bool):
                    raise ValueError("费用不能是布尔值")
                value = float(payload.get(key, 0))
            except (TypeError, ValueError) as exc:
                raise ValueError("费用须为数值") from exc
            if not math.isfinite(value) or not 0 <= value <= 1000:
                raise ValueError("费用须在0至1000基点之间")
            row[key] = value
        if payload.get("method") == "event-forward-v2":
            row["method"] = "event-forward-v2"
            for key in ("author", "expectation", "confirmation", "invalidation"):
                value = payload.get(key)
                if not isinstance(value, str) or not value.strip() or len(value) > (60 if key == "author" else 2000):
                    raise ValueError("请完整填写作者、预期基准、成立和失效条件")
                row[key] = value.strip()
            row["benchmark"] = ":".join(normalize_target(payload.get("benchmark")))
            if row["benchmark"].split(":")[0] not in {"US", "CN", "HK", "KR"}:
                raise ValueError("比较基准市场不支持")
            row["inputs"]["benchmark"] = copy.deepcopy(data.get("histories", {}).get(row["benchmark"]))
            for key in ("tax_bps", "borrow_bps"):
                value = payload.get(key, 0)
                try:
                    if isinstance(value, bool):
                        raise ValueError()
                    value = float(value)
                except (ValueError, TypeError) as exc:
                    raise ValueError("税费及借券费须为数值") from exc
                if not math.isfinite(value) or not 0 <= value <= 10000:
                    raise ValueError("税费及借券费须在0至10000基点之间")
                row[key] = value
            parent_id = payload.get("parent_id") or ""
            parent = next((r for r in data["records"] if r.get("id") == parent_id), None) if parent_id else None
            if parent_id and (not parent or parent["target"] != target):
                raise ValueError("原版本不属于当前组合和标的")
            row.update(parent_id=parent_id, version=(parent.get("version", 1) + 1) if parent else 1)
        row["id"] = uuid.uuid4().hex
        self.ledger.observe(self.kind("portfolio_event_record"), row["id"], row)
        return row

    def shutdown(self):
        with self.lock:
            self._closing = True
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2)
        if self.performance_thread and self.performance_thread.is_alive():
            self.performance_thread.join(timeout=2)
