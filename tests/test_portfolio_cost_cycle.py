import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_account import apply_account


def make_store():
    path = Path(tempfile.mktemp(suffix=".json"))
    path.write_text("{}", encoding="utf-8")
    return ConfigStore(path), path


def open_mp(store, qty, price, date, fee=0):
    return store.add_position({"market": "US", "symbol": "MP", "quantity": qty,
        "average_cost": price, "currency": "USD",
        "opening_trade": {"trade_date": date, "fee": fee}})


class CostCycleTests(unittest.TestCase):
    def test_close_and_rebuy_cost_excludes_realized_loss(self):
        store, path = make_store()
        open_mp(store, 67, 61.75, "2026-09-01")
        store.adjust_position({"market": "US", "symbol": "MP", "action": "sell",
            "quantity": 67, "execution_price": 42.6, "fee": 1.2, "trade_date": "2026-12-23"})
        position = open_mp(store, 28, 42.6, "2026-12-23")
        self.assertEqual(position["average_cost"], 42.6)
        self.assertEqual(float(position["cost_basis_total"]), 1192.8)

    def test_display_repairs_polluted_stored_cost(self):
        # Stored cost polluted by the closed cycle's realized loss:
        # (4137.25 + 1192.8 - 2854.2) / 28 = 88.42. Display must show 42.60.
        store, path = make_store()
        open_mp(store, 67, 61.75, "2026-09-01")
        store.adjust_position({"market": "US", "symbol": "MP", "action": "sell",
            "quantity": 67, "execution_price": 42.6, "fee": 1.2, "trade_date": "2026-12-23"})
        open_mp(store, 28, 42.6, "2026-12-23")
        account = json.loads(path.read_text())["portfolio"]
        account["positions"][0]["average_cost"] = 88.423214
        account["positions"][0]["cost_basis_total"] = "2475.85"
        row = {"market": "US", "symbol": "MP", "currency": "USD", "quantity": 28.0,
               "average_cost": 88.423214, "cost_value": 2475.85,
               "market_value": 1066.52, "pnl": 1066.52 - 2475.85,
               "pnl_pct": -56.92, "price": 38.09, "quote_status": "closed"}
        result = {"positions": [row], "summary": {}}
        apply_account(result, {"fx_rates": {"USD": 6.68}, "status": "closed"}, account)
        self.assertAlmostEqual(row["average_cost"], 42.6, places=6)
        self.assertAlmostEqual(row["cost_value"], 1192.8, places=6)
        self.assertAlmostEqual(row["pnl_pct"], (1066.52 - 1192.8) / 1192.8 * 100, places=4)

    def test_partial_sell_keeps_average_cost(self):
        store, _ = make_store()
        open_mp(store, 100, 50, "2026-09-01", fee=10)  # avg 50.10 incl. fee
        position = store.adjust_position({"market": "US", "symbol": "MP", "action": "sell",
            "quantity": 40, "execution_price": 60, "fee": 2, "trade_date": "2026-12-23"})
        self.assertEqual(position["quantity"], 60.0)
        self.assertAlmostEqual(position["average_cost"], 50.10, places=6)
        self.assertAlmostEqual(float(position["cost_basis_total"]), 3006.0, places=6)

    def test_buy_with_fee_average_cost(self):
        store, _ = make_store()
        open_mp(store, 10, 100, "2026-09-01")
        position = store.adjust_position({"market": "US", "symbol": "MP", "action": "buy",
            "quantity": 10, "execution_price": 120, "fee": 5, "trade_date": "2026-12-23"})
        self.assertAlmostEqual(position["average_cost"], 110.25, places=6)
        self.assertAlmostEqual(float(position["cost_basis_total"]), 2205.0, places=6)


if __name__ == "__main__":
    unittest.main()
