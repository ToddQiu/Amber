import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from quant_news_monitor.asset_monitor import (
    ASSET_ANALYSIS_VERSION,
    AssetMarketData,
    CrossAssetMonitor,
    NEWS_INTERVAL_SECONDS,
    PRICE_INTERVAL_SECONDS,
    PriceBar,
    _aggregate_news,
    _asset_alert_candidate,
    _asset_anomaly_metrics,
    _asset_event_category,
    _build_probabilities,
    build_asset_outlooks,
    _collect_and_analyze_news,
    _deduplicate_asset_articles,
    _fetch_btc_market_data,
    _fetch_gold_market_data,
    _fetch_asset_news,
    _looks_like_gold_company_news,
    _news_direction,
    _parse_iso_datetime,
    _parse_nation_gold_policy_page,
    _select_asset_articles,
)


class CrossAssetProbabilityTests(unittest.TestCase):
    def test_expired_live_quotes_stop_forecasts_alerts_and_cached_snapshot_signals(self) -> None:
        now = datetime.now(timezone.utc)
        for key in ("GOLD", "BTC"):
            with self.subTest(asset=key):
                bars = tuple(PriceBar(int(now.timestamp()) - (60-i)*300, 100, 101, 99, 100, 1)
                             for i in range(61))
                live = AssetMarketData(key=key, symbol=key, name=key, subtitle=key, price=110,
                    currency="USD", price_time=now, change_24h=10, high_24h=110, low_24h=100,
                    volume_24h=100, source="test", source_url="https://example.com", delayed=False, bars=bars)
                monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
                monitor._market_data = {key: live}
                monitor._probabilities = _build_probabilities({key: live}, [], {})
                self.assertTrue(all(row["available"] for row in monitor._probabilities))
                with patch("quant_news_monitor.asset_monitor.utc_now", return_value=now + timedelta(seconds=121)) as clock, \
                        patch("quant_news_monitor.asset_signals.utc_now", clock), patch("quant_news_monitor.asset_quotes.utc_now", clock):
                    snapshot = monitor.snapshot()
                    self.assertEqual(snapshot["assets"][0]["quote_status"], "stale")
                    self.assertFalse(snapshot["assets"][0]["anomaly"]["triggered"])
                    self.assertTrue(all(row["available"] is False and row["up_probability"] is None for row in snapshot["probabilities"]))
                    self.assertIsNone(_asset_alert_candidate(live, replace(live, price=100, price_time=now-timedelta(seconds=1))))
                    rebuilt = _build_probabilities({key: live}, [], {})
                    outlook = next(row for row in build_asset_outlooks(snapshot["assets"], [], rebuilt) if row["asset"] == key)
                    self.assertFalse(outlook["forecast"]["available"])
                    self.assertIsNone(outlook["forecast"]["expected_low"])
                    self.assertIsNone(outlook["forecast"]["up_probability"])
                    self.assertNotIn("50.0%", outlook["forecast"]["text"])
                self.assertTrue(all(row["available"] for row in monitor._probabilities))

    def test_btc_rejects_nonfinite_nonpositive_stale_and_future_tickers(self) -> None:
        now = datetime.now(timezone.utc)
        for price, offset in (("nan", 0), ("inf", 0), ("0", 0), ("-1", 0), ("100", -121), ("100", 1)):
            with self.subTest(price=price, offset=offset), patch("quant_news_monitor.asset_quotes.utc_now", return_value=now), patch(
                "quant_news_monitor.asset_quotes._read_json",
                return_value={"price": price, "time": (now + timedelta(seconds=offset)).isoformat()},
            ) as request:
                with self.assertRaisesRegex(ValueError, "BTC 报价无效或已过期"):
                    _fetch_btc_market_data(5)
                self.assertEqual(request.call_count, 1)

    def test_gold_and_btc_use_different_anomaly_thresholds(self) -> None:
        start = 1_700_000_000
        base_bars = [
            PriceBar(start + index * 300, 100.0, 100.0, 100.0, 100.0, 1.0)
            for index in range(60)
        ]

        def market(key: str, price: float) -> AssetMarketData:
            bars = tuple([*base_bars[:-1], PriceBar(base_bars[-1].timestamp, 100.0, price, 100.0, price, 1.0)])
            return AssetMarketData(
                key=key,
                symbol=f"{key}-USD",
                name="黄金" if key == "GOLD" else "Bitcoin",
                subtitle=key,
                price=price,
                currency="USD",
                price_time=datetime.now(timezone.utc),
                change_24h=(price / 100.0 - 1.0) * 100.0,
                high_24h=price,
                low_24h=100.0,
                volume_24h=60.0,
                source="test",
                source_url="https://example.com",
                delayed=False,
                bars=bars,
            )

        gold = _asset_anomaly_metrics(market("GOLD", 100.5))
        btc = _asset_anomaly_metrics(market("BTC", 100.5))

        self.assertTrue(gold["triggered"])
        self.assertEqual(gold["direction"], "up")
        self.assertFalse(btc["triggered"])

    def test_asset_anomaly_detects_fast_drop(self) -> None:
        start = 1_700_000_000
        bars = tuple(
            PriceBar(start + index * 300, 100.0, 100.0, 98.5 if index == 59 else 100.0, 98.5 if index == 59 else 100.0, 1.0)
            for index in range(60)
        )
        market = AssetMarketData(
            key="BTC",
            symbol="BTC-USD",
            name="Bitcoin",
            subtitle="BTC / USD",
            price=98.5,
            currency="USD",
            price_time=datetime.now(timezone.utc),
            change_24h=-1.5,
            high_24h=100.0,
            low_24h=98.5,
            volume_24h=60.0,
            source="test",
            source_url="https://example.com",
            delayed=False,
            bars=bars,
        )

        anomaly = _asset_anomaly_metrics(market)

        self.assertTrue(anomaly["triggered"])
        self.assertEqual(anomaly["direction"], "down")
        self.assertLess(anomaly["primary_return"], 0)
        self.assertIn(anomaly["label"], {"5分钟急跌", "波动率突增"})

    def test_second_level_system_alert_uses_asset_specific_thresholds(self) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        bars = tuple(
            PriceBar(int(now.timestamp()) - (30 - index) * 300, 100.0, 100.0, 100.0, 100.0, 1.0)
            for index in range(31)
        )

        def market(key: str, price: float, seconds: int) -> AssetMarketData:
            return AssetMarketData(
                key=key,
                symbol=f"{key}-USD",
                name="黄金" if key == "GOLD" else "Bitcoin",
                subtitle=key,
                price=price,
                currency="USD",
                price_time=now + timedelta(seconds=seconds),
                change_24h=0.0,
                high_24h=max(100.0, price),
                low_24h=min(100.0, price),
                volume_24h=31.0,
                source="test",
                source_url="https://example.com",
                delayed=False,
                bars=bars,
            )

        with patch("quant_news_monitor.asset_signals.utc_now", return_value=now + timedelta(seconds=2)):
            gold = _asset_alert_candidate(market("GOLD", 100.1, 2), market("GOLD", 100.0, 0))
            btc = _asset_alert_candidate(market("BTC", 100.1, 2), market("BTC", 100.0, 0))

        self.assertIsNotNone(gold)
        self.assertEqual(gold["label"], "秒级急涨")
        self.assertIsNone(btc)

    def test_system_alert_cooldown_blocks_duplicate_direction(self) -> None:
        class FakeNotifier:
            available = True

            def __init__(self) -> None:
                self.calls = []

            def notify(self, title, body):
                self.calls.append((title, body))
                return True, None

        now = datetime.now(timezone.utc).replace(microsecond=0)
        bars = tuple(
            PriceBar(int(now.timestamp()) - (30 - index) * 300, 100.0, 100.0, 100.0, 100.0, 1.0)
            for index in range(31)
        )

        def market(price: float, seconds: int) -> AssetMarketData:
            return AssetMarketData(
                key="GOLD",
                symbol="XAU-USD",
                name="黄金",
                subtitle="XAU / USD 现货",
                price=price,
                currency="USD",
                price_time=now + timedelta(seconds=seconds),
                change_24h=0.0,
                high_24h=max(100.0, price),
                low_24h=min(100.0, price),
                volume_24h=31.0,
                source="test",
                source_url="https://example.com",
                delayed=False,
                bars=bars,
            )

        notifier = FakeNotifier()
        monitor = CrossAssetMonitor("config.json", system_notifier=notifier)
        previous = {"GOLD": market(100.0, 0)}
        refreshed = {"GOLD": market(100.1, 2)}

        with patch("quant_news_monitor.asset_signals.utc_now", return_value=now + timedelta(seconds=2)):
            monitor._emit_system_alerts(previous, refreshed)
            monitor._emit_system_alerts(previous, refreshed)

        self.assertEqual(len(notifier.calls), 1)
        self.assertIn("黄金秒级急涨", notifier.calls[0][0])

    def test_default_refresh_intervals_use_second_level_prices(self) -> None:
        monitor = CrossAssetMonitor("config.json")

        self.assertEqual(monitor.price_interval_seconds, PRICE_INTERVAL_SECONDS)
        self.assertEqual(monitor.news_interval_seconds, NEWS_INTERVAL_SECONDS)
        self.assertEqual(monitor.price_interval_seconds, 1)
        self.assertEqual(monitor.news_interval_seconds, 15)

    def test_news_due_cycle_does_not_refetch_prices(self) -> None:
        monitor = CrossAssetMonitor(
            "config.json",
            price_interval_seconds=60,
            news_interval_seconds=30,
        )
        cached_news = [{"asset": "GOLD", "title": "Cached headline"}]
        monitor._market_data = {"GOLD": object()}
        monitor._news = cached_news
        monitor._force_prices = False
        monitor._force_news = False
        monitor._next_price_at = 160.0
        monitor._next_news_at = 90.0
        monitor._next_slow_at = {key: float("inf") for key in monitor._next_slow_at}

        with (
            patch("quant_news_monitor.asset_monitor.time.monotonic", return_value=100.0),
            patch("quant_news_monitor.asset_monitor._fetch_gold_market_data") as gold,
            patch("quant_news_monitor.asset_monitor._fetch_btc_market_data") as btc,
            patch(
                "quant_news_monitor.asset_monitor.load_config",
                return_value=SimpleNamespace(
                    analysis=SimpleNamespace(mode="rules", model="gpt-5-mini"), watchlist=()
                ),
            ),
            patch(
                "quant_news_monitor.asset_monitor.select_analyzer",
                return_value=(object(), "规则分析"),
            ),
            patch(
                "quant_news_monitor.asset_monitor._collect_and_analyze_news",
                return_value=(cached_news, []),
            ) as collect_news,
            patch(
                "quant_news_monitor.asset_monitor._build_probabilities",
                return_value=[],
            ),
        ):
            monitor._refresh_once()

        gold.assert_not_called()
        btc.assert_not_called()
        collect_news.assert_called_once()
        self.assertEqual(monitor._next_price_at, 160.0)
        self.assertEqual(monitor._next_news_at, 130.0)

    def test_unchanged_news_reuses_cached_analysis(self) -> None:
        now = datetime.now(timezone.utc)
        cached = [
            {
                "asset": asset,
                "title": f"{asset} headline",
                "summary": "cached analysis",
                "raw_summary": "source summary",
                "source": "example.com",
                "url": f"https://example.com/{asset.lower()}",
                "published_at": now.isoformat(),
                "event_type": "market_news",
                "impact_score": 0.1,
                "direction": "bullish",
                "confidence": 0.5,
                "analyzer": "cache-test",
                "analysis_version": ASSET_ANALYSIS_VERSION,
            }
            for asset in ("GOLD", "BTC", "OIL", "US5Y")
        ]

        class CacheOnlyAnalyzer:
            name = "cache-test"

            def analyze(self, item):
                raise AssertionError(f"cached article was analyzed again: {item.url}")

        def fetched(asset: str, timeout_seconds: int, **kwargs):
            del timeout_seconds
            return [
                {
                    "title": f"{asset} headline",
                    "summary": "source summary",
                    "source": "example.com",
                    "url": f"https://example.com/{asset.lower()}",
                    "published_at": now,
                }
            ]

        with patch("quant_news_monitor.asset_signals._fetch_asset_news", side_effect=fetched):
            news, errors = _collect_and_analyze_news(CacheOnlyAnalyzer(), 5, cached)

        self.assertEqual(errors, [])
        self.assertEqual(len(news), 4)
        self.assertTrue(all(item["summary"] == "cached analysis" for item in news))

    def test_rising_market_and_bullish_news_produce_complete_probability_rows(self) -> None:
        start = 1_700_000_000
        bars = tuple(
            PriceBar(
                timestamp=start + index * 300,
                open=2_000 + index * 0.5,
                high=2_001 + index * 0.5,
                low=1_999 + index * 0.5,
                close=2_000 + index * 0.5,
                volume=100 + index,
            )
            for index in range(80)
        )
        market = AssetMarketData(
            key="GOLD",
            symbol="GC=F",
            name="黄金",
            subtitle="COMEX 黄金期货",
            price=bars[-1].close,
            currency="USD",
            price_time=datetime.now(timezone.utc),
            change_24h=1.5,
            high_24h=bars[-1].high,
            low_24h=bars[0].low,
            volume_24h=10_000,
            source="test",
            source_url="https://example.com/gold",
            delayed=True,
            bars=bars,
        )
        news = [
            {
                "asset": "GOLD",
                "published_at": datetime.now(timezone.utc).isoformat(),
                "impact_score": 0.8,
            }
        ]

        rows = _build_probabilities({"GOLD": market}, news, {})

        self.assertEqual([row["horizon"] for row in rows], ["15m", "1h", "24h"])
        for row in rows:
            self.assertAlmostEqual(row["up_probability"] + row["down_probability"], 100.0)
            self.assertGreater(row["up_probability"], 50.0)
            self.assertEqual(len(row["drivers"]), 3)
            self.assertGreaterEqual(row["confidence"], 0.0)
            self.assertLessEqual(row["confidence"], 100.0)

    def test_asset_outlook_summarizes_only_recent_news_and_uses_24h_probability(self) -> None:
        now = datetime.now(timezone.utc)
        assets = [
            {
                "key": "GOLD",
                "price": 2_400.0,
                "currency": "USD",
            }
        ]
        news = [
            {
                "asset": "GOLD",
                "title": "Gold rises as yields ease",
                "source": "Reuters",
                "url": "https://example.com/recent",
                "published_at": (now - timedelta(hours=2)).isoformat(),
                "event_type": "macro",
                "impact_score": 0.7,
                "direction": "bullish",
                "channels": ["Bing News", "Reuters"],
                "source_count": 2,
                "source_weight": 1.0,
                "relevance_weight": 1.0,
            },
            {
                "asset": "GOLD",
                "title": "Old bearish headline",
                "source": "Archive",
                "url": "https://example.com/old",
                "published_at": (now - timedelta(hours=30)).isoformat(),
                "event_type": "market_news",
                "impact_score": -0.8,
                "direction": "bearish",
            },
        ]
        probabilities = [
            {
                "asset": "GOLD",
                "horizon": "24h",
                "up_probability": 63.0,
                "down_probability": 37.0,
                "confidence": 62.0,
                "volatility": 0.05,
                "signal": "偏多",
                "drivers": ["动量+0.80%", "新闻偏多(1)", "Trump中性"],
            }
        ]

        outlook = build_asset_outlooks(assets, news, probabilities)[0]

        self.assertEqual(outlook["news_summary"]["story_count"], 1)
        self.assertEqual(outlook["news_summary"]["bullish_count"], 1)
        self.assertEqual(outlook["news_summary"]["tone"], "偏多")
        self.assertEqual(outlook["news_summary"]["key_events"][0]["url"], "https://example.com/recent")
        self.assertEqual(outlook["forecast"]["up_probability"], 63.0)
        self.assertEqual(outlook["forecast"]["signal"], "偏多")
        self.assertGreater(outlook["forecast"]["expected_high"], 2_400.0)

    def test_coinbase_nanosecond_timestamp_is_normalized(self) -> None:
        parsed = _parse_iso_datetime("2026-08-24T10:11:12.147791403Z")

        self.assertEqual(parsed.tzinfo, timezone.utc)
        self.assertEqual(parsed.microsecond, 147791)

    def test_bilingual_news_direction(self) -> None:
        self.assertGreater(_news_direction("ETF inflow drives Bitcoin rally"), 0)
        self.assertLess(_news_direction("美元走强，黄金遭遇抛售"), 0)
        self.assertGreater(_news_direction("Gold rises as the dollar slides", "GOLD"), 0)
        self.assertGreater(_news_direction("Bank strategist stays long gold", "GOLD"), 0)

    def test_gold_tax_news_has_its_own_event_category(self) -> None:
        self.assertEqual(
            _asset_event_category(
                "Thailand considers a 1% gold import duty while supporting US dollar trading"
            ),
            "tax_policy",
        )
        self.assertEqual(
            _asset_event_category("AI has made Bitcoin software a target"),
            "market_news",
        )

    def test_gold_quote_uses_live_spot_price(self) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        timestamps = [int(now.timestamp()) - (24 - index) * 300 for index in range(24)]
        closes = [4_680.0 + index for index in range(24)]
        live_quote = {
            "currency": "USD",
            "price": 4_639.2,
            "symbol": "XAU",
            "updatedAt": now.isoformat().replace("+00:00", "Z"),
        }
        futures_history = {
            "chart": {
                "result": [
                    {
                        "meta": {"currency": "USD"},
                        "timestamp": timestamps,
                        "indicators": {
                            "quote": [
                                {
                                    "open": closes,
                                    "high": [value + 1 for value in closes],
                                    "low": [value - 1 for value in closes],
                                    "close": closes,
                                    "volume": [100] * len(closes),
                                }
                            ]
                        },
                    }
                ]
            }
        }

        with patch(
            "quant_news_monitor.asset_quotes._read_json",
            side_effect=[live_quote, futures_history],
        ):
            market = _fetch_gold_market_data(5)

        self.assertEqual(market.symbol, "XAU-USD")
        self.assertEqual(market.subtitle, "XAU / USD 现货")
        self.assertEqual(market.source, "Gold API 即时现货")
        self.assertFalse(market.delayed)
        self.assertAlmostEqual(market.price, live_quote["price"])
        self.assertAlmostEqual(market.bars[-1].close, live_quote["price"])

    def test_fast_btc_refresh_only_requests_latest_ticker(self) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        bucket = int(now.timestamp()) // 300 * 300
        bars = tuple(
            PriceBar(bucket - (23 - index) * 300, 60_000.0, 60_010.0, 59_990.0, 60_000.0, 1.0)
            for index in range(24)
        )
        previous = AssetMarketData(
            key="BTC",
            symbol="BTC-USD",
            name="Bitcoin",
            subtitle="BTC / USD",
            price=60_000.0,
            currency="USD",
            price_time=now,
            change_24h=0.0,
            high_24h=60_010.0,
            low_24h=59_990.0,
            volume_24h=24.0,
            source="Coinbase Exchange",
            source_url="https://www.coinbase.com/advanced-trade/spot/BTC-USD",
            delayed=False,
            bars=bars,
        )
        ticker = {
            "price": "60125.50",
            "time": now.isoformat().replace("+00:00", "Z"),
        }

        with patch(
            "quant_news_monitor.asset_quotes._read_json",
            return_value=ticker,
        ) as read_json:
            market = _fetch_btc_market_data(5, previous, refresh_history=False)

        read_json.assert_called_once()
        self.assertAlmostEqual(market.price, 60_125.50)
        self.assertAlmostEqual(market.bars[-1].close, 60_125.50)
        self.assertEqual(len(market.bars), len(previous.bars))

    def test_nation_gold_tax_search_keeps_direct_article_link(self) -> None:
        published_at = datetime.now(timezone.utc).isoformat()
        payload = {
            "props": {
                "pageProps": {
                    "articles": [
                        {
                            "title": "Thai gold traders oppose possible tax",
                            "blurb": "Association seeks talks over a possible gold import duty.",
                            "tags": ["Gold", "Tax"],
                            "link": "/business/trading-investment/40069901",
                            "published_at": published_at,
                        }
                    ]
                }
            }
        }
        page = (
            '<html><script id="__NEXT_DATA__" type="application/json">'
            + json.dumps(payload)
            + "</script></html>"
        )

        articles = _parse_nation_gold_policy_page(page)

        self.assertEqual(len(articles), 1)
        self.assertEqual(
            articles[0]["url"],
            "https://www.nationthailand.com/business/trading-investment/40069901",
        )

    def test_gold_news_keeps_nation_source_when_bing_is_unavailable(self) -> None:
        now = datetime.now(timezone.utc)
        nation_article = {
            "title": "Thai gold traders oppose possible tax",
            "summary": "Possible gold tax remains under discussion.",
            "source": "The Nation Thailand",
            "url": "https://www.nationthailand.com/business/trading-investment/40069901",
            "published_at": now,
        }

        with (
            patch(
                "quant_news_monitor.asset_signals.urllib.request.urlopen",
                side_effect=OSError("Bing unavailable"),
            ),
            patch(
                "quant_news_monitor.asset_monitor.time.sleep",
                return_value=None,
            ),
            patch(
                "quant_news_monitor.asset_signals._fetch_nation_gold_policy_news",
                return_value=[nation_article],
            ),
        ):
            articles = _fetch_asset_news("GOLD", 1)

        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["url"], nation_article["url"])
        self.assertEqual(articles[0]["channel_count"], 1)

    def test_same_story_from_two_channels_is_only_counted_once(self) -> None:
        now = datetime.now(timezone.utc)
        articles = [
            {
                "title": "Bitcoin rallies as ETF inflows accelerate",
                "summary": "First report",
                "source": "Reuters",
                "url": "https://reuters.com/markets/bitcoin-rally",
                "published_at": now,
                "channel": "Bing News",
                "source_weight": 1.05,
                "relevance_weight": 1.0,
            },
            {
                "title": "Bitcoin rallies as ETF inflows accelerate - CNBC",
                "summary": "Second report",
                "source": "CNBC",
                "url": "https://cnbc.com/markets/bitcoin-rally",
                "published_at": now,
                "channel": "Yahoo Finance RSS",
                "source_weight": 1.05,
                "relevance_weight": 1.0,
            },
        ]

        deduplicated = _deduplicate_asset_articles(articles)

        self.assertEqual(len(deduplicated), 1)
        self.assertEqual(deduplicated[0]["channel_count"], 2)
        self.assertEqual(deduplicated[0]["source_count"], 2)

    def test_news_aggregation_respects_source_quality(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        news = [
            {
                "asset": "GOLD",
                "published_at": now,
                "impact_score": 0.8,
                "source_weight": 1.15,
                "relevance_weight": 1.0,
                "source_count": 2,
            },
            {
                "asset": "GOLD",
                "published_at": now,
                "impact_score": -0.8,
                "source_weight": 0.6,
                "relevance_weight": 0.7,
                "source_count": 1,
            },
        ]

        score, count = _aggregate_news("GOLD", news)

        self.assertEqual(count, 2)
        self.assertGreater(score, 0)

    def test_article_selection_preserves_channel_diversity(self) -> None:
        now = datetime.now(timezone.utc)
        articles = [
            {
                "title": f"Story {index}",
                "published_at": now,
                "channels": [channel],
                "source_weight": 1.0,
                "relevance_weight": 1.0,
                "priority": 0,
            }
            for index, channel in enumerate(
                ["Channel A", "Channel A", "Channel A", "Channel B", "Channel C"]
            )
        ]

        selected = _select_asset_articles(articles, 4)
        channels = {channel for item in selected for channel in item["channels"]}

        self.assertEqual(len(selected), 4)
        self.assertEqual(channels, {"Channel A", "Channel B", "Channel C"})

    def test_gold_company_news_is_demoted_from_spot_signal(self) -> None:
        self.assertTrue(
            _looks_like_gold_company_news(
                "Resolution Minerals confirms gold intercept at exploration project"
            )
        )
        self.assertFalse(
            _looks_like_gold_company_news(
                "Gold price rises as lower yields weaken the dollar"
            )
        )


if __name__ == "__main__":
    unittest.main()
