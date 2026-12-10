from __future__ import annotations

from .config import AppConfig


# Feed cache lifetimes. The old code reused the 60-second detection interval
# as the cache TTL, so every round re-requested all ~69 watch URLs per
# source and news.google.com answered 429. Ten minutes for Google (the
# strictest source) and ten minutes for the rest keep a round to cache hits.
GOOGLE_NEWS_CACHE_SECONDS = 900
OTHER_NEWS_CACHE_SECONDS = 600
from .sources import (
    BingNewsRssSource,
    CustomRssSource,
    GoogleNewsRssSource,
    InboxSource,
    NewsSource,
    YahooFinanceRssSource,
)


def build_sources(config: AppConfig) -> list[NewsSource]:
    sources: list[NewsSource] = [InboxSource(config.sources.inbox)]
    if config.sources.yahoo_finance_rss:
        sources.append(YahooFinanceRssSource(cache_seconds=max(config.news_interval_seconds, OTHER_NEWS_CACHE_SECONDS)))
    if config.sources.google_news_rss:
        sources.append(GoogleNewsRssSource(cache_seconds=max(config.news_interval_seconds, GOOGLE_NEWS_CACHE_SECONDS)))
        sources.append(GoogleNewsRssSource(cache_seconds=max(config.news_interval_seconds, GOOGLE_NEWS_CACHE_SECONDS), chinese=True))
    if config.sources.bing_news_rss:
        sources.append(BingNewsRssSource(cache_seconds=max(config.news_interval_seconds, OTHER_NEWS_CACHE_SECONDS)))
    sources.extend(
        CustomRssSource(feed["name"], feed["url"], cache_seconds=max(config.news_interval_seconds, OTHER_NEWS_CACHE_SECONDS))
        for feed in config.sources.rss_feeds
    )
    return sources
