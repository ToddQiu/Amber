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
