"""US session prices and issuer releases available at the briefing request time."""
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import re
from urllib.parse import quote
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from .briefing_evidence import _iso, _link, _number, _time
from .market_sessions import CalendarUnavailable
from .news_transport import news_http
from .sources import _parse_entry
from .us_sessions import boats_realtime, overnight_period


NY = ZoneInfo("America/New_York")
BJ = ZoneInfo("Asia/Shanghai")
REFERENCES = {"SPY": "标普500 ETF", "QQQ": "纳指100 ETF", "SOXX": "iShares 半导体 ETF"}
WIRES = {
    "GlobeNewswire": "https://www.globenewswire.com/RssFeed/" + quote(
        "subjectcode/13-Earnings Releases and Operating Results/feedTitle/GlobeNewswire - Earnings Releases and Operating Results"),
    "PR Newswire": "https://www.prnewswire.com/rss/financial-services-latest-news/earnings-list.rss",
}
BACKUP_WIRE = "Business Wire"
BACKUP_WIRE_URL = "https://feed.businesswire.com/rss/home/?rss=G1QFDERJXkJeEF9YXA=="
LISTING = re.compile(r"(?i:\b(?:NASDAQ(?:GS|GM|CM| (?:global select|global|capital) market)?|NYSE(?: American| Arca)?))\s*®?\s*:\s*([A-Z][A-Z0-9.-]{0,9})\b")
RESULT = re.compile(r"\b(?:reports?|announces?|releases?|posts?)\b.{0,130}\b(?:results|earnings|net income|financial statements)\b", re.I)
PREVIEW = re.compile(
    r"\b(?:to|will|expects to|plans to)\s+(?:report|release|announce|publish|discuss|review)\b|"
    r"\b(?:date|timing|schedule)\s+(?:of|for)\b|\b(?:projected|anticipated|forecast)\b|"
    r"\b(?:earnings|results)\s+(?:(?:conference|release)\s+)?(?:call|date|preview|webcast)\b", re.I)


def fetch_releases(source):
    url = BACKUP_WIRE_URL if source == BACKUP_WIRE else WIRES[source]
    root = ElementTree.fromstring(news_http.fetch(url, timeout=7, ttl=300))
    channel = root.find("channel")
    if channel is None or (source == BACKUP_WIRE and channel.findtext("title") != "Business Wire Earnings News"):
        raise ValueError("业绩公告源未返回 RSS")
    output = []
    for entry in root.findall("./channel/item"):
        listings = " ".join(c.text or "" for c in entry.findall("category") if c.get("domain", "").endswith("/stock"))
        output.append({**_parse_entry(entry, source), "listings": listings, "modified": entry.findtext("{*}modified")})
    return output


def _wire_time(value):
    if when := _time(value):
        return when
    try:
        when = parsedate_to_datetime(value or "")
        return when if when.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def _released(rows, source, since, cutoff):
    releases = []
    for row in rows:
        title, summary = row.get("title") or "", row.get("summary") or ""
        headline = re.split(r"\s+and\s+(?:schedules|to host|will host)\b", title, maxsplit=1, flags=re.I)[0]
        if not RESULT.search(headline) or PREVIEW.search(headline):
            continue
        ticker = LISTING.search(" ".join((row.get("listings", ""), title, summary)))
        when = _wire_time(row.get("published_at"))
        if row.get("modified"):
            modified = _wire_time(row["modified"])
            if not modified or modified > cutoff:
                continue
        url = _link(row.get("url"))
        if ticker and url and when and since <= when <= cutoff:
            releases.append(dict(title=title, detail=summary[:650], source=source, symbol=ticker[1],
                                 as_of=_iso(when), url=url))
    return releases


def _windows(calendar, last, cutoff):
    local = cutoff.astimezone(NY)
    today = calendar.session("US", local.date())
    four = local.replace(hour=4, minute=0, second=0, microsecond=0)
    if today and four <= cutoff < today.close:
        return [("pre", four, today.open)] if cutoff < today.open else [("regular", today.open, today.close)]
    end = last.close + timedelta(hours=4)
    windows = [("post", last.close, end)]
    next_session = calendar.next("US", last.date)
    next_pre = next_session.open.astimezone(NY).replace(hour=4, minute=0, second=0, microsecond=0)
    if next_pre - timedelta(hours=8) <= cutoff < next_pre:
        windows.append(("overnight", next_pre - timedelta(hours=8), next_pre))
    return windows


_PHASE = {"post": "盘后", "pre": "盘前", "regular": "盘中", "overnight": "夜盘"}


def _latest_sample(chart, tick, phase, start, end, cutoff):
    candidates = []
    for bar in chart.get("candles") or []:
        when = _time(bar.get("datetime"))
        price = _number(bar.get("close"))
        if (when and price and price > 0 and bar.get("session") == phase and start <= when < end
                and when + timedelta(minutes=1) <= cutoff):
            # The close of this minute only became known at the end of the bar.
            candidates.append((when + timedelta(minutes=1), price, chart.get("source"), chart.get("source_url"), "分钟收盘"))
    stamp = _number(tick.get(phase + "MarketTime"))
    price = _number(tick.get(phase + "MarketPrice"))
    delayed = (_number(tick.get("exchangeDataDelayedBy")) or 0) > 0 and phase != "overnight"
    if phase == "overnight" and not boats_realtime(tick):
        delayed = True
    if not delayed and stamp and price and price > 0 and start.timestamp() <= stamp < end.timestamp() and stamp <= cutoff.timestamp():
        candidates.append((datetime.fromtimestamp(stamp, timezone.utc), price, "Yahoo Finance",
                           "https://finance.yahoo.com/quote/" + quote(tick["symbol"], safe="") + "/", "分时报价"))
    return max(candidates, key=lambda item: item[0], default=None)


def collect_us_inputs(monitor, symbols):
    pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="briefing-us")
    jobs, data = {}, {}
    for source in WIRES:
        jobs[pool.submit(_collect_wire, monitor.release_fetcher, source)] = ("releases", source)
    for symbol in symbols:
        jobs[pool.submit(monitor.chart_fetcher, "US", symbol, "5d", mode="intraday", timeout_seconds=6)] = ("chart", symbol)
        jobs[pool.submit(monitor.session_quote_fetcher, symbol, 4)] = ("tick", symbol)
    try:
        for job in as_completed(jobs, timeout=18):
            try:
                kind, name = jobs[job]
                value = job.result()
                if kind == "releases":
                    data.update(value)
                else:
                    data[kind, name] = value
            except Exception:
                continue
    except TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return data


def _collect_wire(fetch, source):
    try:
        return {("releases", source): fetch(source)}
    except (OSError, ValueError, ElementTree.ParseError) as error:
        code = getattr(error.__cause__, "code", None)
        result = {("wire_error", source): f"HTTP {code}" if code else str(error) or type(error).__name__}
    if source == "GlobeNewswire":
        try:
            result["releases", BACKUP_WIRE] = fetch(BACKUP_WIRE)
        except (OSError, ValueError, ElementTree.ParseError) as error:
            result["wire_error", BACKUP_WIRE] = str(error) or type(error).__name__
    return result


def freeze_overnight_references(fetch, now):
    """Read the live-only Blue Ocean marks before setting the report cutoff."""
    if not overnight_period(now.timestamp()):
        return {}
    pool = ThreadPoolExecutor(max_workers=len(REFERENCES), thread_name_prefix="briefing-night")
    jobs = {pool.submit(fetch, symbol, 3): symbol for symbol in REFERENCES}
    result = {}
    try:
        for job in as_completed(jobs, timeout=4):
            symbol = jobs[job]
            try:
                quote_row = job.result()
            except (OSError, ValueError):
                continue
            if quote_row.get("symbol") == symbol and quote_row.get("currency") == "USD" and boats_realtime(quote_row):
                result[symbol] = {k: quote_row.get(k) for k in ("symbol", "quoteSourceName", "marketState",
                    "overnightMarketTime", "overnightMarketPrice")}
    except TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return result


def build_us_update(calendar, last, cutoff, symbols, closes, data, *, overnight_ticks=None):
    phase_section = {"title": "美股分时行情", "rows": []}
    release_section = {"title": "美股已发布财报", "rows": []}
    sections = [phase_section, release_section]
    try:
        windows = _windows(calendar, last, cutoff) if last else []
    except CalendarUnavailable:
        windows = []
    if not windows:
        for section in sections:
            section["summary"] = "美股交易日历不可用，本期无法核对时段。"
        return sections, True
    phase_section["active_phase"] = next((_PHASE[p] for p, start, end in windows if start <= cutoff < end), "休市")
    notes = []
    partial = False
    for phase, start, end in windows:
        missing = []
        for symbol, name in symbols.items():
            chart = data.get(("chart", symbol)) or {}
            tick = data.get(("tick", symbol)) or {}
            if chart.get("symbol") != symbol or chart.get("interval") != "1m" or chart.get("currency") != "USD" or chart.get("stale"):
                chart = {}
            if tick.get("symbol") != symbol or tick.get("currency") != "USD":
                tick = {}
            obs = _latest_sample(chart, tick, phase, start, end, cutoff)
            if phase == "overnight" and (frozen := (overnight_ticks or {}).get(symbol)):
                frozen_obs = _latest_sample({}, frozen, phase, start, end, cutoff)
                if frozen_obs and (not obs or frozen_obs[0] > obs[0]):
                    obs = (*frozen_obs[:2], "Yahoo Finance / Blue Ocean ATS", *frozen_obs[3:])
            if not obs:
                missing.append(symbol)
                continue
            when, price, source, url, basis = obs
            active = start <= cutoff < end
            if active and (cutoff - when > timedelta(minutes=2) or (phase != "overnight"
                    and (_number(tick.get("exchangeDataDelayedBy")) or 0) > 0)):
                missing.append(symbol)
                continue
            base = closes.get(symbol)
            regular_stamp = _number(tick.get("regularMarketTime"))
            if (not base and regular_stamp and last.close.timestamp() <= regular_stamp <= min(
                    cutoff.timestamp(), last.close.timestamp() + 60)):
                candidate = _number(tick.get("regularMarketPrice"))
                if candidate and candidate > 0:
                    base = candidate
            change = f"，较常规收盘 {100 * (price / base - 1):+.2f}%" if base else "，常规收盘基准缺失"
            detail = f"{price:,.2f} USD{change} · {basis}"
            phase_section["rows"].append(dict(title=f"{symbol} · {name} · {_PHASE[phase]}", detail=detail, symbol=symbol,
                                               phase=phase, price=price, as_of=_iso(when), source=source, url=url,
                                               at_cutoff=active, price_basis=basis))
        label = f"{start.astimezone(NY):%m/%d} 美东{_PHASE[phase]}"
        if missing:
            partial = True
            label += "暂无报价 " + "、".join(missing)
        notes.append(label)
    phase_section["summary"] = f"截稿 {cutoff.astimezone(BJ):%m/%d %H:%M:%S} 北京时间。以 {last.date} 美股常规收盘为涨跌基准。" + "。".join(notes)
    sources = [source for source in (*WIRES, BACKUP_WIRE) if ("releases", source) in data]
    by_story = {}
    for source in sources:
        for row in _released(data["releases", source], source, last.close, cutoff):
            by_story.setdefault((row["symbol"], row["title"].casefold().strip()), row)
    releases = sorted(by_story.values(), key=lambda r: r["as_of"], reverse=True)
    for row in releases:
        when = _time(row["as_of"])
        phase = next((_PHASE[p] for p, start, end in windows if start <= when < end), "收盘后")
        row["title"] = f"{row['symbol']} · {phase}披露 · {row['title']}"
    release_section["rows"] = releases
    release_section["summary"] = f"自 {last.close.astimezone(BJ):%m/%d %H:%M} 北京时间美股收盘以来，"
    if sources:
        release_section["summary"] += f"{'、'.join(sources)} 最新公告中有 {len(releases)} 条可核对的美股业绩披露。"
    missing_sources = [s for s in WIRES if s not in sources]
    if missing_sources:
        release_section["summary"] += "本次未能读取 " + "、".join(f"{s}（{data.get(('wire_error', s), '请求未完成')}）" for s in missing_sources) + "。"
    if BACKUP_WIRE in sources:
        release_section["summary"] += f"{BACKUP_WIRE} 为备用公告源，按实际发布的公告列示。"
    elif (reason := data.get(("wire_error", BACKUP_WIRE))):
        release_section["summary"] += f"备用公告源 {BACKUP_WIRE} 请求失败（{reason}）。"
    uncovered = [source for source in missing_sources if source != "GlobeNewswire" or BACKUP_WIRE not in sources]
    return sections, partial or bool(uncovered)
