import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.models import utc_now
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from test_webapp import make_config


class PortfolioPrincipalTests(unittest.TestCase):
    def test_saving_preserves_positions_and_other_configuration(self):
        with TemporaryDirectory() as directory:
            path = make_config(Path(directory))
            store = ConfigStore(path)
            store.add_position({"market": "US", "symbol": "MU", "name": "Micron", "quantity": 10, "average_cost": 100})
            before = store.read()
            self.assertEqual(store.set_portfolio_principal("10000.12"), 10000.12)
            after = ConfigStore(path).read()
            after["portfolio"].pop("principal_cny")
            self.assertEqual(after, before)
            store.adjust_position({"market": "US", "symbol": "MU", "action": "sell", "quantity": 1, "execution_price": 120})
            self.assertEqual(store.read()["portfolio"]["principal_cny"], 10000.12)
            store.clear_positions()
            self.assertEqual(store.read()["portfolio"]["principal_cny"], 10000.12)
            self.assertEqual(store.set_portfolio_principal(0), 0)

    def test_invalid_amounts_do_not_write(self):
        with TemporaryDirectory() as directory:
            store = ConfigStore(make_config(Path(directory)))
            before = store.read()
            for value in (-1, None, "", True, False, "NaN", "Infinity", float("nan"), 1_000_000_000_001):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    store.set_portfolio_principal(value)
                self.assertEqual(store.read(), before)

    def analysis(self, price=80, *, principal=10000, status="live", fx=10, errors=None, positions=True, cash_mode="manual"):
        holdings = [{"market": "US", "symbol": "MU", "name": "Micron", "quantity": 10,
                     "average_cost": 50, "currency": "USD"}] if positions else []
        snapshot = {"quotes": [{"symbol": "MU", "price": price, "status": status, "quote_time": utc_now().isoformat()}],
                    "fx_rates": {"USD": fx} if fx is not None else {}, "errors": errors or []}
        account = {"principal_cny": principal, "cash_mode": cash_mode}
        if cash_mode == "manual":
            account["cash_balances"] = {"CNY": 0}
        return build_portfolio_analysis(holdings, snapshot, [], [], principal_cny=principal, account=account)["summary"]

    def test_loss_uses_entered_principal_not_position_cost(self):
        result = self.analysis()
        self.assertEqual(result["total_cost_cny"], 5000)
        self.assertEqual(result["total_pnl_pct"], 60)
        self.assertEqual(result["principal_pnl_cny"], -2000)
        self.assertAlmostEqual(result["principal_return_pct"], -20)
        self.assertAlmostEqual(result["principal_loss_pct"], 20)
        self.assertEqual(result["principal_status"], "available")

    def test_profit_and_breakeven_are_not_called_losses(self):
        self.assertAlmostEqual(self.analysis(price=120)["principal_return_pct"], 20)
        self.assertEqual(self.analysis(price=120)["principal_loss_pct"], 0)
        self.assertEqual(self.analysis(price=100)["principal_return_pct"], 0)

    def test_legacy_positions_without_currency_use_existing_cny_default(self):
        position = {"market": "CN", "symbol": "600000.SS", "name": "Example", "quantity": 10, "average_cost": 5}
        snapshot = {"quotes": [{"symbol": "600000.SS", "price": 8, "status": "live", "quote_time": utc_now().isoformat()}], "fx_rates": {"CNY": 1}}
        result = build_portfolio_analysis([position], snapshot, [], [], principal_cny=100,
                                          account={"principal_cny": 100, "cash_mode": "manual", "cash_balances": {"CNY": 0}})["summary"]
        self.assertAlmostEqual(result["principal_loss_pct"], 20)

    def test_missing_stale_empty_and_zero_principal_do_not_claim_loss(self):
        cases = [{"price": None}, {"price": 0}, {"price": -1}, {"status": "stale"}, {"status": "waiting"},
                 {"fx": None}, {"fx": -1}, {"fx": float("inf")}, {"errors": ["USD_CNY: connection failure"]},
                 {"principal": 0}, {"principal": None}, {"principal": True},
                 {"principal": float("nan")}, {"principal": -1}, {"principal": 1e-300}]
        for values in cases:
            with self.subTest(values=values):
                result = self.analysis(**values)
                self.assertNotEqual(result["principal_status"], "available")
                self.assertIsNone(result["principal_pnl_cny"])
                self.assertIsNone(result["principal_return_pct"])
                self.assertIsNone(result["principal_loss_pct"])
        empty_auto = self.analysis(positions=False, cash_mode="auto")
        self.assertEqual(empty_auto["cash_base"], 10000)
        self.assertEqual(empty_auto["principal_return_pct"], 0)
        self.assertEqual(empty_auto["principal_loss_pct"], 0)


if __name__ == "__main__":
    unittest.main()
