from __future__ import annotations

import copy
import json
import math
import re
import statistics
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .analyzers import Analyzer, select_analyzer
from .config import load_config
from .market_scanner import (
    _child_text,
    _direct_news_url,
    _feed_datetime,
    _looks_like_article,
    _source_from_url,
)
from .models import NewsItem, iso_utc, news_event_key, utc_now
from .sources import _fetch_rss, _parse_feed_datetime
from .system_notifier import WindowsSystemNotifier
from .research_ledger import ResearchLedger, RecordingAnalyzer
from .news_transport import news_http
from .startup_cache import SnapshotStore


import sys as _sys

def _am(name: str, default=None):
    mod = _sys.modules.get("quant_news_monitor.asset_monitor")
    return getattr(mod, name, default) if mod is not None else default

PRICE_INTERVAL_SECONDS = 1
OIL_PRICE_INTERVAL_SECONDS = 60
SLOW_ASSET_INTERVALS = {"OIL": OIL_PRICE_INTERVAL_SECONDS, "US5Y": 60}
TREASURY_LAST_SECONDS = 12 * 3600
NEWS_INTERVAL_SECONDS = 15
HISTORY_INTERVAL_SECONDS = 5 * 60
NEWS_LOOKBACK_HOURS = 72
POLICY_NEWS_LOOKBACK_HOURS = 14 * 24
MAX_LIVE_QUOTE_AGE_SECONDS = 120
MAX_NEWS_PER_ASSET = 30
ASSET_ANALYSIS_VERSION = 7


@dataclass(frozen=True)
class PriceBar:
    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class AssetMarketData:
    key: str
    symbol: str
    name: str
    subtitle: str
    price: float
    currency: str
    price_time: datetime
    change_24h: float
    high_24h: float
    low_24h: float
    volume_24h: float
    source: str
    source_url: str
    delayed: bool
    bars: tuple[PriceBar, ...]
    contract_name: str = ""
    session_start: int | None = None
    session_end: int | None = None
    previous_close: float | None = None


class _NextDataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._capturing = False
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag.casefold() == "script" and attributes.get("id") == "__NEXT_DATA__":
            self._capturing = True

    def handle_data(self, data: str) -> None:
        if self._capturing:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "script" and self._capturing:
            self._capturing = False

    @property
    def payload(self) -> str:
        return "".join(self._parts).strip()


ASSET_DEFINITIONS = {
    "GOLD": {
        "symbol": "XAU-USD",
        "name": "黄金",
        "subtitle": "XAU / USD 现货",
        "terms": ("gold", "xau", "bullion", "黄金", "金价", "黃金", "金價"),
        "queries": (
            ('黄金 OR 金价 OR XAU', "zh-cn", NEWS_LOOKBACK_HOURS),
            ('"gold price" OR bullion OR XAU', "en-us", NEWS_LOOKBACK_HOURS),
            ('泰国 黄金 (进口税 OR 黄金税 OR 关税)', "zh-cn", POLICY_NEWS_LOOKBACK_HOURS),
            ('Thailand gold (tax OR "import duty" OR tariff)', "en-us", POLICY_NEWS_LOOKBACK_HOURS),
        ),
    },
    "BTC": {
        "symbol": "BTC-USD",
        "name": "Bitcoin",
        "subtitle": "BTC / USD",
        "terms": ("bitcoin", "btc", "比特币", "比特幣"),
        "queries": (
            ('比特币 OR 比特幣 OR BTC', "zh-cn", NEWS_LOOKBACK_HOURS),
            ('Bitcoin OR BTC', "en-us", NEWS_LOOKBACK_HOURS),
        ),
    },
    "OIL": {
        "symbol": "CL=F",
        "name": "WTI 原油",
        "subtitle": "WTI 近月期货 / 美元每桶",
        "terms": ("crude oil", "oil price", "oil prices", "wti", "brent", "opec", "petroleum", "原油", "油价", "油價", "石油"),
        "queries": (
            ('原油 OR 油价 OR OPEC OR 原油库存', "zh-cn", NEWS_LOOKBACK_HOURS),
            ('"crude oil" OR "WTI" OR "Brent" OR "OPEC"', "en-us", NEWS_LOOKBACK_HOURS),
        ),
    },
    "US5Y": {
        "symbol": "^FVX",
        "name": "美债（五年期）",
        "subtitle": "5年期美债收益率 / 年化 %",
        "terms": ("5-year", "five-year", "5 year", "treasury", "treasuries", "bond yields", "5年期", "五年期", "美债", "美債", "美国国债", "美國公債"),
        "queries": (
            ('"5-year Treasury" OR "five-year Treasury" OR "Treasury yields"', "en-us", NEWS_LOOKBACK_HOURS),
            ('五年期美债 OR 5年期美债 OR 美国国债收益率', "zh-cn", NEWS_LOOKBACK_HOURS),
        ),
    },
}

ASSET_ANOMALY_RULES: dict[str, dict[str, float]] = {
    "GOLD": {
        "5m": 0.35,
        "15m": 0.60,
        "24h": 1.50,
        "volatility_floor": 0.25,
        "volatility_multiple": 3.0,
    },
    "BTC": {
        "5m": 0.80,
        "15m": 1.25,
        "24h": 4.00,
        "volatility_floor": 0.55,
        "volatility_multiple": 3.0,
    },
}

ASSET_QUOTE_JUMP_RULES: dict[str, dict[str, float]] = {
    "GOLD": {"fast": 0.08, "minute": 0.18},
    "BTC": {"fast": 0.20, "minute": 0.45},
}
ASSET_ALERT_COOLDOWN_SECONDS = 15 * 60


_MACRO_FEED = ("investingLive", "investingLive", "https://www.forexlive.com/feed/news/", 0.92)
_COMMODITIES_FEED = ("Investing.com 商品", "Investing.com", "https://www.investing.com/rss/news_11.rss", 0.92)
DIRECT_NEWS_FEEDS: dict[str, tuple[tuple[str, str, str, float], ...]] = {
    "US5Y": (
        ("Yahoo Finance RSS", "", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EFVX&region=US&lang=en-US", 0.92),
        ("Google News 美债", "", "https://news.google.com/rss/search?q=treasury+yield+when:3d&hl=en-US&gl=US&ceid=US:en", 0.90),
        _MACRO_FEED,
    ),
    "OIL": (
        ("Yahoo Finance RSS", "", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=CL%3DF&region=US&lang=en-US", 0.92),
        ("OilPrice", "OilPrice", "https://oilprice.com/rss/main", 0.95),
        _COMMODITIES_FEED,
        _MACRO_FEED,
    ),
    "GOLD": (
        (
            "Yahoo Finance RSS",
            "",
            "https://feeds.finance.yahoo.com/rss/2.0/headline?s=GC%3DF&region=US&lang=en-US",
            0.92,
        ),
        _COMMODITIES_FEED,
        _MACRO_FEED,
        ("Gold-Eagle", "Gold-Eagle", "https://www.gold-eagle.com/rss.xml", 0.82),
    ),
    "BTC": (
        (
            "Yahoo Finance RSS",
            "",
            "https://feeds.finance.yahoo.com/rss/2.0/headline?s=BTC-USD&region=US&lang=en-US",
            0.92,
        ),
        ("CoinDesk RSS", "CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", 1.00),
        ("Cointelegraph RSS", "Cointelegraph", "https://cointelegraph.com/rss", 0.92),
        ("Decrypt RSS", "Decrypt", "https://decrypt.co/feed", 0.92),
        (
            "Bitcoin Magazine RSS",
            "Bitcoin Magazine",
            "https://bitcoinmagazine.com/.rss/full/",
            0.88,
        ),
        ("Blockworks RSS", "Blockworks", "https://blockworks.co/feed", 0.95),
        _MACRO_FEED,
    ),
}


EVENT_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tax_policy", ("gold tax", "import tax", "import duty", "capital gains tax", "tariff", "tax", "duty", "黄金税", "进口税", "关税", "征税", "黃金稅", "進口稅", "關稅", "徵稅", "ภาษี")),
    ("macro", ("federal reserve", "interest rate", "inflation", "yield", "dollar", "美联储", "利率", "通胀", "收益率", "美元")),
    ("fund_flows", ("etf", "inflow", "outflow", "central bank", "institutional", "央行", "资金流入", "资金流出", "机构")),
    ("regulation", ("regulation", "sec", "ban", "crackdown", "approval", "监管", "禁令", "打击", "获批")),
    ("market_structure", ("liquidation", "options", "leverage", "technical", "support", "resistance", "爆仓", "清算", "杠杆", "技术面", "支撑", "阻力")),
    ("geopolitics", ("war", "conflict", "sanction", "geopolitical", "战争", "冲突", "制裁", "地缘")),
    ("supply_demand", ("demand", "supply", "mining", "purchase", "reserve", "opec", "inventories", "inventory", "production", "需求", "供应", "矿业", "购买", "储备", "库存", "庫存", "减产", "增产")),
)

GENERAL_POSITIVE = (
    "rally", "surge", "jumps", "climbs", "record high", "breakout", "inflow",
    "approval", "adoption", "buying", "demand rises", "rate cut", "weaker dollar",
    "上涨", "大涨", "走高", "新高", "突破", "流入", "获批", "增持", "购买",
    "降息", "美元走弱", "需求上升",
)
GENERAL_NEGATIVE = (
    "falls", "drops", "slumps", "selloff", "outflow", "liquidation", "hack", "ban",
    "crackdown", "rate hike", "stronger dollar", "yield rises", "下跌", "大跌", "走低",
    "抛售", "流出", "爆仓", "黑客", "禁令", "打击", "加息", "美元走强", "收益率上升",
)


def _trade_age(stamp: datetime) -> float:
    """Wait out subsecond clock skew on the worker, never rewrite the trade timestamp."""
    now = _am("utc_now", utc_now)
    age = (now() - stamp).total_seconds()
    if -1 < age < 0:
        time.sleep(-age)
        age = (now() - stamp).total_seconds()
    return age


def _fetch_btc_market_data(
    timeout_seconds: int,
    previous: AssetMarketData | None = None,
    refresh_history: bool = True,
) -> AssetMarketData:
    headers = {
        "User-Agent": "QuantNewsMonitor/0.1 (+local research tool)",
        "Cache-Control": "no-cache",
        "Accept": "application/json",
    }
    ticker = _am("_read_json", _read_json)(
        "https://api.exchange.coinbase.com/products/BTC-USD/ticker",
        headers,
        timeout_seconds,
    )
    if not isinstance(ticker, dict):
        raise ValueError("Coinbase 即时报价格式异常")
    price = float(ticker["price"])
    price_time = _parse_iso_datetime(str(ticker.get("time", "")), strict=True)
    age = _trade_age(price_time)
    if not math.isfinite(price) or price <= 0 or not 0 <= age <= MAX_LIVE_QUOTE_AGE_SECONDS:
        raise ValueError("BTC 报价无效或已过期")
    bars = previous.bars if previous else ()
    if refresh_history or not bars:
        try:
            bars = _btc_candles(headers, timeout_seconds)
        except (OSError, ValueError, TypeError):
            if not bars:
                raise
    bars = _merge_live_price(bars, price, price_time)
    return _market_data_from_bars(
        key="BTC",
        symbol="BTC-USD",
        name="Bitcoin",
        subtitle="BTC / USD",
        price=price,
        currency="USD",
        price_time=price_time,
        bars=bars,
        source="Coinbase Exchange",
        source_url="https://www.coinbase.com/advanced-trade/spot/BTC-USD",
        delayed=False,
    )


def _btc_candles(headers: dict[str, str], timeout_seconds: int) -> list[PriceBar]:
    candles = _am("_read_json", _read_json)(
        "https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=300",
        headers,
        timeout_seconds,
    )
    if not isinstance(candles, list):
        raise ValueError("Coinbase 返回格式异常")
    bars = sorted(
        (
            PriceBar(
                timestamp=int(row[0]),
                low=float(row[1]),
                high=float(row[2]),
                open=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
            )
            for row in candles
            if isinstance(row, list) and len(row) >= 6
        ),
        key=lambda bar: bar.timestamp,
    )
    if len(bars) < 20:
        raise ValueError("BTC 分钟线不足")
    return bars


def _fetch_gold_market_data(
    timeout_seconds: int,
    previous: AssetMarketData | None = None,
    refresh_history: bool = True,
) -> AssetMarketData:
    headers = {
        "User-Agent": "QuantNewsMonitor/0.1 (+local research tool)",
        "Cache-Control": "no-cache",
        "Accept": "application/json",
    }
    try:
        live_quote = _am("_read_json", _read_json)("https://api.gold-api.com/price/XAU", headers, min(timeout_seconds, 5))
        if not isinstance(live_quote, dict) or live_quote.get("symbol", "XAU") != "XAU" or live_quote.get("currency", "USD") != "USD":
            raise ValueError("黄金即时现货标的或币种异常")
        price = float(live_quote["price"])
        price_time = _parse_iso_datetime(str(live_quote["updatedAt"]), strict=True)
        age = (_am("utc_now", utc_now)() - price_time).total_seconds()
        if not math.isfinite(price) or price <= 0 or not 0 <= age <= MAX_LIVE_QUOTE_AGE_SECONDS:
            raise ValueError("黄金即时现货报价已过期")
        source, source_url = "Gold API 即时现货", "https://gold-api.com/"
    except (OSError, ValueError, KeyError, TypeError):
        tick = _am("_cnbc_live_asset", _cnbc_live_asset)("GOLD", min(timeout_seconds, 5))
        if tick is None:
            raise
        price, price_time = tick["price"], datetime.fromisoformat(tick["price_time"])
        source, source_url = tick["source"], tick["source_url"]

    if previous is not None and not refresh_history:
        bars = _merge_live_price(previous.bars, price, price_time)
        return _market_data_from_bars(
            key="GOLD",
            symbol="XAU-USD",
            name="黄金",
            subtitle="XAU / USD 现货",
            price=price,
            currency="USD",
            price_time=price_time,
            bars=bars,
            source=source,
            source_url=source_url,
            delayed=False,
        )

    # Gold API 提供即时现货，COMEX 分钟线只用于补足技术走势的历史形状。
    symbol = _am("urllib", urllib).parse.quote("GC=F", safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=5m&range=5d"
    try:
        parsed = _am("_read_json", _read_json)(url, {"User-Agent": "Mozilla/5.0"}, timeout_seconds)
    except OSError:
        if previous is None:
            raise
        # A chart refresh failure must not discard a valid spot quote.
        return _market_data_from_bars(
            key="GOLD", symbol="XAU-USD", name="黄金", subtitle="XAU / USD 现货",
            price=price, currency="USD", price_time=price_time,
            bars=_merge_live_price(previous.bars, price, price_time),
            source=source, source_url=source_url, delayed=False,
        )
    try:
        result = parsed["chart"]["result"][0]
        meta = result["meta"]
        timestamps = result["timestamp"]
        quote = result["indicators"]["quote"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("黄金行情返回格式异常") from exc
    bars: list[PriceBar] = []
    for index, timestamp in enumerate(timestamps):
        values = (
            quote["open"][index],
            quote["high"][index],
            quote["low"][index],
            quote["close"][index],
        )
        if any(value is None for value in values):
            continue
        bars.append(
            PriceBar(
                timestamp=int(timestamp),
                open=float(values[0]),
                high=float(values[1]),
                low=float(values[2]),
                close=float(values[3]),
                volume=float(quote.get("volume", [0] * len(timestamps))[index] or 0.0),
            )
        )
    if len(bars) < 20:
        raise ValueError("黄金分钟线不足")
    if bars[-1].close <= 0:
        raise ValueError("黄金分钟线价格异常")
    scale = price / bars[-1].close
    bars = [
        PriceBar(
            timestamp=bar.timestamp,
            open=bar.open * scale,
            high=bar.high * scale,
            low=bar.low * scale,
            close=bar.close * scale,
            volume=bar.volume,
        )
        for bar in bars
    ]
    bars = _merge_live_price(bars, price, price_time)
    return _market_data_from_bars(
        key="GOLD",
        symbol="XAU-USD",
        name="黄金",
        subtitle="XAU / USD 现货",
        price=price,
        currency="USD",
        price_time=price_time,
        bars=bars,
        source=source,
        source_url=source_url,
        delayed=False,
    )


def _cnbc_live_asset(key, timeout, *, allow_previous=False):
    symbol, venue, kind = {"US5Y": ("US5Y", "Tradeweb", "BOND"),
                          "GOLD": ("XAU=", "Exchange", "INDEX"),
                          "OIL": ("@CL.1", "New York Mercantile Exchange", "DERIVATIVE")}[key]
    from .public_quotes import cnbc_quote
    row = cnbc_quote(symbol, timeout)
    if (row.get("symbol") != symbol or row.get("exchange") != venue or row.get("type") != kind
            or str(row.get("realTime")).lower() != "true" or row.get("curmktstatus") != "REG_MKT"):
        return None
    if key == "GOLD" and row.get("currencyCode") != "USD":
        return None
    stamp = _parse_iso_datetime(str(row["last_time"]), strict=True)
    age = (_am("utc_now", utc_now)() - stamp).total_seconds()
    if not 0 <= age <= (TREASURY_LAST_SECONDS if key == "US5Y" and allow_previous else MAX_LIVE_QUOTE_AGE_SECONDS):
        return None
    if key == "US5Y" and not all(str(row[k]).endswith("%") for k in ("last", "previous_day_closing")):
        return None
    price, base = (float(str(row[k]).rstrip("%").replace(",", "")) for k in ("last", "previous_day_closing"))
    if not all(math.isfinite(v) and v > 0 for v in (price, base)):
        return None
    return {"key": key, "name": ASSET_DEFINITIONS[key]["name"], "price": price, "price_time": iso_utc(stamp),
            "currency": "%" if key == "US5Y" else "USD", "unit": "年化收益率 %" if key == "US5Y" else "USD/盎司" if key == "GOLD" else "USD / 桶",
            "change_bps": (price-base)*100 if key == "US5Y" else None, "change_pct": (price/base-1)*100 if key != "US5Y" else None,
            "quote_status": "live" if age <= MAX_LIVE_QUOTE_AGE_SECONDS else "last", "source": f"CNBC / {venue}", "source_url": "https://www.cnbc.com/quotes/" + symbol}


def _eastmoney_treasury_reference(timeout):
    """An independent, timestamped US5Y reference. Never use as a live tick or an FVX bar."""
    source_url = "https://quote.eastmoney.com/stock/171.US5Y.html"
    raw = _am("_read_json", _read_json)(
        "https://push2his.eastmoney.com/api/qt/stock/trends2/get?secid=171.US5Y&ndays=1"
        "&fields1=f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13&fields2=f51,f52,f53,f54,f55,f56,f57,f58",
        {"User-Agent": "Mozilla/5.0", "Referer": source_url}, timeout)
    row = raw.get("data") if isinstance(raw, dict) else None
    if (not isinstance(row, dict) or raw.get("rc") != 0 or row.get("code") != "US5Y"
            or row.get("market") != 171 or row.get("name") != "美国5年期国债收益率"
            or row.get("decimal") != 4 or row.get("status") != 1):
        return None
    trends = row.get("trends")
    if not isinstance(trends, list) or not trends or not isinstance(trends[-1], str):
        return None
    # The minute label is the end of the interval in Beijing time, not the update time.
    stamp = datetime.fromtimestamp(int(row["time"]), timezone.utc)
    if not 0 <= (_am("utc_now", utc_now)() - stamp).total_seconds() <= 1800:
        return None
    fields = trends[-1].split(",")
    if len(fields) < 3:
        return None
    end = datetime.strptime(fields[0], "%Y-%m-%d %H:%M").replace(tzinfo=timezone(timedelta(hours=8)))
    if abs((end - stamp).total_seconds()) > 60:
        return None
    price, previous = float(fields[2]), float(row["preClose"])
    if not all(math.isfinite(number) and number > 0 for number in (price, previous)):
        return None
    return {"key":"US5Y", "name":ASSET_DEFINITIONS["US5Y"]["name"], "unit":"年化收益率 %",
            "price":price, "currency":"%", "change_bps":round((price-previous)*100, 2),
            "price_time":iso_utc(stamp), "source":"东方财富", "source_url":source_url,
            "quote_status":"reference"}


def _tvc_treasury_reference(timeout):
    row = _am("_read_json", _read_json)(
        "https://scanner.tradingview.com/symbol?symbol=TVC%3AUS05Y&fields=name,exchange,"
        "type,country_code,update_mode,close,change_abs,last_bar_update_time",
        {"User-Agent":"Mozilla/5.0", "Accept":"application/json"}, timeout)
    if (not isinstance(row, dict) or row.get("exchange") != "TVC" or row.get("name") != "US05Y"
            or row.get("type") != "bond" or row.get("country_code") != "US" or row.get("update_mode") != "streaming"):
        return None
    stamp = datetime.fromtimestamp(int(row["last_bar_update_time"]), timezone.utc)
    age = (_am("utc_now", utc_now)() - stamp).total_seconds()
    price, change = float(row["close"]), float(row["change_abs"])
    if not 0 <= age <= 1800 or not math.isfinite(price) or price <= 0 or not math.isfinite(change):
        return None
    return {"key":"US5Y", "name":ASSET_DEFINITIONS["US5Y"]["name"], "unit":"年化收益率 %",
            "price":price, "currency":"%", "change_bps":round(change*100, 2),
            "price_time":iso_utc(stamp), "source":"TradingView · US05Y",
            "source_url":"https://www.tradingview.com/symbols/TVC-US05Y/",
            "quote_status":"streaming_reference" if age <= MAX_LIVE_QUOTE_AGE_SECONDS else "last"}


def _treasury_reference(timeout):
    from http.client import HTTPException

    latest = None
    for fetch in (_eastmoney_treasury_reference, _tvc_treasury_reference):
        try:
            quote = fetch(timeout)
        except (OSError, HTTPException, ValueError, TypeError, KeyError, OverflowError):
            continue
        if quote and (not latest or quote["price_time"] > latest["price_time"]):
            latest = quote
            if (_am("utc_now", utc_now)() - datetime.fromisoformat(quote["price_time"])).total_seconds() <= MAX_LIVE_QUOTE_AGE_SECONDS:
                break
    return latest


def _wti_streaming_quote(timeout):
    """WTI CFD ticks only. Never splice these into the NYMEX futures history."""
    for venue in ("TVC", "FX"):
        try:
            row = _am("_read_json", _read_json)(
                f"https://scanner.tradingview.com/symbol?symbol={venue}%3AUSOIL&fields=name,exchange,"
                "type,currency,update_mode,close,change_abs,last_bar_update_time",
                {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout)
            if (not isinstance(row, dict) or row.get("exchange") != venue or row.get("name") != "USOIL"
                    or row.get("type") != "commodity" or row.get("currency") != "USD"
                    or row.get("update_mode") != "streaming"):
                continue
            stamp = datetime.fromtimestamp(int(row["last_bar_update_time"]), timezone.utc)
            age = (_am("utc_now", utc_now)() - stamp).total_seconds()
            price = float(row["close"])
            previous = price - float(row["change_abs"])
            if not 0 <= age <= MAX_LIVE_QUOTE_AGE_SECONDS or not all(
                    math.isfinite(x) and x > 0 for x in (price, previous)):
                continue
            return {"key": "OIL", "name": "WTI 原油 CFD", "symbol": f"{venue}:USOIL",
                    "currency": "USD", "unit": "USD/桶", "price": price, "price_time": iso_utc(stamp),
                    "change_pct": (price / previous - 1) * 100, "quote_status": "live",
                    "source": f"TradingView · {venue}:USOIL",
                    "source_url": f"https://www.tradingview.com/symbols/{venue}-USOIL/"}
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            continue
    return None


def _uso_reference(timeout):
    from .portfolio_monitor import _fetch_position_quote
    row = _fetch_position_quote("USO", timeout)
    if (row.get("symbol") != "USO" or row.get("currency") != "USD" or row.get("status") != "live"
            or row.get("price_kind") != "market_quote" or not row.get("quote_time")):
        return None
    if not 0 <= (_am("utc_now", utc_now)() - datetime.fromisoformat(row["quote_time"])).total_seconds() <= 120:
        return None
    return {"symbol":"USO", "name":"USO 原油基金", "price":row["price"], "unit":"USD/份",
            "quote_status":"live", "price_time":row["quote_time"], "change_pct":row.get("change_pct"),
            "source":row["source"], "source_url":row.get("source_url") or "https://finance.yahoo.com/quote/USO/"}


def _oil_perpetual_reference(timeout):
    symbol = "xyz:CL"
    request = _am("urllib", urllib).request.Request("https://api.hyperliquid.xyz/info",
        data=json.dumps({"type":"recentTrades", "coin":symbol}).encode(),
        headers={"Content-Type":"application/json"})
    with _am("urllib", urllib).request.urlopen(request, timeout=timeout) as response:
        trades = json.load(response)
    trade = max((t for t in trades if t.get("coin") == symbol), key=lambda t: t["time"], default=None)
    if not trade:
        return None
    stamp = datetime.fromtimestamp(trade["time"] / 1000, timezone.utc)
    price = float(trade["px"])
    if not math.isfinite(price) or price <= 0 or not 0 <= _trade_age(stamp) <= MAX_LIVE_QUOTE_AGE_SECONDS:
        return None
    quote = {"symbol":symbol, "name":"xyz:CL 原油永续", "price":price, "unit":"USD/桶",
             "quote_status":"live", "price_time":iso_utc(stamp), "source":"trade.xyz / Hyperliquid",
             "source_url":"https://app.hyperliquid.xyz/trade/xyz:CL"}
    # Use the same perpetual's rolling baseline, independent of NYMEX futures or USO.
    context_request = _am("urllib", urllib).request.Request(request.full_url,
        data=json.dumps({"type": "metaAndAssetCtxs", "dex": "xyz"}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with _am("urllib", urllib).request.urlopen(context_request, timeout=timeout) as response:
            metadata, contexts = json.load(response)
        universe = metadata["universe"]
        if len(universe) == len(contexts):
            for market, context in zip(universe, contexts):
                if market["name"] == symbol:
                    previous = float(context["prevDayPx"])
                    if math.isfinite(previous) and previous > 0:
                        change = _percent_change(price, previous)
                        if math.isfinite(change):
                            quote["change_24h"] = change
                    break
    except (OSError, ValueError, TypeError, KeyError):
        pass  # The latest trade remains usable when the change is unavailable.
    return quote


def _fetch_oil_market_data(timeout_seconds: int) -> AssetMarketData:
    return _am("_fetch_delayed_market_data", _fetch_delayed_market_data)("OIL", timeout_seconds)


def _fetch_treasury_market_data(timeout_seconds: int) -> AssetMarketData:
    return _am("_fetch_delayed_market_data", _fetch_delayed_market_data)("US5Y", timeout_seconds)


def _fetch_delayed_market_data(key: str, timeout_seconds: int) -> AssetMarketData:
    definition = ASSET_DEFINITIONS[key]
    symbol = _am("urllib", urllib).parse.quote(definition["symbol"], safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=5m&range=5d"
    payload = _am("_read_json", _read_json)(url, {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout_seconds)
    try:
        result = payload["chart"]["result"][0]
        meta = result["meta"]
        expected_type = "INDEX" if key == "US5Y" else "FUTURE"
        if meta["symbol"] != definition["symbol"] or meta["instrumentType"] != expected_type or meta["currency"] != "USD":
            raise ValueError("标的或计价单位不符")
        price = float(meta["regularMarketPrice"])
        price_time = datetime.fromtimestamp(int(meta["regularMarketTime"]), timezone.utc)
        timestamps = result.get("timestamp") or []
        quote = result["indicators"]["quote"][0]
    except (KeyError, IndexError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{definition['name']}缺少有效报价和时间") from exc
    if not math.isfinite(price) or price <= 0 or price_time > _am("utc_now", utc_now)() + timedelta(seconds=60):
        raise ValueError(f"{definition['name']}报价或报价时间异常")

    by_time: dict[int, PriceBar] = {}
    for index, timestamp in enumerate(timestamps):
        try:
            stamp = int(timestamp)
            values = [float(quote[field][index]) for field in ("open", "high", "low", "close")]
            volumes = quote.get("volume") or []
            volume = float(volumes[index] or 0) if index < len(volumes) else 0.0
            if stamp <= 0 or stamp > price_time.timestamp() or not all(math.isfinite(v) and v > 0 for v in values):
                continue
            if values[1] < max(values[0], values[3]) or values[2] > min(values[0], values[3]):
                continue
            if not math.isfinite(volume) or volume < 0:
                volume = 0.0
            # Yahoo may append a last-trade row within the final 5-minute bucket.
            bucket = stamp // 300 * 300
            prior = by_time.get(bucket)
            by_time[bucket] = PriceBar(bucket, prior.open if prior else values[0],
                                      max(prior.high, values[1]) if prior else values[1],
                                      min(prior.low, values[2]) if prior else values[2],
                                      values[3], max(prior.volume, volume) if prior else volume)
        except (IndexError, KeyError, TypeError, ValueError, OverflowError):
            continue
    bars = sorted(by_time.values(), key=lambda bar: bar.timestamp)
    if not bars:
        raise ValueError(f"{definition['name']}分钟线暂不可用")
    market = _market_data_from_bars(
        key=key, symbol=definition["symbol"], name=definition["name"], subtitle=definition["subtitle"],
        price=price, currency="%" if key == "US5Y" else "USD", price_time=price_time, bars=bars,
        source="Yahoo Finance / Cboe 收益率指标（延迟）" if key == "US5Y" else "Yahoo Finance / NYMEX（延迟）",
        source_url=f"https://finance.yahoo.com/quote/{symbol}/", delayed=True,
    )
    period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    try:
        session_start, session_end = int(period["start"]), int(period["end"])
        if session_end <= session_start:
            session_start = session_end = None
    except (KeyError, TypeError, ValueError, OverflowError):
        session_start = session_end = None
    try:
        previous_close = float(meta["previousClose"])
        if not math.isfinite(previous_close) or previous_close <= 0:
            previous_close = None
    except (KeyError, TypeError, ValueError):
        previous_close = None
    return replace(market, contract_name=str(meta.get("shortName") or definition["name"]),
                   session_start=session_start, session_end=session_end, previous_close=previous_close)


def _delayed_quote_status(data: AssetMarketData) -> str:
    current = _am("utc_now", utc_now)()
    age = (current - data.price_time).total_seconds()
    now = current.timestamp()
    if age < -60 or age > 3 * 86400:
        return "stale"
    if data.key in {"OIL", "US5Y"}:
        from .portfolio_chart import chart_session_status
        # Yahoo sometimes supplies a whole Sunday calendar day as CL=F's
        # trading period. CME's regular weekend/maintenance closure takes
        # precedence; this does not assert that any holiday is an open session.
        session = chart_session_status("ASSET", data.key, {
            "stats": {"latest_timestamp": data.price_time.timestamp()},
        }, now=current)
        if session == "closed":
            return "closed"
    if data.session_start is not None and data.session_end is not None:
        # A past provider session cannot establish today's closure indefinitely.
        if (0 < data.session_start - now <= 86400 or
                0 <= now - data.session_end <= 86400):
            return "closed"
    if age > 1800:
        return "stale"
    return "delayed"


def _delayed_analysis_unavailable(data: AssetMarketData | None, minutes: int) -> str:
    if data is None:
        return "行情尚未就绪"
    status = _delayed_quote_status(data)
    if status == "closed":
        return "休市，仅展示上一有效报价，暂不生成当前预测"
    if status == "stale":
        return "报价已过期，等待新行情"
    if data.session_start is None or data.session_end is None:
        return "交易时段未确认，暂不生成当前预测"
    if minutes <= 15 and data.delayed:
        return "延迟行情不支持15分钟预测"
    if len(data.bars) < 21 or data.price_time.timestamp() - data.bars[-1].timestamp > 600:
        return "分钟线样本不足或已过期"
    target = int(data.price_time.timestamp()) - minutes * 60
    reference = _bar_at_or_before(data.bars, target)
    if reference is None or target - reference.timestamp > 600:
        return "该周期存在行情缺口，暂不生成研究信号"
    return ""


def _merge_live_price(
    bars: list[PriceBar] | tuple[PriceBar, ...],
    price: float,
    price_time: datetime,
) -> list[PriceBar]:
    merged = list(bars)
    bucket = int(price_time.timestamp()) // 300 * 300
    if not merged:
        return [PriceBar(bucket, price, price, price, price, 0.0)]

    latest = merged[-1]
    if latest.timestamp > bucket and latest.timestamp - bucket < 300:
        latest = PriceBar(
            timestamp=bucket,
            open=latest.open,
            high=latest.high,
            low=latest.low,
            close=latest.close,
            volume=latest.volume,
        )
        merged[-1] = latest
    if latest.timestamp == bucket:
        merged[-1] = PriceBar(
            timestamp=bucket,
            open=latest.open,
            high=max(latest.high, price),
            low=min(latest.low, price),
            close=price,
            volume=latest.volume,
        )
    elif latest.timestamp < bucket:
        merged.append(PriceBar(bucket, price, price, price, price, 0.0))
    else:
        merged[-1] = PriceBar(
            timestamp=latest.timestamp,
            open=latest.open,
            high=max(latest.high, price),
            low=min(latest.low, price),
            close=price,
            volume=latest.volume,
        )
    return merged[-300:]


def _market_data_from_bars(
    *,
    key: str,
    symbol: str,
    name: str,
    subtitle: str,
    price: float,
    currency: str,
    price_time: datetime,
    bars: list[PriceBar],
    source: str,
    source_url: str,
    delayed: bool,
) -> AssetMarketData:
    latest_timestamp = bars[-1].timestamp
    cutoff = latest_timestamp - 24 * 3600
    recent = [bar for bar in bars if bar.timestamp >= cutoff]
    if not recent:
        recent = bars[-1:]
    reference = _bar_at_or_before(bars, cutoff) or bars[0]
    change_24h = _percent_change(price, reference.close)
    return AssetMarketData(
        key=key,
        symbol=symbol,
        name=name,
        subtitle=subtitle,
        price=price,
        currency=currency,
        price_time=price_time,
        change_24h=change_24h,
        high_24h=max(bar.high for bar in recent),
        low_24h=min(bar.low for bar in recent),
        volume_24h=sum(bar.volume for bar in recent),
        source=source,
        source_url=source_url,
        delayed=delayed,
        bars=tuple(bars[-300:]),
    )


def _read_json(url: str, headers: dict[str, str], timeout_seconds: int) -> Any:
    if url == "https://api.gold-api.com/price/XAU":
        # This public feed updates every 30s; all accounts share one request.
        return json.loads(news_http.fetch(url, timeout=timeout_seconds, ttl=30, headers=headers))
    request = _am("urllib", urllib).request.Request(url, headers=headers)
    with _am("urllib", urllib).request.urlopen(request, timeout=timeout_seconds) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError("行情响应过大")
    return json.loads(raw)


def _parse_iso_datetime(value: str, *, strict: bool = False) -> datetime:
    cleaned = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        if strict: raise ValueError("报价缺少有效的原始时间") from None
        return datetime(1970,1,1,tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        if strict: raise ValueError("报价时间缺少时区")
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _bar_at_or_before(bars: list[PriceBar] | tuple[PriceBar, ...], timestamp: int) -> PriceBar | None:
    selected = None
    for bar in bars:
        if bar.timestamp <= timestamp:
            selected = bar
        else:
            break
    return selected


def _return_for_minutes(bars: tuple[PriceBar, ...], minutes: int, current_price: float) -> float:
    target = bars[-1].timestamp - minutes * 60
    reference = _bar_at_or_before(bars, target) or bars[0]
    return _percent_change(current_price, reference.close)


def _percent_change(current: float, previous: float) -> float:
    if previous == 0:
        return 0.0
    return (current / previous - 1.0) * 100.0


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))
