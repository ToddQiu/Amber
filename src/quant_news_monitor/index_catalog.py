"""Index identities and selection rules independent of polling or chart loading."""
from typing import Any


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
