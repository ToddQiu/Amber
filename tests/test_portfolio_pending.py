from io import BytesIO
from unittest.mock import patch

import pytest
from openpyxl import load_workbook

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_book import get_portfolio
from quant_news_monitor.portfolio_export import build_workbook
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from quant_news_monitor.portfolio_workspace import holding_metadata
from test_portfolio_export import STAMP, snapshot, table_rows
from test_webapp import make_config


def test_pending_stays_out_of_valuation_and_becomes_actual_only_after_build(tmp_path):
    store = ConfigStore(make_config(tmp_path))
    other = store.save_portfolio("另一组合")["id"]
    item = {"market": "US", "symbol": "AAPL", "name": "Apple", "analysis": "长期研究", "reason": "原加入理由"}
    store.save_stock_whitelist(item)
    pending = {"market": "US", "symbol": "AAPL", "action": "add"}
    store.save_pending_position(pending)
    store.save_pending_position({**pending, "portfolio_id": other})
    assert len(store.save_pending_position(pending)["items"]) == 1
    with pytest.raises(ValueError, match="待建仓"):
        store.delete_portfolio(other)
    raw = store.read()
    account = get_portfolio(raw)
    assert build_portfolio_analysis([], snapshot(), [], [], account=account)["summary"]["position_count"] == 0
    _, content = build_workbook(account, snapshot(), raw["stock_whitelist"], portfolio_id="default", captured_at=STAMP)
    book = load_workbook(BytesIO(content))
    pending_row, = table_rows(book["组合持仓"])
    assert pending_row["持仓状态"].value == "待建仓"
    assert pending_row["现价"].value == 120
    for key in ("持股数量", "持仓成本", "持仓市值", "仓位占比", "持仓天数"):
        assert pending_row[key].value is None
    assert table_rows(book["标的白名单"])[0]["当前组合关联"].value == "待建仓"

    store.save_stock_whitelist({**item, "action": "update", "reason": "后来修改的理由"})
    identity = {"market": "US", "symbol": "AAPL", "name": "Apple", "currency": "USD", "asset_type": "stock"}
    with patch("quant_news_monitor.security_master.resolve", return_value=identity):
        held = store.add_position({"market": "US", "symbol": "AAPL", "quantity": 2, "average_cost": 10,
                                   "plan": {"opened_date": "2026-11-01"}})
    assert held["plan"]["buy_reason"] == item["reason"]
    assert holding_metadata(held, "default", STAMP) == {
        "holding_id": "default:US:AAPL", "holding_status": "已建仓", "holding_days": 8,
    }
    saved = store.read()
    assert get_portfolio(saved)["pending_positions"] == []
    assert len(get_portfolio(saved, other)["pending_positions"]) == 1
    assert len(saved["stock_whitelist"]) == 1
    with pytest.raises(ValueError, match="已在当前组合持仓中"):
        store.save_pending_position(pending)
    store.save_pending_position({**pending, "action": "remove", "portfolio_id": other})
    assert get_portfolio(store.read(), other)["pending_positions"] == []
