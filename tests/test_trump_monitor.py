import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from quant_news_monitor.trump_monitor import (
    TrumpMonitor,
    XCredentialStore,
    _fetch_x_user_posts,
    _parse_x_post,
    analyze_trump_post,
    apply_trump_factor_to_asset_snapshot,
    build_trump_factor,
)
from quant_news_monitor.research_ledger import ResearchLedger


def make_post(post_id: str, text: str) -> dict:
    return {
        "id": post_id,
        "text": text,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "url": f"https://x.com/realDonaldTrump/status/{post_id}",
        "public_metrics": {},
        "analysis": analyze_trump_post(text),
    }


class TrumpFactorTests(unittest.TestCase):
    def test_public_rss_defaults_and_minimum_are_one_minute(self) -> None:
        with TemporaryDirectory() as root:
            path = Path(root) / "config.json"
            self.assertEqual(TrumpMonitor(path).public_interval_seconds, 60)
            for requested, expected in [(1, 60), (60, 60), (900, 900)]:
                path.write_text(json.dumps({"trump_public_interval_seconds": requested}), encoding="utf-8")
                monitor = TrumpMonitor(path)
                self.assertEqual(monitor.snapshot()["runtime"]["poll_interval_seconds"], expected)

    def test_public_rss_fetch_cache_and_next_check_follow_one_minute(self) -> None:
        now = datetime(2026, 10, 23, 0, 0, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, patch("quant_news_monitor.trump_monitor.PUBLIC_POLICY_FEEDS", [("QA", "https://example.com/rss")]), patch("quant_news_monitor.trump_monitor.utc_now", return_value=now) as clock, patch("quant_news_monitor.trump_monitor.time.monotonic", return_value=100) as monotonic, patch("quant_news_monitor.trump_monitor._fetch_rss", return_value=[]) as fetch:
            monitor = TrumpMonitor(Path(root) / "config.json")
            monitor._refresh_public_once()
            self.assertEqual(fetch.call_args.kwargs["cache_seconds"], 60)
            self.assertEqual(monitor._next_refresh_at, 160)
            monotonic.return_value = 159
            clock.return_value = now + timedelta(seconds=59)
            monitor._refresh_public_once()
            self.assertEqual(fetch.call_count, 1)
            monotonic.return_value = 160
            clock.return_value = now + timedelta(seconds=60)
            monitor._refresh_public_once()
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(monitor._next_refresh_at, 220)

    def test_public_rss_restart_updates_healthy_schedule_not_failed_backoff(self) -> None:
        now = datetime.now(timezone.utc)
        with TemporaryDirectory() as root:
            ledger = ResearchLedger(Path(root) / "research.db")
            for name, failures in [("healthy", 0), ("limited", 1)]:
                ledger.observe("trump_public_schedule", name, {"feed_url": name, "last_checked_at": now.isoformat(),
                    "next_check_at": (now + timedelta(seconds=300 if not failures else 900)).isoformat(),
                    "failures": failures, "error": "HTTP 429" if failures else None})
            monitor = TrumpMonitor(Path(root) / "config.json", ledger=ledger)
            states = monitor._public_sources
            self.assertEqual(datetime.fromisoformat(states["healthy"]["next_check_at"]), now + timedelta(seconds=60))
            self.assertEqual(datetime.fromisoformat(states["limited"]["next_check_at"]), now + timedelta(seconds=900))

    def test_x_timeline_request_uses_incremental_since_id(self) -> None:
        class FakeResponse:
            headers = {
                "x-rate-limit-remaining": "42",
                "x-rate-limit-reset": "1800000000",
            }

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self) -> bytes:
                return json.dumps({"data": []}).encode("utf-8")

        with patch(
            "quant_news_monitor.trump_monitor.urllib.request.urlopen",
            return_value=FakeResponse(),
        ) as urlopen:
            user_id, posts, rate = _fetch_x_user_posts(
                "secret-token",
                user_id="25073877",
                since_id="123456789",
                timeout_seconds=5,
            )

        request = urlopen.call_args.args[0]
        query = parse_qs(urlparse(request.full_url).query)
        self.assertEqual(user_id, "25073877")
        self.assertEqual(posts, [])
        self.assertEqual(query["since_id"], ["123456789"])
        self.assertEqual(query["exclude"], ["retweets"])
        self.assertEqual(rate["remaining"], 42)

    def test_tariff_post_is_negative_for_china_exposure(self) -> None:
        post = make_post(
            "100",
            "I am imposing an additional 50% tariff on China.",
        )

        hong_kong = build_trump_factor(
            [post],
            market="HK",
            symbol="0700.HK",
            name="Tencent Holdings",
        )
        us_broad = build_trump_factor(
            [post],
            market="US",
            symbol="RSP",
            name="S&P 500 Equal Weight ETF",
        )

        self.assertLess(hong_kong["score"], us_broad["score"])
        self.assertLess(hong_kong["score"], -0.2)
        self.assertEqual(hong_kong["direction"], "bearish")
        self.assertIn("tariff", hong_kong["themes"])

    def test_rate_cut_and_crypto_support_help_btc_and_gold(self) -> None:
        post = make_post(
            "101",
            "The Federal Reserve should cut interest rates. We support Bitcoin and crypto.",
        )

        btc = build_trump_factor(
            [post],
            market="GLOBAL",
            symbol="BTC",
            name="Bitcoin BTC crypto",
        )
        gold = build_trump_factor(
            [post],
            market="GLOBAL",
            symbol="GOLD",
            name="Gold XAU USD",
        )

        self.assertGreater(btc["score"], 0.3)
        self.assertGreater(gold["score"], 0.2)
        self.assertEqual(btc["direction"], "bullish")

    def test_asset_probabilities_receive_transparent_adjustment(self) -> None:
        post = make_post(
            "102",
            "The Federal Reserve should cut rates and create a strategic Bitcoin reserve.",
        )
        snapshot = {
            "probabilities": [
                {"asset": "GOLD", "horizon": "15m", "up_probability": 50.0, "down_probability": 50.0, "drivers": []},
                {"asset": "BTC", "horizon": "15m", "up_probability": 50.0, "down_probability": 50.0, "drivers": []},
            ],
            "runtime": {"probability_method": "base"},
        }

        adjusted = apply_trump_factor_to_asset_snapshot(snapshot, [post])

        self.assertGreater(adjusted["probabilities"][0]["up_probability"], 50.0)
        self.assertGreater(adjusted["probabilities"][1]["up_probability"], 50.0)
        self.assertTrue(all("trump_factor" in row for row in adjusted["probabilities"]))
        self.assertTrue(all(len(row["drivers"]) == 1 for row in adjusted["probabilities"]))

    def test_x_post_parser_keeps_direct_x_link(self) -> None:
        parsed = _parse_x_post(
            {
                "id": "123456",
                "text": "A trade deal has been reached.",
                "created_at": "2026-08-24T05:00:00Z",
                "lang": "en",
                "public_metrics": {"retweet_count": 2, "like_count": 5},
            }
        )

        self.assertEqual(
            parsed["url"],
            "https://x.com/realDonaldTrump/status/123456",
        )
        self.assertEqual(parsed["public_metrics"]["repost_count"], 2)

    def test_monitor_without_token_reports_honest_status(self) -> None:
        class EmptyCredentials:
            def source(self) -> str:
                return "none"

            def load(self) -> str:
                return ""

        monitor = TrumpMonitor("config.json", credential_store=EmptyCredentials(), public_enabled=False)
        monitor._refresh_once()

        runtime = monitor.snapshot()["runtime"]
        self.assertEqual(runtime["status"], "not_configured")
        self.assertFalse(runtime["connected"])
        self.assertEqual(runtime["errors"], [])

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI only")
    def test_token_is_encrypted_with_windows_user_credentials(self) -> None:
        previous = os.environ.pop("X_BEARER_TOKEN", None)
        try:
            with TemporaryDirectory() as temp_dir:
                store = XCredentialStore(Path(temp_dir) / "token.bin")
                token = "abcdefghijklmnopqrstuvwxyz0123456789"

                store.save(token)

                self.assertEqual(store.source(), "windows_dpapi")
                self.assertEqual(store.load(), token)
                self.assertNotIn(token.encode("utf-8"), store.path.read_bytes())
        finally:
            if previous is not None:
                os.environ["X_BEARER_TOKEN"] = previous


if __name__ == "__main__":
    unittest.main()
