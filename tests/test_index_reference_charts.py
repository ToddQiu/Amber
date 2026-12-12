from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from quant_news_monitor.portfolio_chart import chart_session_status, fetch_portfolio_chart, resample_intraday_chart


def minute_payload(symbol, kind):
    stamps = [int(datetime.fromisoformat(t).timestamp()) for t in
              ("2026-11-06T16:01:00-05:00", "2026-11-06T16:02:00-05:00")]
    return {"chart": {"result": [{
        "meta": {"symbol": symbol, "instrumentType": kind, "currency": "USD",
                 "exchangeTimezoneName": "America/New_York", "dataGranularity": "1m",
                 "previousClose": 100, "chartPreviousClose": 90},
        "timestamp": stamps,
        "indicators": {"quote": [{"open": [104, 105], "high": [107, 107],
                                  "low": [103, 104], "close": [105, 106], "volume": [10, 20]}]},
    }]}}


@pytest.mark.parametrize("code,wrong_code", [("000688", "000001"), ("000001", "000688")])
def test_cn_indices_use_fresh_code_validated_feed_without_waiting_for_delayed_yahoo(code, wrong_code):
    payload = {"rc": 0, "data": {"code": code, "market": 1,
               "klines": ["2026-11-09 10:30,100,102,103,99,100"]}}
    with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload) as request:
        chart = fetch_portfolio_chart("CN", code + ".SS", mode="intraday")
    assert request.call_count == 1
    assert "eastmoney.com" in request.call_args.args[0]
    assert chart["symbol"] == code + ".SS" and chart["instrument_type"] == "INDEX"
    assert chart["unit"] == "points"
    assert [chart["candles"][0][k] for k in ("open", "high", "low", "close")] == [100, 103, 99, 102]
    assert chart["stats"]["baseline_label"] == "较区间起点"
    payload["data"]["code"] = wrong_code
    with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
        with pytest.raises(RuntimeError, match="主体"):
            fetch_portfolio_chart("CN", code + ".SS", mode="intraday")


def test_nq_chart_keeps_future_identity_units_and_its_own_previous_close():
    with patch("quant_news_monitor.portfolio_chart._request_json", return_value=minute_payload("NQ=F", "FUTURE")):
        chart = fetch_portfolio_chart("US", "NQ=F", mode="intraday")
    assert chart["instrument_type"] == "FUTURE" and chart["unit"] == "points"
    assert not chart["extended_hours"]
    assert chart["stats"]["change_pct"] == 6
    assert chart["stats"]["baseline_label"] == "较来源前收"
    assert "延迟10分钟" in chart["note"]


def test_future_hour_candles_do_not_restart_at_equity_open():
    payload = minute_payload("NQ=F", "FUTURE")
    result = payload["chart"]["result"][0]
    result["timestamp"] = [int(datetime.fromisoformat(t).timestamp()) for t in
                           ("2026-11-06T09:15:00-05:00", "2026-11-06T09:45:00-05:00")]
    with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
        chart = fetch_portfolio_chart("US", "NQ=F", mode="intraday")
    aggregated = resample_intraday_chart(chart, "US", "60m")
    assert len(aggregated["candles"]) == 1
    assert aggregated["candles"][0]["timestamp"] == int(datetime.fromisoformat("2026-11-06T09:00:00-05:00").timestamp())


@pytest.mark.parametrize("moment, expected", [
    ("2026-11-08T18:01:00-05:00", "unknown"),  # Sunday Globex open
    ("2026-11-09T02:00:00-05:00", "unknown"),
    ("2026-11-09T17:30:00-05:00", "closed"),
    ("2026-11-06T17:00:00-05:00", "closed"),
    ("2026-11-07T12:00:00-05:00", "closed"),
    ("2026-03-08T18:01:00-04:00", "unknown"),  # DST Sunday
])
def test_nq_uses_future_session_not_equity_hours(moment, expected):
    assert chart_session_status("US", "NQ=F", {"stats": {"latest_timestamp": 1}},
                                now=datetime.fromisoformat(moment)) == expected


def test_soxx_chart_extended_change_uses_latest_regular_close():
    payload = minute_payload("SOXX", "ETF")
    meta = payload["chart"]["result"][0]["meta"]
    stamp = lambda t: int(datetime.fromisoformat(t).timestamp())
    meta.update(regularMarketPrice=104, regularMarketTime=stamp("2026-11-06T16:00:00-05:00"),
                currentTradingPeriod={
                    "regular": {"start": stamp("2026-11-06T09:30:00-05:00"), "end": stamp("2026-11-06T16:00:00-05:00")},
                    "post": {"start": stamp("2026-11-06T16:00:00-05:00"), "end": stamp("2026-11-06T20:00:00-05:00")}})
    with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload), patch(
        "quant_news_monitor.us_sessions.utc_now",
        return_value=datetime.fromisoformat("2026-11-06T16:05:00-05:00").astimezone(timezone.utc),
    ):
        chart = fetch_portfolio_chart("US", "SOXX", mode="intraday")
    assert chart["stats"]["previous_close"] == 104
    assert chart["stats"]["change_pct"] == round((106 / 104 - 1) * 100, 4)
    assert chart["stats"]["baseline_label"] == "较常规收盘"


@pytest.mark.parametrize("symbol, wrong_kind", [("SOXX", "EQUITY"), ("NQ=F", "INDEX")])
def test_reference_charts_reject_mislabeled_instruments(symbol, wrong_kind):
    with patch("quant_news_monitor.portfolio_chart._request_json", return_value=minute_payload(symbol, wrong_kind)):
        with pytest.raises(RuntimeError, match="品种类型"):
            fetch_portfolio_chart("US", symbol, mode="intraday")


def cfd_line_payload():
    return {"result": {"status": {"code": 0}, "data": {"minLine_1d": [
        ["2026-11-09", "27000", "cme", "", "07:00", "27010", "0", "0", "27005", "2026-11-09 07:00:00"],
        ["07:01", "27020", "0", "0", "27010", "2026-11-09 07:01:00"],
        ["07:02", "NaN", "0", "0", "27010", "2026-11-09 07:02:00"],
        ["07:03", "99999", "0", "0", "27010", "2099-11-09 07:03:00"],
    ]}}}


def test_cfd_chart_uses_its_own_price_samples_and_does_not_invent_ohlc_or_volume():
    with patch("quant_news_monitor.portfolio_chart._request_json", return_value=cfd_line_payload()) as request:
        result = fetch_portfolio_chart("US", "NQ.CFD", mode="intraday")
    assert request.call_count == 1 and "sina.com.cn" in request.call_args.args[0]
    assert result["kind"] == "price_line" and result["instrument_type"] == "CFD"
    assert result["symbol"] == "NQ.CFD" and result["unit"] == "points"
    assert len(result["candles"]) == 2
    assert all(not {"open", "high", "low", "volume"}.intersection(p) for p in result["candles"])
    assert result["candles"][0]["datetime"] == "2026-11-08T23:00:00+00:00"
    assert result["stats"]["previous_close"] == 27000
    assert result["stats"]["change_pct"] == pytest.approx((27020 / 27000 - 1) * 100)
    assert result["stats"]["high"] == 27020
    with pytest.raises(ValueError, match="分时采样"):
        resample_intraday_chart(result, "US", "5m")


@pytest.mark.parametrize("mode, period", [("daily", "1m"), ("weekly", "1y"), ("intraday", "5d")])
def test_cfd_unsupported_windows_do_not_silently_load_real_futures(mode, period):
    with patch("quant_news_monitor.portfolio_chart._request_json") as request:
        with pytest.raises(ValueError, match="CFD"):
            fetch_portfolio_chart("US", "NQ.CFD", period, mode=mode)
    request.assert_not_called()


def test_cfd_line_survives_chart_cache_without_becoming_candles():
    from threading import RLock
    from unittest.mock import Mock
    from quant_news_monitor.webapp import AppState
    with patch("quant_news_monitor.portfolio_chart._request_json", return_value=cfd_line_payload()):
        data = fetch_portfolio_chart("US", "NQ.CFD", mode="intraday")
    key = ["US", "NQ.CFD", "intraday", "1d"]
    state = AppState.__new__(AppState)
    state._chart_cache, state._lock = {}, RLock()
    state.snapshot_store = Mock()
    state.snapshot_store.load.return_value = {"entries": [{"key": key, "data": data}]}
    state._restore_chart_cache()
    assert tuple(key) in state._chart_cache
    with patch("quant_news_monitor.webapp.build_technical_analysis") as technical:
        response = state._chart_response(data, "US", "NQ.CFD")
    technical.assert_not_called()
    assert response["kind"] == "price_line" and response["candles"] == data["candles"]
