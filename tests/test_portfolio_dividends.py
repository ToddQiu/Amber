import copy
import json
import threading
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from test_webapp import make_config
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_account import apply_account
from quant_news_monitor.portfolio_dividends import summarize
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from quant_news_monitor.webapp import AppState, DashboardServer


class DividendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = make_config(Path(self.tmp.name))
        self.store = ConfigStore(self.path)
        self.position = dict(market="CN", symbol="515000.SS", name="科技ETF华宝", currency="CNY", quantity=100200, average_cost=.998)
        data = self.store.read()
        data["portfolio"] = {"positions": [self.position], "cash": 50, "base_currency": "CNY", "cash_currency": "CNY"}
        self.store.write(data)
        self.payload = dict(id=str(uuid.uuid4()), market="CN", symbol="515000.SS", currency="CNY",
                            status="received", payment_date="2026-01-01", gross_amount="100.05", tax="20.01", fee=".04", cash_action="credit")

    def account(self):
        return self.store.read()["portfolio"]

    def save(self, **changes):
        return self.store.save_dividend({**self.payload, **changes})

    def test_paid_is_net_and_retry_is_idempotent(self):
        row = self.save()
        self.assertEqual(row["net_amount"], 80)
        self.assertEqual(self.account()["cash"], 130)
        self.save()
        self.assertEqual(self.account()["cash"], 130)
        self.assertEqual(len(self.account()["dividends"]), 1)
        self.assertEqual(self.account()["positions"][0]["average_cost"], self.position["average_cost"])
        self.assertEqual(self.account()["positions"][0]["quantity"], self.position["quantity"])

    def test_expected_does_not_credit_until_received(self):
        row = self.save(status="expected", cash_action="record_only", tax="", fee="")
        self.assertIsNone(row["net_amount"])
        self.assertEqual(self.account()["cash"], 50)
        summary = summarize(self.account()["dividends"], lambda n,c:n)
        self.assertIsNone(summary["received_net_base"])
        self.assertEqual(summary["expected_gross_base"], 100.05)
        self.save()
        self.assertEqual(self.account()["cash"], 130)

    def test_record_only_and_edit_reversal(self):
        self.save(cash_action="record_only")
        self.assertEqual(self.account()["cash"], 50)
        self.save()
        self.save(gross_amount="200.05")
        self.assertEqual(self.account()["cash"], 230)
        self.save(cash_action="record_only")
        self.assertEqual(self.account()["cash"], 50)
        self.save()
        self.store.delete_dividend(self.payload["id"])
        self.store.delete_dividend(self.payload["id"])
        self.assertEqual(self.account()["cash"], 50)
        self.assertEqual(self.account()["dividends"], [])

    def test_invalid_inputs_never_write(self):
        bad = [{"gross_amount":v} for v in (0,-1,None,True,"NaN","Infinity",1e13)]
        bad += [{"tax":-1},{"fee":-1},{"tax":1000},{"tax":""},{"currency":"EUR"},
                {"status":"expected"},{"status":"wrong"},{"payment_date":"bad"},
                {"payment_date":"2999-01-01"},{"symbol":"OTHER"}, {"id":self.payload["id"].upper()}]
        for changes in bad:
            with self.subTest(changes=changes):
                before = self.store.read()
                with self.assertRaises(ValueError):
                    self.save(**changes)
                self.assertEqual(self.store.read(), before)

    def test_fx_credit_requires_matching_cash_currency(self):
        with self.assertRaisesRegex(ValueError, "币种"):
            self.save(currency="USD")
        self.save(currency="USD", cash_action="record_only", cost_fx_rate=7)
        self.assertEqual(self.account()["cash"], 50)
        summary = summarize(self.account()["dividends"], lambda n,c:None)
        self.assertIsNone(summary["received_net_base"])
        self.assertEqual(summary["received_count"], 1)

    def test_negative_reversal_rejected_without_deleting_history(self):
        self.save()
        self.store.set_portfolio_account({"cash":0})
        before = self.store.read()
        with self.assertRaisesRegex(ValueError, "现金不足"):
            self.store.delete_dividend(self.payload["id"])
        self.assertEqual(self.store.read(),before)

    def test_account_currency_change_blocks_incorrect_reversal(self):
        self.save()
        self.store.set_portfolio_account({"cash_currency":"USD"})
        with self.assertRaisesRegex(ValueError,"币种"):
            self.store.delete_dividend(self.payload["id"])

    def test_portfolio_isolation_and_sold_holding_history(self):
        other = self.store.save_portfolio("另一个组合")["id"]
        self.save(cash_action="record_only")
        self.store.delete_dividend(self.payload["id"], other)
        self.assertEqual(len(self.account()["dividends"]),1)
        with self.assertRaises(ValueError):
            self.save(portfolio_id=other)
        self.store.clear_positions()
        self.save(cash_action="record_only",tax=10)
        self.assertEqual(self.account()["positions"],[])
        self.store.set_portfolio_account({"cash":0})
        with self.assertRaisesRegex(ValueError,"股息记录"):
            self.store.delete_portfolio("default")

    def snapshot(self):
        account = self.account()
        quotes = [dict(market=p['market'],symbol=p['symbol'],price=11,previous_close=10,status='live') for p in account['positions']]
        return build_portfolio_analysis(account['positions'], {'quotes':quotes,'fx_rates':{'CNY':1,'USD':7}}, [], [], account=account)

    def test_net_reduces_cost_without_counting_cash_twice(self):
        before = self.snapshot()
        self.save()
        after = self.snapshot()
        self.assertAlmostEqual(after["summary"]["total_pnl_base"]-before["summary"]["total_pnl_base"],80)
        self.assertEqual(after["summary"]["net_assets_base"]-before["summary"]["net_assets_base"],80)
        self.assertEqual(after["positions"][0]["dividends"]["received_net_base"],80)
        self.assertAlmostEqual(after["positions"][0]["average_cost"],.998-80/100200)

    def test_empty_and_missing_fx_are_not_zero_or_partial_totals(self):
        self.assertIsNone(summarize([], lambda n,c:n)["received_net_base"])
        a = self.save(cash_action="record_only")
        b = self.save(id=str(uuid.uuid4()),currency="USD",cash_action="record_only",cost_fx_rate=7)
        self.assertIsNone(summarize([a,b],lambda n,c:n if c=="CNY" else None)["received_net_base"])

    def test_currency_rounding(self):
        r=self.save(gross_amount="100.015",tax=".005",fee=0)
        self.assertEqual(r["net_amount"],100.01)
        r=self.save(id=str(uuid.uuid4()),currency="KRW",gross_amount="100.5",tax=".1",fee=0,cash_action="record_only",cost_fx_rate=.005)
        self.assertEqual(r["net_amount"],101)

    def test_http_save_dashboard_delete_and_static_assets(self):
        state = AppState(self.path,start_asset_monitor=False)
        server = DashboardServer(("127.0.0.1",0),state)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f"http://127.0.0.1:{server.server_port}"
        def request(path,body=None,method=None):
            req=Request(base+path,data=json.dumps(body).encode() if body is not None else None,
                        headers={"Content-Type":"application/json","Origin":base},method=method)
            with urlopen(req,timeout=15) as response:
                return response.read()
        try:
            request('/api/portfolio/dividends',self.payload,'POST')
            dashboard=json.loads(request('/api/dashboard'))
            self.assertEqual(dashboard['portfolio']['dividends']['received_net_base'],80)
            self.assertEqual(dashboard['portfolio']['account']['cash'],130)
            with self.assertRaises(HTTPError) as error:
                request('/api/portfolio/dividends/'+self.payload['id'],{},'DELETE')
            self.assertEqual(error.exception.code,400)
            error.exception.close()
            request('/api/portfolio/dividends/'+self.payload['id'],{'confirmed':True},'DELETE')
            self.assertEqual(self.account()['cash'],50)
            for path in ('/portfolio_dividends.js','/portfolio_dividends.css'):
                self.assertGreater(len(request(path)),100)
        finally:
            server.shutdown();server.server_close();thread.join();state.shutdown()


if __name__ == '__main__':
    unittest.main()
