import copy
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_workspace import normalize_plan, position_workspace
from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.webapp import DashboardServer
from test_webapp import make_config


PLAN = {"sector": "半导体", "usage": "长期核心", "opened_date": "2026-01-02",
        "valuation_low": 90, "valuation_high": 120, "valuation_basis": "年度盈利与合理PE假设", "valuation_as_of": "2026-11-01"}


class PortfolioWorkspaceTests(unittest.TestCase):
    def test_invalid_plans_reject_missing_basis_bad_dates_and_inconsistent_ranges(self):
        for patch in ({"valuation_low": None}, {"valuation_high": 80}, {"valuation_basis": ""},
                      {"valuation_as_of": ""}, {"opened_date": "2099-01-01"}, {"opened_date": "2026-02-30"},
                      {"opened_date": False}, {"valuation_low": True}, {"valuation_low": "NaN"}, {"usage": "a" * 501}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                normalize_plan({**PLAN, **patch})
        self.assertEqual(normalize_plan({})["opened_date"], "")

    def test_plan_roundtrip_is_per_portfolio_and_does_not_change_cost_cash_or_risk(self):
        with TemporaryDirectory() as directory:
            store = ConfigStore(make_config(Path(directory)))
            other = store.save_portfolio("第二组合")["id"]
            for book in ("default", other):
                store.add_position({"portfolio_id": book, "market": "US", "symbol": "MU", "quantity": 10, "average_cost": 100})
            before = store.read()
            store.set_position_plan({"market": "US", "symbol": "MU", "plan": PLAN})
            after = ConfigStore(store.path).read()
            saved = after["portfolio"]["positions"][0].pop("plan")
            self.assertEqual(saved, {**PLAN, "currency": "USD"})
            self.assertEqual(before, after)
            store.adjust_position({"market": "US", "symbol": "MU", "action": "buy", "quantity": 1, "execution_price": 110})
            self.assertEqual(store.read()["portfolio"]["positions"][0]["plan"], saved)

    def test_sector_fallback_pe_provenance_and_exact_market_matching(self):
        row = {"market": "US", "symbol": "MU", "asset_type": "stock"}
        peers = [{"target": "HK:MU", "industry": "wrong", "observed_at": "2099-01-01"},
                 {"target": "US:MU", "industry": "半导体", "source": "fixture", "observed_at": "2026-11-01",
                  "pe": {"value": 25, "basis": "TTM", "as_of": "2026-11-01"}}]
        result = position_workspace(row, peers, [{"target": "US:MU", "id": "correct"}, {"target": "HK:MU", "id": "wrong"}])
        self.assertEqual(result["sector"], "半导体")
        self.assertEqual(result["pe"]["value"], 25)
        self.assertEqual([r["id"] for r in result["cards"]], ["correct"])
        self.assertEqual(position_workspace({**row, "plan": PLAN}, peers, [])["sector_source"], "手动补录")
        for asset_type in ("fund", "etf", "etn"):
            self.assertTrue(position_workspace({**row, "asset_type": asset_type}, peers, [])["pe"]["not_applicable"])
        self.assertEqual(position_workspace(row, [], [])["pe"], {})

    def test_latest_research_versions_are_shared_by_exact_target_without_overwriting_history(self):
        with TemporaryDirectory() as directory:
            ledger = ResearchLedger(Path(directory) / "research.db")
            card = ledger.save_card({"name": "Micron", "target": "US:MU", "kind": "stock", "stance": "neutral"})
            saved = ledger.save_card({**card, "base_version": 1, "business": "新的业务研究"})
            ledger.save_card({"name": "Other", "target": "US:MUX", "kind": "stock", "stance": "neutral"})
            result = ledger.position_cards({"US:MU"})
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["version"], 2)
            self.assertEqual(result[0]["business"], "新的业务研究")
            with self.assertRaises(ValueError):
                ledger.save_card({**saved, "base_version": 1})
            self.assertEqual(len(ledger.input_detail(saved["input_version_id"])["versions"]), 2)

    def test_http_plan_save_invalid_no_write_and_other_account_stays_unchanged(self):
        with TemporaryDirectory() as directory:
            store = ConfigStore(make_config(Path(directory)))
            store.add_position({"market": "US", "symbol": "MU", "quantity": 10, "average_cost": 100})
            server = DashboardServer(("127.0.0.1", 0), SimpleNamespace(config_store=store))
            worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
            url = f"http://127.0.0.1:{server.server_port}/api/portfolio/plan"
            def save(plan):
                return urlopen(Request(url, data=json.dumps({"market": "US", "symbol": "MU", "plan": plan}).encode(),
                                       headers={"Content-Type": "application/json"}), timeout=5)
            try:
                with save(PLAN) as response:
                    self.assertEqual(json.load(response)["item"]["plan"]["usage"], "长期核心")
                before = store.path.read_bytes()
                with self.assertRaises(HTTPError) as caught:
                    save({**PLAN, "valuation_high": 1})
                with caught.exception as response:
                    self.assertEqual(response.code, 400)
                    self.assertIn("error", json.load(response))
                self.assertEqual(store.path.read_bytes(), before)
            finally:
                server.shutdown(); server.server_close(); worker.join()


if __name__ == '__main__':
    unittest.main()
