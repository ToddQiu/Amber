"""Daily P&L uses the selected portfolio's ledger and actual market sessions."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from quant_news_monitor.portfolio_daily import daily_pnl, extra_targets
from quant_news_monitor.portfolio_research import PortfolioResearch
from quant_news_monitor.research_ledger import ResearchLedger

NOW = datetime(2026, 12, 8, 22, tzinfo=timezone.utc)
STOCK = dict(market="US", symbol="AAPL", currency="USD", name="Apple")
HISTORY = {"US:AAPL": {"currency": "USD", "points": [
    {"time": "2026-12-" + day, "close": close, "adjusted_close": 200}
    for day, close in [("01", 100), ("02", 102), ("03", 97), ("04", 97), ("07", 104), ("08", 108)]
]}}


def buy(day, qty, price, **overrides):
    return {**STOCK, "trade_date": "2026-12-" + day, "action": "buy", "quantity": qty,
            "gross_amount": qty*price, "origin": "opening", "fee": 1, **overrides}


def series(book, history=HISTORY, now=NOW, **kwargs):
    result = daily_pnl(book, history, 2026, {"USD": 7, "HKD": .9}, now=now, **kwargs)
    return {d["date"][-2:]: d for d in result["days"]}


def test_replay_fees_sales_closed_positions_and_paid_dividend_without_double_counting():
    book = {"base_currency": "USD", "positions": [], "trades": [
        buy("01", 10, 99), buy("02", 5, 101, origin="adjust"),
        buy("03", 4, 100, action="sell", origin="adjust", extra_buy_fee=2),
        buy("04", 8, 900, origin="manual"),
        buy("07", 11, 105, action="sell", origin="adjust", closed=True)],
        "dividends": [{**STOCK, "payment_date": "2026-12-04", "net_amount": 5, "status": "received"},
                      {**STOCK, "payment_date": "2026-12-04", "net_amount": 90, "status": "expected"}]}
    assert "US:AAPL" in extra_targets(book, 2026)[1]
    rows = series(book)
    assert [rows[key]["amount"] for key in ["01","02","03","04","07"]] == [9,24,-66,5,87]
    assert rows["02"]["rate"] == pytest.approx(2400/1505)
    assert rows["05"]["state"] == "closed"
    assert "08" not in rows


def test_statement_currency_is_not_the_trading_currency_and_no_preimport_profit():
    pos = dict(market="HK", symbol="0700.HK", currency="HKD", quantity=200)
    book = {"positions": [pos], "position_imports": [
        {**pos, "currency": "CNY", "recorded_at": "2026-12-01T13:00:00+00:00", "action":"initial"}]}
    prices = {"HK:0700.HK": dict(HISTORY["US:AAPL"],currency="HKD")}
    rows = series(book, prices)
    assert "01" not in rows
    assert rows["02"]["amount"] == 360
    assert rows["02"]["rate"] == pytest.approx(2)
    assert rows["04"]["amount"] == 0
    assert rows["05"]["state"] == "closed"


def test_only_reconciled_cycles_count_and_no_current_units_backfilled():
    book = {"positions": [{**STOCK, "quantity": 2, "cycle_id":"active"}], "trades": [
        buy("01", 3, 99, cycle_id="old"),
        buy("02", 3, 102, cycle_id="old", action="sell", origin="adjust", closed=True),
        buy("03", 2, 96, cycle_id="removed"), buy("03", 2, 96, cycle_id="active")]}
    rows = series(book)
    assert rows["01"]["amount"] == 14
    assert rows["03"]["amount"] == 7
    book["positions"][0]["quantity"] = 3
    assert series(book) == {}
    assert series(book, simulate=True)["02"]["amount"] == 42


def test_no_substitute_for_missing_close_and_no_partial_rate_or_intraday_bar():
    book = {"positions": [{**STOCK, "quantity": 2}], "trades": [buy("01", 2, 99)]}
    history = {"US:AAPL": dict(HISTORY["US:AAPL"],points=HISTORY["US:AAPL"]["points"][1:])}
    rows = series(book, history, NOW.replace(hour=16))
    for key in ("01", "02"):
        assert rows[key]["amount"] is None and rows[key]["rate"] is None
        assert rows[key]["state"] == "partial"
    assert rows["03"]["amount"] == -70
    assert rows["08"]["state"] == "pending"
    assert series(book, {"US:AAPL": dict(HISTORY["US:AAPL"], splits=["2026-12-02"])})["02"]["amount"] is None


def test_repo_uses_principal_only_and_holiday_is_not_a_zero_return():
    repo = dict(market="CN", symbol="204007.SS", currency="CNY", quantity=500)
    book = {"positions": [repo], "position_imports": [
        {**repo, "recorded_at":"2026-09-30T12:00:00+00:00","action":"initial"}]}
    rows = daily_pnl(book, {}, 2026, {}, now=NOW)["days"]
    assert rows[0] == {"state":"closed", "date":"2026-10-01"}
    assert rows[-2]["state"] == "ok" and rows[-2]["amount"] == 0


def test_different_book_and_year_cannot_reuse_old_rows(tmp_path):
    book = {"positions":[{**STOCK,"quantity":10}],"trades":[buy("01",10,99)]}
    ident = "a"*32
    app = SimpleNamespace(research_ledger=ResearchLedger(tmp_path/"daily.db"),
        config_store=SimpleNamespace(read=lambda: {"portfolio":book,"portfolios":[{"id":ident,"positions":[]}]}),
        portfolio_monitor=SimpleNamespace(snapshot=lambda _: {"fx_rates":{"USD":7}}))
    with patch.object(PortfolioResearch, "ensure_analysis", return_value=False):
        research = PortfolioResearch(app)
        research.performance = {"year":2026, "histories":HISTORY}
        assert research.daily_snapshot(2025)["days"] == []
        assert PortfolioResearch(app, ident).daily_snapshot(2026)["days"] == []


def test_private_settlement_closed_cycles_and_missing_fills(tmp_path):
    ident = "a"*32
    def row(day, units, price, kind="交易过户", symbol="600001.SS"):
        return dict(date=day, symbol=symbol, name=symbol, units=units, price=price,
                    side=("买入" if units > 0 else "卖出") if kind == "交易过户" else None, kind=kind)

    statement = {"portfolio_id": ident, "rows": [
        row("2025-12-31", 10, 10), row("2025-12-31", 10, 0, "份额分拆"),
        row("2026-01-05", 10, 0, "权益登记"), row("2026-01-05", -10, .2, "权益挂牌"),
        row("2026-01-05", 10, None, symbol="000001.SZ"),
        row("2026-01-06", -20, 6), row("2026-01-07", -10, None, symbol="000001.SZ")],
        "closes":{"2025-12-31":{"600001.SS":11},
                  "2026-01-05":{"600001.SS":5.8,"000001.SZ":10},
                  "2026-01-06":{"000001.SZ":11}}}
    private = tmp_path / "daily-settlements"
    private.mkdir()
    (private / (ident + ".json")).write_text(json.dumps(statement), encoding="utf-8")
    book = {"id": ident, "positions": [], "trades": []}
    app = SimpleNamespace(research_ledger=ResearchLedger(tmp_path/"research.db"),
        config_store=SimpleNamespace(read=lambda: {"portfolio":{},"portfolios":[book]}),
        portfolio_monitor=SimpleNamespace(snapshot=lambda _: {"fx_rates":{}}))
    with patch.object(PortfolioResearch, "ensure_analysis", return_value=False):
        research = PortfolioResearch(app, ident)
        assert PortfolioResearch(app).daily_snapshot(2026)["days"] == []
        assert research.daily_snapshot(2026, simulate=True)["days"] == []
        assert research.daily_snapshot(2025)["days"][-1]["amount"] == 10
        packet = research.daily_snapshot(2026)
        days = {d["date"]:d for d in packet["days"]}
        assert days["2026-01-05"]["amount"] == 6
        assert days["2026-01-05"]["state"] == "partial"
        assert days["2026-01-05"]["rate"] is None
        assert days["2026-01-06"]["amount"] == 14
        assert days["2026-01-06"]["rate"] == pytest.approx(1400/216)
        assert days["2026-01-07"]["amount"] is None
        assert book == {"id":ident, "positions":[], "trades":[]}
        assert "rows" not in packet and "closes" not in packet


def test_shenzhen_midpoint_is_scoped_and_keeps_voucher_prices():
    def fill(date, quantity, price=None, symbol="000001.SZ"):
        return dict(date=date, symbol=symbol, name=symbol, units=quantity, price=price,
                    side="买入" if quantity > 0 else "卖出", kind="交易过户")

    first, last = "2026-01-05", "2026-01-06"
    bar = {"low": 9.01, "high": 10}
    statement = {"rows": [fill(first, 100), fill(first, 10, 10), fill(first, -20),
                          fill(last, -90, 11)],
                 "closes": {first: {"000001.SZ": 9.8}},
                 "sz_ranges": {first: {"000001.SZ": bar}, last: {"000001.SZ": bar}}}
    result = daily_pnl({}, {}, 2026, {}, now=NOW, statement=statement)
    buy_day, sale_day = result["days"]
    assert buy_day["amount"] == pytest.approx(90 * 9.8 - 80 * 9.505 - 100)
    assert buy_day["rate"] == pytest.approx(100 * buy_day["amount"] / 1050.5)
    assert sale_day["amount"] == 108
    assert "2 笔深市" in result["notes"][-1]
    assert statement["rows"][0]["price"] is None
    assert daily_pnl({}, {}, 2026, {}, now=NOW, statement=statement, simulate=True)["days"] == []
    for invalid in ({}, {"low": 11, "high": 10}, {"low": 0, "high": 10}):
        statement["sz_ranges"][first]["000001.SZ"] = invalid
        day = daily_pnl({}, {}, 2026, {}, now=NOW, statement=statement)["days"][0]
        assert day["state"] == "partial" and day["rate"] is None


def test_broker_overlay_replaces_only_matched_ids_and_hands_back_inventory():
    book = {"base_currency": "CNY", "positions": [{**STOCK, "quantity": 12}],
            "trades": [buy("01", 10, 90, id="covered"), buy("02", 1, 100, id="unique"),
                       buy("03", 1, 92, id="later")]}
    statement = {"rows": [{"kind":"权益登记", "side":None}], "brokers": {
        "through":"2026-12-02", "superseded":["covered"],
        "names":{"US:AAPL":"Apple", "HK:0700.HK":"Tencent"},
        "days":{"2026-12-02":{"parts":{"US:AAPL":12, "HK:0700.HK":-10},
                              "basis":{"USD":1000, "HKD":100}, "traded":True, "gaps":[]}}}}
    days = series(book, statement=statement)
    assert "01" not in days
    assert days["02"]["parts"] == {"US:AAPL":91, "HK:0700.HK":-9}
    assert days["02"]["rate"] == pytest.approx(8200 / 7790)
    assert days["03"]["amount"] == (-5 * 11 + 5 - 1) * 7
    assert series(book, statement=statement, simulate=True) == series(book, simulate=True)
    statement["brokers"]["days"]["2026-12-02"]["gaps"].append("未配平")
    assert series(book, statement=statement)["02"]["rate"] is None
    assert len(book["trades"]) == 3


def test_us_trade_recorded_after_beijing_midnight_keeps_market_session_without_rewriting():
    sale = buy("05", 10, 105, origin="adjust", action="sell", closed=True,
               recorded_at="2026-12-04T16:30:00+00:00")
    book = {"base_currency":"USD", "positions":[], "trades":[buy("01",10,100),sale]}
    from quant_news_monitor.portfolio_account import session_trades
    groups = session_trades(book, datetime.fromisoformat("2026-12-04T17:00:00+00:00"))
    assert ("US", "AAPL") in groups
    assert series(book)["04"]["parts"]["US:AAPL"] == 79
    assert sale["trade_date"] == "2026-12-05"
    sale["trade_date"] = "2026-12-03"
    assert series(book)["03"]["parts"]["US:AAPL"] == 29


BUG = dict(market="US", symbol="BUG", currency="USD", name="Global X Cybersecurity ETF")
BUG_HISTORY = {"US:BUG": {"currency": "USD", "points": [
    {"time": "2026-12-01", "close": 50}, {"time": "2026-12-02", "close": 51},
    {"time": "2026-12-03", "close": 49}, {"time": "2026-12-04", "close": 52},
    {"time": "2026-12-07", "close": 53}, {"time": "2026-12-08", "close": 54}]}}


def bug_buy(day, qty, price, **overrides):
    return {**BUG, "trade_date": "2026-12-" + day, "action": "buy", "quantity": qty,
            "gross_amount": qty * price, "origin": "opening", "fee": 1, **overrides}


def test_excluded_bug_without_opening_record_names_reason_and_amounts():
    book = {"base_currency": "USD", "positions": [{**BUG, "quantity": 100}],
            "trades": [bug_buy("01", 40, 50)]}
    result = daily_pnl(book, BUG_HISTORY, 2026, {"USD": 7}, now=NOW)
    assert result["excluded"] == [{"key": "US:BUG", "name": "Global X Cybersecurity ETF",
                                   "reason": "no_opening_record",
                                   "detail": "期初数量 0 股，本年还原 40 股，当前持仓 100 股；当前市值约 5,400.00 USD"}]
    assert any("缺期初记录，未计入 Global X Cybersecurity ETF" in note for note in result["notes"])
    assert not any("US:BUG" in day.get("parts", {}) for day in result["days"])


def test_excluded_bug_with_opening_record_reports_quantity_mismatch():
    book = {"base_currency": "USD", "positions": [{**BUG, "quantity": 50}],
            "position_imports": [{**BUG, "recorded_at": "2025-12-30T12:00:00+00:00",
                                  "action": "initial", "quantity": 100}],
            "trades": [bug_buy("01", 10, 50)]}
    result = daily_pnl(book, BUG_HISTORY, 2026, {"USD": 7}, now=NOW)
    assert [item["reason"] for item in result["excluded"]] == ["quantity_mismatch"]
    assert "期初 100 股，还原 110 股，当前持仓 50 股" in result["excluded"][0]["detail"]
    assert any("数量不符，未计入 Global X Cybersecurity ETF" in note for note in result["notes"])


def test_excluded_bug_with_wrong_trade_currency_reports_invalid_flow():
    book = {"base_currency": "USD", "positions": [{**BUG, "quantity": 100}],
            "trades": [bug_buy("01", 100, 50, currency="CNY")]}
    result = daily_pnl(book, BUG_HISTORY, 2026, {"USD": 7}, now=NOW)
    assert [item["reason"] for item in result["excluded"]] == ["invalid_flow"]
    assert "流水币种与市场币种不符" in result["excluded"][0]["detail"]


def test_excluded_bug_when_us_calendar_unavailable():
    from quant_news_monitor.market_sessions import CalendarUnavailable
    book = {"base_currency": "USD", "positions": [{**BUG, "quantity": 100}],
            "trades": [bug_buy("01", 100, 50)]}
    with patch("quant_news_monitor.portfolio_daily._sessions",
               side_effect=CalendarUnavailable("no calendar")):
        result = daily_pnl(book, BUG_HISTORY, 2026, {"USD": 7}, now=NOW)
    assert [item["reason"] for item in result["excluded"]] == ["calendar_unavailable"]
    assert any("日历不可用，未计入 Global X Cybersecurity ETF" in note for note in result["notes"])


def test_verified_cutoff_wins_after_exit_and_does_not_double_count_unique_buys():
    book = {"base_currency": "USD", "positions": [], "trades": [
        buy("01", 10, 99, id="old"), buy("01", 10, 99, id="other"),
        buy("02", 2, 100, id="unique"), buy("04", 12, 101, id="exit", action="sell"),
    ]}
    statement = {"rows": [{"kind": "权益登记", "side": None}], "brokers": {
        "through": "2026-12-02", "superseded": ["old", "other"],
        "stock_month_reconciliation": {"through": "2026-12-02", "closing": {"US:AAPL": 12}},
        "names": {}, "estimate_notes": ["价格估算"],
        "days": {"2026-12-02": {"parts": {"US:AAPL": 20}, "basis": {"USD": 1000},
                                "traded": True, "gaps": []}}}}
    result = daily_pnl(book, HISTORY, 2026, {}, now=NOW, statement=statement)
    assert not result["excluded"] and "价格估算" in result["notes"]
    days = {d["date"][-2:]: d for d in result["days"]}
    assert days["02"]["amount"] == 23
    assert days["03"]["amount"] == -60
    assert days["04"]["amount"] == 47
    assert "07" not in days
    statement["brokers"]["stock_month_reconciliation"]["through"] = "2026-11-30"
    assert daily_pnl(book, HISTORY, 2026, {}, now=NOW, statement=statement)["excluded"]
