import copy
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from quant_news_monitor.portfolio_trades import summarize
from test_webapp import make_config


ENTRY = {"entry_analysis": "盈利改善，先核对现金流。", "buy_reason": "估值留有安全边际。"}
EXIT = {"exit_analysis": "增长假设没有兑现。", "sell_reason": "投资逻辑失效，退出。"}


class PositionRationaleTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = ConfigStore(make_config(Path(folder.name)))

    def add(self, **changes):
        return self.store.add_position({"market": "US", "symbol": "MU", "quantity": 10,
                                        "average_cost": 100, **changes})

    def adjust(self, **changes):
        return self.store.adjust_position({"market": "US", "symbol": "MU", "action": "sell",
            "quantity": 2, "execution_price": 120, "fee": 2,
            "cost_fees_confirmed": True, "trade_date": "2026-11-01", **changes})

    def account(self):
        return self.store.read()["portfolio"]

    def manual(self, **changes):
        return self.store.add_historical_trade({"market": "US", "symbol": "AAPL", "quantity": 2,
            "average_cost": 100, "execution_price": 120, "fee": 2, "currency": "USD",
            "trade_date": "2026-11-01", "cost_fees_confirmed": True, **changes})

    def whitelist(self, **changes):
        return self.store.save_stock_whitelist({"market": "US", "symbol": "MU", "name": "Micron",
            "analysis": ENTRY["entry_analysis"], "reason": ENTRY["buy_reason"], **changes})

    def test_whitelist_fields_inherit_for_api_buy_and_explicit_edits_win_per_portfolio(self):
        source = self.whitelist()
        first = self.add()
        self.assertEqual({key: first["plan"][key] for key in ENTRY}, ENTRY)
        self.assertEqual({key: first["whitelist_source"][key] for key in source}, source)
        self.assertTrue(first["whitelist_source"]["linked_at"])
        other = self.store.save_portfolio("第二组合")["id"]
        second = self.add(portfolio_id=other, plan={"entry_analysis": "", "buy_reason": "本组合独立理由", "usage": "短线"})
        self.assertEqual(second["plan"]["entry_analysis"], "")
        self.assertEqual(second["plan"]["buy_reason"], "本组合独立理由")
        self.assertEqual(second["plan"]["usage"], "短线")
        self.assertEqual(self.account()["positions"][0], first)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "已在持仓"):
            self.add()
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_whitelist_changes_removal_and_clearance_preserve_original_source(self):
        self.whitelist()
        position = self.add()
        frozen = copy.deepcopy(position["whitelist_source"])
        self.whitelist(action="update", analysis="新的分析", reason="新的等待理由")
        self.store.remove_stock_whitelist("US", "MU")
        self.store.set_position_plan({"market": "US", "symbol": "MU", "plan": {"usage": "核心"}})
        self.assertEqual(ConfigStore(self.store.path).read()["portfolio"]["positions"][0]["whitelist_source"], frozen)
        self.adjust(quantity=10, **EXIT)
        self.assertEqual(self.account()["positions"], [])
        trade = self.account()["trades"][0]
        self.assertEqual(trade["whitelist_source"], frozen)
        self.assertEqual(trade["entry_analysis"], ENTRY["entry_analysis"])
        self.assertEqual(trade["buy_reason"], ENTRY["buy_reason"])
        self.assertEqual(trade["net_pnl"], 198)

    def test_additional_buy_inherits_saved_notes_without_changing_plan_or_retry_hash(self):
        self.whitelist()
        position = self.add()
        self.adjust(action="buy", quantity=1, request_id="inherited-buy")
        trade = self.account()["trades"][0]
        self.assertEqual({key: trade[key] for key in ENTRY}, ENTRY)
        self.assertEqual(trade["whitelist_source"], position["whitelist_source"])
        self.whitelist(action="update", analysis="更新分析", reason="更新理由")
        before = self.store.path.read_bytes()
        self.adjust(action="buy", quantity=1, request_id="inherited-buy")
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_registration_matches_canonical_market_symbol_never_company_name(self):
        source = self.whitelist(market="HK", symbol="700", name="Micron")
        identity = {"market": "HK", "symbol": "0700.HK", "name": "Tencent", "currency": "HKD"}
        with patch("quant_news_monitor.security_master.resolve", return_value=identity) as resolve:
            saved = self.add(market="HK", symbol="00700", currency="HKD")
        self.assertEqual(saved["whitelist_source"]["symbol"], source["symbol"])
        self.assertEqual(saved["name"], "Tencent")
        resolve.assert_called_once_with("HK", "0700.HK")
        not_linked = self.add()
        self.assertNotIn("whitelist_source", not_linked)
        self.assertNotIn("plan", not_linked)

    def test_new_holding_reasons_survive_restart_and_are_isolated_by_portfolio(self):
        other = self.store.save_portfolio("第二组合")["id"]
        self.add(plan={key: f" {value} " for key, value in ENTRY.items()})
        self.add(portfolio_id=other, plan={"entry_analysis": "其他分析", "buy_reason": "另一组合的逻辑"})
        data = ConfigStore(self.store.path).read()
        saved = data["portfolio"]["positions"][0]["plan"]
        self.assertEqual({key: saved.get(key) for key in ENTRY}, ENTRY)
        other_position = next(book for book in data["portfolios"] if book["id"] == other)["positions"][0]
        self.assertEqual(other_position["plan"]["buy_reason"], "另一组合的逻辑")
        self.assertEqual(saved["currency"], "USD")
        account = self.account()
        dashboard = build_portfolio_analysis(account["positions"], {}, [], [], account=account)
        self.assertEqual(dashboard["positions"][0]["plan"]["buy_reason"], ENTRY["buy_reason"])
        self.assertNotEqual(dashboard["positions"][0]["analysis"]["reason"], ENTRY["entry_analysis"])
        self.adjust(portfolio_id=other, **EXIT)
        self.assertNotIn("trades", self.account())
        other_book = next(book for book in self.store.read()["portfolios"] if book["id"] == other)
        self.assertEqual(other_book["trades"][0]["buy_reason"], "另一组合的逻辑")

    def test_new_holding_rejects_explicit_empty_or_invalid_reasons_without_writing(self):
        for field in ENTRY:
            invalid_values = [None, False, [], "字" * 2001]
            if field == "buy_reason":
                invalid_values += ["", " \n\t"]
            for invalid in invalid_values:
                with self.subTest(field=field, invalid=repr(invalid)[:40]):
                    before = self.store.path.read_bytes()
                    with self.assertRaises(ValueError):
                        self.add(plan={**ENTRY, field: invalid})
                    self.assertEqual(self.store.path.read_bytes(), before)
        self.add(plan={"entry_analysis": "", "buy_reason": "字" * 2000})
        self.assertEqual(len(self.account()["positions"][0]["plan"]["buy_reason"]), 2000)

    def test_old_plan_edit_keeps_reasons_and_explicit_empty_reason_is_rejected(self):
        self.add(plan=ENTRY)
        self.store.set_position_plan({"market": "US", "symbol": "MU", "plan": {"usage": "长期核心"}})
        saved = self.account()["positions"][0]["plan"]
        self.assertEqual({key: saved.get(key) for key in ENTRY}, ENTRY)
        self.assertEqual(saved["usage"], "长期核心")
        before = self.store.path.read_bytes()
        with self.assertRaises(ValueError):
            self.store.set_position_plan({"market": "US", "symbol": "MU", "plan": {"buy_reason": "  "}})
        self.assertEqual(self.store.path.read_bytes(), before)
        self.store.set_position_plan({"market": "US", "symbol": "MU", "plan": {"entry_analysis": ""}})
        saved = self.account()["positions"][0]["plan"]
        self.assertEqual(saved["entry_analysis"], "")
        self.assertEqual(saved["buy_reason"], ENTRY["buy_reason"])

    def test_sale_snapshots_current_entry_and_exit_reasons_without_rewriting_earlier_sale(self):
        self.add(plan=ENTRY)
        self.adjust(**EXIT, request_id="partial")
        original = copy.deepcopy(self.account()["trades"][0])
        self.assertEqual({key: original.get(key) for key in (*ENTRY, *EXIT)}, {**ENTRY, **EXIT})
        edited = {"entry_analysis": "新的盈利证据", "buy_reason": "更新后的买入逻辑"}
        self.store.set_position_plan({"market": "US", "symbol": "MU", "plan": edited})
        self.assertIsNone(self.adjust(quantity=8, **EXIT, request_id="close"))
        account = ConfigStore(self.store.path).read()["portfolio"]
        self.assertEqual(account["positions"], [])
        self.assertEqual(account["trades"][0], original)
        final = account["trades"][1]
        self.assertEqual({key: final.get(key) for key in (*ENTRY, *EXIT)}, {**edited, **EXIT})
        visible = summarize(account["trades"], lambda value, currency: value)["records"]
        self.assertEqual(visible[1]["buy_reason"], edited["buy_reason"])
        self.assertEqual([record["net_pnl"] for record in visible], [38, 158])

    def test_sale_retry_uses_submitted_reason_but_not_later_plan_changes(self):
        self.add(plan=ENTRY)
        self.adjust(**EXIT, request_id="sale")
        self.store.set_position_plan({"market": "US", "symbol": "MU",
            "plan": {"entry_analysis": "后续修订", "buy_reason": "后续买入理由"}})
        before = self.store.path.read_bytes()
        self.adjust(**EXIT, request_id="sale")
        self.assertEqual(self.store.path.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "内容已改变"):
            self.adjust(**{**EXIT, "sell_reason": "不同卖出理由"}, request_id="sale")
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_buy_records_its_own_reasons_without_overwriting_original_holding_plan(self):
        self.add(plan=ENTRY)
        extra = {"entry_analysis": "回调后重新核验", "buy_reason": "小幅补仓"}
        self.adjust(action="buy", quantity=1, **extra, request_id="buy")
        account = self.account()
        self.assertEqual({key: account["positions"][0]["plan"].get(key) for key in ENTRY}, ENTRY)
        self.assertEqual({key: account["trades"][0].get(key) for key in ENTRY}, extra)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "内容已改变"):
            self.adjust(action="buy", quantity=1, **{**extra, "entry_analysis": "分析改了"}, request_id="buy")
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_adjust_and_manual_validate_each_submitted_rationale_without_partial_write(self):
        self.add(plan=ENTRY)
        for run, fields in ((self.adjust, ENTRY | EXIT), (self.manual, ENTRY | EXIT)):
            for field in fields:
                invalid_values = [False, None, {}, "字" * 2001]
                if field.endswith("reason"):
                    invalid_values.append(" \n ")
                for invalid in invalid_values:
                    with self.subTest(run=run.__name__, field=field, invalid=repr(invalid)[:40]):
                        before = self.store.path.read_bytes()
                        with self.assertRaises(ValueError):
                            run(**{field: invalid})
                        self.assertEqual(self.store.path.read_bytes(), before)

    def test_manual_sale_preserves_all_reasons_and_fee_completion_cannot_replace_them(self):
        self.add(plan=ENTRY)
        before_positions = copy.deepcopy(self.account()["positions"])
        saved = self.manual(**ENTRY, **EXIT, request_id="manual")
        self.assertEqual({key: saved.get(key) for key in (*ENTRY, *EXIT)}, {**ENTRY, **EXIT})
        self.assertEqual(self.account()["positions"], before_positions)
        with self.assertRaisesRegex(ValueError, "内容已改变"):
            self.manual(**ENTRY, **{**EXIT, "exit_analysis": "改过"}, request_id="manual")
        self.adjust(**EXIT, fee=2, cost_fees_confirmed=False)
        pending = self.account()["trades"][-1]
        completed = self.store.add_historical_trade({"action": "complete_fees", "id": pending["id"],
            "fee": 2, "cost_fees_confirmed": True, "request_id": "fees", "buy_reason": "不能覆盖", "sell_reason": "不能覆盖"})
        self.assertEqual({key: completed.get(key) for key in (*ENTRY, *EXIT)}, {**ENTRY, **EXIT})

    def test_legacy_no_reason_calls_and_request_hashes_remain_compatible(self):
        self.add()
        self.adjust(request_id="legacy")
        record = self.account()["trades"][0]
        normalized = {"origin": "adjust", "market": "US", "symbol": "MU", "action": "sell",
            "quantity": "2", "execution_price": "1.2E+2", "fee": "2", "extra_buy_fee": "0",
            "cost_fees_confirmed": True, "note": "", "trade_date": "2026-11-01"}
        expected = hashlib.sha256(json.dumps(normalized, ensure_ascii=False, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(record["request_sha256"], expected)
        self.assertFalse(set(ENTRY | EXIT).intersection(record))
        self.assertFalse(set(ENTRY).intersection(self.account()["positions"][0].get("plan", {})))
        manual = self.manual(request_id="legacy-manual")
        self.assertNotIn("buy_reason", manual)
        manual_normalized = {"origin": "manual", "market": "US", "symbol": "AAPL", "name": "AAPL",
            "currency": "USD", "quantity": "2", "execution_price": "1.2E+2", "average_cost": "1E+2",
            "fee": "2", "extra_buy_fee": "0", "cost_fees_confirmed": True, "closed": False,
            "note": "", "trade_date": "2026-11-01"}
        expected_manual = hashlib.sha256(json.dumps(manual_normalized, ensure_ascii=False, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(manual["request_sha256"], expected_manual)
        before = self.store.path.read_bytes()
        self.adjust(request_id="legacy")
        self.assertEqual(self.store.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
