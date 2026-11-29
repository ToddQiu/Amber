import base64
import copy
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook

from quant_news_monitor.investment import import_plan, parse_payload, plans, save, validate_plan
from quant_news_monitor.research_ledger import ResearchLedger


def example():
    return dict(schema=1, id="test-plan", name="独立测试方案", currency="CNY", budget=10000, cash_target=1000,
        as_of="2026-10-14", source={}, archived=False,
        targets=[dict(key="CN:600000", market="CN", symbol="600000", name="测试标的", currency="CNY", amount=9000,
            category="测试", is_etf=False, reference_price=None, reference_date="", shock_pct=None)],
        funds={}, research=[], valuations=[], reviews=[], trades=[])


def trade(identifier, kind, **kw):
    return {**dict(id=identifier, date="2026-10-14", account="A", kind=kind, currency="CNY", target="CN:600000",
                fee=0, quantity=None, price=None, amount=None), **kw}


class InvestmentTests(unittest.TestCase):
    def test_budget_not_holdings(self):
        p=validate_plan(example())
        self.assertEqual(p["trades"], [])
        self.assertIsNone(p["targets"][0]["reference_price"])

    def test_budget_overallocation_rejected(self):
        p=example();p["cash_target"]=2000
        with self.assertRaises(ValueError): validate_plan(p)

    def test_quote_currency_cannot_be_relabelled(self):
        p=example();p['targets'][0].update(market='US',symbol='AAPL',key='US:AAPL')
        with self.assertRaisesRegex(ValueError, '单一交易币种'): validate_plan(p)
        p['currency']='USD';p['targets'][0]['currency']='USD'
        validate_plan(p)

    def test_nonfinite_rejected(self):
        for value in (True, float("nan"), float("inf"), -1):
            p=example();p["budget"]=value
            with self.subTest(value=value), self.assertRaises(ValueError): validate_plan(p)

    def test_cash_and_account_isolation(self):
        p=example();p["trades"]=[trade("cash","deposit",amount=1000),trade("buy","buy",quantity=10,price=10)]
        validate_plan(p)
        p["trades"].append(trade("sale","sell",quantity=10,price=12,account="B"))
        with self.assertRaises(ValueError): validate_plan(p)

    def test_no_oversell_or_unfunded_buy(self):
        for kind in ("sell","buy"):
            p=example();p["trades"]=[trade("x",kind,quantity=1,price=10)]
            with self.assertRaises(ValueError): validate_plan(p)

    def test_initial_dividend_close(self):
        p=example();p["trades"]=[trade("initial","initial",quantity=10,price=10),trade("div","dividend",amount=10),trade("sell","sell",quantity=10,price=12)]
        validate_plan(p)
        p["trades"].append(trade("div2","dividend",amount=10))
        with self.assertRaises(ValueError): validate_plan(p)

    def test_real_calendar_date(self):
        p=example();p["as_of"]="2026-02-30"
        with self.assertRaises(ValueError): validate_plan(p)

    def test_version_conflict_archive_and_restore(self):
        with TemporaryDirectory() as folder:
            ledger=ResearchLedger(Path(folder)/"research.db")
            p=example();save(ledger,{"plan":p,"base_version":0})
            with self.assertRaises(ValueError):save(ledger,{"plan":p,"base_version":0})
            p["archived"]=True;save(ledger,{"plan":p,"base_version":1})
            self.assertEqual(plans(ledger),[])
            p["archived"]=False;save(ledger,{"plan":p,"base_version":2})
            self.assertEqual(plans(ledger)[0]["version"],3)

    def test_import_idempotent_keeps_edits(self):
        with TemporaryDirectory() as folder:
            ledger=ResearchLedger(Path(folder)/"research.db")
            payload={"filename":"plan.json","data":base64.b64encode(json.dumps({"format":"stock-investment-plan","plan":example()}).encode()).decode()}
            first=import_plan(ledger,payload);first["plan"]["name"]="编辑后的方案"
            save(ledger,{"plan":first["plan"],"base_version":1})
            again=import_plan(ledger,payload)
            self.assertTrue(again["already_imported"])
            self.assertEqual(again["plan"]["name"],"编辑后的方案")

    def test_xlsm_data_only_no_fake_trades(self):
        book=Workbook();book.active.title="标的研究库"
        r=book.active;r.append(["名称","代码"])
        for i in range(8):
            values=[None]*27;values[0]="标的"+str(i);values[1]=f"{600000+i}.SH";values[4]="ETF";values[19]="2026-10-14";r.append(values)
        config=book.create_sheet("A股配置方案");config["D4"]=100000;config["G4"]="2026-10-14";config["G9"]=20000
        for i in range(8):
            config.cell(10+i,4,"标的"+str(i));config.cell(10+i,5,f"{600000+i}.SH");config.cell(10+i,7,10000)
        holdings=book.create_sheet("ETF持仓穿透");holdings.append(["ETF代码","ETF名称","证券代码","股票名称","上市市场","占ETF净值","报告期","预算","映射","实际","备注","来源"])
        holdings.append(["600000.SH","ETF测试","000001.SZ","成分测试","深圳",.1234,"2026-06-30",0,0,0,"","https://example.com/holdings"])
        data=io.BytesIO();book.save(data)
        p,warnings=parse_payload({"filename":"test.xlsm","data":base64.b64encode(data.getvalue()).decode()})
        self.assertEqual(p["funds"]["CN:600000"]["holdings"][0]["weight"],12.34)
        self.assertEqual(p["trades"],[])
        self.assertIsNone(p["targets"][0]["reference_price"])
        self.assertTrue(warnings)


if __name__ == "__main__": unittest.main()
