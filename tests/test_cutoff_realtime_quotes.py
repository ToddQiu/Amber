import io
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from quant_news_monitor.asset_monitor import _cnbc_live_asset, _uso_reference, _oil_perpetual_reference
from quant_news_monitor.briefing_front import cutoff_quote_section
from quant_news_monitor.index_references import evaluate_reference, fetch_index_reference
from quant_news_monitor.public_quotes import fetch_korean_quote


CUTOFF = datetime(2026, 11, 18, 3, 15, tzinfo=timezone.utc)


def test_cutoff_rejects_future_old_and_delayed_ticks_and_keeps_real_zero_change():
    def quote(seconds, **fields):
        return dict(price=100, quote_status="live", price_time=(CUTOFF + timedelta(seconds=seconds)).isoformat(),
                    source="fixture", **fields)

    assets = {"current_quotes": {"BTC": quote(-2, change_24h=0), "US5Y": quote(1),
                                 "GOLD": quote(-121), "OIL": quote(-1, delayed=True)}}
    ref = {"symbol":"SOXX", "label":"SOXX 半导体 ETF", "market_session":"overnight", "active":False}
    index = {"id":"sox", "symbol":"^SOX", "price":8888, "status":"closed", "name":"费城半导体指数",
             "market":"US", "session_state":"closed", "reference":ref}
    rows = {row["symbol"]:row for row in cutoff_quote_section(CUTOFF, assets, {"quotes":[index]}, {}, [])["rows"]}
    assert "+0.00%" in rows["BTC"]["detail"]
    assert "^SOX" not in rows
    assert all(rows[key]["status"] == "实时源缺失" and rows[key]["price"] is None
               for key in ("US5Y", "GOLD", "OIL", "SOXX"))


def test_oil_fund_reference_keeps_its_own_identity_and_time():
    quote = dict(symbol="USO",currency="USD",status="live",price_kind="market_quote",quote_time=CUTOFF.isoformat(),
                 price=106,change_pct=2,source="fixture",source_url="https://example.test/USO")
    with patch("quant_news_monitor.asset_monitor.utc_now",return_value=CUTOFF), patch(
        "quant_news_monitor.portfolio_monitor._fetch_position_quote",return_value=quote
    ):
        ref = _uso_reference(1)
        rows = {r["symbol"]:r for r in cutoff_quote_section(CUTOFF,{"oil_reference":ref},{},{},[])["rows"]}
        assert rows["OIL"]["price"] is None and rows["USO"]["price"] == 106
        assert "USD/份" in rows["USO"]["detail"]
        quote["status"] = "delayed"
        assert _uso_reference(1) is None
        quote.update(status="live",quote_time=(CUTOFF-timedelta(minutes=3)).isoformat())
        assert _uso_reference(1) is None


def test_cutoff_can_use_delayed_nymex_reference_with_original_time():
    stamp = (CUTOFF-timedelta(minutes=11)).isoformat()
    q = dict(key='OIL', price=82.3, quote_status='delayed', price_time=stamp, source='NYMEX', delayed=True)
    rows = cutoff_quote_section(CUTOFF, {'assets':[q]}, {}, {}, [])['rows']
    oil = next(r for r in rows if r['symbol'] == 'OIL')
    assert (oil['price'], oil['status'], oil['as_of']) == (82.3, '延迟参考', stamp)
    q['price_time'] = (CUTOFF+timedelta(seconds=1)).isoformat()
    rows = cutoff_quote_section(CUTOFF, {'assets':[q]}, {}, {}, [])['rows']
    assert next(r for r in rows if r['symbol'] == 'OIL')['price'] is None


@pytest.mark.parametrize("symbol,age,usable", [("xyz:CL",10,True),("xyz:BRENTOIL",1,False),
                                              ("xyz:CL",121,False),("xyz:CL",-1,False)])
def test_perpetual_reference_keeps_venue_trade_identity_and_age(symbol,age,usable):
    trades = [{"coin":symbol, "time":int((CUTOFF.timestamp()-age)*1000), "px":"81.25"}]
    contexts = [{"universe": [{"name":"xyz:BRENTOIL"}, {"name":"xyz:CL"}]},
                [{"prevDayPx":"85"}, {"prevDayPx":"80"}]]
    def response(request, **_):
        request_body = json.loads(request.data)
        if request_body == {"type":"recentTrades", "coin":"xyz:CL"}:
            return io.BytesIO(json.dumps(trades).encode())
        assert request_body == {"type":"metaAndAssetCtxs", "dex":"xyz"}
        return io.BytesIO(json.dumps(contexts).encode())
    with patch("quant_news_monitor.asset_monitor.utc_now",return_value=CUTOFF), patch(
        "urllib.request.urlopen",side_effect=response):
        ref = _oil_perpetual_reference(1)
    if not usable:
        assert ref is None
        return
    rows = cutoff_quote_section(CUTOFF,{"oil_reference":ref},{},{},[])["rows"]
    assert ref["change_24h"] == pytest.approx(1.5625)
    assert next(r for r in rows if r["symbol"] == "xyz:CL")["price"] == 81.25
    assert next(r for r in rows if r["symbol"] == "OIL")["price"] is None


def test_soxx_overnight_uses_its_own_trade_time_and_last_regular_close():
    tick = {"symbol":"SOXX", "currency":"USD", "quoteType":"ETF", "quoteSourceName":"BOATS Real Time Price", "regularMarketPrice":100,
            "regularMarketTime":CUTOFF.timestamp()-5*3600, "overnightMarketPrice":102,
            "overnightMarketTime":CUTOFF.timestamp()-5, "exchangeDataDelayedBy":15}
    with patch("quant_news_monitor.index_references._SESSION_QUOTES.fetch", return_value=tick):
        ref = fetch_index_reference("SOXX", 1, CUTOFF)
    closed = {"session_state":"closed"}
    assert evaluate_reference(closed, ref, CUTOFF)["active"]
    assert ref["change_pct"] == pytest.approx(2)
    assert not evaluate_reference(closed, ref, CUTOFF+timedelta(minutes=3))["active"]


def test_treasury_uses_yield_basis_points_and_wti_feed_declaring_delay_is_rejected():
    row = {"symbol":"US5Y", "type":"BOND", "exchange":"Tradeweb", "realTime":"true", "curmktstatus":"REG_MKT",
           "last_time":CUTOFF.isoformat(), "last":"4.899%", "previous_day_closing":"4.902%"}
    def response():
        return io.BytesIO(json.dumps({"FormattedQuoteResult":{"FormattedQuote":[row]}}).encode())
    with patch("quant_news_monitor.asset_monitor.utc_now", return_value=CUTOFF), patch(
        "quant_news_monitor.public_quotes.urlopen", side_effect=lambda *args, **kwargs:response()
    ):
        assert _cnbc_live_asset("US5Y", 1)["change_bps"] == pytest.approx(-.3)
        row["last_time"] = (CUTOFF-timedelta(minutes=10)).isoformat()
        assert _cnbc_live_asset("US5Y", 1) is None
        row.update(symbol="@CL.1", realTime="false", type="DERIVATIVE", exchange="New York Mercantile Exchange")
        with pytest.raises(ValueError):
            _cnbc_live_asset("OIL", 1)


def test_korea_at_1959_seoul_prefers_trading_venue_over_krx_close():
    now = datetime.fromisoformat("2026-11-18T19:59:00+09:00")
    row = {"itemCode":"005930", "stockExchangeType":{"code":"KS", "delayTime":0}, "marketStatus":"CLOSE",
           "localTradedAt":"2026-11-18T15:30:00+09:00", "closePrice":"84,000", "compareToPreviousClosePrice":"100",
           "overMarketPriceInfo":{"tradingSessionType":"AFTER_MARKET", "overMarketStatus":"OPEN", "overPrice":"84,500",
                                  "compareToPreviousClosePrice":"600", "localTradedAt":"2026-11-18T19:58:59+09:00"}}
    with patch("quant_news_monitor.public_quotes.urlopen", return_value=io.BytesIO(json.dumps({"datas":[row]}).encode())):
        result = fetch_korean_quote("005930.KS", 1, now=now)
    assert (result["status"], result["price"], result["quote_time"]) == ("live", 84500, row["overMarketPriceInfo"]["localTradedAt"])
