import unittest
import xml.etree.ElementTree as ET

from quant_news_monitor.models import WatchItem
from quant_news_monitor.sources import (
    _google_locale,
    _matches_watch,
    _parse_entry,
    _with_url_publisher,
    _yahoo_symbol,
)


class SourceTests(unittest.TestCase):
    def test_yahoo_symbols_match_each_market(self) -> None:
        cases = [
            (WatchItem("US", "BRK.B", "Berkshire", ""), "BRK-B"),
            (WatchItem("HK", "07747.HK", "Samsung 2x", ""), "07747.HK"),
            (WatchItem("CN", "000001", "Ping An Bank", ""), "000001.SZ"),
            (WatchItem("CN", "601179", "China XD", ""), "601179.SS"),
            (WatchItem("KR", "000660", "SK hynix", ""), "000660.KS"),
            (WatchItem("KR", "005930.KS", "Samsung", ""), "005930.KS"),
        ]
        for watch, expected in cases:
            with self.subTest(symbol=watch.symbol):
                self.assertEqual(_yahoo_symbol(watch), expected)

    def test_korean_google_news_locale(self) -> None:
        self.assertEqual(
            _google_locale("KR"),
            {"hl": "ko", "gl": "KR", "ceid": "KR:ko"},
        )

    def test_rss_entry_keeps_direct_publisher_url(self) -> None:
        entry = ET.fromstring(
            """
            <item>
              <title>Company raises guidance</title>
              <description><![CDATA[<p>Revenue was above expectations.</p>]]></description>
              <source>Reuters</source>
              <link>https://www.reuters.com/markets/example-article/</link>
              <pubDate>Sun, 23 Aug 2026 10:00:00 GMT</pubDate>
            </item>
            """
        )
        parsed = _parse_entry(entry, "rss")
        self.assertEqual(parsed["source"], "Reuters")
        self.assertEqual(
            parsed["url"],
            "https://www.reuters.com/markets/example-article/",
        )
        self.assertEqual(parsed["summary"], "Revenue was above expectations.")

    def test_generic_feed_item_is_not_attached_to_unrelated_stock(self) -> None:
        watch = WatchItem(
            "US",
            "AAPL",
            "Apple Inc.",
            "Apple",
            ("AAPL", "Apple Inc.", "Apple"),
        )
        unrelated = {
            "title": "Nvidia raises prices",
            "summary": "The chipmaker cited strong demand.",
        }
        related = {
            "title": "Apple raises iPhone production target",
            "summary": "Suppliers received updated forecasts.",
        }
        self.assertFalse(_matches_watch(unrelated, watch))
        self.assertTrue(_matches_watch(related, watch))

    def test_missing_source_name_uses_article_domain(self) -> None:
        raw = {
            "source": "yahoo-finance-rss",
            "url": "https://www.fool.com/investing/example/",
        }
        normalized = _with_url_publisher(raw, "yahoo-finance-rss")
        self.assertEqual(normalized["source"], "fool.com")


if __name__ == "__main__":
    unittest.main()
