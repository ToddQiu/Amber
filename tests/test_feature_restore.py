import unittest
import json
import io
from http.client import IncompleteRead
from urllib.error import HTTPError
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.fundamentals import annual_facts, FundamentalMonitor
from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.news_transport import NewsHttpClient
from quant_news_monitor.market_scanner import MarketMovementScanner
from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.news_translation import NewsTranslator
from quant_news_monitor.webapp import AppState, _build_movement_scope, _movement_focus_symbols
from test_webapp import make_config


class FeatureRestoreTests(unittest.TestCase):
    def test_restore_preserves_positions_sources_costs_and_user_research(self):
        with TemporaryDirectory() as directory:
            path = make_config(Path(directory))
            state = AppState(path, start_asset_monitor=False)
            state._stop_event.set()
            try:
                state.config_store.add_position({"market": "US", "symbol": "MU", "name": "Micron", "quantity": 3, "average_cost": 100})
                state.config_store.set_value("forward_validation", {"enabled": False, "latency_seconds": 5, "costs": {"GOLD": {"fee_bps": 8}}})
                state.social_monitor.configure({"enabled": False, "web_sources": ["valuepickr"], "web_interval_seconds": 900,
                                                "platform": "xiaohongshu", "feed_url": "https://example.com/authorized"})
                card = state.research_ledger.save_card({"name": "My Microsoft thesis", "target": "US:MSFT", "kind": "stock", "stance": "bearish"})
                before = state.config_store.read()
                with patch.object(state.translator, "start"), patch.object(state.fundamental_monitor, "trigger_refresh"):
                    result = state.restore_features()
                    self.assertEqual(result["research_drafts_created"], 24)
                    self.assertEqual(state.restore_features()["research_drafts_created"], 0)
                after = state.config_store.read()
                self.assertEqual(after["portfolio"], before["portfolio"])
                self.assertEqual(after["watchlist"], before["watchlist"])
                self.assertEqual({key: after["social_sentiment"]["sources"][key] for key in before["social_sentiment"]["sources"]},
                                 before["social_sentiment"]["sources"])
                self.assertEqual(after["social_sentiment"]["web_interval_seconds"], 900)
                self.assertEqual(after["forward_validation"]["costs"]["GOLD"]["fee_bps"], 8)
                self.assertNotIn("trump", result["features"]["blocked"])
                self.assertTrue(after["news_translation_enabled"])
                self.assertTrue(after["fundamentals_enabled"])
                self.assertEqual(after["movement_scope"], "all")
                cards = state.research_ledger.cards()["items"]
                self.assertEqual(next(row for row in cards if row["target"] == "US:MSFT"), card)
                self.assertTrue(all(row["assessment_status"] == "insufficient" for row in cards))
            finally:
                state.shutdown()

    def test_full_scope_reuses_scanner_but_keeps_korea_to_two_stocks(self):
        scope = _build_movement_scope([], mode="all")
        focus = _movement_focus_symbols(scope)
        self.assertIsNone(focus["US"])
        self.assertIsNone(scope["count"])
        scanner = MarketMovementScanner(RuleAnalyzer(), focus_symbols=focus)
        self.assertEqual(scanner.focus_symbols["KR"], {"005930", "000660"})
        self.assertEqual(len(scanner._active_rules()), 4)

    def test_translation_can_be_enabled_without_restarting_app(self):
        with TemporaryDirectory() as directory:
            translator = NewsTranslator(Path(directory), enabled=False, translate=lambda _: "苹果股价上涨")
            translator.set_enabled(True)
            try:
                translator.lookup("Apple shares rise")
                translator._jobs.join()
                self.assertEqual(translator.lookup("Apple shares rise"), ("苹果股价上涨", "translated"))
                translator.set_enabled(False)
                self.assertEqual(translator.lookup("Apple shares rise"), (None, "disabled"))
            finally:
                translator.shutdown()

    def test_chinese_feed_includes_safe_translations_not_untranslated_english(self):
        from quant_news_monitor.models import NewsItem, utc_now
        from quant_news_monitor.storage import NewsStore
        with TemporaryDirectory() as directory:
            path = make_config(Path(directory))
            state = AppState(path, start_asset_monitor=False)
            try:
                now = utc_now()
                item = NewsItem("US", "MU", "Micron shares rise", "", "publisher", "https://example.com/real", now, now)
                store = NewsStore(Path(directory) / "data/monitor.db")
                store.add_items([item])
                store.save_analysis(item, RuleAnalyzer().analyze(item), now)
                state.translator = NewsTranslator(Path(directory), translate=lambda _: "美光股价上涨")
                state.translator.start()
                self.assertEqual(state.news_snapshot(language="zh")["news"], [])
                state.translator._jobs.join()
                news = state.news_snapshot(language="zh")["news"]
                self.assertEqual(news[0]["title_zh"], "美光股价上涨")
                self.assertEqual(news[0]["url"], item.url)
            finally:
                state.shutdown()

    def test_annual_facts_exclude_quarters_future_values_and_zero_baselines(self):
        def fact(value, start, end, filed="2026-02-01", fp="FY"):
            return {"val": value, "start": start, "end": end, "filed": filed, "fp": fp, "form": "10-K"}
        payload = {"cik": 1, "entityName": "Example", "facts": {"us-gaap": {
            "Revenues": {"units": {"USD": [fact(150, "2025-01-01", "2025-12-31"), fact(100, "2024-01-01", "2024-12-31"),
                                           fact(90, "2025-10-01", "2025-12-31", fp="Q4"), fact(999, "2026-01-01", "2026-12-31", filed="2027-01-01")]}},
            "NetIncomeLoss": {"units": {"USD": [fact(10, "2025-01-01", "2025-12-31"), fact(-5, "2024-01-01", "2024-12-31")]}}
        }}}
        result = annual_facts(payload, today=date(2026, 10, 4))
        self.assertEqual(result["metrics"]["revenue"]["value"], 150)
        self.assertEqual(result["metrics"]["revenue"]["growth_pct"], 50)
        self.assertIsNone(result["metrics"]["net_income"]["growth_pct"])
        self.assertNotIn("eps", result["metrics"])
        self.assertEqual(annual_facts({})["status"], "unsupported")

    def test_public_fundamentals_are_versioned_and_failures_keep_old_data(self):
        with TemporaryDirectory() as directory:
            path = make_config(Path(directory))
            ledger = ResearchLedger(Path(directory) / "research.db")
            monitor = FundamentalMonitor(path, ledger, [])
            payload = {"cik": 1, "entityName": "Example", "facts": {"us-gaap": {
                "Revenues": {"units": {"USD": [{"val": 100, "start": "2025-01-01", "end": "2025-12-31", "filed": "2026-02-01", "form": "10-K", "fp": "FY"}]}}}}}
            catalog = b'{"0":{"ticker":"MU","cik_str":1}}'
            with patch("quant_news_monitor.fundamentals.news_http.fetch", side_effect=[catalog, json.dumps(payload).encode()]) as fetch, \
                    patch("quant_news_monitor.fundamentals._fetch_yahoo_quote", side_effect=OSError("quote unavailable")), \
                    patch.object(monitor._stop, "wait", return_value=False):
                monitor.refresh()
                row = monitor.snapshot()["items"][0]
                self.assertEqual(row["metrics"]["revenue"]["value"], 100)
                self.assertEqual(row["status"], "available")
                self.assertIsNone(row["valuation"]["annual_pe"])
                cached = FundamentalMonitor(path, ledger, []).snapshot()["items"][0]
                self.assertTrue(cached["cached"])
                self.assertEqual(cached["input_version_id"], row["input_version_id"])
                fetch.side_effect = [catalog, HTTPError("https://data.sec.gov/", 429, "limited", {"Retry-After":"3600"}, io.BytesIO())]
                monitor._due["MU"] = 0
                monitor.refresh()
                self.assertEqual(monitor.snapshot()["items"][0]["status"], "stale")
                self.assertFalse(monitor.trigger_refresh())

    def test_scanner_does_not_retry_access_restrictions(self):
        scanner = MarketMovementScanner(RuleAnalyzer())
        error = HTTPError("https://scanner.tradingview.com/", 429, "limited", {"Retry-After":"900"}, io.BytesIO())
        with patch.object(scanner, "_scan_market", side_effect=error) as request:
            result = scanner.run()
        self.assertEqual(request.call_count, 1)
        self.assertEqual(result.retry_after_seconds, 900)

    def test_partial_http_body_is_not_cached_or_retried_immediately(self):
        with patch("quant_news_monitor.news_transport.urllib.request.urlopen") as opener:
            opener.return_value.__enter__.return_value.read.side_effect = IncompleteRead(b"partial")
            client = NewsHttpClient(clock=lambda: 100)
            with self.assertRaises(OSError):
                client.fetch("https://data.sec.gov/example", timeout=5, max_bytes=15_000_000)
            with self.assertRaises(OSError):
                client.fetch("https://data.sec.gov/example", timeout=5, max_bytes=15_000_000)
            self.assertEqual(opener.call_count, 1)


if __name__ == "__main__":
    unittest.main()
