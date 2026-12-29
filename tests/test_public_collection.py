import io
import json
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from quant_news_monitor.fundamentals import BATCH_SIZE, MAX_WORKERS, FundamentalMonitor
from quant_news_monitor.models import iso_utc, parse_datetime, utc_now
from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.sources import PUBLIC_POLICY_FEEDS
from quant_news_monitor.trump_monitor import TrumpMonitor, _parse_public_post, build_trump_factor
from quant_news_monitor.webapp import DashboardHandler


def facts(cik):
    return {"cik": f"{cik:010d}", "entityName": f"Company {cik}", "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [{"val": 100, "start": "2024-01-01", "end": "2024-12-31",
                                         "filed": "2025-02-01", "form": "10-K", "fp": "FY"}]}}
    }}}


def article(**changes):
    return {"title": "Trump announces higher tariffs on China", "summary": "Officials announce new tariffs.",
            "source": "BBC News", "url": "https://www.bbc.co.uk/news/articles/example",
            "published_at": iso_utc(utc_now() - timedelta(hours=1)), **changes}


class FundamentalSchedulingTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "config.json"
        self.path.write_text(json.dumps({"fundamentals_enabled": True, "watchlist": []}), encoding="utf-8")
        self.ledger = ResearchLedger(Path(self.temp.name) / "research.db")
        self.companies = [{"ticker": f"C{i}"} for i in range(1, 13)]
        self.monitor = FundamentalMonitor(self.path, self.ledger, self.companies)
        self.catalog = json.dumps({str(i): {"ticker": f"C{i}", "cik_str": i} for i in range(1, 13)}).encode()
        self.wait_patch = patch.object(self.monitor._stop, "wait", return_value=False)
        self.wait_patch.start()
        self.addCleanup(self.wait_patch.stop)
        quote_patch = patch("quant_news_monitor.fundamentals._fetch_yahoo_quote", side_effect=OSError("no quote"))
        quote_patch.start()
        self.addCleanup(quote_patch.stop)

    def fetch(self, url, **kwargs):
        if url.endswith("company_tickers.json"):
            return self.catalog
        cik = int(url.rsplit("CIK", 1)[1].split(".")[0])
        return json.dumps(facts(cik)).encode()

    def test_incremental_batches_and_restart_skip_fresh_companies(self):
        with patch("quant_news_monitor.fundamentals.news_http.fetch", side_effect=self.fetch) as fetch:
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot()["runtime"]["coverage"]["available"], BATCH_SIZE)
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot()["runtime"]["coverage"]["available"], 12)
            count = fetch.call_count
            self.monitor.refresh()
            self.assertFalse(self.monitor.trigger_refresh())
            restarted = FundamentalMonitor(self.path, self.ledger, self.companies)
            restarted.refresh()
            self.assertEqual(fetch.call_count, count)
            self.assertEqual(len([call for call in fetch.call_args_list if "companyfacts" in call.args[0]]), 12)

    def test_individual_failure_does_not_starve_later_companies(self):
        def fetch(url, **kwargs):
            if "CIK0000000001" in url:
                raise OSError("temporary connection failure")
            return self.fetch(url, **kwargs)
        with patch("quant_news_monitor.fundamentals.news_http.fetch", side_effect=fetch):
            self.monitor.refresh()
            self.monitor.refresh()
        coverage = self.monitor.snapshot()["runtime"]["coverage"]
        self.assertEqual((coverage["available"], coverage["error"]), (11, 1))
        first_delay = self.monitor._due["C1"] - time.monotonic()
        self.assertGreater(first_delay, 290)
        self.monitor._due["C1"] = 0
        with patch("quant_news_monitor.fundamentals.news_http.fetch", side_effect=fetch):
            self.monitor.refresh()
        self.assertGreater(self.monitor._due["C1"] - time.monotonic(), 590)

    def test_provider_limit_is_bounded_and_survives_restart(self):
        def fetch(url, **kwargs):
            if "companyfacts" in url:
                raise HTTPError(url, 429, "limited", {"Retry-After": "3600"}, io.BytesIO())
            return self.catalog
        with patch("quant_news_monitor.fundamentals.news_http.fetch", side_effect=fetch) as request:
            self.monitor.refresh()
            self.assertLessEqual(request.call_count, 1 + MAX_WORKERS)
            self.assertFalse(self.monitor.trigger_refresh())
            count = request.call_count
            self.monitor.refresh()
            restarted = FundamentalMonitor(self.path, self.ledger, self.companies)
            restarted.refresh()
            self.assertEqual(request.call_count, count)
            self.assertGreater(restarted.snapshot()["runtime"]["retry_after_seconds"], 3500)

    def test_concurrency_is_two_and_never_unbounded(self):
        active = peak = 0
        lock = threading.Lock()
        barrier = threading.Barrier(MAX_WORKERS)
        def fetch(url, **kwargs):
            nonlocal active, peak
            if "companyfacts" not in url:
                return self.catalog
            with lock:
                active += 1
                peak = max(active, peak)
            barrier.wait(timeout=5)
            with lock:
                active -= 1
            return self.fetch(url, **kwargs)
        with patch("quant_news_monitor.fundamentals.news_http.fetch", side_effect=fetch):
            self.monitor.refresh()
        self.assertEqual(peak, MAX_WORKERS)

    def test_cik_string_is_accepted_but_wrong_subject_is_not(self):
        for cik, expected in (("0000000001", "available"), (2, "error"), (True, "error"), (1.0, "error")):
            with self.subTest(cik=cik):
                monitor = FundamentalMonitor(self.path, self.ledger, [{"ticker": "C1"}])
                payload = {**facts(1), "cik": cik}
                with patch.object(monitor, "_fetch", return_value=json.dumps(payload).encode()):
                    monitor._rows.clear()
                    monitor._refresh_company("C1", 1)
                self.assertEqual(monitor.snapshot()["items"][0]["status"], expected)

    def test_same_facts_keep_version_and_new_target_is_discovered(self):
        self.monitor.companies = [{"ticker": "C1"}]
        with patch("quant_news_monitor.fundamentals.news_http.fetch", side_effect=self.fetch):
            self.monitor.refresh()
            first = self.monitor.snapshot()["items"][0]
            self.monitor._due["C1"] = 0
            self.monitor.refresh()
            self.assertEqual(first["input_version_id"], self.monitor.snapshot()["items"][0]["input_version_id"])
            self.monitor.companies.append({"ticker": "C2"})
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot()["runtime"]["coverage"]["available"], 2)


class PublicPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "config.json"
        self.path.write_text('{}', encoding="utf-8")
        self.ledger = ResearchLedger(Path(self.temp.name) / "research.db")
        self.credentials = Mock()
        self.credentials.source.return_value = "none"
        self.monitor = TrumpMonitor(self.path, ledger=self.ledger, credential_store=self.credentials)

    def test_default_public_mode_needs_no_token_and_preserves_evidence(self):
        raw = article()
        with patch("quant_news_monitor.trump_monitor._fetch_rss", return_value=[raw]) as fetch, \
             patch("quant_news_monitor.trump_monitor._fetch_x_user_posts") as paid:
            self.monitor._refresh_once()
            self.monitor._refresh_once()
            self.assertFalse(self.monitor.trigger_refresh())
            self.assertEqual(fetch.call_count, 2)
            paid.assert_not_called()
            self.credentials.load.assert_not_called()
        data = self.monitor.snapshot()
        self.assertEqual(data["runtime"]["status"], "connected")
        self.assertFalse(data["runtime"]["configured"])
        self.assertFalse(data["runtime"]["real_time"])
        self.assertEqual(data["runtime"]["poll_interval_seconds"], 60)
        self.assertEqual(len(data["posts"]), 1)
        post = data["posts"][0]
        self.assertEqual(post["url"], raw["url"])
        self.assertEqual(post["facts"]["title"], raw["title"])
        self.assertEqual(post["facts"]["feed_published_at"], raw["published_at"])
        self.assertEqual(post["analysis"]["kind"], "rule_inference")
        factor = build_trump_factor(data["posts"], market="HK", symbol="700", name="Tencent")
        self.assertEqual(factor["evidence"][0]["url"], raw["url"])
        self.assertEqual(factor["evidence"][0]["source_kind"], "media_report")

    def test_restart_restores_articles_and_schedule_without_network(self):
        with patch("quant_news_monitor.trump_monitor._fetch_rss", return_value=[article()]):
            self.monitor._refresh_once()
        monitor = TrumpMonitor(self.path, ledger=self.ledger, credential_store=self.credentials)
        with patch("quant_news_monitor.trump_monitor._fetch_rss") as fetch:
            monitor._refresh_once()
            fetch.assert_not_called()
        self.assertTrue(monitor.snapshot()["posts"][0]["cached"])

    def test_clearing_x_credentials_does_not_clear_public_reports(self):
        with patch("quant_news_monitor.trump_monitor._fetch_rss", return_value=[article()]):
            self.monitor._refresh_once()
        previous = self.monitor.snapshot()["posts"]
        self.monitor.clear_token()
        self.assertEqual(self.monitor.snapshot()["posts"], previous)
        self.assertEqual(self.monitor.snapshot()["runtime"]["status"], "connected")

    def test_partial_failure_is_visible_and_retry_after_is_respected(self):
        error = HTTPError(PUBLIC_POLICY_FEEDS[0][1], 429, "limited", {"Retry-After": "3600"}, io.BytesIO())
        with patch("quant_news_monitor.trump_monitor._fetch_rss", side_effect=[error, [article(source="CNBC")]]):
            self.monitor._refresh_once()
        data = self.monitor.snapshot()
        self.assertTrue(data["runtime"]["connected"])
        self.assertEqual(len(data["runtime"]["errors"]), 1)
        source = data["runtime"]["public_sources"][0]
        self.assertGreater((parse_datetime(source["next_check_at"]) - utc_now()).total_seconds(), 3500)

    def test_failure_retains_previous_report_and_does_not_rejuvenate_publication(self):
        with patch("quant_news_monitor.trump_monitor._fetch_rss", return_value=[article()]):
            self.monitor._refresh_once()
        previous = self.monitor.snapshot()["posts"]
        self.monitor._next_refresh_at = 0
        for source in self.monitor._public_sources.values():
            source["next_check_at"] = iso_utc(utc_now() - timedelta(seconds=1))
        with patch("quant_news_monitor.trump_monitor._fetch_rss", side_effect=OSError("offline")):
            self.monitor._refresh_once()
        self.assertEqual(self.monitor.snapshot()["posts"], previous)
        self.assertEqual(self.monitor.snapshot()["runtime"]["status"], "error")

    def test_missing_future_old_dates_and_redirects_are_not_factors(self):
        for changes in ({"published_at": ""}, {"published_at": "bad date"},
                        {"published_at": iso_utc(utc_now() + timedelta(days=1))},
                        {"published_at": iso_utc(utc_now() - timedelta(days=4))},
                        {"url": "https://news.google.com/rss/articles/opaque"}, {"url": "javascript:alert(1)"}):
            with self.subTest(changes=changes):
                self.assertIsNone(_parse_public_post(article(**changes), PUBLIC_POLICY_FEEDS[0][1]))
        for value in ("", "bad date", iso_utc(utc_now() + timedelta(hours=1))):
            post = {"text": "Trump raises tariffs on China", "created_at": value}
            self.assertEqual(build_trump_factor([post], market="HK", symbol="700", name="Tencent")["post_count"], 0)

    def test_unconfirmed_language_is_retained_but_not_directional(self):
        for phrase in ("Trump could impose tariffs", "Trump denies higher tariffs"):
            post = _parse_public_post(article(title=phrase), PUBLIC_POLICY_FEEDS[0][1])
            self.assertIsNotNone(post)
            self.assertFalse(post["analysis"]["direction_eligible"])
            self.assertEqual(build_trump_factor([post], market="HK", symbol="700", name="Tencent")["score"], 0)

    def test_reprints_do_not_multiply_factor_count(self):
        post = _parse_public_post(article(), PUBLIC_POLICY_FEEDS[0][1])
        reprint = {**post, "id": "copy", "url": "https://www.cnbc.com/copy"}
        factor = build_trump_factor([post, reprint], market="HK", symbol="700", name="Tencent")
        self.assertEqual(factor["post_count"], 1)


class StaticRoutesTests(unittest.TestCase):
    def test_new_routes_reach_static_file_handler(self):
        for name in ("workbench", "annotations", "indices", "briefing_reader"):
            for extension in ("js", "css"):
                handler = Mock()
                handler.headers = {}
                handler.wfile = io.BytesIO()
                with patch.object(Path, "is_file", return_value=True), patch.object(Path, "exists", return_value=True), \
                     patch.object(Path, "read_bytes", return_value=b"/* asset */"):
                    DashboardHandler._serve_static(handler, f"/{name}.{extension}")
                handler.send_error.assert_not_called()
                self.assertEqual(handler.wfile.getvalue(), b"/* asset */")


if __name__ == "__main__":
    unittest.main()
