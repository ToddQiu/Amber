"""One evidence snapshot and one narrative across CN, US, HK and KR."""
from __future__ import annotations

import copy
import json
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from itertools import zip_longest
from urllib.parse import urlencode
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo

from .briefing import INDEXES, MAX_NEWS, MAX_QUOTES, _iso, _time, data_gaps, focus_signals, relevant_targets, select_news
from .briefing_editorial import build_sections, index_commentary
from .briefing_front import lead_news, morning_news_picks, portfolio_moves, selected_books
from .briefing_market_detail import build_market_detail
from .briefing_narrative import _evidence, build_narrative, market_revision_notes
from .briefing_narrative_review import build_narrative_review, freeze_narrative_tracking
from .briefing_us import REFERENCES, build_us_update, collect_us_inputs
from .config import AnalysisConfig, analysis_config_from_raw
from .market_sessions import MARKETS, CalendarUnavailable

ORDER = ("CN", "US", "HK", "KR")
ANCHORS = {**INDEXES, "US": [*INDEXES["US"], ("^DJI", "道琼斯工业指数"), ("^SOX", "费城半导体指数")]}
ZONE = ZoneInfo("Asia/Shanghai")
QUERIES = {
    "CN": ("(A股 OR 沪深300 OR 上证指数 OR 上市公司公告 OR 再融资 OR 产业链) when:4d", "zh-CN", "CN", "CN:zh-Hans"),
    "US": ('("stock market" OR "Wall Street" OR "Federal Reserve" OR chipmaker OR semiconductor OR tariffs OR "board of directors" OR "SEC filing" OR "initial public offering") when:4d', "en-US", "US", "US:en"),
    "HK": ("(港股 OR 恒生指數 OR 恒生科技 OR 港交所公告 OR 香港新股 OR H股配售) when:4d", "zh-HK", "HK", "HK:zh-Hant"),
    "KR": ('(KOSPI OR "Korea stocks" OR "Bank of Korea" OR "Korea IPO" OR "Korea semiconductor") when:4d', "en-US", "US", "US:en"),
}
BING_QUERIES = {"CN": "A股 股市", "HK": "港股 恒生指數", "US": "US stock market", "KR": "KOSPI South Korea stocks"}


def fetch_market_news(market, now):
    from .sources import _fetch_rss
    query, language, country, edition = QUERIES[market]
    feeds = {
        "Google News RSS": "https://news.google.com/rss/search?" + urlencode({"q": query, "hl": language, "gl": country, "ceid": edition}),
        "Bing News RSS": "https://www.bing.com/news/search?" + urlencode({"q": BING_QUERIES[market], "format": "rss", "setlang": language}),
    }
    failures = []
    for source, url in feeds.items():
        try:
            rows = _fetch_rss(url, source, 7, cache_seconds=300)
        except (OSError, ParseError, ValueError) as error:
            code = getattr(error.__cause__, "code", None)
            failures.append(f"{source}：HTTP {code}，来源拒绝或暂缓请求" if code else f"{source}：{error}")
            continue
        output = _market_news_rows(rows, market, now, source)
        if output:
            return output
        failures.append(f"{source}：窗口内无可用报道")
    raise OSError("；".join(failures))


def _market_news_rows(rows, market, now, feed):
    from .sources import _with_bing_url_publisher
    output = []
    for row in rows[:60]:
        if feed == "Bing News RSS":
            row = _with_bing_url_publisher(row, feed)
        published = _time(row.get("published_at"))
        if published is None:
            try:
                published = parsedate_to_datetime(row.get("published_at", ""))
                if not published.tzinfo:
                    continue
            except (TypeError, ValueError):
                continue
        if not now - timedelta(days=4) < published <= now or not row.get("url") or not row.get("title"):
            continue
        output.append({"market": market, "symbol": "", "title": row.get("title"),
                       "news_summary": row.get("summary"), "source": row.get("source"), "url": row.get("url"),
                       "published_at": _iso(published), "discovered_at": _iso(datetime.now(timezone.utc)),
                       "public_at_source": True, "event_key": row.get("url"),
                       "event_type": "other", "evidence_status": "unverified", "market_background": True, "feed": feed})
    return output


def tick_global(monitor):
    now, settings = monitor.now(), monitor.settings()
    local = now.astimezone(ZONE)
    schedule = {"timezone": "Asia/Shanghai", "calendar_note": "每日综合四地市场；休市与报价交易日逐项标明"}
    for kind in ("morning", "close"):
        hour, minute = map(int, settings[f"{kind}_time"].split(":"))
        planned = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        exists = monitor._exists("GLOBAL", kind, local.date().isoformat(), scheduled_at=planned)
        # Do not regenerate earlier reports just because the service restarts.
        # A short recovery window permits ordinary startup jitter, not backdating.
        if settings["enabled"] and not exists and planned <= now < planned + timedelta(minutes=30):
            monitor.trigger("GLOBAL", kind)
            exists = True
        schedule[f"next_{kind}_at"] = _iso(planned + timedelta(days=1) if exists or now >= planned + timedelta(minutes=30) else planned)
    with monitor._lock:
        monitor._schedules["GLOBAL"] = schedule
        monitor._last_checked = _iso(now)


def build_global(monitor, kind, day, cutoff, snapshot=None, sentiment=None):
    raw = monitor.report_config()
    targets = relevant_targets(raw)
    us_symbols = dict(REFERENCES)
    us_symbols.update((row["symbol"], row["name"]) for row in targets if row["market"] == "US" and row["role"] == "holding"
                      and row["symbol"] not in REFERENCES)
    pool = ThreadPoolExecutor(max_workers=5, thread_name_prefix="briefing-collection")
    us_inputs = pool.submit(collect_us_inputs, monitor, us_symbols)
    books = selected_books(raw)
    selected = {(position["market"], position["symbol"]) for book in books for position in book.get("positions", [])}
    try:
        context = monitor.context_provider()
        if not isinstance(context, dict):
            raise ValueError("无效采集结果")
    except Exception as error:
        context = {"errors": [f"既有新闻读取失败：{type(error).__name__}"]}
    context = copy.deepcopy(context)
    errors = list(context.get("errors") or [])
    collected, collection = [], []
    fetcher = monitor.market_news_fetcher or fetch_market_news
    jobs = {pool.submit(fetcher, market, cutoff): market for market in ORDER}
    try:
        for future in as_completed(jobs, timeout=25):
            market = jobs[future]
            try:
                rows = future.result()
                collected.extend(rows)
                feeds = "、".join(dict.fromkeys(row["feed"] for row in rows if row.get("feed")))
                collection.append({"name": f"{MARKETS[market]['name']}市场新闻", "market": market,
                                   "status": "ready" if rows else "partial", "as_of": _iso(monitor.now()),
                                   "note": f"{feeds + ' · ' if feeds else ''}取得 {len(rows)} 条标题或摘要" if rows else "来源未提供可用报道"})
            except Exception as error:
                collection.append({"name": f"{MARKETS[market]['name']}市场新闻", "market": market,
                                   "status": "failed", "as_of": None, "note": str(error)[:400] or type(error).__name__})
    except TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    for market in ORDER:
        if not any(row["market"] == market for row in collection):
            collection.append({"name": f"{MARKETS[market]['name']}市场新闻", "market": market,
                               "status": "failed", "as_of": None, "note": "采集超时，本市场覆盖不足"})
    start = cutoff - timedelta(days=3)
    quote_jobs, target_jobs, sections, sessions = [], [], [], {}
    for market in ORDER:
        info = MARKETS[market]
        section = {"market": market, "name": info["name"], "phase": "时段待确认", "timezone": info["timezone"]}
        try:
            local_day = cutoff.astimezone(ZoneInfo(info["timezone"])).date()
            session = monitor.calendar.session(market, local_day)
            last = monitor.calendar.last_completed(market, cutoff)
            prior = monitor.calendar.previous(market, last.date)
            sessions[market] = last, prior
            upcoming = session if session and cutoff < session.open else monitor.calendar.next(market, local_day)
            section.update(phase="休市" if session is None else "盘前" if cutoff < session.open else "盘中" if cutoff < session.close else "盘后",
                           quote_session_date=last.date.isoformat(), next_open=_iso(upcoming.open),
                           session_open=_iso(session.open) if session else None, session_close=_iso(session.close) if session else None,
                           note="行情采用最近已完成交易日收盘；不同市场收盘时刻不同，不视为同步表现")
            start = min(start, last.close)
            quote_jobs.extend((dict(market=market, symbol=s, name=n, role="index"), last, prior) for s, n in ANCHORS[market])
            if market == "US":
                quote_jobs.extend((dict(market="US", symbol=s, name=n, role="etf_reference"), last, prior)
                                  for s, n in REFERENCES.items() if not any(t["market"] == "US" and t["symbol"] == s for t in targets))
            target_jobs.extend((row, last, prior) for row in targets if row["market"] == market)
        except CalendarUnavailable as error:
            section["note"] = str(error)
            errors.append(f"{info['name']}交易日历不可用；未猜测交易日")
        sections.append(section)
    target_jobs.sort(key=lambda job: (job[0]["market"], job[0]["symbol"]) not in selected)
    quotes = monitor._quotes((quote_jobs + target_jobs)[:MAX_QUOTES])
    quote_omitted = len(quote_jobs) + len(target_jobs) - len(quotes)
    us_close = sessions["US"][0] if "US" in sessions else None
    bases = {row["symbol"]: row["close"] for row in quotes if row["market"] == "US" and row.get("close")
             and us_close and row["session_date"] == us_close.date.isoformat()}
    snapshot = dict(snapshot) if snapshot else None
    overnight_ticks = snapshot.pop("overnight_ticks", None) if snapshot else None
    us_update, us_partial = build_us_update(monitor.calendar, us_close, cutoff, us_symbols, bases, us_inputs.result(), overnight_ticks=overnight_ticks)
    releases = [dict(market="US", symbol=row["symbol"], title=row["title"], source=row["source"], url=row["url"],
                     news_summary=row["detail"], published_at=row["as_of"], discovered_at=_iso(monitor.now()),
                     public_at_source=True, event_key=row["url"], event_type="earnings") for row in us_update[1]["rows"]]
    inputs = [*(context.get("news") or []), *collected, *releases]
    per_market, total = [], 0
    for market in ORDER:
        rows, count = select_news(inputs, market, start, cutoff, targets, limit=None if kind == "morning" else MAX_NEWS)
        total += count
        background = [row for row in rows if not row.get("symbol")]
        companies = [row for row in rows if row.get("symbol")]
        per_market.append([row for pair in zip_longest(background, companies) for row in pair if row is not None])
    # A company-heavy watchlist must not crowd another market out of the report.
    balanced = [row for group in zip_longest(*per_market) for row in group if row is not None]
    headlines, important = morning_news_picks(balanced, cutoff) if kind == "morning" else (lead_news(balanced, cutoff), [])
    featured = [*headlines, *important]
    # Reserve evidence references for both editorial lists before filling the archive.
    release_urls = {row["url"] for row in releases}
    priority = [*featured, *(row for row in balanced if row["url"] in release_urls and row not in featured)][:12]
    news = [*priority, *(row for row in balanced if row not in priority)][:MAX_NEWS]
    for section in sections:
        market = section["market"]
        if market == "US" and us_update[0].get("active_phase"):
            section["phase"] = us_update[0]["active_phase"]
        section.update(news_count=sum(row["market"] == market for row in news),
                       quote_available=sum(row["market"] == market and row["status"] == "ready" for row in quotes))
    events = [row for row in context.get("events") or [] if row.get("market") in ORDER
              and _time(row.get("detected_at")) and start < _time(row["detected_at"]) <= cutoff][:100]
    available = sum(row["status"] == "ready" for row in quotes)
    planned = datetime.fromisoformat(day + "T" + monitor.settings()[f"{kind}_time"]).replace(tzinfo=ZONE)
    late = cutoff >= planned + timedelta(minutes=30)
    limitations = ["跨市场收盘按各自交易日匹配；报道晚于某市场收盘时，只能作为后续催化，不能解释此前涨跌。",
                   "未接入完整市场广度、真实资金流和事前一致预期，不能据局部样本断言资金迁移或超预期。", *errors]
    if late:
        limitations.append("本期按请求生成时刻截稿，验证从报告发布后开始。")
    report = {"title": "全球市场综合早报" if kind == "morning" else "全球市场综合晚报", "market": "GLOBAL", "markets": sections,
              "editorial_version": 2,
              "kind": kind, "session_date": day, "generated_at": _iso(monitor.now()), "scheduled_at": _iso(planned),
              "window": {"start": _iso(start), "end": _iso(cutoff), "timezone": "Asia/Shanghai"},
              "is_preopen": False, "late": late, "summary": "四地市场综合研判", "quotes": quotes, "news": news, "us_update": us_update,
              "focus": focus_signals(targets, news), "events": events, "earnings": context.get("earnings") or [],
              "review": {"status": "unavailable", "items": [], "note": "跨时区按各市场交易日复盘，不将不同收盘日合成单一方向命中率。"},
              "sources": collection + [{"name": "证券/指数收盘", "status": "ready" if available == len(quotes) else "partial",
                                       "as_of": _iso(cutoff), "note": f"有效 {available}/{len(quotes)} 项" + (f"，另有 {quote_omitted} 项超出本期上限" if quote_omitted else "")}],
              "limitations": limitations,
              "coverage": {"target_total": len(targets), "quote_total": len(quote_jobs)+len(target_jobs), "quote_checked": len(quotes),
                           "quote_omitted": quote_omitted, "quote_available": available,
                           "news_total": total, "market_total": 4}}
    report["front_page"] = _front_page(report, headlines, portfolio_moves(books, context.get("portfolio_snapshot") or {}, quotes, cutoff))
    if sentiment:
        report["sentiment_snapshot"] = sentiment
    if snapshot:
        current = {q["symbol"]: q for q in us_update[0]["rows"] if q.get("at_cutoff")}
        for row in snapshot["rows"]:
            sample = current.get(row["symbol"]) if row["market"] == "US" else None
            if sample and (not row["as_of"] or _time(sample["as_of"]) > _time(row["as_of"])):
                row.update(price=sample["price"], status=sample["price_basis"], detail=sample["detail"],
                           as_of=sample["as_of"], source=sample["source"], url=sample["url"])
        report["cutoff_quotes"] = snapshot
    report["front_page"]["market_analysis"] = index_commentary(report["front_page"])
    if kind == "close":
        report["market_detail"] = build_market_detail(monitor, report, sessions)
    elif monitor.week_calendar_fetcher:
        try:
            report["calendar_events"] = monitor.week_calendar_fetcher(cutoff)
            report["sources"].append({"name": "美联储本周日历", "status": "ready", "as_of": _iso(monitor.now()),
                                      "note": "官方政策日程与演讲，按北京时间列示"})
        except (OSError, ValueError):
            report["sources"].append({"name": "美联储本周日历", "status": "unavailable", "as_of": None,
                                      "note": "本轮日历读取失败"})
    from .briefing_skills import DEFAULTS
    report['analysis_skill'] = raw.get('briefing_skills', {}).get(kind) or DEFAULTS[kind]
    config = analysis_config_from_raw(raw, monitor.config_store.path)
    since = (date.fromisoformat(day) - timedelta(days=21)).isoformat()
    with monitor._db() as db:
        prior = [json.loads(row["payload"]) for row in db.execute(
            "SELECT payload FROM briefing_reports WHERE market='GLOBAL' AND session_date BETWEEN ? AND ? "
            "AND status IN ('ready','partial') AND payload IS NOT NULL ORDER BY session_date, created_at, revision, id", (since, day))]
    eligible = [r for r in prior if (end := _time((r.get("window") or {}).get("end"))) and end <= cutoff
                and (published := _time(r.get("generated_at"))) and published <= cutoff and "evidence" in (r.get("narrative") or {})]
    previous = max(reversed(eligible), key=lambda r: (_time(r["window"]["end"]), _time(r["generated_at"])), default=None)
    generation_input = copy.deepcopy(report)
    updates = market_revision_notes(report, previous) if previous else {}
    if updates:
        generation_input["market_updates"] = updates
    try:
        narrative = (monitor.narrative_builder or build_narrative)(generation_input, config)
    except Exception:
        narrative = build_narrative(copy.deepcopy(report), AnalysisConfig(mode="rules", model=config.model))
        narrative["limitations"].append("本期采用本地证据初判，可随新增行情或公告复核。")
    for view in narrative.get("market_views", []):
        if view["market"] in updates:
            view["update"] = updates[view["market"]]
    report.update(narrative=narrative, factual_summary=report["summary"], summary=narrative.get("overview") or report["summary"],
                  generated_at=_iso(monitor.now()))
    report["sections"] = build_sections(report, sessions, important)
    report["narrative_review"] = build_narrative_review(report, prior, calendar=monitor.calendar, chart_fetcher=monitor.chart_fetcher)
    report["generated_at"] = _iso(monitor.now())
    report["narrative_review"]["tracking"] = freeze_narrative_tracking(report, monitor.calendar)
    report["sources"].append({"name": "美股分时行情与业绩公告", "status": "partial" if us_partial else "ready",
                              "as_of": _iso(cutoff), "note": "；".join(section["summary"] for section in us_update)})
    report["sources"].append({"name": "综合叙事研判", "status": "ready", "kind": "analysis",
                              "as_of": report["generated_at"], "note": "模型基于四地同一份证据推演" if narrative.get("mode") == "model" else "按各市场已有行情与报道形成初步判断"})
    report["data_gaps"] = data_gaps(report, errors=[e for e in errors if not e.startswith("新闻刷新尚未完成")])
    status = "partial" if report["data_gaps"] else "ready"
    return report, status


def _front_page(report, headlines, portfolio_rows):
    _, evidence_quotes, evidence_news, _ = _evidence(report)
    news_refs = {(row["market"], row["symbol"], row["event_key"]): row["ref"] for row in evidence_news}
    quote_refs = {(row["market"], row["symbol"]): row["ref"] for row in evidence_quotes}
    by_quote = {(row["market"], row["symbol"]): row for row in report["quotes"] if row["role"] == "index"}
    events = []
    for row in headlines:
        source = row["source"]
        title = row["title"].removesuffix(" - " + source)
        summary = row["excerpt"].removesuffix(source).strip()
        events.append({"title": title, "summary": summary[:200] if summary != title else "", "source": source,
                       "published_at": row["published_at"], "url": row["url"],
                       "ref": news_refs.get((row["market"], row["symbol"], row["event_key"]))})
    markets = []
    for market in ("US", "CN", "HK", "KR"):
        for symbol, label in ANCHORS[market]:
            row = by_quote.get((market, symbol), {})
            markets.append({"market": market, "symbol": symbol, "label": label, "change_pct": row.get("change_pct"),
                            "price": row.get("close"), "session_date": row.get("session_date"), "source": row.get("source"),
                            "status": row.get("status", "unavailable"), "reason": row.get("reason", "交易日历不可用"),
                            "ref": quote_refs.get((market, symbol))})
    return {"events": events, "markets": markets, "portfolios": portfolio_rows}


def run_global(monitor, report_id, kind, day, cutoff, snapshot=None, sentiment=None):
    try:
        with monitor._db() as db:
            db.execute("UPDATE briefing_reports SET status='running' WHERE id=?", (report_id,))
        report, status = build_global(monitor, kind, day, cutoff, snapshot, sentiment)
        with monitor._db() as db:
            db.execute("UPDATE briefing_reports SET status=?,completed_at=?,error=NULL,payload=? WHERE id=?",
                       (status, report["generated_at"], json.dumps(report, ensure_ascii=False, allow_nan=False), report_id))
    except Exception as error:
        with monitor._db() as db:
            db.execute("UPDATE briefing_reports SET status='failed',completed_at=?,error=? WHERE id=?",
                       (_iso(monitor.now()), f"{type(error).__name__}: {str(error)[:400]}", report_id))
    else:
        if not monitor._stop.is_set() and monitor.settings()["auto_export_pdf"]:
            try:
                monitor.export_pdf(report_id)
            except Exception as error:
                with monitor._db() as db:
                    db.execute("INSERT OR REPLACE INTO briefing_pdf_exports VALUES (?,'failed',NULL,?,NULL)", (report_id, str(error)[:500]))
    finally:
        with monitor._lock:
            monitor._active.discard(report_id)
