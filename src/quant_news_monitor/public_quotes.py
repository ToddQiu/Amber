"""Small public quote fallback. Provider time is retained, never replaced by fetch time."""
import math
import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from .market_sessions import SessionCalendar, CalendarUnavailable

_CALENDAR = SessionCalendar()

CNBC_INDICES = {"^SOX": ".SOX", "^IXIC": ".IXIC", "^DJI": ".DJI", "^GSPC": ".SPX", "^NDX": ".NDX"}


def cnbc_quote(symbol, timeout):
    query = urlencode({"symbols": symbol, "requestMethod": "itv", "noform": 1, "partnerId": 2,
                       "fund": 1, "exthrs": 1, "output": "json"})
    url = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?" + query
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as response:
        payload = json.loads(response.read(200_000))
    rows = (payload.get("FormattedQuoteResult") or {}).get("FormattedQuote") or []
    if len(rows) != 1 or rows[0].get("symbol") != symbol or str(rows[0].get("realTime")).lower() != "true":
        raise ValueError("CNBC 未提供该标的实时行情")
    return rows[0]


def cnbc_us_price(symbol, timeout, *, allow_stale=False, now=None):
    from .us_sessions import session_at, us_quote_fields, us_scheduled_periods
    code = CNBC_INDICES.get(symbol, symbol)
    row = cnbc_quote(code, timeout)
    kind = "INDEX" if symbol in CNBC_INDICES else "STOCK"
    if (row.get("symbol") != code or row.get("type") != kind or row.get("currencyCode") != "USD"
            or row.get("countryCode", "US") != "US"):
        raise ValueError("CNBC 行情类别或币种不符")
    source = {"symbol": symbol, "currency": "USD", "source": "CNBC", "source_url": "https://www.cnbc.com/quotes/" + code}
    if kind == "INDEX" and allow_stale and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row.get("last_time"))):
        # A date-only record has no tick time. Only the most recent completed
        # session may supply a labelled close, including shortened sessions.
        now = now or datetime.now(timezone.utc)
        today = _CALENDAR.session("US", now.astimezone(ZoneInfo("America/New_York")).date())
        if today and today.open <= now < today.close:
            raise ValueError("盘中不可用日期代替实时指数报价")
        session = _CALENDAR.last_completed("US", now)
        price = float(str(row["last"]).replace(",", ""))
        if session.date.isoformat() != row["last_time"] or not math.isfinite(price) or price <= 0:
            raise ValueError("CNBC 未提供最近已收盘交易日的指数值")
        # previous_day_closing can already refer to this close after rollover.
        return dict(source, price=price, quote_time=session.close.isoformat(), quote_time_basis="scheduled_close",
                    source_note="CNBC 仅提供日期，时间取 XNYS 交易日历收盘时刻",
                    previous_close=None, change=None, change_pct=None)
    def tick(data):
        stamp = datetime.fromisoformat(data["last_time"])
        price = float(str(data["last"]).replace(",", ""))
        if stamp.tzinfo is None or not math.isfinite(price) or price <= 0:
            raise ValueError("CNBC 无有效价格或时间")
        # A just-traded CNBC tick can lead the PC clock by a fraction of a
        # second. Wait for its actual time; never relabel or move the trade.
        lead = (stamp - (now or datetime.now(timezone.utc))).total_seconds()
        if now is None and 0 < lead <= min(2, timeout):
            time.sleep(lead)
        if stamp > (now or datetime.now(timezone.utc)):
            raise ValueError("CNBC 行情时间在未来")
        return stamp, price
    stamp, regular = tick(row)
    previous = float(str(row.get("previous_day_closing") or 0).replace(",", ""))
    if kind == "INDEX":
        if not allow_stale:
            received = now or datetime.now(timezone.utc)
            periods = us_scheduled_periods(received)
            if (session_at(periods, received.timestamp()) != "regular"
                    or session_at(periods, stamp.timestamp()) != "regular"
                    or not 0 <= (received - stamp).total_seconds() <= 30):
                raise ValueError("尚未取得当前指数点位")
        return dict(source, price=regular, quote_time=stamp.isoformat(), previous_close=previous or None,
                    change=regular-previous if previous else None, change_pct=(regular/previous-1)*100 if previous else None)
    meta = dict(symbol=symbol, currency="USD", exchangeTimezoneName="America/New_York", instrumentType="EQUITY",
                regularMarketTime=stamp.timestamp(), regularMarketPrice=regular, previousClose=previous)
    extra = row.get("ExtendedMktQuote") or {}
    latest = dict(meta, regularMarketPreviousClose=previous, exchangeDataDelayedBy=0)
    if phase := {"PRE_MKT": "pre", "POST_MKT": "post"}.get(extra.get("type")):
        when, price = tick(extra)
        latest.update({phase+"MarketTime": when.timestamp(), phase+"MarketPrice": price})
    fields = us_quote_fields({"meta":meta}, latest=latest, now=now)
    if fields.get("status") != "live" or fields.get("quote_session") == "overnight":
        raise ValueError("CNBC 暂无本时段实时成交")
    venue = extra.get("source") if fields["quote_session"] in {"pre", "post"} else row.get("exchange")
    if fields["quote_session"] == "regular":
        from .us_sessions import number
        for key in ("high", "low"):
            value = number(str(row.get(key)).replace(",", ""))
            if value and value > 0 and (value >= regular if key == "high" else value <= regular):
                fields["day_" + key] = value
        fields["name"] = row.get("altName") or row.get("name")
    return {**source, **fields, "source_note": "CNBC · " + str(venue or "美股行情")}


def fetch_korean_quote(symbol, timeout, *, now=None):
    code, suffix = symbol.split(".")
    if not re.fullmatch(r"[0-9A-Z]{6}", code) or suffix not in {"KS", "KQ"}:
        raise ValueError("韩国证券代码无效")
    url = f"https://polling.finance.naver.com/api/realtime/domestic/stock/{code}"
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as response:
        row = (json.loads(response.read(200_000)).get("datas") or [{}])[0]
    exchange = row.get("stockExchangeType") or {}
    if row.get("itemCode") != code or exchange.get("code") != suffix or exchange.get("delayTime") != 0:
        raise ValueError("韩国实时源证券或行情权限不匹配")
    choices = [(row, "closePrice", row.get("marketStatus"), "KRX")]
    for key in ("overMarketPriceInfo", "nxtOverMarketPriceInfo"):
        if extra := row.get(key):
            venue = "NXT" if key == "nxtOverMarketPriceInfo" or extra.get("tradingSessionType") in {"PRE_MARKET", "AFTER_MARKET"} else "韩国综合行情"
            choices.append((extra, "overPrice", extra.get("overMarketStatus"), venue))
    received = now or datetime.now(timezone.utc)
    latest = received if now else received + timedelta(seconds=2)
    candidates = []
    for data, key, state, venue in choices:
        try:
            price = float(str(data[key]).replace(",", ""))
            stamp = datetime.fromisoformat(data["localTradedAt"])
            diff = float(str(data["compareToPreviousClosePrice"]).replace(",", ""))
        except (KeyError, TypeError, ValueError):
            continue
        if stamp.tzinfo and stamp <= latest and math.isfinite(price) and price > 0 and math.isfinite(diff):
            candidates.append((stamp, price, diff, state, venue))
    if not candidates:
        raise ValueError("韩国行情缺少有效交易时间")
    stamp, price, diff, state, venue = max(candidates, key=lambda v: (v[3] == "OPEN" and (received-v[0]).total_seconds() <= 120, v[0]))
    # Naver's sub-second clock can run slightly ahead of the workstation.
    if stamp > received:
        time.sleep((stamp-received).total_seconds())
    fresh = 0 <= ((now or datetime.now(timezone.utc))-stamp).total_seconds() <= 120
    trading = any(choice[2] == "OPEN" for choice in choices)
    status = "live" if state == "OPEN" and fresh else "closed" if state == "CLOSE" and not trading else "stale"
    base = price - diff
    daily = row.get("integratedPriceInfo") or row
    def daily_price(key):
        try:
            value = float(str(daily[key]).replace(",", ""))
            return value if math.isfinite(value) and value > 0 else None
        except (KeyError, TypeError, ValueError):
            return None
    return {"symbol": symbol, "market": "KR", "currency": "KRW", "price": price, "name": row.get("stockName"),
            "day_high": daily_price("highPrice"), "day_low": daily_price("lowPrice"),
            "previous_close": base if base > 0 else None, "change_pct": 100*diff/base if base > 0 else None,
            "quote_time": stamp.isoformat(), "status": status, "price_label": venue + " 行情",
            "source": "Naver Finance / " + venue, "source_url": f"https://m.stock.naver.com/domestic/stock/{code}/total"}


def tencent_code(market, symbol):
    if market == "US" and re.fullmatch(r"[A-Z][A-Z0-9.-]{0,23}", symbol):
        return "us" + symbol
    code = symbol.split(".")[0]
    if market == "HK" and symbol == "^HSI":
        return "hkHSI"
    if market == "HK" and code.isdigit():
        return "hk" + code.zfill(5)
    if market == "CN" and re.fullmatch(r"\d{6}\.(SS|SZ|BJ)", symbol):
        return {"SS": "sh", "SZ": "sz", "BJ": "bj"}[symbol[-2:]] + code
    raise ValueError("备用行情不支持该证券")


def parse_tencent(text, market, symbol, *, realtime=False):
    key = tencent_code(market, symbol)
    if realtime and market == "HK":
        key = "r_" + key
    match = re.fullmatch(r'\s*v_' + re.escape(key) + r'="([^"\r\n]+)";\s*', text)
    if not match:
        raise ValueError("备用来源证券代码不符")
    parts = match[1].split("~")
    if len(parts) < 47 or not parts[1]:
        raise ValueError("备用来源字段不足")
    actual = parts[2].split(".")[0]
    requested = "HSI" if market == "HK" and symbol == "^HSI" else symbol.split(".")[0] if market != "US" else symbol
    if (actual.lstrip("0") if market != "US" else actual) != (requested.lstrip("0") if market != "US" else requested):
        raise ValueError("备用来源主体不符")
    def number(index):
        try:
            value = float(parts[index])
            return value if math.isfinite(value) else None
        except (ValueError, IndexError):
            return None
    price, previous = number(3), number(4)
    if not price or price <= 0:
        raise ValueError("备用来源价格无效")
    fmt, zone = ("%Y%m%d%H%M%S", "Asia/Shanghai") if market == "CN" else ("%Y/%m/%d %H:%M:%S", "Asia/Hong_Kong") if market == "HK" else ("%Y-%m-%d %H:%M:%S", "America/New_York")
    moment = datetime.strptime(parts[30], fmt).replace(tzinfo=ZoneInfo(zone)).astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    if (moment - now).total_seconds() > 60:
        raise ValueError("备用来源报价时间在未来")
    currency = {"US": "USD", "CN": "CNY", "HK": "HKD"}[market]
    high, low = number(33), number(34)
    status = "stale" if (now - moment).total_seconds() > 7 * 86400 else "delayed"
    if realtime and market in {"CN", "HK"}:
        local = now.astimezone(ZoneInfo(zone))
        try:
            session = _CALENDAR.session(market, local.date())
            lunch_start = 1130 if market == "CN" else 1200
            lunch = lunch_start <= local.hour*100 + local.minute < 1300
            if not session or not session.open <= now < session.close or lunch:
                status = "closed"
            else:
                status = "live" if moment >= session.open and 0 <= (now-moment).total_seconds() <= 120 else "stale"
        except CalendarUnavailable:
            status = "stale"
    return {"market": market, "symbol": symbol, "name": parts[46] if market == "US" else parts[1],
            "price": price, "previous_close": previous if previous and previous > 0 else None,
            "day_high": high if high and high >= price else None,
            "day_low": low if low and 0 < low <= price else None,
            "change_pct": (price / previous - 1) * 100 if previous and previous > 0 else None,
            "currency": currency, "quote_time": moment.isoformat(),
            "status": status,
            "source": "腾讯财经", "source_url": "https://gu.qq.com/" + tencent_code(market, symbol),
            "source_note": "时间取自腾讯行情。"}


def fetch_tencent_quote(market, symbol, timeout=5):
    key = tencent_code(market, symbol)
    request_key = "r_" + key if market == "HK" else key
    request = Request("https://qt.gtimg.cn/q=" + request_key, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
    with urlopen(request, timeout=timeout) as response:
        data = response.read(20001)
    if len(data) > 20000:
        raise ValueError("备用来源响应过大")
    return parse_tencent(data.decode("gbk"), market, symbol, realtime=market in {"CN", "HK"})
