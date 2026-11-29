from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from quant_news_monitor.briefing_market_detail import build_market_detail
from quant_news_monitor.market_sessions import Session


UTC = timezone.utc
DAY = date(2026, 11, 11)
OPEN = datetime(2026, 11, 11, 1, 30, tzinfo=UTC)
CLOSE = datetime(2026, 11, 11, 7, tzinfo=UTC)
CUTOFF = CLOSE + timedelta(hours=3)
SESSION = Session("CN", DAY, OPEN, CLOSE, "test")
PREVIOUS = Session("CN", DAY - timedelta(days=1), OPEN - timedelta(days=1), CLOSE - timedelta(days=1), "test")
MONITOR = SimpleNamespace(now=lambda: CUTOFF)


def source_fixture(url, params=None, *, payload=None):
    if "/stock/get" in url:
        return {"rc": 0, "data": {"f57": params["secid"].split(".")[1], "f47": 432_000, "f48": 123_000_000,
                                  "f86": int((CLOSE + timedelta(minutes=1)).timestamp())}}
    if "/fflow/" in url:
        exchange, code = params["secid"].split(".")
        return {"rc": 0, "data": {"code": code, "market": int(exchange), "klines": [
            "2026-11-10,900000000,0,0,100000000,800000000", "2026-11-11,60000000,0,0,-10000000,70000000",
            "2026-11-12,800000000,0,0,700000000,100000000"]}}
    if "/clist/" in url:
        return {"rc": 0, "data": {"total": 40, "diff": [{"f12": "BK1234" if params["po"] else "BK4321",
            "f14": "行业甲" if params["po"] else "行业乙", "f3": 1.4 if params["po"] else -2.5,
            "f124": int((CLOSE + timedelta(minutes=1)).timestamp())}]}}
    assert "/china/scan" in url and payload["sort"]["sortBy"] == "Value.Traded"
    return {"data": [{"s": f"SSE:{code}", "d": [code, name, "制造", "SSE", "stock", change, 800_000,
                        int(OPEN.timestamp()), "delayed_streaming_900", "CNY"]}
                     for code, name, change in (("600001", "个股甲", 1.1), ("600002", "个股乙", 6.2), ("600003", "个股丙", -0.2))]}


def test_verified_activity_and_ranks_are_frozen_to_matching_market_session():
    result = build_market_detail(MONITOR, {}, {"CN": (SESSION, PREVIOUS)}, fetch=source_fixture)
    sh, sz, *_ = result["activity"]
    assert sh["session_date"] == sz["session_date"] == "2026-11-11"
    assert sh["turnover"] == 123_000_000 and sh["volume_unit"] == "手"
    assert sh["main_net_flow"] == 60_000_000 and "大单" in sh["flow_note"]
    assert "沪市 +0.60 亿元" in result["analysis"][0]["text"]
    assert "较前一交易日净额变化为沪市 -8.40 亿元" in result["analysis"][0]["text"]
    assert [(row["name"], row["rank"]) for row in result["sectors"]] == [("行业甲", 1), ("行业乙", 40)]
    assert [row["symbol"] for row in result["leaders"]] == ["600002", "600001"]
    assert all("3 只股票样本" in row["basis"] for row in result["leaders"])


def test_unsettled_future_or_wrong_session_fields_are_left_unavailable():
    def bad_fetch(url, params=None, *, payload=None):
        result = source_fixture(url, params, payload=payload)
        if "/stock/get" in url:
            result["data"]["f86"] = int((CUTOFF + timedelta(minutes=1)).timestamp())
        if "/fflow/" in url:
            result["data"]["klines"] = ["2026-11-11,30000000,0,0,-10000000,70000000"]
        if "/clist/" in url:
            result["data"]["diff"][0]["f124"] = int((CLOSE - timedelta(hours=1)).timestamp())
        if "/scan" in url:
            for row in result["data"]:
                row["d"][7] = int((OPEN - timedelta(days=1)).timestamp())
        return result

    result = build_market_detail(MONITOR, {}, {"CN": (SESSION, None)}, fetch=bad_fetch)
    assert result["activity"][0]["turnover"] is None
    assert result["activity"][0]["main_net_flow"] is None
    assert not result["leaders"] and not result["sectors"]


def test_injected_quote_adapter_can_build_without_network():
    report = {"quotes": [{"market": "CN", "role": "index", "symbol": "000001.SS", "session_date": DAY.isoformat(),
                          "status": "ready", "volume": 300, "previous_volume": 200, "source": "test"}],
              "front_page": {"markets": [{"market": "CN", "symbol": "000001.SS", "ref": "Q1"}]}}
    result = build_market_detail(MONITOR, report, {"CN": (SESSION, None)})
    row = result["activity"][0]
    assert row["volume"] == 300 and row["volume_change_pct"] == 50
    assert row["main_net_flow"] is None and row["turnover"] is None
    assert result["analysis"][0]["refs"] == ["Q1"] and "+50.00%" in result["analysis"][0]["text"]
