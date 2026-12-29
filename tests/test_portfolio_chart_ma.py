import unittest

from quant_news_monitor.portfolio_chart import build_technical_analysis


def candles(count, start=100.0):
    return [
        {"close": start + index, "high": start + index + 1,
         "low": start + index - 1, "volume": 1000}
        for index in range(count)
    ]


def overlay(technical, key):
    return next(item for item in technical["overlays"] if item["key"] == key)


class PortfolioChartMa60Tests(unittest.TestCase):
    def test_ma60_overlay_present_with_full_sample(self):
        technical = build_technical_analysis(candles(70), mode="daily", is_fund=False)
        self.assertEqual(
            [item["key"] for item in technical["overlays"]],
            ["ma5", "ma20", "ma60"],
        )
        ma60 = overlay(technical, "ma60")
        self.assertEqual(ma60["label"], "MA60")
        # 与现有 MA 口径一致：收盘价简单移动平均。
        self.assertAlmostEqual(ma60["values"][59], sum(100.0 + i for i in range(60)) / 60)
        self.assertAlmostEqual(ma60["values"][-1], sum(100.0 + i for i in range(10, 70)) / 60)
        self.assertEqual(technical["levels"]["ma60"], ma60["values"][-1])

    def test_ma60_left_blank_when_sample_short(self):
        technical = build_technical_analysis(candles(30), mode="daily", is_fund=False)
        ma60 = overlay(technical, "ma60")
        self.assertEqual(ma60["values"], [None] * 30)
        self.assertIsNone(technical["levels"]["ma60"])
        # 短样本不补假数据，但已有均线不受影响。
        self.assertIsNotNone(overlay(technical, "ma5")["values"][-1])
        self.assertIsNotNone(overlay(technical, "ma20")["values"][-1])

    def test_ma60_values_start_only_after_sixty_closes(self):
        technical = build_technical_analysis(candles(61), mode="daily", is_fund=False)
        values = overlay(technical, "ma60")["values"]
        self.assertEqual(values[:59], [None] * 59)
        self.assertIsNotNone(values[59])
        self.assertIsNotNone(values[60])

    def test_ma60_overlay_present_in_intraday_payload(self):
        # 后端口径与 MA5/MA20 一致：各模式都返回；分时是否画线由前端按模式过滤。
        technical = build_technical_analysis(candles(70), mode="intraday", is_fund=False)
        keys = [item["key"] for item in technical["overlays"]]
        self.assertIn("ma60", keys)
        self.assertIn("vwap", keys)


if __name__ == "__main__":
    unittest.main()
