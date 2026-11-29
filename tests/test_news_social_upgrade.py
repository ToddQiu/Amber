import hashlib
import json
import sqlite3
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.config import load_config
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.models import WatchItem, iso_utc, utc_now
from quant_news_monitor.news_translation import MODEL_VERSION, NewsTranslator, needs_translation, translation_is_safe, is_chinese_headline
from quant_news_monitor.public_discussions import parse_hackernews, hackernews_queries, PublicDiscussionClient, WebSourceError
from quant_news_monitor.social_discovery import SocialDiscoveryCatalog, parse_directory
from quant_news_monitor.social_sentiment import SocialSentimentMonitor, normalize_post, opinion_text
from quant_news_monitor.webapp import AppState
from quant_news_monitor.stock_mentions import matches_stock, social_stock_text
from quant_news_monitor.storage import NewsStore
from test_webapp import make_config
from test_public_discussions import Response


DIRECTORY = b"Symbol|Security Name|Test Issue|ETF\nNVDA|NVIDIA Corporation - Common Stock|N|N\nMU|Micron Technology, Inc. - Common Stock|N|N\nTEST|Test Corp|Y|N\nQQQ|Example Fund|N|Y\n"


class TranslationTests(unittest.TestCase):
    def test_packaged_tokenizers_use_bytes_for_unicode_resource_paths(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            resources = root / "分享包 带空格"
            tokenizer = resources / "data/translation-models/marian-tokenizer"
            tokenizer.mkdir(parents=True)
            (tokenizer / "source.spm").write_bytes(b"source-model")
            (tokenizer / "target.spm").write_bytes(b"target-model")
            (tokenizer / "vocab.json").write_text("{}", encoding="utf-8")
            translator = NewsTranslator(root)
            with patch.dict("os.environ", {"STOCK_RESOURCE_ROOT": str(resources), "STOCK_NODE_EXECUTABLE": ""}), \
                 patch("sentencepiece.SentencePieceProcessor") as factory, \
                 patch("quant_news_monitor.news_translation.shutil.which", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "runtime is unavailable"):
                    translator._start_worker()
            self.assertEqual([call.kwargs for call in factory.call_args_list],
                             [{"model_proto": b"source-model"}, {"model_proto": b"target-model"}])

    def test_chinese_publisher_does_not_make_english_article_chinese(self):
        self.assertFalse(is_chinese_headline("Gold prices rise - 富途牛牛", "富途牛牛"))
        self.assertTrue(is_chinese_headline("苹果发布新款 iPhone - 财经日报", "财经日报"))
        self.assertTrue(needs_translation("Gold prices rise - 富途牛牛"))
        self.assertFalse(needs_translation("苹果发布新款 iPhone - 财经日报"))

    def test_display_translation_covers_summaries_policy_posts_and_evidence_without_mutation(self):
        with TemporaryDirectory() as root:
            translator = NewsTranslator(Path(root), translate=lambda text: "金价上涨")
            original = {"title": "Gold prices rise", "summary": "Gold demand increases",
                        "news_summary": "Investors buy gold", "text": "Gold market news",
                        "evidence_title": "Gold gains", "score": .4, "url": "https://example.com/news"}
            translator.decorate(original)
            translator.start()
            try:
                translator._jobs.join()
                display = translator.decorate(original)
                for field in ("title", "summary", "news_summary", "text", "evidence_title"):
                    self.assertEqual(display[field], original[field])
                    self.assertEqual(display[field + "_zh"], "金价上涨")
                    self.assertNotIn(field + "_zh", original)
                self.assertEqual(display["score"], .4)
                self.assertEqual(display["url"], original["url"])
            finally:
                translator.shutdown()
    def test_wrong_financial_amounts_and_missing_percentages_are_rejected(self):
        self.assertFalse(translation_is_safe("Gold ETFs received $18 billion", "黄金基金流入18亿美元"))
        self.assertTrue(translation_is_safe("Gold ETFs received $18 billion", "黄金基金流入180亿美元"))
        self.assertFalse(translation_is_safe("Growth is 25% in 2026", "2026年增长"))
        self.assertFalse(translation_is_safe("Gold news", "黄金新闻阿玛蒂玛阿玛蒂玛阿玛蒂玛"))

    def test_disabled_experimental_translation_never_surfaces_cached_bad_text(self):
        with TemporaryDirectory() as root:
            translator = NewsTranslator(Path(root), enabled=False)
            translator.start()
            self.assertIsNone(translator._thread)
            self.assertEqual(translator.lookup("Gold ETF inflows"), (None, "disabled"))

    def test_background_translation_preserves_raw_fields_and_reuses_disk_cache(self):
        with TemporaryDirectory() as directory:
            started, release = threading.Event(), threading.Event()
            def translate(text):
                started.set()
                release.wait(2)
                return "苹果股价上涨"
            root = Path(directory)
            translator = NewsTranslator(root, translate=translate)
            original = [{"title": "Apple shares rise", "url": "https://example.com/original", "score": .2}]
            initial = translator.decorate(original)
            self.assertIsNone(initial[0]["title_zh"])
            self.assertNotIn("title_zh", original[0])
            translator.start()
            self.assertTrue(started.wait(2))
            self.assertEqual(translator.status()["pending"], 1)
            translator.decorate(original)
            self.assertEqual(translator.status()["pending"], 1)
            release.set()
            translator._jobs.join()
            translated = translator.decorate(original)[0]
            self.assertEqual(translated["title_zh"], "苹果股价上涨")
            self.assertEqual(translated["title"], original[0]["title"])
            self.assertEqual(translated["url"], original[0]["url"])
            self.assertEqual(translated["score"], .2)
            translator.shutdown()
            cached = NewsTranslator(root)
            self.assertEqual(cached.lookup("Apple shares rise"), ("苹果股价上涨", "translated"))
            self.assertEqual(cached.status()["pending"], 0)

    def test_chinese_is_not_retranslated_and_long_text_has_no_fake_translation(self):
        with TemporaryDirectory() as root:
            translator = NewsTranslator(Path(root))
            self.assertFalse(needs_translation("BTC 价格上涨"))
            self.assertEqual(translator.lookup("黄金上涨"), ("黄金上涨", "original"))
            self.assertEqual(translator.lookup("word " * 400), (None, "too_long"))

    def test_project_questions_preserve_the_source_amount_and_relationship(self):
        with TemporaryDirectory() as root:
            translator = NewsTranslator(Path(root))
            title = "Why Is Nvidia (NVDA) Tied To A $44 Billion Space AI Build?"
            for suffix in ("", " - Yahoo Finance"):
                original = title + suffix
                result = translator.decorate({"title": original, "market": "US", "score": 0.12})
                self.assertEqual(result["title_zh"], "Nvidia（NVDA）为何与一项规模为440亿美元的「Space AI」建设项目有关？" + suffix)
                self.assertEqual(result["title_translation_status"], "translated")
                self.assertTrue(translation_is_safe(original, result["title_zh"]))
                self.assertFalse(translation_is_safe(original, "Nvidia为何涉及44亿的太空项目？"))
                self.assertEqual(result["title"], original)
                self.assertEqual(result["score"], 0.12)
            other = "How is AMD (AMD) linked to a US$1.5 Billion Regional Wind construction project?"
            self.assertEqual(translator.lookup(other), ("AMD（AMD）与一项规模为15亿美元的「Regional Wind」建设项目有何关联？", "translated"))
            self.assertEqual(translator.status()["pending"], 0)

    def test_single_source_amount_is_separate_from_pending_title_translation(self):
        with TemporaryDirectory() as root:
            translator = NewsTranslator(Path(root), translate=lambda text:
                                        "Acme签订750万美元订单" if "order" in text else "Acme营收达到750万美元")
            for title in ("Acme reports revenue of $7.5 million", "Acme signs an order for $7.5 million"):
                row = translator.decorate({"title": title, "market": "US"})
                self.assertEqual(row["title_source_amount_zh"], "750万美元")
                self.assertEqual(row["title_translation_status"], "pending")
                self.assertIsNone(row["title_zh"])
            self.assertEqual(translator.status()["pending"], 2)
            translator.start()
            translator._jobs.join()
            resolved = translator.decorate(row)
            self.assertEqual(resolved["title_translation_status"], "translated")
            self.assertNotIn("title_source_amount_zh", resolved)
            translator.shutdown()

    def test_previously_checked_project_translation_is_reused_after_restart(self):
        with TemporaryDirectory() as root:
            original = "Why Is Nvidia (NVDA) Tied To A $44 Billion Space AI Build?"
            saved = "Nvidia（NVDA）与该440亿美元的太空人工智能建设项目有何关联？"
            self.assertTrue(translation_is_safe(original, saved))
            cache = NewsTranslator(Path(root)).path
            with sqlite3.connect(cache) as db:
                key = hashlib.sha256((MODEL_VERSION + original).encode()).hexdigest()
                db.execute("INSERT INTO translations VALUES (?,?)", (key, saved))
            db.close()
            translator = NewsTranslator(Path(root))
            self.assertEqual(translator.lookup(original), (saved, "translated"))
            self.assertEqual(translator.status()["pending"], 0)
            self.assertEqual(NewsTranslator(Path(root), enabled=False).lookup(original), (None, "disabled"))

    def test_ambiguous_money_news_stays_with_the_checked_model(self):
        with TemporaryDirectory() as root:
            translator = NewsTranslator(Path(root), translate=lambda _: "错误译文44亿")
            cases = (
                "Why Is Nvidia (NVDA) Tied To A $44 Billion Space AI Build And A $5 Billion Project?",
                "Why Is Nvidia (NVDA) Tied To A C$44 Billion Space AI Build?",
                "Why Is Nvidia (NVDA) Tied To A $44 Billion Space AI Build With A 10% Yield?",
                "Could Nvidia (NVDA) Win A $44 Billion Space AI Contract?",
                "Why Is Nvidia (NVDA) Tied To A $44 Billion Space AI Build If Funding Is Approved?",
                "Nvidia (NVDA) trades at $44 after a $7 million sale",
            )
            for original in cases:
                self.assertEqual(translator.lookup(original), (None, "pending"))
                self.assertNotIn("title_source_amount_zh", translator.decorate({"title": original, "market": "US"}))
            self.assertNotIn("title_source_amount_zh", translator.decorate({"title": "Issuer reports $44 billion revenue", "market": "HK"}))
            self.assertEqual(translator.decorate({"title": "Issuer reports US$44 billion revenue", "market": "HK"})["title_source_amount_zh"], "440亿美元")
            translator.start()
            translator._jobs.join()
            for original in cases:
                self.assertEqual(translator.lookup(original), (None, "unavailable"))
            translator.shutdown()

    def test_bad_translation_is_not_cached_as_success(self):
        with TemporaryDirectory() as root:
            translator = NewsTranslator(Path(root), translate=lambda text: "invalid English")
            translator.lookup("Apple shares fall")
            translator.start()
            translator._jobs.join()
            self.assertEqual(translator.lookup("Apple shares fall"), (None, "unavailable"))
            self.assertEqual(translator.status()["cached"], 0)
            translator.shutdown()


class SecondSchedulingTests(unittest.TestCase):
    def test_demo_records_are_retained_but_not_shown_as_live_news_or_alerts(self):
        with TemporaryDirectory() as root:
            store = NewsStore(Path(root) / "news.db")
            with store._session() as db:
                for source, title in (("demo", "Example earnings"), ("manual", "[演示数据] 测试"), ("publisher", "真实中文新闻")):
                    db.execute("INSERT INTO news_items(fingerprint,market,symbol,title,news_summary,source,url,published_at,discovered_at,analyzed_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                               (source, "US", "MU", title, "", source, "https://example.com/" + source, iso_utc(utc_now()), iso_utc(utc_now()), iso_utc(utc_now())))
                    db.execute("INSERT INTO alerts VALUES(?,?,?,?,?)", (source, iso_utc(utc_now()), "bullish", "medium", .4))
                    db.execute("""UPDATE news_items SET analysis_metadata=
                        '{"judgment_version":"evidence-v1","evidence_status":"supported","direction_eligible":true}'
                        WHERE fingerprint=?""", (source,))
            self.assertEqual([row["source"] for row in store.recent_news()], ["publisher"])
            self.assertEqual([row["source"] for row in store.recent_alerts()], ["publisher"])
            with store._session() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM news_items").fetchone()[0], 3)

    def test_news_writer_commits_while_ui_read_snapshot_is_open(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "news.db"
            store = NewsStore(path)
            reader = sqlite3.connect(path)
            try:
                reader.execute("BEGIN")
                reader.execute("SELECT COUNT(*) FROM news_items").fetchone()
                with store._session() as writer:
                    writer.execute("INSERT INTO alerts VALUES(?,?,?,?,?)", ("test", iso_utc(utc_now()), "bullish", "medium", .4))
                self.assertEqual(reader.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 0)
                reader.rollback()
                self.assertEqual(reader.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 1)
            finally:
                reader.close()

    def test_chinese_company_aliases_work_without_matching_politicians(self):
        self.assertTrue(matches_stock("苹果发布新产品", WatchItem("US", "AAPL", "APPLE", "")))
        mp = WatchItem("US", "MP", "MP Materials", "")
        self.assertFalse(matches_stock("Iranian MP discusses diplomacy", mp))
        self.assertTrue(matches_stock("MP Materials earnings rise", mp))

    def test_matching_cache_respects_keyword_changes(self):
        watch = WatchItem("US", "ZZZX", "Example Corporation", "")
        text = "Freshbrand stock is bullish"
        self.assertEqual(social_stock_text(text, watch), "")
        self.assertTrue(social_stock_text(text, watch, additional=["Freshbrand"]))
        self.assertEqual(social_stock_text(text, watch), "")

    def test_seconds_and_legacy_minutes_round_trip_without_changing_positions(self):
        with TemporaryDirectory() as root:
            path = make_config(Path(root))
            store = ConfigStore(path)
            before = store.read()["watchlist"]
            self.assertEqual(load_config(path).news_interval_seconds, 900)
            store.update_settings({"poll_interval_seconds": 1, "asset_news_interval_seconds": 1})
            self.assertEqual(load_config(path).news_interval_seconds, 1)
            store.update_settings({"poll_interval_minutes": 2})
            self.assertEqual(load_config(path).news_interval_seconds, 120)
            self.assertEqual(store.read()["watchlist"], before)
            for value in (0, -1, 86401):
                with self.assertRaises(ValueError):
                    store.update_settings({"poll_interval_seconds": value})

    def test_fast_news_endpoint_does_not_load_full_dashboard_or_quotes(self):
        with TemporaryDirectory() as root:
            state = AppState(make_config(Path(root)), start_asset_monitor=False)
            try:
                with patch.object(state, "dashboard", side_effect=AssertionError()), patch.object(state.portfolio_monitor, "snapshot", side_effect=AssertionError()):
                    result = state.news_snapshot()
                self.assertEqual(result["news"], [])
                self.assertIn("poll_interval_seconds", result["runtime"])
            finally:
                state.shutdown()

    def test_news_seconds_do_not_run_movement_scan_every_second(self):
        with TemporaryDirectory() as root:
            state = AppState(make_config(Path(root)), start_asset_monitor=False)
            try:
                state.config_store.update_settings({"poll_interval_seconds": 1})
                state.auto_enabled = True
                state._next_scan_at = time.monotonic() + 9999
                with patch("quant_news_monitor.webapp.NewsMonitor"), patch("quant_news_monitor.webapp._serialize_run", return_value={}), patch.object(state, "trigger_movement_scan") as movements:
                    state._run_scan(offline=True, follow_with_movement=True)
                    state._run_scan(offline=True, follow_with_movement=True)
                    self.assertEqual(movements.call_count, 1)
                    self.assertLessEqual(state._next_scan_at - time.monotonic(), 1)
            finally:
                state.shutdown()


class DiscoveryTests(unittest.TestCase):
    def test_directory_excludes_test_issues_and_etfs(self):
        self.assertEqual({x["symbol"] for x in parse_directory(DIRECTORY)}, {"MU", "NVDA"})
        with self.assertRaises(ValueError):
            parse_directory(b"<html>Login</html>")

    def test_discovery_finds_verified_stocks_outside_pool_without_mutating_watchlist(self):
        with TemporaryDirectory() as root:
            path = make_config(Path(root))
            monitor = SocialSentimentMonitor(path)
            with patch("quant_news_monitor.social_discovery.news_http.fetch", return_value=DIRECTORY):
                monitor.discovery_catalog.refresh()
            text = "Nvidia stock is undervalued and earnings are strong"
            post = normalize_post({"id": "123", "text": text, "url": "https://news.ycombinator.com/item?id=123",
                                   "published_at": iso_utc(utc_now()-timedelta(minutes=1)), "author": "alice",
                                   "context": {"analysis_text": text}}, "hackernews", origin="web")
            monitor.store.save_posts([post])
            before = monitor.config.read()["watchlist"]
            data = monitor.snapshot()
            self.assertEqual(data["summary"]["post_count"], 0)
            self.assertEqual(data["discovery"]["summary"]["post_count"], 1)
            self.assertEqual(data["discovery"]["stocks"][0]["symbol"], "NVDA")
            self.assertEqual(data["discovery"]["stocks"][0]["covered_platforms"], [])
            self.assertEqual(monitor.config.read()["watchlist"], before)

    def test_unknown_tickers_and_product_chatter_are_not_discovery_signals(self):
        with TemporaryDirectory() as root:
            catalog = SocialDiscoveryCatalog(Path(root))
            with patch("quant_news_monitor.social_discovery.news_http.fetch", return_value=DIRECTORY):
                catalog.refresh()
            self.assertEqual(catalog.candidates(["$FAKE bullish"]), ())
            post = {"platform": "hackernews", "origin": "web", "text": "I buy Apple phones for calls."}
            self.assertEqual(opinion_text(post), "")
            self.assertIn("stock", opinion_text({**post, "text": "Apple stock is undervalued."}))

    def test_position_only_discussions_are_archived_but_not_shown_as_opportunities(self):
        with TemporaryDirectory() as root:
            monitor = SocialSentimentMonitor(make_config(Path(root)))
            with patch("quant_news_monitor.social_discovery.news_http.fetch", return_value=DIRECTORY):
                monitor.discovery_catalog.refresh()
            text = "I am still holding Nvidia. 持有英伟达。"
            post = normalize_post({"id": "holding", "text": text, "author": "alice",
                "url": "https://forum.valuepickr.com/t/investing/123#post_7",
                "published_at": iso_utc(utc_now()-timedelta(minutes=1))}, "valuepickr", origin="web")
            monitor.store.save_posts([post])
            stocks = monitor.snapshot()["discovery"]["stocks"]
            self.assertEqual(stocks, [])
            self.assertEqual(len(monitor.store.read()[0]), 1)
            self.assertEqual(monitor.snapshot()["web_samples"], [])
            monitor.shutdown()

    def test_hackernews_recognizes_explicit_opinions_but_rejects_product_holdings(self):
        watch = WatchItem("US", "NVDA", "Nvidia", "")
        for text in ("Nvidia is undervalued", "Nvidia shares look overvalued"):
            body = opinion_text({"platform": "hackernews", "origin": "web", "text": text})
            self.assertTrue(social_stock_text(body, watch))
        for text in ("I am holding an Apple phone", "Stockfish wins at chess", "CMI shares in the excitement of the mathematical community",
                     "> Nvidia is bullish\nI disagree with the quoted author", "Investing in saving the Amazon rain forest trees"):
            body = opinion_text({"platform": "hackernews", "origin": "web", "text": text})
            self.assertEqual(body, "")

    def test_global_search_is_not_limited_to_the_watchlist(self):
        queries = hackernews_queries((WatchItem("US", "MU", "Micron", ""),))
        self.assertIn("stock", queries)
        self.assertIn("undervalued", queries)
        self.assertIn("bearish", queries)
        self.assertIn("Micron stock", queries)

    def test_generic_company_names_and_share_classes_do_not_create_fake_opportunities(self):
        raw = DIRECTORY + b"BLSH|Bullish|N|N\nNWS|News Corporation - Class B Common Stock|N|N\nNWSA|News Corporation - Class A Common Stock|N|N\nSTRC|Strategy Inc - Perpetual Preferred Stock|N|N\n"
        with TemporaryDirectory() as root:
            catalog = SocialDiscoveryCatalog(Path(root))
            with patch("quant_news_monitor.social_discovery.news_http.fetch", return_value=raw):
                catalog.refresh()
            self.assertEqual(catalog.candidates(["Bullish earnings news helped our team investment strategy"]), ())
            self.assertEqual(catalog.candidates(["News Corporation stock is rising"]), ())
            self.assertEqual([w.symbol for w in catalog.candidates(["$BLSH is undervalued"])], ["BLSH"])
            self.assertEqual(catalog.candidates(["$STRC is undervalued"]), ())


class HackerNewsTests(unittest.TestCase):
    def payload(self, now, **updates):
        return json.dumps({"hits": [{"objectID": "123", "created_at": iso_utc(now-timedelta(minutes=1)),
                                    "author": "alice", "comment_text": "Nvidia stock is undervalued",
                                    "story_title": "Technology", **updates}]}).encode()

    def test_original_link_time_and_body_without_invented_query_context(self):
        now = utc_now()
        posts, skipped = parse_hackernews(self.payload(now), now=now)
        self.assertEqual(skipped, 0)
        self.assertEqual(posts[0]["url"], "https://news.ycombinator.com/item?id=123")
        self.assertEqual(posts[0]["context"]["analysis_text"], "Nvidia stock is undervalued")
        self.assertNotIn("license", posts[0]["context"])
        for changes in ({"objectID": "../bad"}, {"created_at": iso_utc(now+timedelta(hours=1))}, {"comment_text": None}):
            self.assertEqual(parse_hackernews(self.payload(now, **changes), now=now), ([], 1))

    def test_search_deduplicates_and_respects_persistent_interval(self):
        now = utc_now()
        with TemporaryDirectory() as root:
            calls = []
            def opener(request, timeout):
                calls.append(request.full_url)
                return Response(self.payload(now))
            path = Path(root) / "cache.db"
            client = PublicDiscussionClient(path, opener=opener, clock=now.timestamp)
            result = client.fetch("hackernews", queries=["stock", "earnings"], interval=60, now=now)
            self.assertEqual(len(result["posts"]), 1)
            self.assertEqual(len(calls), 2)
            restarted = PublicDiscussionClient(path, opener=opener, clock=now.timestamp)
            with self.assertRaises(WebSourceError):
                restarted.fetch("hackernews", queries=["IPO"], interval=60, now=now)
            with self.assertRaises(WebSourceError):
                restarted._request("https://evil.test/feed", ttl=0)
            self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
