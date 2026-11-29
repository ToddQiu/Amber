from datetime import datetime, timedelta, timezone
import math
import unittest
from unittest.mock import patch

from quant_news_monitor import market_mood_offhours as off
from quant_news_monitor import market_mood as mood


class OffhoursTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.since = self.now - timedelta(hours=10)

    def crypto(self, change=0):
        return {"price":100 + change, "previous_close":100, "day_high":110, "day_low":90,
                "quote_time":self.now.isoformat(), "source":"Binance"}

    def news(self, title="Central bank raises interest rates", **extra):
        row = {"title":title, "summary":"", "published_at":(self.now-timedelta(hours=1)).isoformat(),
               "source":"CNBC", "url":"https://example.com/event", **extra}
        return {"articles":[row], "sources":["CNBC"], "fetched_at":self.now.isoformat()}

    def test_exchange_fallback_validates_time_and_identity(self):
        old = {"symbol":"BTCUSDT", "lastPrice":"100", "openPrice":"99", "highPrice":"110", "lowPrice":"90",
               "closeTime":(self.now-timedelta(minutes=3)).timestamp()*1000}
        good = {"code":"0", "data":[{"instType":"SPOT", "instId":"BTC-USDT", "last":"100", "open24h":"99",
               "high24h":"110", "low24h":"90", "ts":self.now.timestamp()*1000}]}
        with patch.object(off, "_request_json", side_effect=[old,good]):
            self.assertEqual(off.crypto_quote("BTC")["source"], "OKX")
        good["data"][0]["instId"]="ETH-USDT"
        with patch.object(off, "_request_json", side_effect=[old,good]):
            self.assertEqual(off.crypto_quote("BTC"), {})

    def test_recent_macro_news_has_conservative_direction(self):
        negative, articles, status = off.news_signal(self.news(), self.since, self.now)
        self.assertTrue(40 < negative < 50)
        self.assertIn("初步偏空", articles[0]["judgment"])
        positive = off.news_signal(self.news("央行宣布降准"), self.since, self.now)[0]
        self.assertTrue(50 < positive < 60)

    def test_denial_questions_and_old_news_do_not_push_direction(self):
        for title in ["央行否认降息", "美联储是否降息？", "去年央行宣布降息", "1元购？皖能电力买的啥"]:
            with self.subTest(title=title):
                self.assertIsNone(off.news_signal(self.news(title), self.since, self.now)[0])
        before = self.news(published_at=(self.since-timedelta(seconds=1)).isoformat())
        self.assertEqual(off.news_signal(before, self.since, self.now)[1], [])

    def test_news_deduplicates_caps_and_decays(self):
        news = self.news()
        news["articles"] *= 6
        score, selected, _ = off.news_signal(news, self.since, self.now)
        self.assertEqual(len(selected), 1)
        later = off.news_signal(news | {"fetched_at":(self.now+timedelta(hours=2)).isoformat()}, self.since, self.now+timedelta(hours=2))[0]
        self.assertTrue(score < later < 50)
        stale = news | {"fetched_at":(self.now-timedelta(minutes=16)).isoformat()}
        self.assertIsNone(off.news_signal(stale, self.since, self.now)[0])
        news["articles"] = [self.news(f"Central bank {i} raises interest rates as inflation accelerates in region {i}", url=f"https://example.com/{i}")["articles"][0] for i in range(10)]
        self.assertLessEqual(len(off.news_signal(news,self.since,self.now)[1]), 5)

    def test_repeated_macro_story_counts_once_and_expectations_are_discounted(self):
        titles = ["美联储宣布加息25个基点", "Fed raises interest rates", "美联储加息预期升温"]
        news = self.news(titles[0])
        news["articles"] = [self.news(title, url=f"https://example.com/{i}")["articles"][0] for i,title in enumerate(titles)]
        score, rows, _ = off.news_signal(news,self.since,self.now)
        self.assertEqual(len(rows),1)
        low = off.news_signal(self.news(titles[2]),self.since,self.now)[0]
        self.assertTrue(score < low < 50)

    def test_weighting_and_partial_coverage(self):
        data = off.calculate_offhours({"BTC":self.crypto(4), "ETH":self.crypto()}, self.news(), self.since, self.now)
        expected_crypto = 50 + 50 * (.7 * math.tanh(1) + .3 * .4)
        expected_news = off.news_signal(self.news(),self.since,self.now)[0]
        self.assertAlmostEqual(data["score"], round(.4*expected_crypto+.2*50+.4*expected_news,1))
        self.assertEqual([c["weight"] for c in data["components"]],[40,20,40])
        partial = off.calculate_offhours({"BTC":self.crypto(4), "ETH":self.crypto()}, {}, self.since, self.now)
        self.assertEqual(partial["coverage"],2)
        self.assertIn("仅加密参考",partial["basis"])
        self.assertIsNone(off.calculate_offhours({"BTC":self.crypto()}, {}, self.since,self.now)["score"])

    def test_stale_crypto_and_mode_switch(self):
        old = self.crypto() | {"quote_time":(self.now-timedelta(minutes=3)).isoformat()}
        self.assertIsNone(off.calculate_offhours({"BTC":old,"ETH":old},{},self.since,self.now)["score"])
        monitor=mood.MarketMood()
        monitor.pending=True
        monitor.calendar_ready=True
        monitor.crypto={"BTC":self.crypto(), "ETH":self.crypto()}
        with patch.object(mood,"closed_since",return_value=self.since):
            self.assertEqual(monitor.snapshot()["mode"],"offhours")
            self.assertIn("stock_reference",monitor.snapshot())
        with patch.object(mood,"closed_since",return_value=None):
            self.assertNotIn("stock_reference",monitor.snapshot())


if __name__ == "__main__":
    unittest.main()
