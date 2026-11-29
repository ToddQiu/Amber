from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant_news_monitor.analyzers import RuleAnalyzer  # noqa: E402
from quant_news_monitor.models import NewsItem  # noqa: E402


def make_item(title: str, symbol: str = "TEST", market: str = "US", target_name: str = "Test Co") -> NewsItem:
    return NewsItem(
        market=market,
        symbol=symbol,
        target_name=target_name,
        title=title,
        summary="",
        source="test",
        url="https://example.com/test",
        published_at=datetime.now(timezone.utc),
    )


class RuleAnalyzerTests(unittest.TestCase):
    def test_strong_positive_news_scores_positive(self) -> None:
        result = RuleAnalyzer().analyze(make_item("公司上调业绩指引，营收超预期并获得大额订单"))
        self.assertGreater(result.score, 0.1)
        self.assertEqual(result.event_type, "earnings")

    def test_strong_negative_news_scores_negative(self) -> None:
        result = RuleAnalyzer().analyze(make_item("公司遭监管调查并下调盈利指引"))
        self.assertLess(result.score, -0.1)

    def test_neutral_news_has_zero_direction(self) -> None:
        result = RuleAnalyzer().analyze(make_item("公司将于下周召开年度股东大会"))
        self.assertEqual(result.direction, 0.0)
        self.assertEqual(result.score, 0.0)

    def test_market_language_is_fact_not_direction(self) -> None:
        positive = RuleAnalyzer().analyze(
            make_item("SK Hynix Surges 7% as Memory Bid Widens Beyond NAND", "000660.KS", "KR", "SK Hynix")
        )
        negative = RuleAnalyzer().analyze(make_item("Why Apple Stock Sank on Friday", "AAPL", target_name="Apple"))

        self.assertEqual(positive.score, 0)
        self.assertEqual(negative.score, 0)
        self.assertEqual(positive.metadata['evidence_status'], 'price_only')
        self.assertIn("价格变化", " ".join(positive.risk_flags))

    def test_mixed_headline_is_kept_as_weak_signal(self) -> None:
        result = RuleAnalyzer().analyze(
            make_item(
                "Jim Cramer Bullish on MP Materials But Warns Investors Not to Expect Quick Results", "MP", target_name="MP Materials"
            )
        )

        self.assertGreater(result.score, 0)
        self.assertLess(result.score, 0.15)
        self.assertIn("已排除", " ".join(result.risk_flags))

    def test_revenue_growth_and_guidance_cut_are_mixed(self) -> None:
        result = RuleAnalyzer().analyze(
            make_item("Revenue rises but company cuts guidance")
        )
        self.assertEqual(result.score, 0)
        self.assertEqual(result.metadata['evidence_status'], 'mixed')
        self.assertEqual(result.event_type, "earnings")

    def test_sensitive_rules_capture_operating_and_risk_signals(self) -> None:
        positive = RuleAnalyzer().analyze(
            make_item("Micron secures contract as backlog grows and margin expansion continues", "MU", target_name="Micron")
        )
        negative = RuleAnalyzer().analyze(
            make_item("Company reports order cancellation, margin compression and export curbs")
        )
        chinese = RuleAnalyzer().analyze(make_item("公司订单增长，毛利率提升并提高分红"))

        self.assertGreater(positive.score, 0.35)
        self.assertLess(negative.score, -0.1)
        self.assertGreater(chinese.score, 0.1)
        self.assertEqual(RuleAnalyzer.analysis_id, "rules-v7-evidence")


if __name__ == "__main__":
    unittest.main()
