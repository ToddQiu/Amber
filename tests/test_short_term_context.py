from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from quant_news_monitor.models import Analysis, NewsItem
from quant_news_monitor.short_term_context import build_context
from quant_news_monitor.short_term_research import MinuteResearch
from quant_news_monitor.storage import NewsStore
from quant_news_monitor.webapp import AppState
from test_short_term_research import chart, multi_day


NOW = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
LAST_PRICE = datetime(2026, 10, 30, 19, 59, tzinfo=timezone.utc)


def news(*, now=NOW, symbol="NVDA", **changes):
    observed = (now - timedelta(hours=1)).isoformat()
    return {
        "market": "US", "symbol": symbol, "title": "Company raises revenue guidance",
        "source": "Company release", "url": "https://example.com/guidance",
        "published_at": observed, "discovered_at": observed, "analyzed_at": observed,
        "event_key": "guidance", "evidence_status": "supported", "event_type": "guidance",
        "analysis_metadata": {"direction_eligible": True}, "score": .6,
        "impact_reason": "已披露收入指引上调，关注开盘价格确认。", **changes,
    }


def result():
    return {"available": True, "anchor_price": 100, "path": [{"price": 100}, {"price": 101}],
            "history": [{"timestamp": LAST_PRICE.timestamp(), "close": 100}],
            "starts_next_session": True}


def snapshot(records=None, **changes):
    return {"news": [news()] if records is None else records, "news_covered": True,
            "news_runtime": {"auto_enabled": True, "last_run": None},
            "fundamentals": None, **changes}


class ContextTests(unittest.TestCase):
    def context(self, records=None, **changes):
        return build_context("US", "NVDA", NOW, result(), snapshot(records, **changes))

    def test_closed_market_includes_news_after_last_price_before_issue(self):
        context = self.context()
        self.assertEqual(context["news"]["bias"], 1)
        self.assertEqual(context["news"]["items"][0]["source"], "Company release")
        self.assertTrue(context["news"]["items"][0]["after_price"])
        self.assertFalse(context["price_adjusted"])
        self.assertEqual(context["assessment"]["technical_direction"], 1)
        self.assertEqual(context["assessment"]["news_direction"], 1)

    def test_future_publication_discovery_and_analysis_are_excluded(self):
        for field in ("published_at", "discovered_at", "analyzed_at"):
            with self.subTest(field=field):
                context = self.context([news(**{field: (NOW + timedelta(seconds=1)).isoformat()})])
                self.assertEqual(context["news"]["items"], [])
                self.assertIsNone(context["news"]["bias"])

    def test_unknown_or_invalid_times_cannot_be_directional(self):
        for field in ("published_at", "discovered_at", "analyzed_at"):
            for value in (None, "not-a-time"):
                with self.subTest(field=field, value=value):
                    context = self.context([news(**{field: value})])
                    self.assertIsNone(context["news"]["bias"])
                    self.assertTrue(all(row["direction"] == 0 for row in context["news"]["items"]))

    def test_exact_target_and_event_deduplication(self):
        context = self.context([news(), news(url="https://example.com/reprint"),
                                news(symbol="NVDAA", event_key="other-company"),
                                news(market="HK", event_key="other-market")])
        self.assertEqual(len(context["news"]["items"]), 1)
        self.assertEqual(context["news"]["counts"]["bullish"], 1)

    def test_only_supported_fundamental_evidence_contributes_direction(self):
        variants = [news(evidence_status="mixed"), news(evidence_status="legacy"),
                    news(analysis_metadata={"direction_eligible": False}),
                    news(event_type="other"), news(score=float("nan"))]
        for item in variants:
            with self.subTest(item=item):
                context = self.context([item])
                self.assertIsNone(context["news"]["bias"])
                self.assertTrue(all(row["direction"] == 0 for row in context["news"]["items"]))

    def test_supported_score_without_an_explanation_is_not_directional(self):
        context = self.context([news(impact_reason="", analysis_summary="")])
        self.assertIsNone(context["news"]["bias"])
        self.assertTrue(all(row["direction"] == 0 for row in context["news"]["items"]))

    def test_publication_order_uses_utc_instead_of_timestamp_text(self):
        earlier = news(event_key="earlier", title="Earlier in UTC", published_at="2026-11-01T11:00:00+03:00")
        later = news(event_key="later", title="Later in UTC", published_at="2026-11-01T09:00:00+00:00")
        context = self.context([earlier, later])
        self.assertEqual([row["title"] for row in context["news"]["items"]], ["Later in UTC", "Earlier in UTC"])

    def test_opposing_evidence_and_technical_disagreement_stay_visible(self):
        negative = news(score=-.6, event_key="guidance-cut", title="Company cuts guidance")
        mixed = self.context([news(), negative])
        self.assertEqual(mixed["news"]["bias"], 0)
        self.assertEqual(mixed["news"]["counts"]["bullish"], 1)
        self.assertEqual(mixed["news"]["counts"]["bearish"], 1)
        opposite = self.context([negative])
        self.assertEqual(opposite["assessment"]["technical_direction"], 1)
        self.assertEqual(opposite["assessment"]["news_direction"], -1)
        self.assertIn("分歧", opposite["assessment"]["label"] + opposite["assessment"]["detail"])

    def test_no_coverage_no_news_and_source_failure_are_distinct(self):
        covered = self.context([])
        uncovered = self.context([], news_covered=False)
        failed = self.context([], news_error="news cache read failed")
        self.assertEqual(failed["news"]["status"], "unavailable")
        self.assertNotEqual(covered["news"]["status"], uncovered["news"]["status"])
        for context in (covered, uncovered, failed):
            self.assertIsNone(context["news"]["bias"])

    def test_old_news_does_not_become_current_evidence(self):
        stale = (NOW - timedelta(days=8)).isoformat()
        context = self.context([news(published_at=stale, discovered_at=stale, analyzed_at=stale)])
        self.assertEqual(context["news"]["items"], [])
        self.assertIsNone(context["news"]["bias"])

    def test_long_closure_extends_window_since_quote_but_never_beyond_week(self):
        technical = result()
        technical["history"][0]["timestamp"] = (NOW - timedelta(days=6)).timestamp()
        old = (NOW - timedelta(hours=100)).isoformat()
        context = build_context("US", "NVDA", NOW, technical,
                                snapshot([news(published_at=old, discovered_at=old, analyzed_at=old)]))
        self.assertEqual(context["news"]["bias"], 1)
        self.assertGreater(context["news"]["window_hours"], 72)
        self.assertLessEqual(context["news"]["window_hours"], 168)

    def test_annual_facts_retain_dates_and_exclude_future_filing(self):
        facts = {"symbol": "NVDA", "status": "available", "source": "SEC EDGAR · 年度财报",
                 "source_url": "https://www.sec.gov/edgar/browse/?CIK=1045810",
                 "collected_at": (NOW - timedelta(hours=2)).isoformat(), "data_as_of": "2026-01-31",
                 "metrics": {"revenue": {"label": "营业收入", "value": 100, "unit": "USD",
                                           "end": "2026-01-31", "filed": "2026-02-25", "growth_pct": 25},
                             "eps": {"label": "每股收益", "value": 10, "unit": "USD/shares",
                                     "end": "2026-01-31", "filed": "2026-11-02"}}}
        context = self.context([], fundamentals=facts)
        fundamentals = context["fundamentals"]
        self.assertEqual(fundamentals["metrics"]["revenue"]["filed"], "2026-02-25")
        self.assertEqual(fundamentals["source_url"], facts["source_url"])
        self.assertNotIn("eps", fundamentals["metrics"])
        self.assertIsNone(context["news"]["bias"])
        self.assertFalse(context["price_adjusted"])
        for changed in ({"symbol": "MSFT"}, {"collected_at": (NOW + timedelta(hours=1)).isoformat()}):
            with self.subTest(changed=changed):
                invalid = self.context([], fundamentals={**facts, **changed})
                self.assertFalse(invalid["fundamentals"].get("metrics"))


class CachedSourceTests(unittest.TestCase):
    def test_news_query_filters_target_before_applying_limit(self):
        with TemporaryDirectory() as directory:
            store = NewsStore(Path(directory) / "news.db")
            analysis = Analysis("guidance", .6, .8, .0, .9, .7, "1-5d", "Guidance raised", (), "fixture")
            for index, (market, symbol) in enumerate((("US", "NVDA"), ("US", "NVDAA"), ("HK", "NVDA"))):
                item = NewsItem(market, symbol, f"Guidance revision {index}", "Revenue guidance raised",
                                "fixture", f"https://example.com/{index}", NOW - timedelta(hours=3-index), NOW)
                store.add_items([item])
                store.save_analysis(item, analysis, NOW)
            records = store.recent_news(1, market="US", symbol="NVDA")
            self.assertEqual([(r["market"], r["symbol"]) for r in records], [("US", "NVDA")])
            self.assertEqual(len(store.recent_news()), 3)

    def test_app_context_uses_only_target_cached_sources(self):
        config = SimpleNamespace(storage=SimpleNamespace(database=Path("fixture.db")),
                                 watchlist=[SimpleNamespace(market="US", symbol="NVDA")])
        facts = {"symbol": "NVDA", "status": "available", "metrics": {}}
        state = SimpleNamespace(config_path=Path("fixture.json"), auto_enabled=True,
                                last_run={"finished_at": NOW.isoformat(), "errors": []},
                                fundamental_monitor=Mock())
        state.fundamental_monitor.snapshot.return_value = {"items": [{"symbol": "MSFT"}, facts]}
        with patch("quant_news_monitor.webapp.load_config", return_value=config), \
                patch("quant_news_monitor.webapp.NewsStore") as news_store:
            news_store.return_value.recent_news.return_value = [news()]
            data = AppState.short_term_context(state, "US", "NVDA", NOW)
            news_store.return_value.recent_news.assert_called_once_with(1000, market="US", symbol="NVDA")
            self.assertTrue(data["news_covered"])
            self.assertEqual(data["fundamentals"], facts)
            self.assertEqual(data["news"][0]["symbol"], "NVDA")
            self.assertIsNone(data["news_error"])

    def test_one_cached_source_failure_preserves_the_other(self):
        config = SimpleNamespace(storage=SimpleNamespace(database=Path("fixture.db")), watchlist=[])
        facts = {"symbol": "NVDA", "status": "available", "metrics": {}}
        state = SimpleNamespace(config_path=Path("fixture.json"), auto_enabled=False, last_run=None,
                                fundamental_monitor=Mock())
        state.fundamental_monitor.snapshot.return_value = {"items": [facts]}
        with patch("quant_news_monitor.webapp.load_config", return_value=config), \
                patch("quant_news_monitor.webapp.NewsStore") as news_store:
            news_store.return_value.recent_news.side_effect = OSError("news unavailable")
            data = AppState.short_term_context(state, "US", "NVDA", NOW)
            self.assertIn("news unavailable", data["news_error"])
            self.assertEqual(data["fundamentals"], facts)
            self.assertFalse(data["news_covered"])
            news_store.return_value.recent_news.side_effect = None
            news_store.return_value.recent_news.return_value = [news()]
            state.fundamental_monitor.snapshot.side_effect = OSError("facts unavailable")
            data = AppState.short_term_context(state, "US", "NVDA", NOW)
            self.assertIn("facts unavailable", data["fundamentals_error"])
            self.assertEqual(len(data["news"]), 1)


class FrozenContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.rows = multi_day(1, 180)
        self.now = datetime.fromtimestamp(self.rows[-1]["timestamp"] + 60, timezone.utc)
        self.data = snapshot([news(now=self.now, symbol="SOXX")])
        self.provider = Mock(side_effect=lambda market, symbol, now: self.data)
        self.engine = MinuteResearch(Path(self.temp.name) / "minute.db", Mock(return_value=chart(self.rows)),
                                     now=lambda: self.now, context_provider=self.provider)

    def tearDown(self):
        self.engine.shutdown()
        self.temp.cleanup()

    def test_manual_context_is_frozen_and_does_not_modify_price_path(self):
        issued = self.engine.issue("US", "SOXX", chart(self.rows), hours=1)
        original = deepcopy(issued["result"]["context"])
        path = deepcopy(issued["result"]["path"])
        self.provider.assert_called_with("US", "SOXX", self.now)
        self.data["news"][0]["score"] = -.6
        self.data["news"][0]["title"] = "Changed later"
        again = self.engine.issue("US", "SOXX", chart(self.rows), hours=1)
        self.assertEqual(again["result"]["path"], path)
        self.assertEqual(again["result"]["context"]["news"]["bias"], -1)
        frozen = self.engine.record(issued["forecast_id"])["forecast"]
        self.assertEqual(frozen["result"]["context"], original)

    def test_automatic_records_freeze_context_before_later_news(self):
        self.engine.ingest("US", "SOXX", chart(self.rows))
        self.engine.issue_automatic("US", "SOXX", self.rows)
        records = self.engine.snapshot("US", "SOXX")["records"]
        self.assertEqual(len(records), 4)
        self.data["news"][0]["score"] = -.6
        for record in records:
            context = self.engine.record(record["id"])["forecast"]["result"]["context"]
            self.assertEqual(context["news"]["bias"], 1)
            self.assertFalse(context["price_adjusted"])

    def test_all_assessed_news_is_frozen_beyond_the_six_item_display(self):
        self.data["news"] = [news(now=self.now, symbol="SOXX", event_key=f"event-{index}",
                                  title=f"Disclosure {index}", score=.6 if index < 7 else -.6)
                             for index in range(8)]
        issued = self.engine.issue("US", "SOXX", chart(self.rows), hours=1)
        frozen = self.engine.record(issued["forecast_id"])["forecast"]["result"]["context"]
        self.assertEqual(len(frozen["news"]["items"]), 8)
        self.assertEqual(frozen["news"]["counts"]["total"], 8)
        self.assertEqual(frozen["news"]["counts"]["bearish"], 1)
        self.assertEqual(frozen["news"]["bias"], 0)

    def test_provider_failure_does_not_turn_into_no_news_or_fail_price(self):
        self.provider.side_effect = OSError("cache unavailable")
        issued = self.engine.issue("US", "SOXX", chart(self.rows), hours=1)
        self.assertTrue(issued["result"]["available"])
        self.assertIn("forecast_id", issued)
        self.assertEqual(issued["result"]["context"]["news"]["status"], "unavailable")
        self.assertIsNone(issued["result"]["context"]["news"]["bias"])

    def test_closed_unavailable_intraday_strategy_still_returns_context(self):
        self.now = datetime(2026, 10, 3, 12, tzinfo=timezone.utc)
        self.data = snapshot([news(now=self.now, symbol="SOXX")])
        issued = self.engine.issue("US", "SOXX", chart(self.rows), hours=24, model_id="vwap_reversion")
        self.assertFalse(issued["result"]["available"])
        self.assertNotIn("forecast_id", issued)
        self.assertEqual(issued["result"]["context"]["news"]["bias"], 1)
        self.assertTrue(issued["result"]["context"]["news"]["items"][0]["after_price"])


if __name__ == "__main__":
    unittest.main()
