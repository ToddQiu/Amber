import copy
from datetime import date, datetime, timezone
from io import BytesIO
import json
import threading
from types import SimpleNamespace
import unittest
from urllib.error import HTTPError
from urllib.parse import unquote
from urllib.request import urlopen
from unittest.mock import Mock, patch

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries

from quant_news_monitor.portfolio_export import (
    HOLDING_HEADERS, MIME_TYPE, TRADE_HEADERS, WHITELIST_HEADERS, build_workbook,
)
from quant_news_monitor.webapp import AppState, DashboardServer


STAMP = datetime(2026, 11, 9, 8, 0, tzinfo=timezone.utc)
BOOK = "a" * 32


def position(symbol="AAPL", **values):
    return {"market": "US", "symbol": symbol, "name": "测试公司", "currency": "USD",
            "quantity": 2, "average_cost": 100, "asset_type": "stock", "identity_source": "test",
            "plan": {"opened_date": "2026-11-01", "buy_reason": "已验证需求", "entry_analysis": "跟踪现金流",
                     "usage": "长期核心", "currency": "USD", "valuation_low": 90, "valuation_high": 130,
                     "valuation_basis": "自填合理估值", "valuation_as_of": "2026-11-01"}, **values}


def snapshot():
    return {"status": "live", "updated_at": STAMP.isoformat(), "source": "fixture",
        "fx_rates": {"CNY": 1, "USD": 7, "HKD": .9}, "fx_valid": True, "fx_details": {},
        "quotes": [{"symbol": "AAPL", "currency": "USD", "price": 120, "previous_close": 120, "change_pct": 0,
            "status": "closed", "quote_time": "2026-11-06T21:00:00+00:00", "source": "Test quotes", "market_session": "closed",
            "source_url": "https://example.test/quotes/AAPL"}], "errors": []}


def trade(**values):
    return {"id": "trade-one", "market": "US", "symbol": "AAPL", "name": "测试公司", "currency": "USD",
        "action": "sell", "quantity": 1, "average_cost": 100, "execution_price": 110, "gross_amount": 110,
        "cost_amount": 100, "fee": 0, "extra_buy_fee": 0, "net_pnl": 10, "fee_complete": True,
        "trade_date": "2026-11-06", "recorded_at": "2026-11-07T01:02:03+00:00", "closed": False,
        "exit_analysis": "估值已反映预期", "sell_reason": "执行减仓", **values}


def account(**values):
    return {"name": "港币组合", "base_currency": "HKD", "positions": [position()], "trades": [trade()], **values}


def table_rows(sheet):
    table = next(iter(sheet.tables.values()))
    _, _, width, last = range_boundaries(table.ref)
    headers = [sheet.cell(1, i).value for i in range(1, width + 1)]
    return [dict(zip(headers, [sheet.cell(r, i) for i in range(1, width + 1)])) for r in range(2, last + 1)]


def metadata(sheet, key):
    return next(sheet.cell(cell.row, 4).value for cell in sheet["A"] if cell.value == key)


class PortfolioExportTests(unittest.TestCase):
    def test_cash_snapshot_keeps_original_balances_and_converted_total(self):
        _, book = self.export(account(cash_balances={'CNY':900,'USD':100,'HKD':200}))
        sheet = book['组合持仓']
        self.assertEqual(metadata(sheet,'库存现金原币（CNY）'),900)
        self.assertEqual(metadata(sheet,'库存现金原币（USD）'),100)
        self.assertEqual(metadata(sheet,'库存现金原币（HKD）'),200)
        self.assertAlmostEqual(metadata(sheet,'现金（计价币）'),900/.9+100*7/.9+200)

    def setUp(self):
        self.identity = patch("quant_news_monitor.security_master.cached_identity", return_value=None)
        self.identity.start()
        self.addCleanup(self.identity.stop)
        self.export_identity = patch("quant_news_monitor.portfolio_export.cached_identity", return_value=None)
        self.export_identity.start()
        self.addCleanup(self.export_identity.stop)

    def export(self, current=None, market=None, whitelist=None, **kwargs):
        name, content = build_workbook(current if current is not None else account(),
            market if market is not None else snapshot(), whitelist or [], portfolio_id=BOOK, captured_at=STAMP, **kwargs)
        return name, load_workbook(BytesIO(content))

    def test_template_structure_and_native_types_include_zero_without_formulas(self):
        name, book = self.export()
        self.assertEqual(book.sheetnames, ["标的白名单", "组合持仓", "交易记录", "例会管理", "打新与执行"])
        self.assertEqual(book.active.title, "组合持仓")
        self.assertEqual(name, "STock-港币组合-复盘-20261109-160000.xlsx")
        for title, headers, frozen in [("组合持仓", HOLDING_HEADERS, "F2"), ("标的白名单", WHITELIST_HEADERS, "B2"), ("交易记录", TRADE_HEADERS, "D2")]:
            sheet = book[title]
            self.assertEqual([sheet.cell(1, i).value for i in range(1, len(headers) + 1)], headers)
            self.assertEqual(sheet.freeze_panes, frozen)
            self.assertEqual(sheet["A1"].font.name, "楷体")
            self.assertEqual(sheet["A1"].font.sz, 14)
        row = table_rows(book["组合持仓"])[0]
        self.assertEqual(row["现价"].value, 120)
        self.assertEqual(row["涨跌幅"].value, 0)
        self.assertEqual(row["当日盈亏估算（计价币）"].value, 0)
        self.assertEqual(row["仓位占比"].value, 1)
        self.assertEqual(row["仓位占比"].number_format, "0.00%;[Green]-0.00%;0.00%")
        self.assertAlmostEqual(row["持仓市值（计价币）"].value, 240 * 7 / .9)
        self.assertEqual(row["报价时间（北京时间）"].value, datetime(2026, 11, 7, 5))
        self.assertEqual(row["导出时间（北京时间）"].value, datetime(2026, 11, 9, 16))
        self.assertEqual(row["建仓日期"].value.date(), date(2026, 11, 1))
        self.assertEqual(row["持仓天数"].value, 8)
        self.assertEqual(row["浮动盈亏"].font.color.rgb, "00C62828")
        self.assertEqual(row["账户名称"].value, None)
        self.assertEqual(row["清仓后总收益率"].value, None)
        self.assertEqual(table_rows(book["例会管理"]), [])
        self.assertEqual(book["打新与执行"]["B8"].value, "沪市")
        for address in ("C5", "C8", "D8", "E8", "F8", "G8", "H8", "G9"):
            self.assertIsNone(book["打新与执行"][address].value)
        self.assertFalse(any(cell.data_type == "f" for sheet in book for row in sheet for cell in row))

    def test_missing_quotes_fx_and_restored_cache_remain_explicit(self):
        market = snapshot()
        market.update(status="stale", restored_from_cache=True, fx_rates={"CNY": 1}, fx_valid=False)
        market["quotes"][0]["status"] = "stale"
        market["quotes"][0]["price"] = 90
        _, book = self.export(account(positions=[position(), position("MSFT", plan={})]), market)
        rows = table_rows(book["组合持仓"])
        self.assertEqual(rows[0]["现价"].value, 90)
        self.assertEqual(rows[0]["浮动盈亏"].value, -20)
        self.assertEqual(rows[0]["浮动盈亏"].font.color.rgb, "0018804B")
        for row in rows:
            self.assertIsNone(row["持仓市值（计价币）"].value)
            self.assertIsNone(row["仓位占比"].value)
            self.assertIsNone(row["当日盈亏估算（计价币）"].value)
            self.assertIn("不可确认", row["估值可用性"].value)
        self.assertIsNone(rows[1]["现价"].value)
        self.assertIsNone(rows[1]["建仓日期"].value)
        self.assertIn("上次启动缓存", metadata(book["组合持仓"], "缓存状态"))
        self.assertIsNone(metadata(book["交易记录"], "已实现净盈亏（计价币）"))
        self.assertEqual(metadata(book["交易记录"], "汇率折算完整性"), "缺失汇率")

    def test_user_text_is_literal_and_long_urls_are_not_truncated(self):
        bad = '=HYPERLINK("https://example.test", "name")'
        current = account(name="组合/安全测试", positions=[position(name=bad, plan={"buy_reason": "=1+1", "entry_analysis": "@SUM(1,1)", "sector": "#REF!"})])
        market = snapshot()
        market["quotes"][0]["source_url"] += "?note=" + "x" * 4000
        name, book = self.export(current, market)
        row = table_rows(book["组合持仓"])[0]
        for header, expected in [("标的名称", bad), ("配置理由", "=1+1"), ("买入分析", "@SUM(1,1)"), ("行业", "#REF!")]:
            self.assertEqual(row[header].value, expected)
            self.assertEqual(row[header].data_type, "s")
        self.assertEqual(row["来源链接"].value, market["quotes"][0]["source_url"])
        self.assertNotIn("/", name)

    def test_small_reference_exchange_rates_keep_visible_precision(self):
        market = snapshot()
        market["fx_rates"]["KRW"] = .00512345
        market["status"] = "ready"
        _, book = self.export(market=market)
        sheet = book["组合持仓"]
        label = next(cell for cell in sheet["A"] if cell.value == "参考汇率：1 KRW 折 CNY")
        cell = sheet.cell(label.row, 4)
        self.assertEqual(cell.value, .00512345)
        self.assertEqual(cell.number_format, "0.00000000")
        self.assertEqual(metadata(sheet, "缓存状态"), "已采集")

    def test_archived_return_and_dividends_export_without_current_valuation(self):
        first = trade(id="first", action="buy", origin="opening", cycle_id="first", trade_date="2026-11-01",
                      opened_date="2026-11-01", execution_price=100, gross_amount=100, cost_amount=None, fee=1, net_pnl=None)
        last = trade(id="last", cycle_id="first", closed=True, cost_amount=101, fee=2, net_pnl=7)
        dividend = {"id":"dividend-1", "market":"US", "symbol":"AAPL", "name":"测试公司", "currency":"USD",
                    "status":"received", "payment_date":"2026-11-05", "gross_amount":20, "tax":1, "fee":1, "net_amount":18}
        _, book = self.export(account(positions=[], trades=[first, last], dividends=[dividend]))
        holdings = table_rows(book["组合持仓"])
        self.assertEqual(len(holdings), 1)
        self.assertEqual(holdings[0]["持仓状态"].value, "已清仓")
        self.assertAlmostEqual(holdings[0]["清仓后总收益率"].value, 7/101, places=9)
        self.assertEqual(holdings[0]["持仓天数"].value, 5)
        self.assertIsNone(holdings[0]["持仓市值"].value)
        self.assertEqual(metadata(book["组合持仓"], "组合市值（计价币）"), 0)
        rows = table_rows(book["交易记录"])
        self.assertEqual([row["交易类型"].value for row in rows], ["建仓", "清仓", "股息到账"])
        self.assertEqual([row["资金变动"].value for row in rows], [-101, 108, 18])
        self.assertIsNone(rows[-1]["实现盈亏"].value)

    def test_global_whitelist_links_only_current_positions_and_keeps_unavailable_fields_blank(self):
        whites = [{"market": "US", "symbol": symbol, "name": symbol, "analysis": "分析 " + symbol,
                   "reason": "原因 " + symbol, "created_at": "2026-11-01T02:00:00+00:00"} for symbol in ("AAPL", "MSFT")]
        peers = [{"target": "US:AAPL", "pe": {"value": 0, "basis": "TTM", "as_of": "2026-11-01"}, "source": "fixture"}]
        _, book = self.export(whitelist=whites, peers=peers)
        rows = table_rows(book["标的白名单"])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["当前组合关联"].value, "已持仓")
        self.assertEqual(rows[0]["当前 PE"].value, 0)
        self.assertEqual(rows[0]["PE 资料时间"].value.date(), date(2026, 11, 1))
        self.assertEqual(rows[0]["标的用法"].value, "长期核心")
        self.assertEqual(rows[1]["当前组合关联"].value, "未持仓")
        self.assertEqual(rows[1]["分析&行动"].value, "分析 MSFT")
        self.assertEqual(rows[1]["加入理由"].value, "原因 MSFT")
        self.assertIsNone(rows[1]["现价"].value)
        self.assertIsNone(rows[0]["目标价"].value)
        self.assertIn("全局股票池", metadata(book["标的白名单"], "白名单范围"))

    def test_whitelist_cached_quote_is_not_labelled_live_and_market_mismatch_is_ignored(self):
        whites = [{"market": "US", "symbol": "MSFT", "name": "Microsoft", "analysis": "分析", "reason": "理由"}]
        market = snapshot()
        market.update(restored_from_cache=True)
        market["quotes"] = [{**market["quotes"][0], "market": "US", "symbol": "MSFT", "status": "live"},
                            {**market["quotes"][0], "market": "HK", "symbol": "MSFT", "price": 999}]
        _, book = self.export(market=market, whitelist=whites)
        row = table_rows(book["标的白名单"])[0]
        self.assertEqual(row["现价"].value, 120)
        self.assertEqual(row["报价状态"].value, "历史缓存/待确认")
        market["quotes"].pop(0)
        _, book = self.export(market=market, whitelist=whites)
        self.assertIsNone(table_rows(book["标的白名单"])[0]["现价"].value)

    def test_trade_net_profit_and_fee_unknown_are_distinct_from_zero(self):
        _, book = self.export(account(trades=[trade(), trade(id="unknown", fee=None, net_pnl=None, fee_complete=False)]))
        rows = table_rows(book["交易记录"])
        self.assertEqual(rows[0]["税费"].value, 0)
        self.assertEqual(rows[0]["实现盈亏"].value, 10)
        self.assertEqual(rows[0]["资金变动"].value, 110)
        self.assertIsNone(rows[0]["交易时间"].value)
        self.assertEqual(rows[0]["登记时间（北京时间）"].value, datetime(2026, 11, 7, 9, 2, 3))
        self.assertEqual(rows[0]["卖出理由"].value, "执行减仓")
        self.assertIsNone(rows[1]["税费"].value)
        self.assertIsNone(rows[1]["实现盈亏"].value)
        self.assertIsNone(rows[1]["资金变动"].value)
        self.assertIsNone(metadata(book["交易记录"], "已实现净盈亏（计价币）"))
        self.assertEqual(metadata(book["交易记录"], "待补齐卖出记录数"), 1)


class PortfolioExportHTTPTests(unittest.TestCase):
    def setUp(self):
        self.raw = {"portfolio": account(name="默认组合"), "portfolios": [{"id": BOOK, **account(name="另一组合", positions=[], trades=[])}],
                    "stock_whitelist": [{"market": "US", "symbol": "MSFT", "name": "Microsoft", "analysis": "全局", "reason": "理由"}]}
        self.state = AppState.__new__(AppState)
        self.state.config_store = Mock(read=Mock(side_effect=lambda: copy.deepcopy(self.raw)))
        self.state.portfolio_monitor = Mock(snapshot=Mock(side_effect=lambda identifier: snapshot()))
        self.state._lock = threading.RLock()
        self.state._portfolio_researches = {}
        self.state.research_ledger = Mock(inputs=Mock(return_value={"items": []}), position_cards=Mock(return_value=[]))
        self.server = DashboardServer(("127.0.0.1", 0), self.state)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def get(self, query):
        try:
            response = urlopen(f"http://127.0.0.1:{self.server.server_port}/api/portfolio/export.xlsx?{query}", timeout=10)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.headers, response.read()

    def test_selected_book_isolation_single_snapshot_read_and_binary_contract(self):
        before = copy.deepcopy(self.raw)
        with patch("quant_news_monitor.portfolio_export.cached_identity", return_value=None):
            status, headers, body = self.get("portfolio_id=" + BOOK)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], MIME_TYPE)
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("attachment;", headers["Content-Disposition"])
        self.assertIn("另一组合", unquote(headers["Content-Disposition"]))
        self.state.config_store.read.assert_called_once_with()
        self.state.portfolio_monitor.snapshot.assert_called_once_with(BOOK)
        self.state.portfolio_monitor.trigger_refresh.assert_not_called()
        self.state.config_store.write.assert_not_called()
        self.assertEqual(self.raw, before)
        book = load_workbook(BytesIO(body))
        self.assertEqual(table_rows(book["组合持仓"]), [])
        self.assertEqual(table_rows(book["交易记录"]), [])
        self.assertEqual(len(table_rows(book["标的白名单"])), 1)
        self.assertEqual(metadata(book["组合持仓"], "组合名称"), "另一组合")
        self.assertTrue(all(call.args[0].endswith(":" + BOOK) for call in self.state.research_ledger.inputs.call_args_list))

    def test_unknown_book_is_json_error_before_snapshot(self):
        status, headers, content = self.get("portfolio_id=" + "b" * 32)
        self.assertEqual(status, 400)
        self.assertIn("application/json", headers["Content-Type"])
        self.assertIn("组合不存在", json.loads(content)["error"])
        self.state.portfolio_monitor.snapshot.assert_not_called()


if __name__ == "__main__":
    unittest.main()
