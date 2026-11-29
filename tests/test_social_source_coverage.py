"""Source health must not turn failed or incomplete queries into zero mentions."""
import unittest
from datetime import datetime, timedelta, timezone

from quant_news_monitor.models import WatchItem, iso_utc
from quant_news_monitor.social_sentiment import build_social_dashboard


class SocialCoverageTests(unittest.TestCase):
    def test_coverage_is_union_of_complete_queries_only_while_latest_is_healthy(self):
        now = datetime(2026, 11, 30, tzinfo=timezone.utc)
        watches = tuple(WatchItem("US", code, code, code) for code in ("MSFT", "NVDA", "MU"))

        def run(platform, symbols, *, status="connected", end=None):
            return {"platform": platform, "status": status, "coverage": symbols,
                    "window_start": iso_utc(now-timedelta(hours=24)),
                    "window_end": iso_utc(end or now)}

        runs = [run("x", ["US:MSFT"]), run("x", ["US:NVDA"]),
                run("x", ["US:MU"], end=now-timedelta(hours=1)),
                run("threads", [], status="error"), run("threads", ["US:MU"])]
        data = build_social_dashboard([], runs, watches, now=now)
        rows = {row["symbol"]: row for row in data["stocks"]}
        self.assertEqual(rows["MSFT"]["covered_platforms"], ["x"])
        self.assertEqual(rows["NVDA"]["covered_platforms"], ["x"])
        self.assertEqual(rows["MU"]["covered_platforms"], [])
        self.assertIsNone(rows["MU"]["score"])
        self.assertEqual(rows["MU"]["attention"], "覆盖不足")


if __name__ == "__main__":
    unittest.main()
