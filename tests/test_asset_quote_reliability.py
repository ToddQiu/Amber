import io
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from quant_news_monitor.asset_monitor import (
    AssetMarketData, PriceBar, _fetch_gold_market_data, _fetch_btc_market_data, _read_json, _cnbc_live_asset,
)
from quant_news_monitor.news_transport import NewsHttpClient


class AssetQuoteReliabilityTests(unittest.TestCase):
    def test_gold_public_quote_is_shared_for_30_seconds_without_rewriting_time(self):
        stamp = datetime.now(timezone.utc).isoformat()
        payload = {"price": 3500, "updatedAt": stamp}
        clock = [0]
        response = io.BytesIO(json.dumps(payload).encode())
        response.headers = {}
        with patch("urllib.request.urlopen", return_value=response) as fetch:
            client = NewsHttpClient(clock=lambda: clock[0])
            with patch("quant_news_monitor.asset_monitor.news_http", client):
                a = _read_json("https://api.gold-api.com/price/XAU", {}, 5)
                clock[0] = 29
                b = _read_json("https://api.gold-api.com/price/XAU", {}, 5)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(a, b)
            self.assertEqual(b["updatedAt"], stamp)

    def test_gold_keeps_valid_spot_when_history_refresh_fails(self):
        now = datetime.now(timezone.utc)
        bars = tuple(PriceBar(int(now.timestamp())-i*300, 3500,3500,3500,3500,0) for i in range(25,0,-1))
        previous = AssetMarketData(key="GOLD",symbol="XAU-USD",name="黄金",subtitle="XAU / USD 现货",
            price=3500,currency="USD",price_time=now-timedelta(minutes=1),change_24h=0,
            high_24h=3500,low_24h=3500,volume_24h=0,source="Gold API 即时现货",source_url="https://gold-api.com/",delayed=False,bars=bars)
        with patch("quant_news_monitor.asset_monitor._read_json",side_effect=[
            {"price":3535,"updatedAt":now.isoformat()}, TimeoutError("history")]):
            current = _fetch_gold_market_data(5,previous)
        self.assertEqual(current.price,3535)
        self.assertEqual(current.price_time,now)
        self.assertAlmostEqual(current.change_24h,1)
        self.assertEqual(current.bars[-1].close,3535)

    def test_old_spot_is_not_resurrected_by_good_history(self):
        with patch("quant_news_monitor.asset_monitor._cnbc_live_asset",return_value=None), patch("quant_news_monitor.asset_monitor._read_json",return_value={
            "price":3500,"updatedAt":(datetime.now(timezone.utc)-timedelta(minutes=4)).isoformat()}):
            with self.assertRaisesRegex(ValueError,"过期"):
                _fetch_gold_market_data(5)

    def test_gold_backup_requires_same_instrument_currency_and_recent_quote(self):
        now = datetime.now(timezone.utc)
        row = {"symbol":"XAU=", "exchange":"Exchange", "type":"INDEX", "realTime":"true",
               "curmktstatus":"REG_MKT", "currencyCode":"USD", "last":"3,535", "previous_day_closing":"3,500",
               "last_time":now.isoformat()}
        with patch("quant_news_monitor.public_quotes.cnbc_quote",return_value=row):
            quote = _cnbc_live_asset("GOLD",5)
            self.assertAlmostEqual(quote["change_pct"],1)
            self.assertEqual(quote["unit"],"USD/盎司")
            self.assertEqual(quote["price_time"],now.isoformat())
            row['last_time']=(now-timedelta(minutes=3)).isoformat()
            self.assertIsNone(_cnbc_live_asset("GOLD",5))
            row.update(last_time=now.isoformat(),currencyCode="EUR")
            self.assertIsNone(_cnbc_live_asset("GOLD",5))

    def test_gold_failed_or_stalled_feed_uses_fresh_spot_backup_and_keeps_provenance(self):
        now = datetime.now(timezone.utc)
        bars = tuple(PriceBar(int(now.timestamp())-i*300, 3500,3500,3500,3500,0) for i in range(25,0,-1))
        previous = AssetMarketData(key="GOLD",symbol="XAU-USD",name="黄金",subtitle="XAU / USD 现货",
            price=3500,currency="USD",price_time=now-timedelta(minutes=1),change_24h=0,
            high_24h=3500,low_24h=3500,volume_24h=0,source="Gold API 即时现货",source_url="https://gold-api.com/",delayed=False,bars=bars)
        tick={"price":3535,"price_time":now.isoformat(),"source":"CNBC / Exchange","source_url":"https://www.cnbc.com/quotes/XAU="}
        for primary in (TimeoutError(), {"price":3500,"updatedAt":(now-timedelta(seconds=121)).isoformat()},
                        {"price":3500,"updatedAt":now.isoformat(),"symbol":"XAG"}):
            with self.subTest(primary=primary), patch("quant_news_monitor.asset_monitor._read_json",side_effect=[primary]), patch(
                    "quant_news_monitor.asset_monitor._cnbc_live_asset",return_value=tick):
                current = _fetch_gold_market_data(5,previous,refresh_history=False)
                self.assertEqual(current.price,3535)
                self.assertEqual(current.price_time,now)
                self.assertEqual(current.source,tick['source'])

    def test_bitcoin_ticker_survives_candle_timeout(self):
        now = datetime.now(timezone.utc)
        bars = tuple(PriceBar(int(now.timestamp())-i*300, 50000,50000,50000,50000,0) for i in range(25,0,-1))
        previous = AssetMarketData(key="BTC",symbol="BTC-USD",name="Bitcoin",subtitle="BTC / USD",
            price=50000,currency="USD",price_time=now-timedelta(minutes=1),change_24h=0,
            high_24h=50000,low_24h=50000,volume_24h=0,source="Coinbase Exchange",source_url="",delayed=False,bars=bars)
        with patch("quant_news_monitor.asset_monitor._read_json", side_effect=[
                {"price":"50001", "time":now.isoformat()}, TimeoutError("candles")]):
            quote = _fetch_btc_market_data(5,previous)
        self.assertEqual((quote.price,quote.price_time,quote.bars[-1].close), (50001,now,50001))

    def test_subsecond_clock_skew_waits_for_the_actual_trade_time(self):
        from quant_news_monitor.asset_quotes import _trade_age
        now = datetime.now(timezone.utc)
        stamp = now + timedelta(milliseconds=175)
        with patch("quant_news_monitor.asset_monitor.utc_now", side_effect=[now, stamp, now, now]), \
                patch("quant_news_monitor.asset_quotes.time.sleep") as wait:
            self.assertEqual(_trade_age(stamp), 0)
            # A clock that did not catch up still yields an ineligible future timestamp.
            self.assertLess(_trade_age(stamp), 0)
            self.assertEqual(wait.call_count, 2)
            wait.assert_called_with(0.175)
