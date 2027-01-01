import unittest

from quant_news_monitor import portfolio_fx


def trade(action, quantity, gross, day, currency="USD"):
    return {"action": action, "origin": "adjust", "market": "US", "symbol": "AAPL", "currency": currency,
            "quantity": quantity, "gross_amount": gross, "trade_date": day, "recorded_at": day + "T00:00:00+00:00"}


SERIES = [("2026-01-05", 7.0), ("2026-03-02", 7.2), ("2026-06-01", 7.1)]


def result(quantity=15, cost=100.0):
    return {"summary": {}, "positions": [{"market": "US", "symbol": "AAPL", "currency": "USD",
                                          "quantity": quantity, "average_cost": cost}]}


class PortfolioFxTest(unittest.TestCase):
    def test_rate_on_uses_last_close_on_or_before(self):
        self.assertEqual(portfolio_fx.rate_on(SERIES, "2026-03-05"), 7.2)
        self.assertIsNone(portfolio_fx.rate_on(SERIES, "2025-12-31"))

    def test_weighted_buy_date_basis_after_partial_sale(self):
        account = {"trades": [trade("buy", 10, 1000, "2026-01-06"), trade("buy", 10, 1000, "2026-03-03"),
                              trade("sell", 5, 600, "2026-04-01")]}
        data = result()
        portfolio_fx.summarize(data, account, {"USD": 7.3, "CNY": 1}, lambda v: v,
                               fetcher=lambda currency, start: SERIES)
        row = data["positions"][0]
        self.assertAlmostEqual(row["fx_basis_rate"], 7.1)
        self.assertAlmostEqual(data["summary"]["fx_pnl_base"], 1500 * 0.2)
        self.assertEqual(data["summary"]["fx_pnl_count"], 1)

    def test_imported_holding_without_buy_date_stays_pending(self):
        account = {"trades": [{**trade("initial", 15, 1500, "2026-01-06")}]}
        data = result()
        portfolio_fx.summarize(data, account, {"USD": 7.3, "CNY": 1}, lambda v: v,
                               fetcher=lambda currency, start: SERIES)
        self.assertIsNone(data["positions"][0]["fx_pnl_base"])
        self.assertIsNone(data["summary"]["fx_pnl_base"])
        self.assertEqual(data["summary"]["fx_pnl_total_count"], 1)

    def test_cny_only_book_reports_zero(self):
        data = {"summary": {}, "positions": [{"market": "CN", "symbol": "600519.SS", "currency": "CNY",
                                              "quantity": 1, "average_cost": 1}]}
        portfolio_fx.summarize(data, {"trades": []}, {"CNY": 1}, lambda v: v)
        self.assertEqual(data["summary"]["fx_pnl_base"], 0.0)


if __name__ == "__main__":
    unittest.main()
