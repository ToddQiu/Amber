from __future__ import annotations

import copy
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time as clock_time, timezone
from typing import Any, Callable
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from .models import iso_utc, utc_now
from .portfolio_chart import ChartDataUnavailable, _fetch_naver_chart, _request_json
from .market_sessions import SessionCalendar
from .startup_cache import SnapshotStore
from .config_store import ConfigStore
from .public_quotes import fetch_tencent_quote


# Yahoo's individual US index pages currently say "Delayed Quote", although the
# exchange-family table says real-time: https://help.yahoo.com/kb/SLN2310.html.
# Use the individual source_url label unless response metadata declares a delay.
INDEX_DEFINITIONS = (
    {"id": "shanghai", "symbol": "000001.SS", "name": "上证指数", "short_name": "000001",
     "english_name": "SSE Composite Index", "market": "CN", "timezone": "Asia/Shanghai",
     "provider_currency": "CNY", "news_query": '"上证指数" OR "上证综指"', "public_delay": "unknown"},
    {"id": "kospi", "symbol": "^KS11", "name": "韩国综合指数", "short_name": "KOSPI",
     "english_name": "KOSPI Composite Index", "market": "KR", "timezone": "Asia/Seoul",
     "provider_currency": "KRW", "news_query": '"KOSPI" index', "public_delay": "unknown"},
    {"id": "star50", "symbol": "000688.SS", "name": "科创50", "short_name": "000688",
     "english_name": "SSE STAR 50 Index", "market": "CN", "timezone": "Asia/Shanghai",
     "provider_currency": "CNY", "news_query": '"科创50" 指数', "public_delay": "unknown"},
    {"id": "sox", "symbol": "^SOX", "name": "费城半导体指数", "short_name": "SOX",
     "english_name": "PHLX Semiconductor Index", "market": "US", "timezone": "America/New_York",
     "provider_currency": "USD", "news_query": '"PHLX Semiconductor" index', "public_delay": "delayed"},
    {"id": "nasdaq", "symbol": "^IXIC", "name": "纳斯达克综合指数", "short_name": "IXIC",
     "english_name": "NASDAQ Composite", "market": "US", "timezone": "America/New_York",
     "provider_currency": "USD", "news_query": '"Nasdaq Composite" index', "public_delay": "delayed"},
)
INDEX_CATALOG = INDEX_DEFINITIONS + (
    {"id": "dow", "symbol": "^DJI", "name": "道琼斯工业平均指数", "short_name": "DJI",
     "english_name": "Dow Jones Industrial Average", "market": "US", "timezone": "America/New_York",
     "provider_currency": "USD", "news_query": '"Dow Jones Industrial Average" index', "public_delay": "delayed"},
    {"id": "sp500", "symbol": "^GSPC", "name": "标普500指数", "short_name": "SPX",
     "english_name": "S&P 500", "market": "US", "timezone": "America/New_York",
     "provider_currency": "USD", "news_query": '"S&P 500" index', "public_delay": "delayed"},
    {"id": "nasdaq100", "symbol": "^NDX", "name": "纳斯达克100指数", "short_name": "NDX",
     "english_name": "NASDAQ 100", "market": "US", "timezone": "America/New_York",
     "provider_currency": "USD", "news_query": '"Nasdaq 100" index', "public_delay": "delayed"},
)


def index_selection(ids: Any) -> tuple[dict, ...]:
    catalog = {d["id"]: d for d in INDEX_CATALOG}
    if (not isinstance(ids, list) or len(ids) > len(catalog)
            or any(not isinstance(key, str) or key not in catalog for key in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("请选择支持的指数，每个指数只能添加一次")
    return tuple(catalog[key] for key in ids)


REFRESH_INTERVAL_SECONDS = 10
IDLE_INTERVAL_SECONDS = 300
FAST_INDEX_IDS = frozenset({"kospi", "star50", "shanghai"})
REFERENCE_SYMBOLS = {"sox": "SOXX", "nasdaq": "NQ.CFD", "nasdaq100": "NQ.CFD"}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _timestamp(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Quote timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _identity(definition: dict) -> dict:
    symbol = quote(definition["symbol"], safe="")
    source, source_url = {
        "kospi": ("Naver Finance", "https://m.stock.naver.com/domestic/index/KOSPI/total"),
        "star50": ("腾讯财经 · 公开参考", "https://gu.qq.com/sh000688"),
        "shanghai": ("腾讯财经 · 公开参考", "https://gu.qq.com/sh000001"),
    }.get(definition["id"], ("Yahoo Finance", f"https://finance.yahoo.com/quote/{symbol}/"))
    return {key: definition[key] for key in ("id", "symbol", "name", "short_name", "english_name", "market", "timezone")} | {
        "instrument_type": "INDEX", "unit": "points", "currency": None,
        "source": source, "source_url": source_url,
        "news_url": "https://www.bing.com/news/search?" + urlencode({"q": definition["news_query"]}),
        "news_kind": "external_search", "news_query": definition["news_query"],
    }


def _empty_quote(definition: dict) -> dict:
    return {**_identity(definition), "price": None, "previous_close": None, "change": None,
            "change_pct": None, "day_high": None, "day_low": None, "quote_time": None,
            "fetched_at": None, "error": None, "restored_from_cache": False,
            "delay_status": definition["public_delay"], "delay_seconds": None,
            "session_start": None, "session_end": None, "market_status": None}


def _fetch_cn_index_sina(definition: dict, timeout_seconds: int, tencent_error: Exception) -> dict:
    """Fallback for 上证/科创50 when Tencent's quote endpoint is unreachable.

    Sina's public quote text (GBK): name, open, previous close, price, high,
    low, ..., date, time. Verified live 2026-12-11.
    """
    import urllib.request

    code = {"shanghai": "sh000001", "star50": "sh000688"}[definition["id"]]
    request = urllib.request.Request(
        f"https://hq.sinajs.cn/list={code}",
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"},
    )
    try:
        with urllib.request.urlopen(request, timeout=min(timeout_seconds, 5)) as response:
            raw = response.read(4096).decode("gbk", errors="replace")
    except Exception as exc:
        raise ValueError(f"指数行情暂不可用（腾讯: {tencent_error}；新浪: {exc}）") from exc
    fields = raw.split('"')[1].split(",") if '"' in raw else []
    try:
        price = _number(fields[3])
        previous = _number(fields[2])
        if price is None or price <= 0:
            raise ValueError("Missing positive finite index value")
        stamp = datetime.strptime(f"{fields[30]} {fields[31]}", "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=ZoneInfo("Asia/Shanghai"))
    except (IndexError, ValueError) as exc:
        raise ValueError(f"指数行情暂不可用（腾讯: {tencent_error}；新浪响应无效）") from exc
    return {**_empty_quote(definition), "price": price, "previous_close": previous,
            "change": price - previous if previous else None,
            "change_pct": _number((price / previous - 1) * 100) if previous else None,
            "quote_time": iso_utc(stamp), "day_high": _number(fields[4]), "day_low": _number(fields[5]),
            "provider_currency": "CNY", "delay_seconds": None, "delay_status": "unknown",
            "market_status": None, "source": "新浪财经 · 公开参考",
            "source_url": f"https://finance.sina.com.cn/realstock/company/{code}/nc.shtml"}


def _fetch_index_quote(definition: dict, timeout_seconds: int) -> dict:
    if definition["id"] == "kospi":
        return _fetch_kospi_quote(definition, timeout_seconds)
    if definition["id"] in {"star50", "shanghai"}:
        try:
            row = fetch_tencent_quote("CN", definition["symbol"], min(timeout_seconds, 5))
        except Exception as exc:
            return _fetch_cn_index_sina(definition, timeout_seconds, exc)
        previous = row["previous_close"]
        return {**_empty_quote(definition), **{key: row[key] for key in (
            "price", "previous_close", "change_pct", "quote_time", "day_high", "day_low")},
            "change": row["price"] - previous if previous else None, "provider_currency": "CNY",
            "delay_seconds": 0 if row.get("status") == "live" else None,
            "market_status": "OPEN" if row.get("status") == "live" else None}
    from .public_quotes import cnbc_us_price
    from .us_sessions import us_scheduled_periods, session_at
    now = utc_now()
    periods = us_scheduled_periods(now)
    session = session_at(periods, now.timestamp())
    if session == "regular":
        # Regular hours: CNBC first (fresh quote), Yahoo as fallback.
        try:
            tick = cnbc_us_price(definition["symbol"], min(timeout_seconds, 5))
            return {**_empty_quote(definition), **tick, "provider_currency": "USD", "currency": None,
                    "session_start": periods["regular"]["start"], "session_end": periods["regular"]["end"],
                    "delay_seconds": 0, "delay_status": "reported_realtime"}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            cnbc_error = exc
        try:
            return _fetch_yahoo_index_quote(definition, timeout_seconds)
        except Exception as exc:
            raise ValueError(f"指数行情暂不可用（CNBC: {cnbc_error}；Yahoo: {exc}）") from exc
    # Outside regular hours Yahoo used to be the only source, and its chart
    # API now returns 429 for unauthenticated requests. Try it first (its
    # fixtures stay mockable in tests), then fall back to CNBC's last quote,
    # accepted stale and labelled delayed instead of leaving the index blank.
    try:
        return _fetch_yahoo_index_quote(definition, timeout_seconds)
    except Exception as exc:
        yahoo_error = exc
    try:
        tick = cnbc_us_price(definition["symbol"], min(timeout_seconds, 5), allow_stale=True, now=now)
        quote_age = (now - _timestamp(tick["quote_time"])).total_seconds() if tick.get("quote_time") else None
        fresh = tick.get("quote_time_basis") != "scheduled_close" and quote_age is not None and 0 <= quote_age <= 120
        regular = periods.get("regular", {})
        return {**_empty_quote(definition), **tick, "provider_currency": "USD", "currency": None,
                "session_start": regular.get("start"), "session_end": regular.get("end"),
                "delay_seconds": 0 if fresh else None, "delay_status": "reported_realtime" if fresh else "delayed"}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"指数行情暂不可用（Yahoo: {yahoo_error}；CNBC: {exc}）") from exc


def _fetch_yahoo_index_quote(definition: dict, timeout_seconds: int) -> dict:
    encoded = quote(definition["symbol"], safe="")
    payload = _request_json(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1d&range=1d&includePrePost=false",
        timeout_seconds=timeout_seconds,
    )
    try:
        result = payload["chart"]["result"][0]
        meta = result["meta"]
        if (meta["symbol"] != definition["symbol"] or meta["instrumentType"] != "INDEX"
                or meta["currency"] != definition["provider_currency"]):
            raise ValueError("Index identity mismatch (ETF proxies are not accepted)")
        stamp = _number(meta["regularMarketTime"])
        if stamp is None or stamp <= 0:
            raise ValueError("Missing quote timestamp")
        timestamp = datetime.fromtimestamp(stamp, timezone.utc)
        price = _number(meta["regularMarketPrice"])
        if price is None or price <= 0:
            raise ValueError("Missing positive finite index value")
    except (KeyError, IndexError, TypeError, OverflowError, OSError) as exc:
        raise ValueError("Invalid index response") from exc
    previous = _number(meta.get("previousClose")) or _number(meta.get("chartPreviousClose"))
    previous = previous if previous and previous > 0 else None
    delay_minutes = _number(meta.get("exchangeDataDelayedBy"))
    delay_seconds = delay_minutes * 60 if delay_minutes is not None and 0 <= delay_minutes <= 1440 else None
    delay_status = definition["public_delay"] if delay_seconds is None else "delayed" if delay_seconds else "reported_realtime"
    period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    start, end = _number(period.get("start")), _number(period.get("end"))
    if start is None or end is None or not 0 < start < end or end - start > 86400:
        start = end = None
    high, low = _number(meta.get("regularMarketDayHigh")), _number(meta.get("regularMarketDayLow"))
    return {**_empty_quote(definition), "price": price, "quote_time": iso_utc(timestamp),
            "previous_close": previous, "change": price - previous if previous else None,
            "change_pct": _number((price / previous - 1) * 100) if previous else None,
            "day_high": high if high and high >= price else None,
            "day_low": low if low and 0 < low <= price else None,
            "provider_currency": meta["currency"], "delay_status": delay_status,
            "delay_seconds": delay_seconds, "session_start": start, "session_end": end}


def _fetch_kospi_quote(definition: dict, timeout_seconds: int) -> dict:
    try:
        return _fetch_kospi_polling(definition, timeout_seconds)
    except (OSError, ChartDataUnavailable) as exc:
        last_error = exc
    # Only transport failures take this path. Invalid polling identities still fail.
    now = utc_now()
    calendar = SessionCalendar()
    today = calendar.session("KR", now.astimezone(ZoneInfo("Asia/Seoul")).date())
    if today and today.open <= now < today.close:
        try:
            chart = _fetch_naver_chart("KR", "^KS11", "1d", "intraday", timeout_seconds)
            stats = chart["stats"]
            stamp = datetime.fromtimestamp(stats["latest_timestamp"], timezone.utc)
            if today.open <= stamp <= now:
                price, previous = stats["latest"], stats["previous_close"]
                return {**_empty_quote(definition), "price": price, "quote_time": iso_utc(stamp),
                        "previous_close": previous, "change": price - previous if previous else None,
                        "change_pct": _number((price / previous - 1) * 100) if previous else None,
                        "day_high": stats["high"], "day_low": stats["low"],
                        "provider_currency": "KRW", "delay_status": "delayed",
                        "source_note": "Naver 分时参考（轮询接口暂不可用）"}
        except (OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            last_error = f"{last_error}；分时: {exc}"

    # /day may contain just today's unfinished bar. Never assign a future close.
    completed = calendar.last_completed("KR", now)
    import json as _json
    import urllib.request as _request

    request = _request.Request("https://api.stock.naver.com/chart/domestic/index/KOSPI/day",
                               headers={"User-Agent": "Mozilla/5.0"})
    try:
        with _request.urlopen(request, timeout=timeout_seconds) as response:
            rows = _json.loads(response.read(200_000))
        by_day = {str(r["localDate"]): r for r in rows}
        last = by_day[completed.date.strftime("%Y%m%d")]
        price = _number(last["closePrice"])
        if price is None or price <= 0:
            raise ValueError("Missing positive finite index value")
        stamp = completed.close
        prior_day = calendar.previous("KR", completed.date).date.strftime("%Y%m%d")
        previous = _number(by_day.get(prior_day, {}).get("closePrice"))
        previous = previous if previous and previous > 0 else None
    except (KeyError, IndexError, TypeError, ValueError, OSError) as exc:
        raise ValueError(f"KOSPI 行情暂不可用（轮询: {last_error}；日线: {exc}）") from exc
    return {**_empty_quote(definition), "price": price, "quote_time": iso_utc(stamp),
            "previous_close": previous, "change": price - previous if previous else None,
            "change_pct": _number((price / previous - 1) * 100) if previous else None,
            "day_high": _number(last.get("highPrice")), "day_low": _number(last.get("lowPrice")),
            "provider_currency": "KRW", "delay_seconds": None, "delay_status": "delayed",
            "market_status": None, "quote_time_basis": "scheduled_close",
            "source_note": "Naver 日线收盘，时间取 XKRX 交易日历收盘时刻"}


def _fetch_kospi_polling(definition: dict, timeout_seconds: int) -> dict:
    payload = _request_json("https://polling.finance.naver.com/api/realtime/domestic/index/KOSPI",
                            timeout_seconds=timeout_seconds)
    try:
        row = payload["datas"][0]
        exchange = row["stockExchangeType"]
        if row["itemCode"] != "KOSPI" or row["symbolCode"] != "KOSPI" or exchange["zoneId"] != "Asia/Seoul":
            raise ValueError("KOSPI index identity mismatch")
        price = _number(row["closePriceRaw"])
        if price is None or price <= 0:
            raise ValueError("Missing positive finite index value")
        stamp = _timestamp(row["localTradedAt"])
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("Invalid KOSPI response") from exc
    change = _number(row.get("compareToPreviousClosePriceRaw"))
    previous = _number(price - change) if change is not None else None
    previous = previous if previous and previous > 0 else None
    delay = _number(exchange.get("delayTime"))
    delay = delay * 60 if delay is not None and 0 <= delay <= 1440 else None
    high, low = _number(row.get("highPriceRaw")), _number(row.get("lowPriceRaw"))
    return {**_empty_quote(definition), "price": price, "quote_time": iso_utc(stamp),
            "previous_close": previous, "change": change,
            "change_pct": _number((price / previous - 1) * 100) if previous else None,
            "day_high": high if high and high >= price else None,
            "day_low": low if low and 0 < low <= price else None,
            "provider_currency": "KRW", "delay_seconds": delay,
            "delay_status": "unknown" if delay is None else "reported_realtime" if delay == 0 else "delayed",
            "market_status": row.get("marketStatus")}


def _session_state(definition: dict, row: dict, now: datetime) -> tuple[str, str]:
    local = now.astimezone(ZoneInfo(definition["timezone"]))
    clock = local.time().replace(tzinfo=None)
    hours = {"KR": (clock_time(9), clock_time(15, 30)),
             "CN": (clock_time(9, 30), clock_time(15)),
             "US": (clock_time(9, 30), clock_time(16))}
    opening, closing = hours[definition["market"]]
    basis = "regular_hours_not_holiday_calendar"
    # shortcut: no exchange holiday calendar; uncertain weekdays remain unknown.
    if local.weekday() >= 5 or clock < opening or clock >= closing:
        return "closed", basis
    if definition["market"] == "CN" and clock_time(11, 30) <= clock < clock_time(13):
        return "break", basis
    if definition["id"] in FAST_INDEX_IDS and row.get("market_status") in {"OPEN", "CLOSE"} and row.get("quote_time"):
        if _timestamp(row["quote_time"]).astimezone(local.tzinfo).date() == local.date():
            return ("open" if row["market_status"] == "OPEN" else "closed"), "provider_session"
    try:
        start, end = float(row["session_start"]), float(row["session_end"])
        session_date = datetime.fromtimestamp(start, local.tzinfo).date()
        if session_date == local.date() and start < end:
            return ("open" if start <= now.timestamp() < end else "closed"), "provider_session"
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    return "unknown", basis


class IndexMonitor:
    """User-selected real indices with nonblocking reads and single-flight refresh."""

    def __init__(self, *, interval_seconds: int = REFRESH_INTERVAL_SECONDS,
                 timeout_seconds: int = 10, now: Callable[[], datetime] = utc_now,
                 snapshot_store: SnapshotStore | None = None, config_store: ConfigStore | None = None):
        self.interval_seconds = max(10, int(interval_seconds))
        self.timeout_seconds = timeout_seconds
        self.now = now
        self._snapshot_store = snapshot_store
        self._config_store = config_store
        ids = config_store.read().get("index_watchlist", [d["id"] for d in INDEX_DEFINITIONS]) if config_store else [d["id"] for d in INDEX_DEFINITIONS]
        self._definitions = index_selection(ids)
        self._generation = 0
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._research_thread: threading.Thread | None = None
        self._next_research_at = 0.0
        self._next_refresh_at = 0.0
        self._references: dict[str, dict] = {}
        self._reference_fetched_at: dict[str, datetime] = {}
        self._snapshot = {"schema_version": 1, "updated_at": None, "interval_seconds": self.interval_seconds,
                          "quotes": [_empty_quote(d) for d in self._definitions], "research_inputs": {}, "research_errors": {}}
        saved = snapshot_store.load("indices") if snapshot_store else None
        if isinstance(saved, dict) and saved.get("schema_version") == 1 and isinstance(saved.get("quotes"), list):
            for key in ("research_inputs", "research_errors"):
                if isinstance(saved.get(key), dict):
                    self._snapshot[key] = copy.deepcopy(saved[key])
            for index, definition in enumerate(self._definitions):
                for row in saved["quotes"]:
                    if not isinstance(row, dict) or row.get("symbol") != definition["symbol"]:
                        continue
                    if row.get("source") != _identity(definition)["source"]:
                        continue
                    try:
                        self._validate(row, definition, self.now())
                    except (ValueError, TypeError):
                        continue
                    restored = {key: copy.deepcopy(row[key]) for key in _empty_quote(definition) if key in row}
                    self._snapshot["quotes"][index].update(restored)
                    self._snapshot["quotes"][index].update(_identity(definition), restored_from_cache=True,
                                                          error="Cached quote awaiting source confirmation")
        self._extra_watchers: dict[str, tuple[dict, ...]] = {}
        self._rows_by_id: dict[str, dict] = {row["id"]: copy.deepcopy(row) for row in self._snapshot["quotes"]}

    def _all_definitions(self) -> tuple[dict, ...]:
        seen = {}
        for definition in self._definitions:
            seen[definition["id"]] = definition
        for extra in self._extra_watchers.values():
            for definition in extra:
                seen.setdefault(definition["id"], definition)
        return tuple(seen.values())

    def watch_extra(self, key: str, ids: Any) -> None:
        definitions = index_selection(ids)
        added = False
        with self._lock:
            self._extra_watchers[key] = definitions
            for definition in definitions:
                if definition["id"] not in self._rows_by_id:
                    self._rows_by_id[definition["id"]] = _empty_quote(definition)
                    added = True
            if added:
                self._next_refresh_at = 0.0
                self._next_research_at = 0.0
        if added:
            self._wake.set()

    def unwatch_extra(self, key: str) -> None:
        with self._lock:
            self._extra_watchers.pop(key, None)

    def configure(self, ids: Any) -> dict:
        definitions = index_selection(ids)
        with self._lock:
            # Persist before changing memory so a failed disk write cannot report success.
            if self._config_store:
                self._config_store.set_value("index_watchlist", list(ids))
            rows = {row["id"]: row for row in self._snapshot["quotes"]}
            self._definitions = definitions
            self._snapshot["quotes"] = [rows.get(d["id"], self._rows_by_id.get(d["id"], _empty_quote(d))) for d in definitions]
            for quote_row in self._snapshot["quotes"]:
                self._rows_by_id.setdefault(quote_row["id"], copy.deepcopy(quote_row))
            self._generation += 1
            self._next_refresh_at = 0.0
            self._next_research_at = 0.0
        self._wake.set()
        return self.snapshot()

    @staticmethod
    def _validate(row: dict, definition: dict, now: datetime) -> None:
        if row.get("symbol") != definition["symbol"] or row.get("instrument_type") != "INDEX":
            raise ValueError("Index identity mismatch")
        if not isinstance(row.get("price"), (int, float)):
            raise ValueError("Index value must be a number")
        price = _number(row.get("price"))
        if price is None or price <= 0:
            raise ValueError("Invalid index value")
        timestamp = _timestamp(row.get("quote_time"))
        if timestamp.timestamp() <= 0 or (timestamp - now).total_seconds() > 60:
            raise ValueError("Invalid or future quote timestamp")

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            result = copy.deepcopy(self._snapshot)
            definitions = self._definitions
            references = copy.deepcopy(self._references)
            research_running = bool(self._research_thread and self._research_thread.is_alive())
        return self._build_snapshot(definitions, result, references, research_running)

    def snapshot_for(self, ids: Any) -> dict[str, Any]:
        definitions = index_selection(ids)
        with self._lock:
            result = {
                "schema_version": self._snapshot.get("schema_version", 1),
                "updated_at": self._snapshot.get("updated_at"),
                "interval_seconds": self.interval_seconds,
                "quotes": [copy.deepcopy(self._rows_by_id.get(d["id"], _empty_quote(d))) for d in definitions],
                "research_inputs": copy.deepcopy(self._snapshot.get("research_inputs", {})),
                "research_errors": copy.deepcopy(self._snapshot.get("research_errors", {})),
            }
            references = copy.deepcopy(self._references)
            research_running = bool(self._research_thread and self._research_thread.is_alive())
        return self._build_snapshot(definitions, result, references, research_running)

    def _build_snapshot(self, definitions, result, references, research_running) -> dict[str, Any]:
        from .index_outlook import build_index_research
        result["selected_ids"] = [d["id"] for d in definitions]
        result["catalog"] = [_identity(d) for d in INDEX_CATALOG]
        result["research_refresh_in_progress"] = research_running
        research_inputs = result.pop("research_inputs", {})
        research_errors = result.pop("research_errors", {})
        now = self.now()
        for definition, row in zip(definitions, result["quotes"]):
            row["session_state"], row["session_basis"] = _session_state(definition, row, now)
            age = (now - _timestamp(row["quote_time"])).total_seconds() if row["quote_time"] else None
            row["quote_age_seconds"] = age
            row["cached"] = bool(row["restored_from_cache"] or row["error"])
            realtime = row.get("delay_seconds") == 0
            declared_delay = _number(row.get("delay_seconds"))
            threshold = 30 if realtime else 120 + (declared_delay or 0)
            # The Yahoo feed may omit its delay duration; keep that uncertainty explicit.
            if declared_delay is None and row["delay_status"] == "delayed":
                threshold = 1800
            if row["price"] is None:
                row["status"] = "unavailable" if row["error"] else "waiting"
            elif row["cached"] or age is not None and age < 0:
                row["status"] = "stale"
            elif row["session_state"] in {"closed", "break"}:
                row["status"] = row["session_state"]
            elif age is None or age > threshold:
                row["status"] = "stale"
            else:
                row["status"] = "live" if realtime and row["session_state"] == "open" else "delayed" if row["delay_status"] == "delayed" else "available"
            reference_symbol = REFERENCE_SYMBOLS.get(definition["id"])
            if reference_symbol and reference_symbol in references:
                from .index_references import evaluate_reference
                row["reference"] = evaluate_reference(row, references[reference_symbol], now)
            row["research"] = build_index_research(definition, row, research_inputs.get(definition["id"], {}),
                                                   now=now, errors=research_errors.get(definition["id"], {}))
        usable = [row for row in result["quotes"] if row["price"] is not None]
        result["status"] = "waiting" if not usable and not any(q["error"] for q in result["quotes"]) else (
            "error" if not usable else "partial" if len(usable) < len(definitions) or any(q["status"] == "stale" for q in usable)
            else "closed" if all(q["session_state"] in {"closed", "break"} for q in usable) else "ready")
        result["as_of"] = iso_utc(now)
        result["refresh_in_progress"] = self._refresh_lock.locked()
        result["restored_from_cache"] = any(q["restored_from_cache"] for q in result["quotes"])
        result["errors"] = [f'{q["symbol"]}: {q["error"]}' for q in result["quotes"] if q["error"]]
        return result

    def refresh(self, *, force: bool = False) -> dict[str, Any]:
        if not self._refresh_lock.acquire(blocking=False):
            return self.snapshot()
        try:
            if not force and time.monotonic() < self._next_refresh_at:
                result = self.snapshot()
                result["refresh_in_progress"] = False
                return result
            with self._lock:
                primary_definitions, generation = self._definitions, self._generation
                definitions = self._all_definitions()
                existing_primary = {r["id"]: r for r in self._snapshot["quotes"]}
                rows = [copy.deepcopy(existing_primary.get(d["id"], self._rows_by_id.get(d["id"], _empty_quote(d))))
                        for d in definitions]
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="index-quote") as executor:
                jobs = {executor.submit(_fetch_index_quote, definition, self.timeout_seconds): (i, definition)
                        for i, definition in enumerate(definitions)
                        if force or definition["id"] in FAST_INDEX_IDS or not rows[i].get("fetched_at")
                        or (definition["market"] == "US" and _session_state(definition, rows[i], self.now())[0] not in {"closed", "break"})
                        or (self.now() - _timestamp(rows[i]["fetched_at"])).total_seconds() >= 60}
                for future in as_completed(jobs):
                    index, definition = jobs[future]
                    try:
                        row = future.result()
                        fetched_at = self.now()
                        self._validate(row, definition, fetched_at)
                        prior_time = rows[index].get("quote_time")
                        if prior_time and _timestamp(row["quote_time"]) < _timestamp(prior_time):
                            prior = rows[index]
                            backwards = (_timestamp(prior_time) - _timestamp(row["quote_time"])).total_seconds()
                            same_values = all(row.get(key) == prior.get(key) for key in (
                                "price", "previous_close", "day_high", "day_low"))
                            same_day = _timestamp(prior_time).astimezone(ZoneInfo(definition["timezone"])).date() == _timestamp(row["quote_time"]).astimezone(ZoneInfo(definition["timezone"])).date()
                            if (backwards <= 2 and same_values and same_day
                                    and row.get("source") == prior.get("source")
                                    and _session_state(definition, prior, fetched_at)[0] == "closed"):
                                row = prior
                            else:
                                raise ValueError("Older source quote rejected; keeping last valid value")
                        rows[index] = {**row, **_identity(definition), "source":row["source"], "source_url":row["source_url"], "fetched_at": iso_utc(fetched_at),
                                       "error": None, "restored_from_cache": False}
                    except Exception as exc:
                        rows[index]["error"] = f"{type(exc).__name__}: {exc}"[:400]
                    with self._lock:
                        self._rows_by_id[definition["id"]] = copy.deepcopy(rows[index])
                        if generation == self._generation:
                            for idx, d in enumerate(self._definitions):
                                if d["id"] == definition["id"]:
                                    self._snapshot["quotes"][idx] = copy.deepcopy(rows[index])
            self._refresh_references(definitions, force=force)
            with self._lock:
                # An older in-flight response must not undo an edited selection.
                if generation != self._generation:
                    return self.snapshot()
                for definition, row in zip(definitions, rows):
                    self._rows_by_id[definition["id"]] = copy.deepcopy(row)
                primary_rows = [copy.deepcopy(self._rows_by_id.get(d["id"], _empty_quote(d))) for d in primary_definitions]
                self._snapshot.update(quotes=primary_rows, updated_at=iso_utc(self.now()))
                payload = copy.deepcopy(self._snapshot)
                idle = all(_session_state(d, q, self.now())[0] in {"closed", "break"}
                           for d, q in zip(definitions, rows))
                reference_symbols = {REFERENCE_SYMBOLS[d["id"]] for d in definitions if d["id"] in REFERENCE_SYMBOLS}
                idle_interval = 10 if reference_symbols else IDLE_INTERVAL_SECONDS
                self._next_refresh_at = time.monotonic() + (max(idle_interval, self.interval_seconds) if idle else self.interval_seconds)
            if self._snapshot_store:
                self._snapshot_store.save("indices", payload)
        finally:
            self._refresh_lock.release()
        return self.snapshot()

    def _refresh_references(self, definitions: tuple[dict, ...], *, force: bool) -> None:
        from .index_references import empty_index_reference, fetch_index_reference
        symbols = {REFERENCE_SYMBOLS[d["id"]] for d in definitions if d["id"] in REFERENCE_SYMBOLS}
        now = self.now()
        due = [symbol for symbol in symbols if force or symbol not in self._reference_fetched_at
               or (now - self._reference_fetched_at[symbol]).total_seconds() >= self.interval_seconds]
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="index-reference") as executor:
            jobs = {executor.submit(fetch_index_reference, symbol, min(self.timeout_seconds, 6), now): symbol
                    for symbol in due}
            for future in as_completed(jobs):
                symbol = jobs[future]
                try:
                    reference = future.result()
                except Exception as exc:
                    reference = {**empty_index_reference(symbol), **self._references.get(symbol, {}), "active": False,
                                 "error": f"{type(exc).__name__}: {exc}"[:400]}
                with self._lock:
                    self._references[symbol] = reference
                    self._reference_fetched_at[symbol] = self.now()

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, name="index-monitor", daemon=True)
            self._thread.start()

    def _schedule_research(self) -> None:
        # Slow public chart/news sources never delay ten-second quotes or API reads.
        with self._lock:
            if (self._stop_event.is_set() or time.monotonic() < self._next_research_at
                    or self._research_thread and self._research_thread.is_alive()):
                return
            self._research_thread = threading.Thread(target=self._refresh_research, name="index-research", daemon=True)
            self._research_thread.start()

    def _refresh_research(self) -> None:
        from .index_outlook import collect_index_inputs
        with self._lock:
            definitions, generation = self._all_definitions(), self._generation
            previous = copy.deepcopy(self._snapshot["research_inputs"])
        any_error = False
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="index-research-source") as executor:
            jobs = {executor.submit(collect_index_inputs, d, previous.get(d["id"]), now=self.now(),
                                    timeout=min(self.timeout_seconds, 6)): d for d in definitions if not self._stop_event.is_set()}
            for future in as_completed(jobs):
                definition = jobs[future]
                try:
                    inputs, errors = future.result()
                except Exception as exc:
                    inputs, errors = previous.get(definition["id"], {}), {"collection": f"{type(exc).__name__}: {exc}"[:240]}
                any_error = any_error or bool(errors)
                with self._lock:
                    if generation == self._generation and not self._stop_event.is_set():
                        self._snapshot["research_inputs"][definition["id"]] = inputs
                        self._snapshot["research_errors"][definition["id"]] = errors
        payload = None
        with self._lock:
            if generation == self._generation and not self._stop_event.is_set():
                self._next_research_at = time.monotonic() + (60 if any_error else 300)
                payload = copy.deepcopy(self._snapshot)
        if self._snapshot_store and payload is not None:
            self._snapshot_store.save("indices", payload)

    def shutdown(self) -> None:
        self._stop_event.set()
        self._wake.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2)
        # Serialize final persistence with any in-flight refresh, never overwrite newer values.
        with self._refresh_lock:
            if self._snapshot_store:
                with self._lock:
                    self._snapshot_store.save("indices", copy.deepcopy(self._snapshot), force=True)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake.clear()
            self.refresh()
            self._schedule_research()
            self._wake.wait(self.interval_seconds)
