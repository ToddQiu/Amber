import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from quant_news_monitor.social_sentiment import analyze_opinion, build_social_dashboard, opinion_text
from quant_news_monitor.stock_mentions import social_stock_text
from quant_news_monitor.models import WatchItem, utc_now
from quant_news_monitor.public_discussions import PublicDiscussionClient
from test_social_sentiment import WATCHES, post
from test_public_discussions import Response


class OpinionEvidenceTests(unittest.TestCase):
    def test_explicit_actions_valuations_and_expectations(self):
        samples = {
            "$MU bought more shares after earnings": ("看多", "买入意向"),
            "I increased my position in Micron shares": ("看多", "仓位增加"),
            "Micron stock seems very cheap": ("看多", "估值判断"),
            "Micron shares will outperform": ("看多", "上涨预期"),
            "美光股票估值太贵": ("看空", "估值判断"),
            "$MU sold my shares": ("看空", "卖出意向"),
            "$MU I am short": ("看空", "仓位减少"),
            "I reduced my position in $MU": ("看空", "仓位减少"),
            "$MU I expect the stock will fall": ("看空", "下跌预期"),
        }
        for text, (label, kind) in samples.items():
            with self.subTest(text=text):
                analysis = analyze_opinion(social_stock_text(text, WATCHES[0]))
                self.assertEqual(analysis["label"], label)
                self.assertIn(kind, [s["kind"] for s in analysis["signals"]])
                self.assertTrue(all(s["evidence"] in text and s["excerpt"] in text for s in analysis["signals"]))

    def test_non_views_never_become_opinions(self):
        for text in ("$MU earnings rose 30%", "$MU long term roadmap", "$MU short interest rose",
                     "$MU I am still holding", "$MU not bullish", "$MU not very cheap", "$MU 不看空",
                     "$MU should I buy?", "美光股票能买吗？", "If $MU falls I will buy", "$MU used to be undervalued",
                     "$MU bought shares last year", "$MU analysts rate the stock buy", '$MU someone said "bullish"',
                     "$MU I don't think the stock is undervalued", "$MU I didn't buy", "$MU the company announced buying shares",
                     "$MU I buy the phones", "$MU guaranteed profit buy now", "$MU 我该买入吗",
                     "I bought puts on $MU", "I sold $MU calls", "I bought to cover $MU short", "$MU 买入期权对冲"):
            with self.subTest(text=text):
                self.assertEqual(analyze_opinion(text)["label"], "未表态")

    def test_question_marks_survive_attribution_and_hn_filter(self):
        for platform in ("x", "hackernews"):
            raw = {"origin": "web", "platform": platform, "text": "Is Micron stock undervalued?"}
            text = social_stock_text(opinion_text(raw), WATCHES[0])
            self.assertIn("?", text)
            self.assertEqual(analyze_opinion(text)["label"], "未表态")

    def test_ambiguous_and_mixed_views_remain_hidden(self):
        result = build_social_dashboard([post(1, "$MU bullish and bearish"), post(2, "$MU not bullish")], [], WATCHES)
        self.assertEqual(result["summary"]["post_count"], 0)

    def test_new_actions_do_not_leak_across_companies(self):
        text = "Added amazon over last 2 years & accumulated more of meta in recent fall. Still holding alphabet.. I think hyperscalers + meta will be winners of ai boom"
        for watch in (WatchItem("US", "AMZN", "Amazon", ""), WatchItem("US", "GOOG", "Alphabet", "")):
            self.assertEqual(analyze_opinion(social_stock_text(text, watch))["label"], "未表态")

    def test_explicit_sentences_can_follow_a_question(self):
        result = analyze_opinion("Is $MU undervalued? I bought $MU shares.")
        self.assertEqual(result["label"], "看多")
        self.assertEqual(len(result["signals"]), 1)

    def test_option_hedge_does_not_override_explicit_view(self):
        self.assertEqual(analyze_opinion("$MU bearish and I bought puts")["label"], "看空")
        self.assertNotIn("技术走势", analyze_opinion("$MU bullish because demand supports valuation")["signals"][0]["drivers"])


class OpinionQualityTests(unittest.TestCase):
    def stock(self, posts, now):
        return build_social_dashboard(posts, [], WATCHES, now=now)["stocks"][0]

    def test_one_loud_author_is_not_corroboration_or_burst(self):
        now = utc_now()
        items = [post(i, f"$MU bullish on earnings {i}", age=.25, author="same", now=now) for i in range(30)]
        signal = self.stock(items, now)["signal"]
        self.assertEqual(signal["level"], 0)
        self.assertFalse(signal["burst"])
        self.assertEqual(signal["author_concentration_pct"], 100)
        self.assertIn("观点集中于单个账号", signal["risks"])
        self.assertIsNone(signal["hour_change_pct"])
        self.assertEqual(len(signal["reasons"]["bullish"]), 3)
        self.assertEqual(signal["reasons"]["bearish"], [])
        self.assertIn("业绩", signal["reasons"]["bullish"][0]["drivers"])

    def test_heat_caps_repeated_posts_by_same_account(self):
        now = utc_now()
        few = [post(i, f"$MU bullish {i}", author="same", now=now) for i in range(3)]
        many = [post(i, f"$MU bullish {i}", author="same", now=now) for i in range(30)]
        other = [post(100+i, f"$NVDA bullish {i}", now=now) for i in range(6)]
        a = next(r for r in build_social_dashboard(few+other, [], WATCHES, now=now)["stocks"] if r["symbol"] == "MU")
        b = next(r for r in build_social_dashboard(many+other, [], WATCHES, now=now)["stocks"] if r["symbol"] == "MU")
        self.assertEqual(a["heat"], b["heat"])

    def test_multiple_sources_and_hourly_baseline(self):
        now = utc_now()
        items = [post(i, f"$MU bullish {i}", age=.2, platform="x" if i % 2 else "threads", now=now) for i in range(10)]
        items += [post(100+i, f"$MU bearish {i}", age=1.5, now=now) for i in range(4)]
        signal = self.stock(items, now)["signal"]
        self.assertEqual(signal["level"], 2)
        self.assertEqual(signal["recent_hour"], 10)
        self.assertEqual(signal["previous_hour"], 4)
        self.assertEqual(signal["hour_change_pct"], 150)
        self.assertTrue(signal["burst"])
        self.assertTrue(signal["reasons"]["bearish"])

    def test_no_sample_or_short_window_never_implies_zero_previous_hour(self):
        now = utc_now()
        stock = build_social_dashboard([], [], WATCHES, now=now, hours=1)["stocks"][0]
        self.assertEqual(stock["signal"]["label"], "无有效观点")
        self.assertIsNone(stock["signal"]["previous_hour"])
        self.assertIsNone(stock["signal"]["hour_change_pct"])


class ExactSearchTests(unittest.TestCase):
    def test_live_queries_disable_fuzzy_title_and_prefix_matches(self):
        requests = []
        def opener(request, timeout):
            requests.append(request)
            return Response(b'{"hits": []}')
        with TemporaryDirectory() as root:
            client = PublicDiscussionClient(Path(root)/"cache.db", opener=opener)
            client.fetch("hackernews", queries=["stock"], interval=60, now=utc_now())
        params = parse_qs(urlsplit(requests[0].full_url).query)
        self.assertEqual(params["typoTolerance"], ["false"])
        self.assertEqual(params["queryType"], ["prefixNone"])
        self.assertEqual(params["restrictSearchableAttributes"], ["comment_text"])


if __name__ == "__main__":
    unittest.main()
