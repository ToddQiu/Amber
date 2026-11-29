import unittest
import re

from quant_news_monitor.news_impact import PRICE_UP_TERMS, PRICE_DOWN_TERMS, _PRICE_MOVE_RE, explain_news_impact


class NewsImpactTests(unittest.TestCase):
    def test_combined_price_match_preserves_all_term_boundaries_and_whitespace(self):
        terms = (*PRICE_UP_TERMS, *PRICE_DOWN_TERMS)
        texts = ["surgeon discusses growth", "insider rates", "falling margins", "annual meeting", "closes\n above 100", "closes\tbelow 90"]
        for term in terms:
            texts.extend((term, f"shares {term} 7%", f"a{term}z", f"1{term}2", f"中文{term}报告", term.upper()))
        for text in texts:
            normalized = text.casefold()
            legacy = any(re.search(r"(?<![a-z])" + re.escape(term).replace(r"\ ", r"\s+") + r"(?![a-z])", normalized) is not None
                         if term.isascii() else term in normalized for term in terms)
            with self.subTest(text=text):
                self.assertEqual(_PRICE_MOVE_RE.search(normalized) is not None, legacy)

    def test_earnings_signal_explains_profit_transmission(self) -> None:
        impact = explain_news_impact("earnings", 0.55, "Revenue beats estimates")

        self.assertEqual(impact["label"], "利多影响")
        self.assertEqual(impact["area"], "盈利预期")
        self.assertIn("盈利预测上修", impact["reason"])

    def test_offering_explains_dilution_risk(self) -> None:
        impact = explain_news_impact(
            "capital_action",
            -0.45,
            "Company announces public offering",
        )

        self.assertEqual(impact["label"], "利空影响")
        self.assertEqual(impact["area"], "股权稀释与资金供给")
        self.assertIn("每股价值", impact["reason"])

    def test_price_move_is_not_presented_as_fundamental_change(self) -> None:
        impact = explain_news_impact("other", 0.20, "Shares surge 7%")

        self.assertEqual(impact["area"], "短线资金与动量")
        self.assertIn("不等同于基本面", impact["reason"])

    def test_neutral_signal_states_what_is_missing(self) -> None:
        impact = explain_news_impact("other", 0.0, "Annual meeting scheduled")

        self.assertEqual(impact["label"], "影响判断")
        self.assertEqual(impact["area"], "待确认")
        self.assertIn("盈利、估值或资金面", impact["reason"])


if __name__ == "__main__":
    unittest.main()
