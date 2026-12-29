import copy
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_monitor import PortfolioMonitor, build_portfolio_analysis
from quant_news_monitor.portfolio_trades import summarize
from quant_news_monitor.webapp import DashboardServer
from test_webapp import make_config


class PortfolioTradeTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = ConfigStore(make_config(Path(self.folder.name)))
        self.store.add_position({"market": "US", "symbol": "MU", "quantity": 10, "average_cost": 100})

    def adjust(self, **changes):
        values = {"market": "US", "symbol": "MU", "action": "sell", "quantity": 2,
                  "execution_price": 120, "fee": 2, "cost_fees_confirmed": True}
        return self.store.adjust_position({**values, **changes})

    def account(self):
        return self.store.read()["portfolio"]

    def manual(self, **changes):
        values = {"market": "US", "symbol": "AAPL", "name": "Apple", "quantity": 3,
                  "average_cost": 100, "execution_price": 120, "currency": "USD", "fee": 2,
                  "extra_buy_fee": 1, "trade_date": "2026-11-01", "cost_fees_confirmed": True}
        return self.store.add_historical_trade({**values, **changes})

    def test_sale_settles_manual_cash_in_trade_currency_once(self):
        self.store.set_portfolio_account({"cash_balances": {"USD": 50, "CNY": 20}})
        self.adjust(quantity=2, fee=1, extra_buy_fee=4, request_id="partial")
        self.assertEqual(self.account()["cash_balances"], {"USD": 289, "CNY": 20})
        for _ in range(2):
            self.assertIsNone(self.adjust(quantity=8, fee=1, request_id="close"))
        account = ConfigStore(self.store.path).read()["portfolio"]
        self.assertEqual(account["cash_balances"], {"USD": 1248, "CNY": 20})
        result = build_portfolio_analysis([], {"quotes": [], "fx_rates": {"CNY": 1, "USD": 7}}, [], [], account=account)
        self.assertEqual(result["summary"]["cash_base"], 8756)
        self.assertEqual(result["summary"]["net_assets_base"], 8756)
        self.assertEqual(result["trades"]["summary"]["realized_net_base"], 194 * 7)
        self.manual()
        self.assertEqual(self.account()["cash_balances"], account["cash_balances"])

    def test_sale_preserves_other_currencies_and_other_portfolios(self):
        other = self.store.save_portfolio("Another")["id"]
        self.store.set_portfolio_account({"portfolio_id": other, "cash": 20})
        self.store.set_portfolio_account({"cash": 10, "cash_currency": "CNY"})
        self.adjust(quantity=10, execution_price=80.0005, fee=1)
        self.assertEqual(self.account()["cash_balances"], {"CNY": 10, "USD": 799.01})
        self.assertNotIn("cash", self.account())
        self.assertEqual(self.store.read()["portfolios"][0]["cash"], 20)

    def test_sale_automatic_cash_is_not_credited_twice(self):
        self.store.set_portfolio_account({"principal": 8000, "cash_mode": "auto"})
        self.adjust(quantity=10)
        account = self.account()
        self.assertNotIn("cash_balances", account)
        result = build_portfolio_analysis([], {"quotes": [], "fx_rates": {"CNY": 1, "USD": 7}}, [], [], account=account)
        self.assertEqual(result["summary"]["cash_base"], 9386)

    def test_sale_fee_completion_posts_only_the_difference(self):
        self.store.set_portfolio_account({"cash": 50, "cash_currency": "USD"})
        self.adjust(quantity=10, cost_fees_confirmed=False)
        self.assertEqual(self.account()["cash"], 1248)
        trade = self.account()["trades"][0]
        for _ in range(2):
            self.store.complete_trade_fees({"id": trade["id"], "fee": 3, "extra_buy_fee": 2,
                                            "request_id": "complete", "cost_fees_confirmed": True})
        self.assertEqual(self.account()["cash"], 1247)

    def test_missing_sale_fee_waits_for_completion(self):
        self.store.set_portfolio_account({"cash_balances": {"USD": 50}})
        self.store.adjust_position({"market": "US", "symbol": "MU", "action": "sell",
                                    "quantity": 10, "execution_price": 120})
        self.assertEqual(self.account()["cash_balances"], {"USD": 50})
        self.store.complete_trade_fees({"id": self.account()["trades"][0]["id"], "fee": 2,
                                        "cost_fees_confirmed": True})
        self.assertEqual(self.account()["cash_balances"], {"USD": 1248})

    def test_cash_limit_failure_preserves_position_and_history(self):
        self.store.set_portfolio_account({"cash_balances": {"USD": 10**12}})
        before = self.store.path.read_bytes()
        with self.assertRaises(ValueError):
            self.adjust(quantity=10)
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_partial_and_full_sales_allocate_cost_and_buy_fee_once(self):
        self.adjust(action="buy", quantity=10, execution_price=120, fee=10, cost_fees_confirmed=False)
        row = self.adjust(quantity=5, execution_price=130)
        self.assertEqual(row["quantity"], 15)
        # Accounting average stays 110.5; displayed cost is net cash 2210 - (5*130-2) = 1562.
        self.assertAlmostEqual(row["average_cost"], round(1562 / 15, 6))
        self.assertAlmostEqual(float(row["cost_basis_total"]), 1657.5)
        self.assertIsNone(self.adjust(quantity=15, execution_price=140, fee=3, cost_fees_confirmed=False))
        records = self.account()["trades"]
        self.assertEqual([r["net_pnl"] for r in records], [None, 95.5, 439.5])
        result = summarize(records, lambda value, currency: value)["summary"]
        self.assertEqual(result["realized_net_base"], 535)
        self.assertEqual(result["realized_cost_base"], 2210)
        self.assertAlmostEqual(result["realized_return_pct"], 535 / 2210 * 100)
        self.assertEqual(result["fees_base"], 15)
        self.assertEqual(result["sell_count"], 2)
        self.assertEqual(self.account()["positions"], [])
        restarted = ConfigStore(self.store.path)
        self.assertEqual(restarted.read()["portfolio"]["trades"], records)

    def test_import_snapshot_is_frozen_and_never_counts_as_an_execution(self):
        initial = copy.deepcopy(self.account()['position_imports'])
        self.assertEqual(len(initial), 1)
        self.assertEqual(initial[0]['quantity'], 10)
        self.assertEqual(initial[0]['average_cost'], 100)
        self.assertNotIn('trade_date', initial[0])
        self.adjust(action='buy', quantity=2, execution_price=120)
        self.adjust(quantity=12, execution_price=130)
        account = self.account()
        self.assertEqual(account['position_imports'], initial)
        result = build_portfolio_analysis([], {'quotes':[], 'fx_rates':{'USD':7,'CNY':1}}, [], [], account=account)
        self.assertEqual(result['trades']['initial_positions'], initial)
        self.assertEqual(result['trades']['summary']['record_count'], 2)
        self.assertEqual(result['trades']['summary']['sell_count'], 1)
        self.assertEqual([row['trade_type'] for row in result['trades']['records']], ['加仓','清仓'])

    def test_realized_percent_uses_sold_cost_and_extra_buy_fees_only(self):
        self.adjust(quantity=2, execution_price=120, fee=2, extra_buy_fee=3)
        records = self.account()["trades"]
        summary = summarize(records, lambda value, currency: value * 7 if value is not None else None)["summary"]
        self.assertEqual(summary["realized_cost_base"], 203 * 7)
        self.assertAlmostEqual(summary["realized_return_pct"], 35 / 203 * 100)
        self.assertIsNone(summarize([], lambda value, currency: value)["summary"]["realized_return_pct"])
        self.assertIsNone(summarize(records, lambda value, currency: None)["summary"]["realized_return_pct"])
        records[0]["fee_complete"] = False
        self.assertIsNone(summarize(records, lambda value, currency: value)["summary"]["realized_return_pct"])

    def test_explicit_opening_and_adds_form_one_fee_adjusted_cycle(self):
        opening = {"market": "US", "symbol": "AAPL", "quantity": 10, "average_cost": 100,
                   "opening_trade": {"trade_date": "2026-11-01", "fee": 2, "request_id": "opening-1"}}
        position = self.store.add_position(opening)
        self.assertEqual(position["average_cost"], 100.2)
        self.assertEqual(position["plan"]["opened_date"], "2026-11-01")
        self.assertEqual(self.store.add_position(opening), position)
        self.assertEqual(len(self.account()["trades"]), 1)
        with self.assertRaisesRegex(ValueError, "内容已改变"):
            self.store.add_position({**opening, "average_cost": 101})
        with self.assertRaises(ValueError):
            self.adjust(symbol="AAPL", action="buy", trade_date="2026-10-31")
        self.adjust(symbol="AAPL", action="buy", quantity=5, execution_price=110, fee=1, trade_date="2026-11-03")
        self.adjust(symbol="AAPL", quantity=4, execution_price=120, fee=1, trade_date="2026-11-04")
        self.assertIsNone(self.adjust(symbol="AAPL", quantity=11, execution_price=115, fee=2, trade_date="2026-11-06"))
        result = summarize(self.account()["trades"], lambda value, currency: value)
        self.assertEqual([row["trade_type"] for row in result["records"]], ["建仓", "加仓", "减仓", "清仓"])
        self.assertEqual(result["records"][0]["cash_change"], -1002)
        close = result["records"][-1]
        self.assertEqual(close["cycle_id"], position["cycle_id"])
        self.assertEqual(close["closed_buy_cost"], 1553)
        self.assertEqual(close["closed_net_pnl"], 189)
        self.assertAlmostEqual(close["closed_return_pct"], 189 / 1553 * 100, places=7)
        self.assertEqual(close["holding_days"], 5)
        self.assertEqual(close["closed_date"], "2026-11-06")

    def test_manual_open_backfill_reconciles_cycle_without_moving_cash_or_counting_dividends(self):
        before = self.account()
        self.manual(average_cost=101, fee=2, extra_buy_fee=0, closed=True, trade_date="2026-11-06", opened_date="2026-11-01")
        pending = summarize(self.account()["trades"], lambda value, currency: value)["records"][0]
        self.assertIsNone(pending["closed_return_pct"])
        self.assertIn("建仓", pending["closed_return_status"])
        self.manual(action="buy", opening=True, execution_price=100, fee=3, extra_buy_fee=0)
        after = self.account()
        self.assertEqual(after["positions"], before["positions"])
        self.assertEqual(after.get("cash"), before.get("cash"))
        dividend = {"id":"dividend-1", "market":"US", "symbol":"AAPL", "currency":"USD", "status":"received",
                    "payment_date":"2026-11-05", "gross_amount":20, "tax":1, "fee":1, "net_amount":18}
        result = summarize(after["trades"], lambda value, currency: value, dividends=[dividend, {**dividend, "status":"expected"}])
        self.assertEqual([row["trade_type"] for row in result["records"]], ["清仓", "建仓", "股息到账", "股息待到账"])
        self.assertAlmostEqual(result["records"][0]["closed_return_pct"], 55 / 303 * 100, places=7)
        self.assertEqual(result["records"][-2]["cash_change"], 18)
        self.assertIsNone(result["records"][-1]["cash_change"])
        self.assertEqual(result["records"][-2]["fee"], 1)
        self.assertEqual(result["records"][-2]["deductions"], 2)
        self.assertEqual(result["summary"]["realized_net_base"], 55)
        self.assertEqual(result["summary"]["fees_base"], 5)

    def test_unknown_legacy_fees_do_not_become_zero_or_complete_profit(self):
        self.store.adjust_position({"market": "US", "symbol": "MU", "action": "buy", "quantity": 1, "execution_price": 100})
        self.adjust(quantity=1, fee=0, cost_fees_confirmed=False)
        record = self.account()["trades"][-1]
        self.assertFalse(record["fee_complete"])
        self.assertIsNone(record["net_pnl"])
        summary = summarize(self.account()["trades"], lambda value, currency: value)["summary"]
        self.assertIsNone(summary["realized_net_base"])
        self.assertEqual(summary["incomplete_count"], 1)
        self.assertFalse(summary["fees_complete"])

    def test_extra_buy_fee_confirmation_does_not_confirm_the_remaining_cost(self):
        self.adjust(extra_buy_fee=3)
        self.assertFalse(self.account()["positions"][0]["cost_fees_complete"])
        self.assertEqual(self.account()["trades"][0]["net_pnl"], 35)
        self.adjust(cost_fees_confirmed=False)
        self.assertIsNone(self.account()["trades"][-1]["net_pnl"])
        self.adjust()
        self.assertTrue(self.account()["positions"][0]["cost_fees_complete"])
        self.adjust(extra_buy_fee=1, cost_fees_confirmed=False)
        self.assertFalse(self.account()["positions"][0]["cost_fees_complete"])
        self.adjust(cost_fees_confirmed=False)
        self.assertIsNone(self.account()["trades"][-1]["net_pnl"])

    def test_corrected_remaining_cost_replaces_cost_pool_without_rewriting_past_trades(self):
        self.adjust(action="buy", quantity=10, execution_price=120, fee=10)
        prior = copy.deepcopy(self.account()["trades"])
        self.store.correct_position_identity({"market": "US", "symbol": "MU", "confirmed": True,
                                              "original_cost": 90, "cost_currency": "USD"})
        self.adjust(quantity=20, execution_price=100, fee=0)
        self.assertEqual(self.account()["trades"][:-1], prior)
        self.assertEqual(self.account()["trades"][-1]["net_pnl"], 200)

    def test_retries_are_idempotent_even_after_close_and_reopening(self):
        self.adjust(quantity=10, request_id="close-1")
        before = self.store.path.read_bytes()
        self.assertIsNone(self.adjust(quantity=10, request_id="close-1"))
        self.assertEqual(before, self.store.path.read_bytes())
        self.store.add_position({"market": "US", "symbol": "MU", "quantity": 7, "average_cost": 90})
        self.assertIsNone(self.adjust(quantity=10, request_id="close-1"))
        self.assertEqual(self.account()["positions"][0]["quantity"], 7)
        self.assertEqual(len(self.account()["trades"]), 1)
        with self.assertRaisesRegex(ValueError, "内容已改变"):
            self.adjust(quantity=10, execution_price=121, request_id="close-1")

    def test_adjust_dates_cannot_reverse_the_cost_pool_and_early_retries_still_deduplicate(self):
        early = {"action": "buy", "quantity": 10, "execution_price": 200, "fee": 0,
                 "trade_date": "2026-11-05", "request_id": "early-buy"}
        self.adjust(**early)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "历史补录"):
            self.adjust(quantity=5, execution_price=150, fee=0, trade_date="2026-11-04")
        self.assertEqual(self.store.path.read_bytes(), before)
        same_day = self.adjust(quantity=2, execution_price=160, fee=0, trade_date="2026-11-05")
        self.assertEqual(same_day["quantity"], 18)
        forward = self.adjust(quantity=2, execution_price=160, fee=0, trade_date="2026-11-06")
        self.assertEqual(forward["quantity"], 16)
        before = self.store.path.read_bytes()
        self.assertEqual(self.adjust(**early)["quantity"], 16)
        self.assertEqual(self.store.path.read_bytes(), before)
        self.manual(symbol="MU", trade_date="2026-11-01")
        self.assertEqual(self.account()["positions"][0]["quantity"], 16)

    def test_manual_history_does_not_restrict_adjustment_date(self):
        self.manual(symbol="MU", trade_date="2026-11-05")
        self.adjust(quantity=2, fee=0, trade_date="2026-11-04")
        self.assertEqual(self.account()["positions"][0]["quantity"], 8)
        self.assertEqual(self.account()["trades"][-1]["origin"], "adjust")

    def test_deleting_or_clearing_holdings_keeps_trade_history_and_book_deletion_is_blocked(self):
        self.adjust()
        record = self.account()["trades"]
        self.store.remove_position("US", "MU")
        self.assertEqual(self.account()["trades"], record)
        self.store.add_position({"market": "US", "symbol": "MU", "quantity": 1, "average_cost": 20})
        self.store.clear_positions()
        self.assertEqual(self.account()["trades"], record)
        self.store.save_portfolio("其他账户")
        with self.assertRaisesRegex(ValueError, "成交记录"):
            self.store.delete_portfolio("default")

    def test_historical_records_do_not_change_current_positions_cash_or_principal(self):
        before = copy.deepcopy(self.account())
        record = self.manual(request_id="manual-1")
        self.assertEqual(record["net_pnl"], 57)
        self.assertEqual(record["origin"], "manual")
        account = self.account()
        account.pop("trades")
        self.assertEqual(account, before)
        self.assertEqual(self.manual(request_id="manual-1")["id"], record["id"])
        self.assertEqual(len(self.account()["trades"]), 1)

    def test_legacy_incomplete_sale_can_complete_fees_without_repeating_the_trade(self):
        self.store.adjust_position({"market": "US", "symbol": "MU", "action": "sell", "quantity": 2, "execution_price": 120})
        original = self.account()["trades"][0]
        position = self.account()["positions"]
        payload = {"action": "complete_fees", "id": original["id"], "fee": 2, "extra_buy_fee": 3,
                   "cost_fees_confirmed": True, "request_id": "complete-1"}
        saved = self.store.add_historical_trade(payload)
        self.assertEqual(saved["net_pnl"], 35)
        self.assertEqual(saved["id"], original["id"])
        self.assertEqual(saved["fees_completion"]["previous"]["fee"], None)
        for key in ("quantity", "average_cost", "execution_price", "gross_amount", "cost_amount", "recorded_at", "trade_date"):
            self.assertEqual(saved[key], original[key])
        self.assertEqual(self.account()["positions"], position)
        self.assertEqual(len(self.account()["trades"]), 1)
        before = self.store.path.read_bytes()
        self.assertEqual(self.store.add_historical_trade(payload), saved)
        self.assertEqual(self.store.add_historical_trade({**payload, "trade_date": "2099-01-01"}), saved)
        self.assertEqual(self.account()["trades"][0]["trade_date"], original["trade_date"])
        self.assertEqual(self.store.path.read_bytes(), before)
        for changes in ({"request_id": "new-id"}, {"fee": 3}, {"cost_fees_confirmed": False}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.store.add_historical_trade({**payload, **changes})
            self.assertEqual(self.store.path.read_bytes(), before)

    def test_other_portfolios_have_independent_history_and_request_ids(self):
        other = self.store.save_portfolio("另一个账户")["id"]
        first = self.manual(request_id="same")
        second = self.manual(request_id="same", portfolio_id=other)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(self.account()["trades"]), 1)
        self.assertEqual(len(self.store.read()["portfolios"][0]["trades"]), 1)

    def test_invalid_values_never_write(self):
        for changes in ({"fee": None}, {"fee": ""}, {"fee": True}, {"fee": -1}, {"fee": "NaN"},
                        {"extra_buy_fee": float("inf")}, {"quantity": True}, {"trade_date": "2099-01-01"},
                        {"trade_date": "2026-02-30"}, {"cost_fees_confirmed": "true"}, {"request_id": ""},
                        {"quantity": 11}, {"quantity": 0.0000001}):
            before = self.store.path.read_bytes()
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.adjust(**changes)
            self.assertEqual(self.store.path.read_bytes(), before)
        for changes in ({"currency": "HKD"}, {"action": "buy"}, {"fee": None}, {"cost_fees_confirmed": False}, {"trade_date": ""}):
            before = self.store.path.read_bytes()
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.manual(**changes)
            self.assertEqual(self.store.path.read_bytes(), before)

    def test_summary_keeps_original_currency_and_marks_missing_fx_or_fee(self):
        self.manual()
        account = self.account()
        account["base_currency"] = "CNY"
        result = build_portfolio_analysis([], {"fx_rates": {"USD": 7}}, [], [], account=account)
        self.assertEqual(result["trades"]["summary"]["realized_net_base"], 399)
        self.assertEqual(result["trades"]["records"][0]["net_pnl"], 57)
        self.assertEqual(result["trades"]["records"][0]["net_pnl_base"], 399)
        result = build_portfolio_analysis([], {"fx_rates": {}}, [], [], account=account)
        self.assertIsNone(result["trades"]["summary"]["realized_net_base"])
        self.assertFalse(result["trades"]["summary"]["fx_complete"])
        self.assertEqual(result["trades"]["summary"]["by_currency"][0]["net_pnl"], 57)
        account["base_currency"] = "HKD"
        result = build_portfolio_analysis([], {"fx_rates": {"USD": 7, "HKD": .875}}, [], [], account=account)
        self.assertEqual(result["trades"]["summary"]["realized_net_base"], 456)

    def test_closed_portfolio_still_fetches_fx_for_trade_currency(self):
        self.adjust(quantity=10, trade_date="2026-11-02")
        monitor = PortfolioMonitor(str(self.store.path))
        with patch("quant_news_monitor.portfolio_monitor._fetch_yahoo_quote", return_value={"price": 7, "quote_time": "2026-11-01T00:00:00Z"}) as fetch:
            result = monitor.refresh()
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(result["fx_rates"]["USD"], 7)

    def test_http_manual_save_and_retry_use_isolated_config(self):
        server = DashboardServer(("127.0.0.1", 0), SimpleNamespace(config_path=self.store.path,
            briefing_monitor=SimpleNamespace(), config_store=self.store, trigger_portfolio_refresh=Mock()))
        worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
        url = f"http://127.0.0.1:{server.server_port}/api/portfolio/trades"
        payload = {"market": "US", "symbol": "AAPL", "currency": "USD", "quantity": 2,
                   "average_cost": 100, "execution_price": 120, "fee": 1, "trade_date": "2026-11-01",
                   "cost_fees_confirmed": True, "request_id": "http-1"}
        def save(value):
            return urlopen(Request(url, data=json.dumps(value).encode(), headers={"Content-Type": "application/json"}), timeout=5)
        try:
            for _ in range(2):
                with save(payload) as response:
                    self.assertEqual(response.status, 201)
                    self.assertEqual(json.load(response)["item"]["net_pnl"], 39)
            self.assertEqual(len(self.account()["trades"]), 1)
            with self.assertRaises(HTTPError) as caught:
                save({**payload, "fee": 2})
            with caught.exception as response:
                self.assertEqual(response.code, 400)
                self.assertIn("error", json.load(response))
        finally:
            server.shutdown(); server.server_close(); worker.join()

    def test_purchase_settles_manual_cash_and_preserves_net_cost_basis(self):
        self.store.set_portfolio_account({"cash_balances": {"USD": 3000, "CNY": 100}})
        opened = self.store.add_position({
            "market": "US", "symbol": "AAPL", "quantity": 5, "average_cost": 200,
            "opening_trade": {"trade_date": "2026-11-01", "fee": 3, "request_id": "open-aapl"},
        })
        self.assertAlmostEqual(opened["average_cost"], 200.6)
        self.assertEqual(self.account()["cash_balances"], {"USD": 1997.0, "CNY": 100.0})
        # Adding shares deducts manual cash and updates net invested cost; legacy buy without fee leaves cash unchanged.
        added = self.store.adjust_position({
            "market": "US", "symbol": "AAPL", "action": "buy", "quantity": 5,
            "execution_price": 220, "fee": 2, "trade_date": "2026-11-02", "request_id": "add-aapl",
        })
        self.assertAlmostEqual(added["average_cost"], 210.5)
        self.assertEqual(self.account()["cash_balances"], {"USD": 895.0, "CNY": 100.0})
        sold = self.store.adjust_position({
            "market": "US", "symbol": "AAPL", "action": "sell", "quantity": 5,
            "execution_price": 250, "fee": 5, "trade_date": "2026-11-03",
            "cost_fees_confirmed": True, "request_id": "sell-aapl",
        })
        # Net cost remaining = 2105 - (5*250 - 5) = 860 -> 172/share; manual cash = 895 + 1245 = 2140.
        self.assertAlmostEqual(sold["average_cost"], 172.0)
        self.assertEqual(self.account()["cash_balances"], {"USD": 2140.0, "CNY": 100.0})

    def test_toggle_realized_excludes_rolled_cost_sell_from_realized_summary_while_keeping_record(self):
        self.manual(symbol="MP", quantity=67, average_cost=61.75, execution_price=42.6, fee=1.2, extra_buy_fee=0, trade_date="2026-12-23")
        self.manual(symbol="AAPL", quantity=2, average_cost=100, execution_price=120, fee=1, extra_buy_fee=0, trade_date="2026-12-24")
        mp_trade = next(r for r in self.account()["trades"] if r["symbol"] == "MP")
        before = build_portfolio_analysis([], {"fx_rates": {"USD": 7}}, [], [], account=self.account())
        self.assertEqual(before["trades"]["summary"]["sell_count"], 2)
        self.assertEqual(before["trades"]["summary"]["excluded_sell_count"], 0)
        self.assertAlmostEqual(before["trades"]["summary"]["realized_net_base"], (-1284.25 + 39) * 7, places=2)

        updated = self.store.add_historical_trade({
            "action": "toggle_realized", "id": mp_trade["id"], "exclude_from_realized": True,
        })
        self.assertTrue(updated["exclude_from_realized"])
        after = build_portfolio_analysis([], {"fx_rates": {"USD": 7}}, [], [], account=self.account())
        self.assertEqual(after["trades"]["summary"]["sell_count"], 1)
        self.assertEqual(after["trades"]["summary"]["excluded_sell_count"], 1)
        self.assertEqual(after["trades"]["summary"]["realized_net_base"], 39 * 7)
        self.assertEqual(len(after["trades"]["records"]), 2)
        self.assertTrue(next(r for r in after["trades"]["records"] if r["id"] == mp_trade["id"])["exclude_from_realized"])

        restored = self.store.add_historical_trade({
            "action": "toggle_realized", "id": mp_trade["id"], "exclude_from_realized": False,
        })
        self.assertNotIn("exclude_from_realized", restored)
        final = build_portfolio_analysis([], {"fx_rates": {"USD": 7}}, [], [], account=self.account())
        self.assertEqual(final["trades"]["summary"]["sell_count"], 2)
        self.assertEqual(final["trades"]["summary"]["excluded_sell_count"], 0)


if __name__ == '__main__':
    unittest.main()
