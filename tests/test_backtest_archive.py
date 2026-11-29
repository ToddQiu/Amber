import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from quant_news_monitor.backtest_archive import save, read, validate, VERSION
from quant_news_monitor.research_ledger import ResearchLedger


def snapshot():
    return {"engine_version": VERSION, "created_at": "2026-02-01T00:00:00Z", "options": {
        "target": "US:AAPL", "benchmark": "US:SPY", "strategy": "buy_hold", "capital": 1000, "allocation": 100,
        "fee_bps": 5, "slippage_bps": 5, "sell_tax_bps": 0, "fast": 10, "slow": 30, "breakout": 20,
        "exit_window": 10, "stop_loss": 0, "hold_days": 14, "price_mode": "adjusted", "liquidate": True, "start": "", "end": ""},
        "history": {"currency": "USD", "source": "fixture", "points": [{"time": f"2026-01-0{i}", "close": 100+i, "adjusted_close": 100+i} for i in range(1, 5)]}, "records": []}


class BacktestArchiveTests(unittest.TestCase):
    def test_snapshot_is_private_immutable_and_list_is_small(self):
        with TemporaryDirectory() as root:
            ledger = ResearchLedger(Path(root) / "research.db")
            a = SimpleNamespace(ledger=ledger, kind=lambda name: name)
            b = SimpleNamespace(ledger=ledger, kind=lambda name: name+":other")
            data = snapshot()
            stored = save(a, {"name": "test", "snapshot": data})
            data["options"]["capital"] = 9000
            saved = read(a, stored["id"])
            self.assertEqual(saved["snapshot"]["options"]["capital"], 1000)
            self.assertEqual(len(read(a)["items"]), 1)
            self.assertNotIn("snapshot", read(a)["items"][0])
            self.assertEqual(read(b)["items"], [])
            with self.assertRaises(ValueError):
                read(b, stored["id"])
            self.assertEqual(saved["sha256"], stored["sha256"])

    def test_profit_claims_are_not_stored(self):
        data = snapshot()
        data["result"] = {"profit": 999999}
        self.assertNotIn("result", validate(data))

    def test_invalid_inputs(self):
        data = snapshot()
        for field, value in [("capital", float("nan")), ("capital", True), ("allocation", 120), ("slow", 2), ("fast", 2.5), ("price_mode", "magic"), ("liquidate", "false"), ("target", "USD; script"), ("start", "2026-02-30")]:
            with self.subTest(field=field, value=value):
                changed = copy.deepcopy(data)
                changed["options"][field] = value
                with self.assertRaises(ValueError):
                    validate(changed)
        for field, value in [("currency", "?"), ("points", []), ("source", "")]:
            changed = copy.deepcopy(data)
            changed["history"][field] = value
            with self.assertRaises(ValueError):
                validate(changed)

    def test_duplicate_future_and_invalid_prices(self):
        for change in ({"time": "2026-01-02"}, {"time": "2026-02-01"}, {"close": -1}, {"adjusted_close": None}):
            changed = snapshot()
            changed["history"]["points"][0].update(change)
            with self.assertRaises(ValueError):
                validate(changed)

    def test_byte_budget(self):
        data = snapshot()
        data["history"]["source"] = "汉" * 170000
        with self.assertRaisesRegex(ValueError, "500KB"):
            validate(data)


if __name__ == "__main__":
    unittest.main()
