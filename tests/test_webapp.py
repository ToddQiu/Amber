import gzip
import json
import threading
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.models import NewsItem, iso_utc, utc_now
from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.storage import NewsStore
from quant_news_monitor.webapp import (
    AppState,
    DashboardServer,
    _build_movement_scope,
    _deduplicate_records,
    _movement_focus_symbols,
)


def make_config(root: Path) -> Path:
    config = {
        "auto_monitor_enabled": False,
        "poll_interval_minutes": 15,
        "lookback_hours": 72,
        "max_items_per_asset": 10,
        "alert_threshold": 0.35,
        "analysis": {"mode": "rules", "model": "gpt-5-mini"},
        "storage": {
            "database": "data/monitor.db",
            "alerts": "data/alerts.jsonl",
        },
        "sources": {
            "google_news_rss": False,
            "yahoo_finance_rss": False,
            "inbox": "data/inbox.jsonl",
            "rss_feeds": [],
        },
        "watchlist": [
            {
                "market": "US",
                "symbol": "MU",
                "name": "Micron Technology",
                "query": "Micron Technology MU",
                "aliases": ["Micron"],
            }
        ],
    }
    path = root / "config.json"
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    return path


class ConfigStoreTests(unittest.TestCase):
    def test_watch_replacement_is_atomic_preserves_order_and_positions(self):
        with TemporaryDirectory() as directory:
            store = ConfigStore(make_config(Path(directory)))
            store.add_watch_item({"market":"US", "symbol":"AAPL", "name":"Apple"})
            before = store.read()
            with self.assertRaisesRegex(ValueError, "已在"):
                store.add_watch_item({"market":"US", "symbol":"AAPL", "name":"Apple"}, replace=("US", "MU"))
            self.assertEqual(store.read(), before)
            with patch.object(store, "write", side_effect=OSError("disk failure")), self.assertRaises(OSError):
                store.add_watch_item({"market":"HK", "symbol":"1398", "name":"ICBC"}, replace=("US", "MU"))
            self.assertEqual(store.read(), before)
            replaced = store.add_watch_item({"market":"HK", "symbol":"1398", "name":"ICBC"}, replace=("US", "MU"))
            self.assertEqual(replaced["symbol"], "1398.HK")
            self.assertEqual([r["symbol"] for r in store.read()["watchlist"]], ["1398.HK", "AAPL"])
            self.assertEqual({k:v for k,v in store.read().items() if k != "watchlist"}, {k:v for k,v in before.items() if k != "watchlist"})
            with self.assertRaisesRegex(ValueError, "已不存在"):
                store.add_watch_item({"market":"US", "symbol":"MSFT", "name":"Microsoft"}, replace=("US", "MU"))

    def test_same_watch_edit_keeps_collection_queries(self):
        with TemporaryDirectory() as directory:
            store = ConfigStore(make_config(Path(directory)))
            before = store.read()["watchlist"][0]
            saved = store.add_watch_item({"market":"US", "symbol":"MU", "name":"Micron"}, replace=("US", "MU"))
            self.assertEqual(saved["query"], before["query"])
            self.assertEqual(saved["aliases"], before["aliases"])

    def test_watch_factors_only_use_attributed_directional_evidence(self):
        from quant_news_monitor.webapp import _watch_news_factors
        base = {"market":"US", "symbol":"AAPL", "evidence_status":"supported", "score":.5,
                "impact_reason":"Revenue guidance raised", "published_at":"2026-10-24T00:00:00Z"}
        records = [base, {**base, "symbol":"MSFT", "score":-.5},
                   {**base, "score":-.3}, {**base, "evidence_status":"mixed"},
                   {**base, "evidence_status":"legacy"}, {**base, "score":float('nan')},
                   {**base, "analysis_metadata":{"direction_eligible":False}}]
        result = _watch_news_factors(records)
        self.assertEqual(result[("US", "AAPL")]["bullish_count"], 1)
        self.assertEqual(result[("US", "AAPL")]["bearish_count"], 1)
        self.assertEqual(result[("US", "MSFT")]["bearish_count"], 1)

    def setUp(self):
        from quant_news_monitor.security_master import normalize, CURRENCIES, cached_identity
        def identity(market, symbol):
            market, symbol = normalize(market, symbol)
            return cached_identity(market, symbol) or {"market": market, "symbol": symbol, "name": "Fixture registered security", "currency": CURRENCIES[market], "source": "Test directory"}
        resolver = patch("quant_news_monitor.security_master.resolve", side_effect=identity)
        resolver.start()
        self.addCleanup(resolver.stop)
    def test_clear_positions_backs_up_portfolio_preserves_other_data_and_is_idempotent(self):
        with TemporaryDirectory() as directory:
            store = ConfigStore(make_config(Path(directory)))
            for market, symbol in (("US", "NVDA"), ("FUND", "110022")):
                store.add_position({"market": market, "symbol": symbol, "name": "Test asset", "quantity": 4, "average_cost": 10})
            before = store.read()
            self.assertEqual(store.clear_positions(), 2)
            after = store.read()
            self.assertEqual(after["portfolio"], {**before["portfolio"], "positions": []})
            self.assertEqual({k:v for k,v in after.items() if k!="portfolio"}, {k:v for k,v in before.items() if k!="portfolio"})
            backups = list((Path(directory) / "data/backups/portfolio").glob("positions-*.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8"))["portfolio"], before["portfolio"])
            self.assertEqual(store.clear_positions(), 0)
            self.assertEqual(len(list(backups[0].parent.glob("positions-*.json"))), 1)
            store.add_position({"market": "US", "symbol": "NVDA", "name": "New position", "quantity": 1, "average_cost": 12})
            self.assertEqual(store.read()["portfolio"]["positions"][0]["quantity"], 1)
            self.assertEqual(store.read()["watchlist"], before["watchlist"])

    def test_clear_failure_never_removes_positions(self):
        with TemporaryDirectory() as directory:
            store = ConfigStore(make_config(Path(directory)))
            store.add_position({"market": "US", "symbol": "NVDA", "name": "Test", "quantity": 1, "average_cost": 10})
            before = store.read()
            with patch.object(Path, "mkdir", side_effect=OSError("Backup unavailable")), self.assertRaises(OSError):
                store.clear_positions()
            self.assertEqual(store.read(), before)
            with patch.object(store, "write", side_effect=OSError("Save unavailable")), self.assertRaises(OSError):
                store.clear_positions()
            self.assertEqual(store.read(), before)
            backup = next((Path(directory) / "data/backups/portfolio").glob("positions-*.json"))
            self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["portfolio"], before["portfolio"])

    def test_watchlist_and_settings_are_persisted(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = make_config(Path(temp_dir))
            store = ConfigStore(path)

            added = store.add_watch_item(
                {
                    "market": "hk",
                    "symbol": "0700.hk",
                    "name": "Tencent Holdings",
                    "aliases": "Tencent, 腾讯",
                }
            )
            store.update_settings(
                {
                    "poll_interval_minutes": 30,
                    "alert_threshold": 0.5,
                    "analysis_mode": "auto",
                    "google_news_rss": True,
                    "yahoo_finance_rss": True,
                    "bing_news_rss": True,
                }
            )

            saved = store.read()
            self.assertEqual(added["market"], "HK")
            self.assertEqual(added["aliases"], ["Tencent", "腾讯"])
            self.assertEqual(saved["poll_interval_minutes"], 30)
            self.assertEqual(saved["alert_threshold"], 0.5)
            self.assertTrue(saved["sources"]["google_news_rss"])
            self.assertTrue(saved["sources"]["yahoo_finance_rss"])
            self.assertTrue(saved["sources"]["bing_news_rss"])
            self.assertTrue(store.remove_watch_item("HK", "0700.HK"))

    def test_last_watch_item_cannot_be_removed(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = ConfigStore(make_config(Path(temp_dir)))
            with self.assertRaisesRegex(ValueError, "至少保留一只"):
                store.remove_watch_item("US", "MU")

    def test_positions_can_be_added_adjusted_and_removed(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = ConfigStore(make_config(Path(temp_dir)))

            added = store.add_position(
                {
                    "market": "kr",
                    "symbol": "5930",
                    "name": "三星电子",
                    "quantity": 10,
                    "average_cost": 100,
                }
            )
            self.assertEqual(added["symbol"], "005930.KS")
            self.assertEqual(added["currency"], "KRW")

            bought = store.adjust_position(
                {
                    "market": "KR",
                    "symbol": "005930.KS",
                    "action": "buy",
                    "quantity": 10,
                    "execution_price": 120,
                }
            )
            self.assertEqual(bought["quantity"], 20)
            self.assertEqual(bought["average_cost"], 110)

            sold = store.adjust_position(
                {
                    "market": "KR",
                    "symbol": "005930.KS",
                    "action": "sell",
                    "quantity": 5,
                    "execution_price": 130,
                }
            )
            self.assertEqual(sold["quantity"], 15)
            # 净投入: 20*110 - 5*130 = 1550, remaining unit cost 1550/15
            self.assertAlmostEqual(sold["average_cost"], round(1550 / 15, 6))
            self.assertEqual(sold["last_action"], "sell")

            with self.assertRaisesRegex(ValueError, "不能超过"):
                store.adjust_position(
                    {
                        "market": "KR",
                        "symbol": "005930.KS",
                        "action": "sell",
                        "quantity": 16,
                        "execution_price": 130,
                    }
                )

            saved = store.read()
            self.assertTrue(
                any(item["symbol"] == "005930.KS" for item in saved["watchlist"])
            )
            self.assertTrue(store.remove_position("KR", "5930"))
            self.assertEqual(store.read()["portfolio"]["positions"], [])

    def test_china_fund_position_keeps_six_digit_code_and_cny(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = ConfigStore(make_config(Path(temp_dir)))
            fund = store.add_position(
                {
                    "market": "FUND",
                    "symbol": "110022",
                    "name": "易方达消费行业股票",
                    "fund_type": "股票型",
                    "quantity": 1234.56,
                    "average_cost": 2.8,
                    "currency": "CNY",
                }
            )

            self.assertEqual(fund["symbol"], "110022")
            self.assertEqual(fund["currency"], "CNY")
            self.assertEqual(fund["asset_type"], "fund")
            self.assertEqual(fund["fund_type"], "股票型")
            self.assertTrue(
                any(
                    item["market"] == "FUND" and item["symbol"] == "110022"
                    for item in store.read()["watchlist"]
                )
            )


class DashboardServerTests(unittest.TestCase):
    def test_large_json_compression_is_lossless_and_respects_client_support(self):
        payload = {"news": [{"evidence": "完整证据" * 100_000}]}
        with patch.object(self.state, "dashboard", return_value=payload):
            for accept, compressed in (("gzip", True), ("gzip;q=0", False), ("identity", False)):
                with self.subTest(accept=accept), urlopen(Request(self.base_url + "/api/dashboard", headers={"Accept-Encoding": accept}), timeout=3) as response:
                    body = response.read()
                    self.assertEqual(response.headers.get("Content-Encoding") == "gzip", compressed)
                    self.assertEqual(int(response.headers["Content-Length"]), len(body))
                    if compressed:
                        self.assertLess(len(body), 20_000)
                        body = gzip.decompress(body)
                    self.assertEqual(json.loads(body), payload)

    def test_freshness_is_source_collection_and_analysis_time_not_response_time(self):
        now = utc_now()
        item = NewsItem("US", "MU", "Micron raises guidance", "", "manual", "https://example.com/report",
                        now-timedelta(hours=3), discovered_at=now-timedelta(hours=2), target_name="Micron")
        store = NewsStore(Path(self.temp_dir.name) / "data" / "monitor.db")
        store.add_items([item])
        store.save_analysis(item, RuleAnalyzer().analyze(item), now-timedelta(hours=1))
        _, data = self.request("/api/dashboard")
        self.assertEqual(data["freshness"]["news_published_at"], iso_utc(item.published_at))
        self.assertEqual(data["freshness"]["news_collected_at"], iso_utc(item.discovered_at))
        self.assertEqual(data["freshness"]["news_analyzed_at"], iso_utc(now-timedelta(hours=1)))
        self.assertNotEqual(data["freshness"]["news_collected_at"], data["generated_at"])

    def test_extended_events_follow_portfolio_quotes_without_news_scan(self):
        self.state.config_store.add_position({"market": "US", "symbol": "MU", "name": "Micron", "quantity": 10, "average_cost": 90})
        now = utc_now()
        quote = {"symbol": "MU", "price": 103, "previous_close": 100, "currency": "USD", "status": "live",
                 "quote_time": iso_utc(now-timedelta(seconds=30)), "regular_price": 100,
                 "quote_session": "pre", "market_session": "pre", "extended_change_pct": 3,
                 "session_periods": {"pre": {"start": now.timestamp()-3600, "end": now.timestamp()+3600}}}
        with patch.object(self.state.portfolio_monitor, "snapshot", return_value={"quotes": [quote], "fx_rates": {"USD": 7}, "status": "live"}):
            _, result = self.request("/api/dashboard")
            self.assertEqual(result["extended_monitor"]["triggered_count"], 1)
            self.assertEqual(result["movements"][0]["session"], "pre")
            self.assertEqual(result["movements"][0]["confidence"], 0)
            self.assertEqual(result["movements"][0]["trump_confidence_adjustment"], 0)
            quote["quote_time"] = iso_utc(now-timedelta(minutes=5))
            _, stale = self.request("/api/dashboard")
            self.assertEqual(stale["extended_monitor"]["triggered_count"], 0)
            self.assertEqual(stale["movements"], [])

    def test_dashboard_statistics_use_only_current_analyzed_watchlist_news(self):
        now = utc_now()
        store = NewsStore(Path(self.temp_dir.name) / "data" / "monitor.db")
        items = [
            NewsItem("US", "MU", "Micron raises guidance", "", "manual", "https://example.com/mu", now),
            NewsItem("US", "MU", "Micron product update", "", "manual", "https://example.com/neutral", now),
            NewsItem("US", "AAPL", "Apple cuts guidance", "", "manual", "https://example.com/apple", now),
            NewsItem("US", "MU", "Micron cuts guidance", "", "manual", "https://example.com/expired", now-timedelta(hours=73)),
            NewsItem("US", "MU", "Micron pending analysis", "", "manual", "https://example.com/pending", now),
        ]
        store.add_items(items)
        for item in items[:-1]:
            store.save_analysis(item, RuleAnalyzer().analyze(item), now)
        _, result = self.request("/api/dashboard")
        expected = {"window_hours": 72, "total_news": 5, "news_count": 2,
                    "bullish": 1, "bearish": 0, "neutral": 1, "alert_count": 0}
        for key, value in expected.items():
            self.assertEqual(result["stats"][key], value, key)
        self.assertEqual(result["stats"]["last_analyzed_at"], iso_utc(now))

        correction = NewsItem("US", "MU", "Micron denies raised guidance", "", "manual", items[0].url, now+timedelta(seconds=1))
        store.add_items([correction])
        store.save_analysis(correction, RuleAnalyzer().analyze(correction), now+timedelta(seconds=1))
        _, corrected = self.request("/api/dashboard")
        self.assertEqual(corrected["stats"]["total_news"], 6)
        self.assertEqual(corrected["stats"]["news_count"], 2)
        self.assertEqual(corrected["stats"]["bullish"], 0)
        self.assertEqual(corrected["stats"]["neutral"], 2)

    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.state = AppState(
            make_config(Path(self.temp_dir.name)),
            start_asset_monitor=False,
        )
        self.server = DashboardServer(("127.0.0.1", 0), self.state)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.state.shutdown()
        self.thread.join(timeout=2)
        self.temp_dir.cleanup()

    def request(
        self,
        path: str,
        payload: dict | None = None,
        method: str | None = None,
    ) -> tuple[int, dict]:
        data = None
        headers = {}
        request_method = method or "GET"
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
            request_method = method or "POST"
        request = Request(
            self.base_url + path,
            data=data,
            headers=headers,
            method=request_method,
        )
        with urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_cold_news_timeout_is_retryable_on_each_snapshot_endpoint(self):
        from quant_news_monitor.read_snapshot import ReadSnapshotTimeout

        paths = ("/api/dashboard?details=0", "/api/portfolio/snapshot",
                 "/api/news/instrument?market=US&symbol=MU", "/api/news?cached=1")
        with patch.object(self.state, "_news_inputs", side_effect=ReadSnapshotTimeout("新闻快照读取超时")):
            for path in paths:
                with self.subTest(path=path):
                    with self.assertRaises(HTTPError) as failed:
                        self.request(path)
                    with failed.exception as response:
                        self.assertEqual(response.code, 503)
                        self.assertEqual(json.load(response), {"error": "新闻快照读取超时", "retry_after_seconds": 1})

    def test_instrument_news_matches_holding_window_instead_of_global_feed_limit(self):
        self.state.config_store.add_position({"market": "US", "symbol": "MU", "quantity": 1, "average_cost": 100})
        now = utc_now()
        def row(market, symbol, key, **updates):
            return {"market": market, "symbol": symbol, "name": symbol, "title": f"Micron update {key}",
                    "source": "manual", "published_at": iso_utc(now-timedelta(hours=2)),
                    "event_key": key, "fingerprint": key, "score": 0, **updates}
        records = [row("US", "OTHER", f"other-{i}") for i in range(450)] + [
            row("US", "MU", "held"), row("US", "MU", "held"),
            row("US", "MU", "expired", published_at=iso_utc(now-timedelta(hours=80))),
            row("US", "MU", "future", published_at=iso_utc(now+timedelta(hours=2))),
            row("HK", "MU", "wrong-market"),
            row("US", "MU", "irrelevant", source="rss", title="Unrelated weather forecast")]
        snapshot = {"value": {"news": records, "as_of": iso_utc(now)}, "stale": False, "refreshing": False, "error": None}
        with patch.object(self.state, "_news_inputs", return_value=snapshot), patch.object(self.state.translator, "decorate", side_effect=lambda rows: rows):
            _, data = self.request("/api/news/instrument?market=us&symbol=MU")
            self.assertEqual(data['count'], 1)
            self.assertEqual([r['event_key'] for r in data['news']], ['held'])
            self.assertEqual(data['lookback_hours'], 72)
            self.assertEqual(self.state.portfolio_snapshot()['portfolio']['positions'][0]['news_count'], data['count'])
            with self.assertRaises(HTTPError) as error:
                self.request("/api/news/instrument?market=HK&symbol=MU")
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
            snapshot['error'] = 'news refresh failed'
            snapshot['stale'] = True
            _, data = self.request("/api/news/instrument?market=US&symbol=MU")
            self.assertEqual(data['count'], 1)
            self.assertEqual(data['news_refresh']['error'], 'news refresh failed')

    def test_earnings_routes_filters_export_refresh_and_validation(self) -> None:
        from quant_news_monitor.earnings_calendar import parse_directory
        from test_earnings_calendar import directory
        self.state.earnings_calendar._cache["items"] = parse_directory(directory(("MU", None, 100, 2_000_000, 1)))
        status, result = self.request("/api/research/earnings?include_unknown=1&scope=watchlist")
        self.assertEqual(status, 200)
        self.assertEqual(result["items"][0]["symbol"], "MU")
        self.assertTrue(result["items"][0]["watched"])
        with patch.object(self.state.earnings_calendar, "_fetch_directory") as fetch:
            status, annotations = self.request("/api/research/earnings/annotations?search=not-in-pool&offset=999")
        self.assertEqual(status, 200)
        fetch.assert_not_called()
        self.assertEqual(annotations["items"][0]["symbol"], "MU")
        self.assertEqual(annotations["items"][0]["date_status"], "unknown")
        self.assertNotIn("dollar_volume", annotations["items"][0])
        _, export = self.request("/api/research/earnings/export?include_unknown=1")
        self.assertEqual(export["total"], 1)
        with self.assertRaises(HTTPError) as invalid:
            self.request("/api/research/earnings?days=bad")
        self.assertEqual(invalid.exception.code, 400)
        invalid.exception.close()
        with patch.object(self.state.earnings_calendar, "trigger_refresh", return_value=True) as refresh:
            status, result = self.request("/api/research/earnings/refresh", {})
            self.assertEqual(status, 202)
            refresh.assert_called_once()
        with patch.object(self.state.earnings_calendar, "trigger_refresh", return_value=False), self.assertRaises(HTTPError) as busy:
            self.request("/api/research/earnings/refresh", {})
        self.assertEqual(busy.exception.code, 409)
        busy.exception.close()

    def test_health_dashboard_and_settings_endpoints(self) -> None:
        status, health = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["build_id"], self.state.build_id)
        self.assertEqual(health["ui_build_id"], self.state.ui_build_id)

        _, dashboard = self.request("/api/dashboard")
        self.assertEqual(dashboard["stats"]["watch_count"], 1)
        self.assertEqual(dashboard["news"], [])
        self.assertEqual(dashboard["movements"], [])
        self.assertEqual(dashboard["movement_stats"]["count"], 0)
        self.assertEqual(dashboard["movement_stats"]["monitored_count"], 2)

        self.assertEqual(dashboard["movement_scope"]["portfolio_count"], 0)
        self.assertEqual(dashboard["movement_scope"]["markets"], ["KR"])
        self.assertEqual(dashboard["trump"]["runtime"]["status"], "waiting")
        self.assertTrue(dashboard["trump"]["runtime"]["public_enabled"])
        self.assertEqual(len(dashboard["trump"]["factors"]), 1)
        self.assertIn("trump_factor", dashboard["watchlist"][0])
        self.assertIsNone(dashboard["watchlist"][0]["adr_premium"])

        status, assets = self.request("/api/assets")
        self.assertEqual(status, 200)
        self.assertEqual(assets["assets"], [])
        self.assertEqual(assets["probabilities"], [])
        self.assertEqual(assets["outlooks"], [])
        self.assertFalse(assets["runtime"]["refresh_in_progress"])
        self.assertEqual(assets["runtime"]["price_interval_seconds"], 1)
        self.assertEqual(assets["runtime"]["news_interval_seconds"], 15)
        self.assertEqual(assets["runtime"]["trump_status"], "waiting")
        self.assertTrue(assets["runtime"]["trump_factor_included"])

        status, result = self.request("/api/trump/token", {"clear": True})
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])

        status, result = self.request(
            "/api/settings",
            {"lookback_hours": 48, "alert_threshold": 0.55},
        )
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        _, dashboard = self.request("/api/dashboard")
        self.assertEqual(dashboard["settings"]["lookback_hours"], 48)
        self.assertEqual(dashboard["settings"]["alert_threshold"], 0.55)

    def test_feature_status_restore_and_fundamental_endpoints(self):
        self.state._stop_event.set()
        status, features = self.request("/api/features")
        self.assertEqual(status, 200)
        self.assertNotIn("trump", features["blocked"])
        status, facts = self.request("/api/fundamentals")
        self.assertEqual(status, 200)
        self.assertFalse(facts["runtime"]["enabled"])
        with patch.object(self.state.translator, "start"), patch.object(self.state.fundamental_monitor, "trigger_refresh"):
            status, result = self.request("/api/features/restore", {})
        self.assertEqual(status, 200)
        self.assertEqual(result["research_drafts_created"], 25)
        self.assertTrue(result["ok"])
        self.assertEqual(self.state.config_store.read().get("portfolio", {}).get("positions", []), [])

    def test_invalid_watch_item_returns_bad_request(self) -> None:
        with self.assertRaises(HTTPError) as raised:
            self.request(
                "/api/watchlist",
                {"market": "XX", "symbol": "BAD", "name": "Bad Market"},
            )
        try:
            self.assertEqual(raised.exception.code, 400)
        finally:
            raised.exception.close()

    def test_watch_replacement_endpoint_uses_official_identity_and_keeps_original_on_failure(self):
        identity = {"market": "US", "symbol": "AAPL", "name": "Apple Inc.", "currency": "USD"}
        before = self.state.config_store.read()
        with patch("quant_news_monitor.security_master.resolve", return_value=identity):
            status, result = self.request("/api/watchlist/replace", {
                "previous": {"market": "US", "symbol": "MU"},
                "market": "US", "symbol": "AAPL", "name": "Unverified alias",
            })
            self.assertEqual(status, 200)
            self.assertEqual(result["item"]["name"], "Apple Inc.")
            after = self.state.config_store.read()
            self.assertEqual({k: v for k, v in before.items() if k != "watchlist"},
                             {k: v for k, v in after.items() if k != "watchlist"})
            for previous in (None, {"market": "US", "symbol": "MU"}):
                with self.assertRaises(HTTPError) as error:
                    self.request("/api/watchlist/replace", {"previous": previous, "market": "US", "symbol": "AAPL"})
                with error.exception as response:
                    self.assertEqual(response.code, 400)
                self.assertEqual(self.state.config_store.read(), after)

    def test_social_dashboard_import_filter_and_duplicate_workflow(self):
        _, empty = self.request("/api/social")
        self.assertEqual(empty["summary"]["post_count"], 0)
        self.assertEqual(empty["cold"], [])
        payload = {"posts": [{"platform": "x", "id": "unit-test-1", "text": "$MU bullish", "url": "https://x.com/i/status/123",
                               "published_at": iso_utc(utc_now()), "author": "unit-test"}]}
        status, added = self.request("/api/social/import", payload)
        self.assertEqual(status, 201)
        self.assertEqual(added["inserted"], 1)
        _, repeated = self.request("/api/social/import", payload)
        self.assertEqual(repeated["inserted"], 0)
        _, data = self.request("/api/social?hours=24&platform=x")
        self.assertEqual(data["summary"]["post_count"], 1)
        self.assertGreater(data["stocks"][0]["score"], 0)
        _, filtered = self.request("/api/social?platform=threads")
        self.assertEqual(filtered["summary"]["post_count"], 0)

    def test_social_settings_validation_and_static_script(self):
        _, saved = self.request("/api/social/settings", {"enabled": False, "interval_seconds": 60})
        self.assertTrue(saved["ok"])
        _, data = self.request("/api/social")
        self.assertFalse(data["runtime"]["enabled"])
        self.assertEqual(data["runtime"]["interval_seconds"], 60)
        for path, payload in (("/api/social?hours=2", None), ("/api/social/settings", {"interval_seconds": 1}),
                              ("/api/social/import", {"posts": ["bad"]})):
            with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                self.request(path, payload)
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        with urlopen(self.base_url+"/social.js", timeout=3) as response:
            self.assertEqual(response.status, 200)
            self.assertIn(b"renderSocial", response.read())

    def test_brand_assets_have_matching_bytes_and_content_types(self):
        ui = Path(__file__).resolve().parents[1] / "src" / "quant_news_monitor" / "ui"
        for route, filename, content_type in (
            ("/logo.svg?v=ribbon-20261231", "logo.svg", "image/svg+xml"),
            ("/logo.png?v=ribbon-20261231", "logo.png", "image/png"),
            ("/favicon.ico?v=ribbon-20261231", "logo.ico", "image/x-icon"),
            ("/startup_memory.js", "startup_memory.js", "text/javascript; charset=utf-8"),
            ("/earnings.js", "earnings.js", "text/javascript; charset=utf-8"),
            ("/watchlist.js", "watchlist.js", "text/javascript; charset=utf-8"),
            ("/chart_tools.js", "chart_tools.js", "text/javascript; charset=utf-8"),
            ("/chart_tools.css", "chart_tools.css", "text/css; charset=utf-8"),
        ):
            with self.subTest(route=route), urlopen(self.base_url + route, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Content-Type"], content_type)
                self.assertEqual(response.headers["Cache-Control"], "no-cache")
                self.assertEqual(response.read(), (ui / filename).read_bytes())

    def test_social_refresh_without_source_returns_actionable_error(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(HTTPError) as error:
                self.request("/api/social/refresh", {})
            with error.exception as response:
                self.assertEqual(response.code, 400)
                self.assertIn("尚未接入", json.load(response)["error"])
            _, data = self.request("/api/social")
            self.assertEqual(data["runtime"]["state"], "not_configured")
            self.assertIsNone(data["runtime"]["last_success_at"])

    def test_web_discussion_settings_are_exposed_without_claiming_connection(self):
        self.request("/api/social/settings", {"web_sources": ["valuepickr", "tradingqna"], "web_interval_seconds": 900, "enabled": False})
        _, data = self.request("/api/social?platform=valuepickr")
        self.assertEqual(data["runtime"]["web_interval_seconds"], 900)
        self.assertEqual(data["runtime"]["web_connected_count"], 0)
        self.assertEqual(data["runtime"]["configured_count"], 2)
        self.assertEqual(data["web_samples"], [])
        source = next(s for s in data["sources"] if s["key"] == "valuepickr")
        self.assertEqual(source["status"], "waiting")
        self.assertEqual(source["credential_source"], "not_required")
        for payload in ({"web_interval_seconds": 1}, {"web_sources": ["unknown"]}):
            with self.assertRaises(HTTPError) as error:
                self.request("/api/social/settings", payload)
            with error.exception as response:
                self.assertEqual(response.code, 400)

    def test_social_keyword_and_sample_filter_endpoints(self):
        self.request("/api/social/settings", {"stock_keywords":{"US:MU":["New Company Name"]}})
        _, data = self.request("/api/social?sample_scope=matched&sample_query=MU")
        self.assertEqual(data["keyword_settings"][0]["custom"], ["New Company Name"])
        self.assertIn("Micron", data["keyword_settings"][0]["base"])
        self.assertEqual(data["sample_selection"]["scope"], "matched")
        self.assertEqual(data["sample_selection"]["query"], "MU")
        for path in ("/api/social?sample_scope=bad", "/api/social?sample_query="+"x"*101):
            with self.assertRaises(HTTPError) as error:
                self.request(path)
            with error.exception as response:
                self.assertEqual(response.code, 400)

    def test_social_connection_verification_reports_actual_fetch_result(self):
        with patch.dict("os.environ", {}, clear=True):
            self.request("/api/social/settings", {"platform": "x", "feed_url": "https://example.test/x", "enabled": False})
            _, data = self.request("/api/social")
            self.assertEqual(next(s for s in data["sources"] if s["key"] == "x")["status"], "waiting")
            with patch("quant_news_monitor.social_sentiment.get_json", return_value={"posts": []}) as get:
                status, response = self.request("/api/social/refresh", {"platform": "x"})
                self.assertEqual(status, 202)
                self.assertTrue(response["accepted"])
                self.state.social_monitor._worker.join(timeout=5)
            get.assert_called_once_with("https://example.test/x", "")
            _, data = self.request("/api/social")
            self.assertEqual(next(s for s in data["sources"] if s["key"] == "x")["status"], "connected")
            self.assertIsNotNone(data["runtime"]["last_success_at"])
            self.assertEqual(data["summary"]["collected_count"], 0)

    def test_research_endpoints_start_empty_and_do_not_backfill(self):
        _,data=self.request("/api/research")
        self.assertEqual(data["records"],[])
        self.assertEqual(data["groups"],[])
        self.assertEqual(data["summary"]["evaluated"],0)
        self.assertTrue(data["settings"]["enabled"])
        with urlopen(self.base_url+"/research.js",timeout=3) as response:
            self.assertEqual(response.status,200)
            self.assertIn(b"refreshResearch",response.read())

    def test_social_revisions_are_visible_in_research_inputs(self):
        item={"platform":"x","id":"history-test","text":"$MU bullish","url":"https://x.com/i/status/123",
              "published_at":iso_utc(utc_now()),"metrics":{"like_count":1}}
        self.request("/api/social/import",{"posts":[item]})
        self.request("/api/social/import",{"posts":[{**item,"text":"$MU bearish","metrics":{"like_count":999}}]})
        _,data=self.request("/api/research/inputs?kind=social")
        self.assertEqual(data["total"],2)
        first=data["items"][-1]
        _,detail=self.request(f"/api/research/inputs/{first['id']}")
        self.assertEqual(detail["payload"]["metrics"]["like_count"],1)
        self.assertEqual(len(detail["versions"]),2)
        self.assertEqual(len(detail["analyses"]),1)
        self.assertEqual(detail["display"]["text"], detail["payload"]["text"])
        self.assertIn("text_translation_status", detail["display"])
        self.assertNotIn("text_zh", detail["payload"])
        self.assertIn("display", first)
        _,export=self.request("/api/research/export?type=inputs&kind=social")
        self.assertEqual(export["exported_count"],2)
        self.assertFalse(export["truncated"])
        self.assertTrue(all("display" not in row and "text_zh" not in row["payload"] for row in export["inputs"]))

    def test_etf_import_roundtrips_in_existing_research_inputs_without_touching_portfolio(self):
        import base64
        from test_etf_research import CSV
        before = self.state.config_store.read()
        status, saved = self.request("/api/research/etf/import", {"filename":"bug.csv", "symbol":"BUG", "data":base64.b64encode(CSV).decode()})
        self.assertEqual(status, 201)
        _, data = self.request("/api/research/inputs?kind=etf_holdings")
        self.assertEqual(data["items"][0]["id"], saved["input_id"])
        self.assertEqual(data["items"][0]["payload"]["funds"]["BUG"]["holdings"][2]["weight"], -.02)
        self.assertEqual(self.state.config_store.read(), before)
        with self.assertRaises(HTTPError) as error:
            self.request("/api/research/etf/import", {"filename":"bad.xlsx", "data":"not-base64"})
        self.assertEqual(error.exception.code, 400)
        error.exception.close()
        _, unchanged = self.request("/api/research/inputs?kind=etf_holdings")
        self.assertEqual(unchanged["total"], 1)

    def test_research_detail_export_and_future_only_settings(self):
        from test_research_ledger import T0, quote, signal, POLICY, ENGINE
        evidence = {"text": "frozen" * 1500}
        identifier=self.state.research_ledger.create_forecast(signal(),quote(),evidence,policy=POLICY,engine=ENGINE,now=T0)
        _,original=self.request(f"/api/research/forecasts/{identifier}")
        _,saved=self.request("/api/research/settings",{"enabled":False,"latency_seconds":3,"costs":{"BTC":{"fee_bps":8}}})
        self.assertTrue(saved["ok"])
        _,after=self.request(f"/api/research/forecasts/{identifier}")
        self.assertEqual(after,original)
        _,export=self.request("/api/research/export?asset=BTC")
        self.assertEqual(export["records"][0]["input_sha256"],original["input_sha256"])
        self.assertEqual(export["records"][0]["inputs"], evidence)
        _, versions = self.request("/api/research/export?type=inputs&kind=forecast_inputs")
        self.assertEqual(versions["inputs"][0]["payload"], evidence)
        for path,payload,method in (("/api/research?asset=BAD",None,None),("/api/research/settings",{"latency_seconds":0},None),
                                     (f"/api/research/forecasts/{identifier}",None,"DELETE")):
            with self.subTest(path=path),self.assertRaises(HTTPError) as error:
                self.request(path,payload,method)
            self.assertIn(error.exception.code,(400,404));error.exception.close()

    def test_research_export_respects_shared_input_origin(self):
        from quant_news_monitor.research_ledger import ResearchLedger
        from quant_news_monitor.shared_layer import SharedResearchReader

        local = self.state.research_ledger
        shared = ResearchLedger(local.path.with_name("shared.db"))
        evidence = {"text": "shared" * 1500}
        shared.observe("forecast_inputs", "public", evidence)
        local.observe("personal", "private", {"text": "unrelated"})
        local.shared = SharedResearchReader(shared.path)
        _, result = self.request("/api/research/export?type=inputs&kind=forecast_inputs")
        self.assertEqual(result["inputs"][0]["payload"], evidence)
        self.assertEqual(result["inputs"][0]["analyses"], [])

    def test_external_origin_and_rebinding_host_are_rejected(self):
        for headers in ({"Origin": "https://untrusted.example"}, {"Host": "untrusted.example:"+str(self.server.server_port)}):
            request = Request(self.base_url+"/api/health", headers=headers)
            with self.subTest(headers=headers), self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=3)
            self.assertEqual(error.exception.code, 403)
            error.exception.close()

    def test_chart_connection_error_includes_retry_delay(self) -> None:
        from quant_news_monitor.portfolio_chart import ChartDataUnavailable
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", side_effect=ChartDataUnavailable("请求受限", retry_after_seconds=120)):
            with self.assertRaises(HTTPError) as error:
                self.request("/api/portfolio/chart?market=US&symbol=AAPL&mode=intraday&period=1d")
            self.assertEqual(error.exception.code, 502)
            payload = json.loads(error.exception.read())
            error.exception.close()
        self.assertEqual(payload["retry_after_seconds"], 120)
        self.assertIn("请求受限", payload["error"])

    def test_portfolio_principal_endpoint_and_dashboard_rate(self):
        before = self.state.config_store.read()
        status, saved = self.request("/api/portfolio/principal", {"principal_cny": 10000})
        self.assertEqual(status, 200)
        self.assertEqual(saved["principal_cny"], 10000)
        self.assertEqual(self.state.config_store.read()["watchlist"], before["watchlist"])
        self.request("/api/portfolio/account", {"cash_mode": "manual", "cash_balances": {"CNY": 0}})
        self.state.config_store.add_position({"market": "US", "symbol": "MU", "name": "Micron", "quantity": 10, "average_cost": 50})
        snapshot = {"quotes": [{"symbol": "MU", "price": 80, "status": "live", "quote_time": iso_utc(utc_now())}], "fx_rates": {"USD": 10}}
        with patch.object(self.state.portfolio_monitor, "snapshot", return_value=snapshot):
            _, dashboard = self.request("/api/dashboard")
        self.assertAlmostEqual(dashboard["portfolio"]["summary"]["principal_loss_pct"], 20)
        for value in (-1, None, True):
            with self.subTest(value=value), self.assertRaises(HTTPError) as error:
                self.request("/api/portfolio/principal", {"principal_cny": value})
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        self.assertEqual(self.state.config_store.read()["portfolio"]["principal_cny"], 10000)

    def test_portfolio_risk_endpoint_validates_and_preserves_holdings(self):
        self.request("/api/portfolio/positions", {"market": "US", "symbol": "NVDA", "name": "Test", "quantity": 2, "average_cost": 100})
        with patch.object(self.state.portfolio_monitor, "trigger_refresh") as refresh:
            status, saved = self.request("/api/portfolio/risk", {"market": "US", "symbol": "NVDA", "risk_settings": {"take_profit_pct": 20, "stop_loss_pct": 5, "weight_max_pct": 30}})
            self.assertEqual(status, 200)
            self.assertEqual(saved["item"]["quantity"], 2)
            self.assertEqual(saved["item"]["risk_settings"]["take_profit_pct"], 20)
            self.assertEqual(saved["item"]["risk_settings"]["stop_loss_pct"], 5)
            self.assertIsNone(saved["item"]["risk_settings"]["stop_price"])
            refresh.assert_called_once()
        _, dashboard = self.request("/api/dashboard")
        self.assertEqual(dashboard["portfolio"]["positions"][0]["risk_settings"]["weight_max_pct"], 30)
        self.assertIn("risk", dashboard["portfolio"])
        _, saved = self.request("/api/portfolio/risk", {"market": "US", "symbol": "NVDA",
                               "risk_settings": {"take_profit_amount": 10000, "stop_loss_amount": 10000}})
        self.assertEqual(saved["item"]["risk_settings"]["amount_currency"], "CNY")
        _, dashboard = self.request("/api/dashboard")
        self.assertEqual(dashboard["portfolio"]["positions"][0]["risk_settings"]["stop_loss_amount"], 10000)
        for values in ({"stop_price": -1}, {"stop_loss_pct": 101}, {"take_profit_pct": -1}, {"weight_min_pct": 50, "weight_max_pct": 30}, {"enabled": "true"}):
            with self.subTest(values=values), self.assertRaises(HTTPError) as error:
                self.request("/api/portfolio/risk", {"market": "US", "symbol": "NVDA", "risk_settings": values})
            self.assertEqual(error.exception.code, 400)
        with self.assertRaises(HTTPError) as error:
            self.request("/api/portfolio/risk", {"market": "US", "symbol": "MISSING", "risk_settings": {}})
        self.assertEqual(error.exception.code, 400)

    def test_portfolio_endpoints_persist_position_changes(self) -> None:
        status, created = self.request(
            "/api/portfolio/positions",
            {
                "market": "US",
                "symbol": "NVDA",
                "name": "NVIDIA",
                "quantity": 4,
                "average_cost": 150,
                "currency": "USD",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(created["item"]["quantity"], 4)

        status, adjusted = self.request(
            "/api/portfolio/adjust",
            {
                "market": "US",
                "symbol": "NVDA",
                "action": "buy",
                "quantity": 2,
                "execution_price": 180,
            },
        )
        self.assertEqual(status, 200)
        self.assertFalse(adjusted["closed"])
        self.assertEqual(adjusted["item"]["quantity"], 6)
        self.assertEqual(adjusted["item"]["average_cost"], 160)

        _, dashboard = self.request("/api/dashboard")
        self.assertEqual(dashboard["portfolio"]["summary"]["position_count"], 1)
        self.assertEqual(dashboard["portfolio"]["positions"][0]["symbol"], "NVDA")
        self.assertEqual(dashboard["stats"]["watch_count"], 2)
        self.assertEqual(dashboard["movement_scope"]["count"], 3)
        self.assertEqual(dashboard["movement_scope"]["portfolio_count"], 1)
        self.assertIn("US", dashboard["movement_scope"]["markets"])

        status, deleted = self.request(
            "/api/portfolio/positions/US/NVDA",
            method="DELETE",
        )
        self.assertEqual(status, 200)
        self.assertTrue(deleted["ok"])
        _, dashboard = self.request("/api/dashboard")
        self.assertEqual(dashboard["movement_scope"]["count"], 2)
        self.assertEqual(dashboard["movement_scope"]["markets"], ["KR"])

    def test_clear_portfolio_requires_confirmation_and_resets_cached_valuation(self):
        for market, symbol in (("US", "NVDA"), ("FUND", "110022")):
            self.request("/api/portfolio/positions", {"market": market, "symbol": symbol, "name": "Test", "quantity": 2, "average_cost": 10})
        self.state.research_ledger.save_card({"name": "Keep research", "target": "US:NVDA", "kind": "stock", "stance": "neutral"})
        before = self.state.config_store.read()
        for payload in (None, {}, {"confirmed": False}, {"confirmed": "true"}, {"confirmed": 1}):
            with self.subTest(payload=payload), self.assertRaises(HTTPError) as error:
                self.request("/api/portfolio/positions", payload, "DELETE")
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
            self.assertEqual(self.state.config_store.read(), before)
        self.state.portfolio_monitor._snapshot = {"quotes": [{"symbol": "NVDA", "price": 999}], "fx_rates": {"CNY": 1, "USD": 7}}
        with patch.object(self.state.portfolio_monitor, "trigger_refresh") as refresh:
            status, removed = self.request("/api/portfolio/positions", {"confirmed": True}, "DELETE")
            self.assertEqual(status, 200)
            self.assertEqual(removed["removed_count"], 2)
            refresh.assert_called_once()
            _, repeated = self.request("/api/portfolio/positions", {"confirmed": True}, "DELETE")
            self.assertEqual(repeated["removed_count"], 0)
            refresh.assert_called_once()
        _, dashboard = self.request("/api/dashboard")
        summary = dashboard["portfolio"]["summary"]
        self.assertEqual(summary["position_count"], 0)
        for field in ("total_market_value_cny", "total_cost_cny", "total_pnl_cny", "daily_pnl_cny"):
            self.assertEqual(summary[field], 0)
        self.assertEqual(dashboard["portfolio"]["allocations"], [])
        self.assertIsNone(dashboard["portfolio"]["analysis"]["risk_level"])
        self.assertIn("等待录入", dashboard["portfolio"]["analysis"]["title"])
        self.assertEqual(self.state.config_store.read()["watchlist"], before["watchlist"])
        self.assertEqual(dashboard["movement_scope"]["count"], 2)
        self.assertEqual(self.state.research_ledger.cards()["total"], 1)
        with urlopen(self.base_url + "/trash.svg", timeout=3) as response:
            self.assertEqual(response.status, 200)
            self.assertIn(b"<svg", response.read())

    def test_clear_portfolio_storage_failure_is_reported_without_deletion(self):
        self.request("/api/portfolio/positions", {"market": "US", "symbol": "NVDA", "name": "Test", "quantity": 1, "average_cost": 10})
        before = self.state.config_store.read()
        with patch.object(self.state.config_store, "write", side_effect=OSError("Disk unavailable")):
            with self.assertRaises(HTTPError) as error:
                self.request("/api/portfolio/positions", {"confirmed": True}, "DELETE")
            self.assertEqual(error.exception.code, 500)
            self.assertIn("Disk unavailable", json.loads(error.exception.read())["error"])
            error.exception.close()
        self.assertEqual(self.state.config_store.read(), before)

    def test_fund_search_endpoint_returns_results(self) -> None:
        expected = [
            {
                "code": "110022",
                "name": "易方达消费行业股票",
                "fund_type": "股票型",
            }
        ]
        with patch(
            "quant_news_monitor.webapp.search_china_funds",
            return_value=expected,
        ) as search:
            status, result = self.request("/api/funds/search?q=110022")

        self.assertEqual(status, 200)
        self.assertEqual(result["items"], expected)
        self.assertEqual(result["source"], "天天基金")
        search.assert_called_once_with("110022")

    def test_portfolio_chart_endpoint_returns_history(self) -> None:
        expected = {
            "kind": "candlestick",
            "symbol": "MU",
            "period": "3m",
            "candles": [{"timestamp": 1, "close": 100.0}],
        }
        with patch(
            "quant_news_monitor.webapp.fetch_portfolio_chart",
            return_value=expected,
        ) as fetch:
            status, result = self.request(
                "/api/portfolio/chart?market=US&symbol=MU&mode=weekly&period=1y"
            )

        self.assertEqual(status, 200)
        self.assertEqual({key: result[key] for key in expected}, expected)
        self.assertIn("oscillators", result["technical"])
        fetch.assert_called_once_with("US", "MU", "1y", mode="weekly")

    def test_kospi_minute_cache_expires_after_ten_seconds(self):
        expected = {"symbol": "^KS11", "mode": "intraday", "note": "Naver", "candles": [{"close": 100}]}
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=expected) as fetch:
            self.state.portfolio_chart("KR", "^KS11", "1d", "intraday")
            self.state.portfolio_chart("KR", "^KS11", "1d", "intraday")
            self.assertEqual(fetch.call_count, 1)
            key = ("KR", "^KS11", "intraday", "1d")
            saved_at, saved = self.state._chart_cache[key]
            self.state._chart_cache[key] = (saved_at - 11, saved)
            self.state.portfolio_chart("KR", "^KS11", "1d", "intraday")
            self.assertEqual(fetch.call_count, 2)

    def test_chart_cache_reuses_matching_data_and_labels_failed_refresh_without_crossing_modes(self):
        expected = {"symbol": "AAPL", "mode": "intraday", "note": "真实公开数据", "candles": [{"close": 100}]}
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=expected) as fetch:
            first = self.state.portfolio_chart("US", "AAPL", "1d", "intraday")
            first["candles"][0]["close"] = 0
            second = self.state.portfolio_chart("US", "AAPL", "1d", "intraday")
            self.assertEqual(second["candles"][0]["close"], 100)
            self.assertEqual(fetch.call_count, 1)
        key = ("US", "AAPL", "intraday", "1d")
        saved_at, saved = self.state._chart_cache[key]
        self.state._chart_cache[key] = (saved_at - 400, saved)
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", side_effect=RuntimeError("unavailable")):
            old = self.state.portfolio_chart("US", "AAPL", "1d", "intraday")
            self.assertTrue(old["retained_from_cache"])
            self.assertIn("不是最新报价", old["note"])
            with self.assertRaises(RuntimeError):
                self.state.portfolio_chart("US", "AAPL", "3m", "daily")
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=expected):
            for index in range(20):
                self.state.portfolio_chart("US", f"TEST{index}", "3m", "daily")
        self.assertLessEqual(len(self.state._chart_cache), 16)

    def test_chart_snapshot_survives_restart_and_preserves_actual_time_on_closed_source_failure(self):
        stamp = 1791576000
        expected = {"symbol": "AAPL", "mode": "intraday", "period": "1d", "interval": "1m", "currency": "USD",
                    "source_url": "https://finance.yahoo.com/quote/AAPL/chart/",
                    "stats": {"latest": 101, "latest_timestamp": stamp}, "note": "原始行情说明",
                    "candles": [{"timestamp": stamp, "date": "2026-10-09", "open": 100, "high": 102, "low": 99, "close": 101}]}
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=expected), patch("quant_news_monitor.webapp.chart_session_status", return_value="closed"):
            first = self.state.portfolio_chart("US", "AAPL", "1d", "intraday")
        self.assertEqual(first["session_status"], "closed")
        self.assertIn("休市", first["note"])
        second = AppState(self.state.config_path, start_asset_monitor=False)
        try:
            with patch("quant_news_monitor.webapp.fetch_portfolio_chart", side_effect=RuntimeError("offline")) as fetch, patch("quant_news_monitor.webapp.chart_session_status", return_value="closed"):
                restored = second.portfolio_chart("US", "AAPL", "1d", "intraday")
                self.assertEqual(restored["stats"]["latest_timestamp"], stamp)
                self.assertEqual(restored["candles"], expected["candles"])
                self.assertTrue(restored["retained_from_cache"])
                self.assertIn("未能确认新数据", restored["note"])
                self.assertEqual(restored["note"].count("当前图表时段"), 1)
                fetch.assert_called_once()
                with self.assertRaises(RuntimeError):
                    second.portfolio_chart("US", "MSFT", "1d", "intraday")
                with self.assertRaises(RuntimeError):
                    second.portfolio_chart("US", "AAPL", "3m", "daily")
            newer = {**expected, "stats": {"latest": 102, "latest_timestamp": stamp + 60}}
            with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=newer), patch("quant_news_monitor.webapp.chart_session_status", return_value="unknown"):
                recovered = second.portfolio_chart("US", "AAPL", "1d", "intraday")
            self.assertNotIn("retained_from_cache", recovered)
            self.assertNotIn("session_status", recovered)
            self.assertNotIn("休市", recovered["note"])
        finally:
            second.shutdown()

    def test_chart_snapshot_rejects_broken_entries_and_wrong_timeframes(self):
        candle = {"timestamp": 1791576000, "open": 100, "high": 102, "low": 99, "close": 101}
        data = {"mode": "intraday", "period": "1d", "stats": {"latest": 101}, "source_url": "https://finance.yahoo.com/quote/AAPL/chart/", "candles": [candle]}
        entries = [{"key": ["US", "AAPL", "daily", "3m"], "data": data},
                   {"key": ["US", "AAPL", "intraday", "1d"], "data": {**data, "candles": [{**candle, "high": 90}]}},
                   {"key": ["US", "MSFT", "intraday", "1d"], "data": {**data, "stats": "broken"}}]
        self.assertTrue(self.state.snapshot_store.save("charts", {"entries": entries}, force=True))
        self.state._chart_cache.clear()
        self.state._restore_chart_cache()
        self.assertEqual(self.state._chart_cache, {})

    def test_asset_system_notification_settings_and_test_endpoint(self) -> None:
        status, result = self.request(
            "/api/assets/notifications",
            {"enabled": False},
        )
        self.assertEqual(status, 200)
        self.assertFalse(result["enabled"])
        self.assertFalse(
            self.state.config_store.read()["asset_system_notifications_enabled"]
        )

        with patch.object(
            self.state.asset_monitor._system_notifier,
            "notify",
            return_value=(True, None),
        ) as notify:
            status, result = self.request("/api/assets/alert-test", {})

        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        notify.assert_called_once()


class DashboardPresentationTests(unittest.TestCase):
    def test_movement_scope_is_portfolio_plus_fixed_korean_core(self) -> None:
        scope = _build_movement_scope(
            [
                {"market": "CN", "symbol": "601168.SS", "name": "西部矿业"},
                {"market": "US", "symbol": "MU", "name": "Micron"},
                {"market": "KR", "symbol": "005930.KS", "name": "Samsung"},
                {"market": "FUND", "symbol": "110022", "name": "中国基金"},
            ]
        )

        self.assertEqual(scope["count"], 4)
        self.assertEqual(scope["portfolio_count"], 3)
        self.assertEqual(scope["core_count"], 2)
        self.assertEqual(scope["markets"], ["CN", "US", "KR"])
        samsung = next(item for item in scope["items"] if item["symbol"] == "005930.KS")
        hynix = next(item for item in scope["items"] if item["symbol"] == "000660.KS")
        self.assertEqual(samsung["source"], "portfolio_core")
        self.assertEqual(hynix["source"], "core")
        focus = _movement_focus_symbols(scope)
        self.assertEqual(focus["CN"], {"601168.SS"})
        self.assertEqual(focus["US"], {"MU"})
        self.assertEqual(focus["KR"], {"005930.KS", "000660.KS"})

    def test_duplicate_headline_prefers_direct_publisher_link(self) -> None:
        google = {
            "market": "US",
            "symbol": "MU",
            "title": "Micron raises guidance - Reuters",
            "url": "https://news.google.com/rss/articles/example",
        }
        direct = {
            "market": "US",
            "symbol": "MU",
            "title": "Micron raises guidance",
            "url": "https://www.reuters.com/technology/example/",
        }
        result = _deduplicate_records([google, direct], limit=10)
        self.assertEqual(result, [direct])


if __name__ == "__main__":
    unittest.main()
