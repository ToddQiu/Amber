"""Scheduled exchange sessions, including holidays, DST and shortened sessions.

These are planned exchange calendars, not a claim that an exchange is live.
Unexpected suspensions still require the exchange's announcement and quote data.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo


MARKETS = {
    "CN": {"name": "A股", "calendar": "XSHG", "timezone": "Asia/Shanghai"},
    "HK": {"name": "港股", "calendar": "XHKG", "timezone": "Asia/Hong_Kong"},
    "US": {"name": "美股", "calendar": "XNYS", "timezone": "America/New_York"},
    "KR": {"name": "韩股", "calendar": "XKRX", "timezone": "Asia/Seoul"},
}


class CalendarUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class Session:
    market: str
    date: date
    open: datetime
    close: datetime
    source: str


def _exchange_schedule(exchange_calendars, market, year):
    name = MARKETS[market]["calendar"]
    start, end = f"{year}-01-01", f"{year}-12-31"
    try:
        return exchange_calendars.get_calendar(name, start=start, end=end), name
    except ValueError:
        if (market, year) != ("CN", 2027):
            raise
        from exchange_calendars.exchange_calendar_xshg import XSHGExchangeCalendar
        if XSHGExchangeCalendar.bound_max().year >= year:
            raise

    # 4.13.x ends in 2026. Extend this instance only, using the exchange's
    # published closures. Keep XSHG hours, breaks and weekend rules.
    # https://www.sse.com.cn/disclosure/announcement/general/c/c_20261223_10841920.shtml
    import pandas as pd

    class Shanghai2027(XSHGExchangeCalendar):
        @classmethod
        def precomputed_holidays(cls):
            closed = ("01-01", "02-05", "02-08", "02-09", "02-10", "02-11", "02-12",
                      "04-05", "05-03", "05-04", "05-05", "06-09", "09-15",
                      "10-01", "10-04", "10-05", "10-06", "10-07")
            return super().precomputed_holidays().union(pd.to_datetime(["2027-" + day for day in closed]))

    return Shanghai2027(start=start, end=end), "XSHG / SSE 2026-12-23"


class SessionCalendar:
    """Share read-only exchange schedules by year across all workspaces."""

    _cache = {}
    _lock = threading.RLock()

    def _calendar(self, market, year):
        if market not in MARKETS:
            raise ValueError("市场必须是 CN、HK、US 或 KR")
        key = (market, year)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        with self._lock:
            if key not in self._cache:
                try:
                    import exchange_calendars
                    value, source = _exchange_schedule(exchange_calendars, market, year)
                    self._cache[key] = (value, f"exchange-calendars {exchange_calendars.__version__} / {source}")
                except ImportError as error:
                    raise CalendarUnavailable("未安装交易日历依赖，自动早晚报暂不运行") from error
                except (ValueError, OverflowError) as error:
                    raise CalendarUnavailable(f"{MARKETS[market]['name']} {year} 年交易日历尚无有效覆盖，请更新日历依赖") from error
            return self._cache[key]

    def session(self, market: str, day: date) -> Session | None:
        cal, source = self._calendar(market, day.year)
        # first/last session can exclude holidays at the requested year's edges.
        if day < cal.first_session.date() or day > cal.last_session.date():
            return None
        if not cal.is_session(day.isoformat()):
            return None
        return Session(market, day, cal.session_open(day.isoformat()).to_pydatetime(),
                       cal.session_close(day.isoformat()).to_pydatetime(), source)

    def previous(self, market: str, day: date) -> Session:
        for offset in range(1, 46):
            value = self.session(market, day - timedelta(days=offset))
            if value is not None:
                return value
        raise CalendarUnavailable("前一交易日超出可用日历范围")

    def next(self, market: str, day: date) -> Session:
        for offset in range(1, 46):
            value = self.session(market, day + timedelta(days=offset))
            if value is not None:
                return value
        raise CalendarUnavailable("下一交易日超出可用日历范围")

    def last_completed(self, market: str, now: datetime) -> Session:
        day = now.astimezone(ZoneInfo(MARKETS[market]["timezone"])).date()
        current = self.session(market, day)
        if current is not None and current.close <= now:
            return current
        return self.previous(market, day)


def warm_market_calendars(now: datetime | None = None) -> None:
    """Prepare the four public sentiment benchmarks for their local years."""
    now = now or datetime.now(timezone.utc)
    calendar = SessionCalendar()
    for market in ("US", "CN", "HK", "KR"):
        year = now.astimezone(ZoneInfo(MARKETS[market]["timezone"])).year
        try:
            calendar._calendar(market, year)
        except CalendarUnavailable:
            # Leave misses uncached. Callers must still see unavailable years.
            continue


def start_calendar_warmup() -> None:
    """Launch once per local server entry point, never per workspace or request."""
    threading.Thread(target=warm_market_calendars, name="calendar-warmup", daemon=True).start()
