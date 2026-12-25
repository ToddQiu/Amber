import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from test_webapp import make_config


class NetInvestmentCostTests(unittest.TestCase):
    def store(self, directory):
        path = make_config(Path(directory))
        return ConfigStore(path)

    def test_loss_sale_raises_remaining_unit_cost_and_rebuy_keeps_unrecovered_cash(self):
        with TemporaryDirectory() as directory:
            store = self.store(directory)
            store.add_position({"market": "US", "symbol": "MP", "name": "MP Materials",
                                "quantity": 67, "average_cost": 61.75,
                                "opening_trade": {"trade_date": "2026-12-01", "fee": 0}})
            sold = store.adjust_position({"market": "US", "symbol": "MP", "action": "sell",
                                          "quantity": 39, "execution_price": 42.6, "fee": 0,
                                          "trade_date": "2026-12-10", "sell_reason": "trim"})
            self.assertEqual(sold["quantity"], 28)
            self.assertAlmostEqual(sold["average_cost"], 88.423214, places=6)
            store.adjust_position({"market": "US", "symbol": "MP", "action": "sell",
                                   "quantity": 28, "execution_price": 42.6, "fee": 0,
                                   "trade_date": "2026-12-11", "sell_reason": "close"})
            reopened = store.add_position({"market": "US", "symbol": "MP", "name": "MP Materials",
                                           "quantity": 28, "average_cost": 42.6,
                                           "opening_trade": {"trade_date": "2026-12-12", "fee": 0}})
            self.assertAlmostEqual(reopened["average_cost"], 88.423214, places=6)
            account = store.read()["portfolio"]
            self.assertNotIn("MP", str(account.get("net_cost_carry", {})))
            analysis = build_portfolio_analysis(
                account["positions"],
                {"quotes": [{"symbol": "MP", "price": 42.6, "previous_close": 42.6,
                             "status": "live", "quote_time": "2026-12-12T20:00:00+00:00"}],
                 "fx_rates": {"USD": 1, "CNY": 1}},
                [], [], account={**account, "base_currency": "USD", "principal": 8000, "cash_mode": "auto"})
            self.assertAlmostEqual(analysis["positions"][0]["average_cost"], 88.423214, places=6)
            # Auto cash still uses allocated remaining cost of the new cycle, not 净投入.
            self.assertAlmostEqual(analysis["summary"]["cash_base"],
                                   8000 - 28 * 42.6 + analysis["trades"]["summary"]["realized_net_base"])

    def test_profit_sale_lowers_remaining_unit_cost_without_changing_realized_allocation(self):
        with TemporaryDirectory() as directory:
            store = self.store(directory)
            store.add_position({"market": "US", "symbol": "MU", "quantity": 10, "average_cost": 100})
            sold = store.adjust_position({"market": "US", "symbol": "MU", "action": "sell",
                                          "quantity": 4, "execution_price": 130, "fee": 0,
                                          "cost_fees_confirmed": True, "sell_reason": "trim"})
            self.assertEqual(sold["quantity"], 6)
            self.assertAlmostEqual(sold["average_cost"], round((1000 - 520) / 6, 6))
            trade = store.read()["portfolio"]["trades"][-1]
            self.assertAlmostEqual(trade["cost_amount"], 400)
            self.assertAlmostEqual(trade["net_pnl"], 120)
