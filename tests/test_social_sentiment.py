import json
from urllib.parse import parse_qs, urlsplit
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.models import WatchItem, iso_utc, utc_now
from quant_news_monitor.social_sentiment import (
    SocialSentimentMonitor, SocialStore, SourceError, analyze_opinion,
    build_social_dashboard, fetch_threads, fetch_x, normalize_post, strict_time, matching_signature,
)
from quant_news_monitor.stock_mentions import contains_alias, social_stock_text


WATCHES = (
    WatchItem("US", "MU", "Micron", "Micron", ("美光",)),
    WatchItem("US", "NVDA", "NVIDIA", "NVIDIA", ("英伟达",)),
)


def post(index=1, text="$MU bullish", *, platform="x", age=1, author=None, now=None):
    now = now or utc_now()
    urls = {"x": f"https://x.com/i/status/{index}", "threads": f"https://www.threads.net/@test/post/{index}",
            "douyin": f"https://www.douyin.com/video/{index}", "xiaohongshu": f"https://www.xiaohongshu.com/explore/{index}"}
    return normalize_post({"id": str(index), "text": text, "url": urls[platform],
                           "author": author or f"author-{index}", "published_at": iso_utc(now-timedelta(hours=age))}, platform, now=now)


def complete_run(now, **overrides):
    return {"platform": "x", "checked_at": iso_utc(now), "status": "connected", "message": "ok",
            "coverage": ["US:MU", "US:NVDA"], "window_start": iso_utc(now-timedelta(hours=24)),
            "window_end": iso_utc(now-timedelta(seconds=15)), **overrides}


def config(root):
    path = root / "config.json"
    path.write_text(json.dumps({"watchlist": [dict(market=w.market, symbol=w.symbol, name=w.name, query=w.query, aliases=list(w.aliases)) for w in WATCHES],
                               "social_sentiment": {"enabled": False, "interval_seconds": 300, "sources": {}}}), encoding="utf-8")
    return path


class SocialValidationTests(unittest.TestCase):
    def test_reddit_and_instagram_authorized_feed_and_import(self):
        with TemporaryDirectory() as temp, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(temp)))
            for platform, url in (("reddit", "https://www.reddit.com/r/stocks/comments/test"), ("instagram", "https://www.instagram.com/p/test/")):
                self.assertFalse(monitor._configured(platform, monitor.settings()))
                raw = {"id": "test", "text": "$MU bullish on earnings growth", "url": url, "published_at": iso_utc(utc_now())}
                with self.assertRaises(ValueError):
                    normalize_post(raw | {"url": "https://evil.test/p/test"}, platform)
                monitor.configure({"platform": platform, "feed_url": "https://approved.example.test/"+platform})
                with patch("quant_news_monitor.social_sentiment.get_json", return_value={"posts": [raw]}) as request:
                    monitor._refresh(platform)
                request.assert_called_once()
                snapshot = monitor.snapshot(platform=platform)
                source = next(s for s in snapshot["sources"] if s["key"]==platform)
                self.assertEqual(source["status"], "connected")
                self.assertEqual(source["post_count"], 1)
                self.assertEqual(source["mode"], "feed")
            monitor.shutdown()

    def test_trump_factor_is_independent_of_ordinary_discussion(self):
        with TemporaryDirectory() as temp:
            now = utc_now()
            trump_post = {"id": "991", "text": "I am imposing an additional 50% tariff on China.",
                          "url": "https://x.com/realDonaldTrump/status/991", "created_at": iso_utc(now-timedelta(hours=1))}
            snapshot = {"posts": [trump_post, trump_post], "runtime": {"configured": True, "connected": True, "status": "connected"}}
            monitor = SocialSentimentMonitor(config(Path(temp)), trump_snapshot=lambda: snapshot)
            monitor.store.save_posts([post(991, "$MU bullish", author="realDonaldTrump", now=now), post(992, "$MU bullish", author="another_investor", now=now)])
            result = monitor.snapshot()
            self.assertEqual(result["summary"]["post_count"], 1)
            self.assertEqual(result["summary"]["policy_posts_excluded"], 1)
            self.assertEqual(len(result["trump"]["posts"]), 1)
            self.assertTrue(result["trump"]["independent"])
            self.assertTrue(result["trump"]["factors"][0]["post_count"])
            self.assertEqual(result["stocks"][0]["score"], analyze_opinion("$MU bullish")["score"]*100)
            self.assertEqual(result["stocks"][0]["trump_factor"]["symbol"], "MU")

    def test_trump_missing_data_is_not_zero_and_filters_bad_timestamps(self):
        with TemporaryDirectory() as temp:
            now = utc_now()
            posts = [{"id": str(i), "text": "Tariffs will increase", "created_at": when} for i, when in enumerate(
                (iso_utc(now+timedelta(days=1)), iso_utc(now-timedelta(days=4)), "invalid"))]
            monitor = SocialSentimentMonitor(config(Path(temp)), trump_snapshot=lambda: {"posts": posts, "runtime": {"configured": False}})
            result = monitor.snapshot()
            self.assertEqual(result["trump"]["posts"], [])
            self.assertIsNone(result["trump"]["global_factor"]["score"])
            self.assertTrue(all(factor["score"] is None for factor in result["trump"]["factors"]))

    def test_trump_failure_does_not_break_ordinary_discussion(self):
        with TemporaryDirectory() as temp:
            def fail():
                raise OSError("read failure")
            monitor = SocialSentimentMonitor(config(Path(temp)), trump_snapshot=fail)
            monitor.store.save_posts([post(100)])
            result = monitor.snapshot()
            self.assertEqual(result["summary"]["post_count"], 1)
            self.assertEqual(result["trump"]["runtime"]["status"], "error")

    def test_policy_view_preserves_funds_without_ranking_them_as_stocks(self):
        with TemporaryDirectory() as temp:
            path = config(Path(temp))
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw["watchlist"].append({"market": "FUND", "symbol": "000001", "name": "Fund", "query": "Fund", "aliases": []})
            path.write_text(json.dumps(raw), encoding="utf-8")
            monitor = SocialSentimentMonitor(path)
            result = monitor.snapshot()
            self.assertEqual(result["summary"]["stock_count"], 2)
            self.assertEqual(len(result["trump"]["factors"]), 3)
            self.assertTrue(any(factor["market"] == "FUND" for factor in result["trump"]["factors"]))

    def test_requires_timezone_and_rejects_bad_numbers(self):
        for value in ("", None, "2026-09-07T12:00:00", float("inf"), float("nan"), 10**50):
            with self.subTest(value=value), self.assertRaises(ValueError):
                strict_time(value)

    def test_platform_links_and_future_dates_are_checked(self):
        item = post()
        for url in ("javascript:alert(1)", "http://x.com/a", "https://x.com.evil.test/a", "https://user:secret@x.com/a"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                normalize_post({**item, "url": url}, "x")
        with self.assertRaises(ValueError):
            normalize_post({**item, "published_at": iso_utc(utc_now()+timedelta(hours=1))}, "x")

    def test_malformed_metrics_are_validation_errors(self):
        for metrics in ([], None, {"like_count": None}, {"like_count": -1}, {"like_count": "nan"}):
            with self.subTest(metrics=metrics), self.assertRaises(ValueError):
                normalize_post({**post(), "metrics": metrics}, "x")

    def test_short_symbol_does_not_match_inside_word(self):
        self.assertFalse(contains_alias("community music", "MU"))
        self.assertTrue(contains_alias("$MU bullish", "MU"))
        self.assertFalse(social_stock_text("Micron announces a company picnic", WATCHES[0]))
        on = WatchItem("US", "ON", "ON Semiconductor", "ON Semiconductor", ("ON",))
        self.assertFalse(social_stock_text("BUY ON A DIP in $MU", on))
        self.assertTrue(social_stock_text("$ON bullish", on))
        self.assertTrue(social_stock_text("ON Semiconductor earnings", on))

    def test_financial_alias_and_negation(self):
        self.assertTrue(social_stock_text("美光利多", WATCHES[0]))
        self.assertGreater(analyze_opinion("美光利多")["score"], 0)
        self.assertEqual(analyze_opinion("not bullish")["label"], "未表态")
        self.assertEqual(analyze_opinion("不看空")["label"], "未表态")
        self.assertEqual(analyze_opinion("shareholder meeting")["label"], "未表态")

    def test_unrelated_long_posts_skip_sentence_matching(self):
        with patch("quant_news_monitor.stock_mentions.re.split", side_effect=AssertionError("unnecessary sentence matching")):
            self.assertEqual(social_stock_text("A discussion about unrelated shares. "*150, WATCHES[0]), "")

    def test_prefilter_preserves_sentence_attribution_and_custom_names(self):
        text = "Other shares are bullish. Micron earnings are weak, but $NVDA bullish."
        self.assertEqual(social_stock_text(text, WATCHES[0]), "Micron earnings are weak")
        self.assertEqual(social_stock_text(text, WATCHES[1]), "$NVDA bullish.")
        self.assertEqual(social_stock_text("Test Semiconductor shares rose.", WATCHES[0], additional=["Test Semiconductor"]), "Test Semiconductor shares rose.")

    def test_commodity_nickname_does_not_imply_discussion_of_a_specific_fund(self):
        gold_fund = WatchItem("US", "GDXU", "GOLD", "GOLD", ("GOLD", "黄金", "GDXU"))
        for text in ("Central banks are buying gold", "GOLD bullish", "黄金看多", "$GOLD bullish"):
            with self.subTest(text=text):
                self.assertFalse(social_stock_text(text, gold_fund))
        self.assertTrue(social_stock_text("$GDXU bullish", gold_fund))
        self.assertTrue(social_stock_text("GDXU shares are undervalued", gold_fund))

    def test_financial_words_do_not_match_inside_technical_words(self):
        samsung = WatchItem("KR", "005930.KS", "Samsung Electronics", "Samsung", ("Samsung",))
        for text in ("Samsung Electronics uses computational lithography to boost output.", "Samsung recalls a refrigerator."):
            with self.subTest(text=text):
                self.assertFalse(social_stock_text(text, samsung))
        self.assertTrue(social_stock_text("Buying Samsung Electronics shares", samsung))

    def test_company_names_are_supplemented_without_relaxing_financial_context(self):
        micron = WatchItem("US", "MU", "MU", "MU", ("MU",))
        self.assertTrue(social_stock_text("Micron earnings look bullish", micron))
        self.assertTrue(social_stock_text("美光盈利增长", micron))
        self.assertFalse(social_stock_text("Micron is organizing a company picnic", micron))
        self.assertTrue(social_stock_text("CustomMicron bullish", micron, additional=["CustomMicron"]))


class SocialAggregationTests(unittest.TestCase):
    def test_empty_is_unknown_not_bearish_or_cold(self):
        data = build_social_dashboard([], [], WATCHES)
        self.assertEqual(data["summary"]["unknown_count"], 2)
        self.assertEqual(data["cold"], [])
        for stock in data["stocks"]:
            self.assertIsNone(stock["score"])
            self.assertIsNone(stock["heat"])

    def test_cold_requires_fresh_complete_search(self):
        now = utc_now()
        self.assertEqual(len(build_social_dashboard([], [complete_run(now)], WATCHES, now=now)["cold"]), 2)
        for run in (complete_run(now, coverage=[]), complete_run(now, window_end=iso_utc(now-timedelta(hours=1)))):
            self.assertEqual(build_social_dashboard([], [run], WATCHES, now=now)["cold"], [])
        runs = [complete_run(now, status="error"), complete_run(now-timedelta(minutes=1))]
        self.assertEqual(build_social_dashboard([], runs, WATCHES, now=now)["cold"], [])

    def test_distinct_stock_clauses_have_opposite_sentiment(self):
        data = build_social_dashboard([post(text="$MU bullish, but $NVDA bearish")], [], WATCHES)
        stocks = {s["symbol"]: s for s in data["stocks"]}
        self.assertGreater(stocks["MU"]["score"], 0)
        self.assertLess(stocks["NVDA"]["score"], 0)

    def test_text_copies_and_duplicate_links_are_removed(self):
        first = post()
        changed = {**first, "id": "changed", "text": "$MU buying"}
        data = build_social_dashboard([first, post(2), changed], [], WATCHES)
        self.assertEqual(data["stocks"][0]["mentions"], 1)
        self.assertEqual(data["stocks"][0]["duplicates"], 2)

    def test_previous_window_deduplicates_independently(self):
        now = utc_now()
        data = build_social_dashboard([post(now=now), post(2, age=25, now=now)], [], WATCHES, now=now)
        self.assertEqual(data["stocks"][0]["previous_mentions"], 1)
        self.assertEqual(data["stocks"][0]["change_pct"], 0)

    def test_counts_are_not_truncated_to_evidence_limit(self):
        items = [post(i, f"$MU bullish {i}") for i in range(45)]
        data = build_social_dashboard(items, [], WATCHES)
        self.assertEqual(data["summary"]["post_count"], 45)
        self.assertEqual(len(data["stocks"][0]["evidence"]), 30)

    def test_platform_filter_excludes_posts_without_clear_direction(self):
        data = build_social_dashboard([post(text="$MU earnings tomorrow"), post(2, platform="douyin")], [], WATCHES, platform="x")
        self.assertEqual(data["summary"]["post_count"], 0)
        self.assertIsNone(data["stocks"][0]["score"])
        self.assertEqual(data["stocks"][0]["neutral"], 0)
        self.assertEqual(data["stocks"][0]["discussion_count"], 1)
        self.assertEqual(data["posts"], [])

    def test_only_clear_stock_specific_opinions_affect_heat_authors_and_baseline(self):
        now = utc_now()
        items = [post(1, "$MU bullish, $NVDA earnings tomorrow", now=now),
                 post(2, "$MU bullish and bearish", now=now), post(3, "$MU holding", now=now),
                 post(4, "$MU bearish", age=25, now=now), post(5, "$MU earnings tomorrow", age=25, now=now)]
        stocks = {s["symbol"]: s for s in build_social_dashboard(items, [], WATCHES, now=now)["stocks"]}
        self.assertEqual(stocks["MU"]["mentions"], 1)
        self.assertEqual(stocks["MU"]["authors"], 1)
        self.assertEqual(stocks["MU"]["previous_mentions"], 1)
        self.assertEqual(stocks["MU"]["change_pct"], 0)
        self.assertEqual(stocks["NVDA"]["mentions"], 0)
        self.assertEqual(stocks["NVDA"]["evidence"], [])

    def test_opposing_clear_posts_remain_visible_when_aggregate_score_is_zero(self):
        now = utc_now()
        items = [post(1, "$MU bullish", now=now), post(2, "$MU bearish", now=now)]
        stock = build_social_dashboard(items, [], WATCHES, now=now)["stocks"][0]
        self.assertEqual(stock["score"], 0)
        self.assertEqual(stock["mentions"], 2)
        self.assertEqual(stock["bullish"], 1)
        self.assertEqual(stock["bearish"], 1)

    def test_filtered_discussions_do_not_make_a_stock_appear_cold(self):
        now = utc_now()
        items = [post(i, f"$MU earnings tomorrow {i}", now=now) for i in range(5)]
        data = build_social_dashboard(items, [complete_run(now)], WATCHES, now=now)
        self.assertNotIn("US:MU", data["cold"])
        self.assertEqual(data["hot"], [])
        self.assertEqual(next(s for s in data["stocks"] if s["symbol"] == "MU")["discussion_count"], 5)

    def test_author_cannot_dominate_direction_by_posting_repeatedly(self):
        items = [post(i, f"$MU bullish {i}", author="same") for i in range(20)]
        items += [post(100+i, f"$MU bearish {i}") for i in range(4)]
        data = build_social_dashboard(items, [], WATCHES)
        self.assertLess(data["stocks"][0]["score"], 0)


class SocialCollectionTests(unittest.TestCase):
    def test_keyword_updates_preserve_portfolio_and_other_stock_keywords(self):
        with TemporaryDirectory() as root:
            monitor = SocialSentimentMonitor(config(Path(root)))
            before = monitor.config.read()
            monitor.configure({"stock_keywords": {"US:MU": ["Example Company"]}})
            monitor.configure({"stock_keywords": {"US:NVDA": ["Nvidia Corporation"]}})
            self.assertEqual(monitor.settings()["stock_keywords"]["US:MU"], ["Example Company"])
            self.assertEqual(monitor.config.read()["watchlist"], before["watchlist"])
            for invalid in ({"US:OTHER": ["Unknown"]}, {"US:MU": "Micron"}, {"US:MU": ["X"]}, {"US:MU": ["GOLD"]}):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    monitor.configure({"stock_keywords": invalid})
            monitor.import_posts({"posts": [post(text="Example Company bullish")]})
            self.assertEqual(monitor.snapshot()["summary"]["post_count"], 1)
            monitor.configure({"stock_keywords": {"US:MU": []}})
            self.assertEqual(monitor.snapshot()["summary"]["post_count"], 0)
            monitor.shutdown()

    def test_x_queries_include_names_and_do_not_claim_truncated_keyword_coverage(self):
        with patch("quant_news_monitor.social_sentiment.get_json", return_value={}) as get:
            _, coverage = fetch_x(WATCHES, "test", utc_now(), stock_keywords={"US:MU": ["CustomMicron"]})
        query = parse_qs(urlsplit(get.call_args.args[0]).query)["query"][0]
        self.assertIn('"CustomMicron"', query)
        self.assertIn('"美光"', query)
        self.assertIn("US:MU", coverage)
        with patch("quant_news_monitor.social_sentiment.get_json", return_value={}):
            _, coverage = fetch_x(WATCHES[:1], "test", utc_now(), stock_keywords={"US:MU": [f"Long Name {i}"*4 for i in range(20)]})
        self.assertEqual(coverage, [])

    def test_source_health_separates_successes_from_keyword_coverage(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform":"x", "feed_url":"https://example.test/social", "enabled":False})
            now = utc_now()+timedelta(seconds=1)
            signature = matching_signature(WATCHES, {})
            monitor.store.save_run(complete_run(now, query_signature=signature))
            # Move the observation clock beyond the explicitly recorded fixture time.
            with patch("quant_news_monitor.social_sentiment.utc_now", return_value=now+timedelta(seconds=1)):
                first = monitor.snapshot()
                self.assertEqual(len(first["cold"]), 2)
                health = next(s for s in first["sources"] if s["key"]=="x")["health"]
                self.assertEqual(health["success_rate"], 100)
                monitor.configure({"stock_keywords":{"US:MU":["Changed Search"]}})
                changed = monitor.snapshot()
                self.assertEqual(changed["cold"], [])
                self.assertEqual(next(s for s in changed["sources"] if s["key"]=="x")["status"], "connected")
            monitor.shutdown()
    def test_store_upserts_and_releases_windows_file_handle(self):
        with TemporaryDirectory() as root:
            path = Path(root)/"social.db"
            store = SocialStore(path)
            item = post()
            self.assertEqual(store.save_posts([item]), 1)
            self.assertEqual(store.save_posts([{**item, "metrics": {"like_count": 12}}]), 0)
            store.save_run(complete_run(utc_now()))
            saved, runs = store.read()
            self.assertEqual(saved[0]["metrics"]["like_count"], 12)
            self.assertEqual(len(runs), 1)
            path.unlink()

    def test_x_pagination_does_not_claim_complete_when_truncated(self):
        with patch("quant_news_monitor.social_sentiment.get_json", return_value={"meta": {"next_token": "more"}}) as get:
            posts, coverage = fetch_x(WATCHES, "test", utc_now())
        self.assertEqual(get.call_count, 2)
        self.assertEqual(coverage, [])

    def test_x_normalizes_real_permalink_and_exhausted_coverage(self):
        row = {"id": "123", "text": "$MU bullish", "created_at": iso_utc(utc_now()-timedelta(minutes=5)), "author_id": "456"}
        with patch("quant_news_monitor.social_sentiment.get_json", return_value={"data": [row]}):
            posts, coverage = fetch_x(WATCHES, "test", utc_now())
        self.assertEqual(posts[0]["url"], "https://x.com/i/status/123")
        self.assertEqual(coverage, ["US:MU", "US:NVDA"])

    def test_threads_sample_does_not_claim_zero_coverage(self):
        row = {"id": "1", "text": "$MU bullish", "timestamp": iso_utc(utc_now()-timedelta(hours=1)),
               "permalink": "https://www.threads.net/@test/post/abc", "username": "test"}
        with patch("quant_news_monitor.social_sentiment.get_json", return_value={"data": [row]}):
            posts, coverage = fetch_threads(WATCHES[:1], "test", utc_now())
        self.assertEqual(posts[0]["author"], "test")
        self.assertEqual(coverage, [])

    def test_no_credentials_means_no_network_and_no_synthetic_posts(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            with patch("quant_news_monitor.social_sentiment.get_json") as get:
                monitor._refresh()
            get.assert_not_called()
            data = monitor.snapshot()
            self.assertEqual(data["summary"]["post_count"], 0)
            self.assertTrue(all(s["status"] == "not_configured" for s in data["sources"]))
            self.assertEqual(data["runtime"]["state"], "not_configured")
            self.assertIsNone(data["runtime"]["last_success_at"])
            self.assertIsNone(data["runtime"]["last_attempt_at"])
            self.assertFalse(data["runtime"]["can_refresh"])
            self.assertFalse(monitor.trigger_refresh())
            self.assertEqual(monitor.store.read()[1], [])
            with self.assertRaisesRegex(ValueError, "尚未接入"):
                monitor.trigger_refresh(manual=True)
            monitor.shutdown()

    def test_legacy_config_checks_are_not_successful_fetches(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.store.save_run(complete_run(utc_now(), status="not_configured", coverage=[]))
            data = monitor.snapshot()
            self.assertIsNone(data["runtime"]["last_attempt_at"])
            self.assertIsNone(data["runtime"]["last_success_at"])
            monitor.configure({"platform": "x", "feed_url": "https://example.test/x", "enabled": True})
            data = monitor.snapshot()
            source = next(s for s in data["sources"] if s["key"] == "x")
            self.assertEqual(source["status"], "waiting")
            self.assertEqual(data["runtime"]["state"], "waiting")
            self.assertIsNone(source["checked_at"])
            monitor.shutdown()

    def test_imports_have_samples_but_do_not_connect_sources(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.import_posts({"posts": [post(), post(2, platform="douyin"), post(3, age=25)]})
            data = monitor.snapshot(platform="x")
            self.assertEqual(data["summary"]["collected_count"], 1)
            self.assertEqual(data["summary"]["imported_count"], 1)
            self.assertEqual(data["summary"]["post_count"], 1)
            self.assertEqual(data["runtime"]["configured_count"], 0)
            self.assertIsNone(data["runtime"]["last_success_at"])
            monitor.shutdown()

    def test_successful_fetch_is_distinct_from_stock_matching_and_cooldown(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform": "x", "feed_url": "https://example.test/x", "enabled": True})
            with patch("quant_news_monitor.social_sentiment.get_json", return_value={"posts": [post(text="An unrelated holiday photo")]}):
                monitor._refresh()
            data = monitor.snapshot()
            self.assertEqual(data["runtime"]["state"], "connected")
            self.assertEqual(data["runtime"]["connected_count"], 1)
            self.assertIsNotNone(data["runtime"]["last_success_at"])
            self.assertEqual(data["summary"]["collected_count"], 1)
            self.assertEqual(data["summary"]["post_count"], 0)
            self.assertEqual(data["summary"]["imported_count"], 0)
            source = next(s for s in data["sources"] if s["key"] == "x")
            self.assertIsNotNone(source["next_request_at"])
            self.assertIsNone(source["retry_at"])
            self.assertFalse(data["runtime"]["can_refresh"])
            with self.assertRaisesRegex(ValueError, "等待期"):
                monitor.trigger_refresh("x", manual=True)
            monitor.shutdown()

    def test_config_changes_invalidate_old_success_and_coverage(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform": "x", "feed_url": "https://example.test/old"})
            monitor.store.save_run(complete_run(utc_now()))
            self.assertEqual(next(s for s in monitor.snapshot()["sources"] if s["key"] == "x")["status"], "connected")
            for new_url, expected in (("https://example.test/new", "waiting"), ("", "not_configured")):
                monitor.configure({"platform": "x", "feed_url": new_url})
                data = monitor.snapshot()
                source = next(s for s in data["sources"] if s["key"] == "x")
                self.assertEqual(source["status"], expected)
                self.assertIsNone(source["last_success_at"])
                self.assertEqual(data["cold"], [])
            monitor.shutdown()

    def test_resaving_unchanged_connection_does_not_bypass_backoff(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform": "x", "feed_url": "https://example.test/x"})
            with patch("quant_news_monitor.social_sentiment.get_json", side_effect=SourceError("limited", 900)) as get:
                monitor._refresh()
                retry = monitor._next_allowed["x"]
                monitor.configure({"platform": "x", "feed_url": "https://example.test/x", "interval_seconds": 60})
                monitor._refresh()
            self.assertEqual(get.call_count, 1)
            self.assertEqual(monitor._next_allowed["x"], retry)
            monitor.shutdown()

    def test_manual_validation_targets_only_selected_platform(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            for platform in ("x", "threads"):
                monitor.configure({"platform": platform, "feed_url": f"https://example.test/{platform}"})
            with patch("quant_news_monitor.social_sentiment.get_json", return_value={"posts": []}) as get:
                self.assertTrue(monitor.trigger_refresh("x", manual=True))
                monitor._worker.join(timeout=5)
            self.assertFalse(monitor._worker.is_alive())
            get.assert_called_once_with("https://example.test/x", "")
            data = monitor.snapshot(platform="threads")
            self.assertTrue(data["runtime"]["can_refresh"])
            self.assertFalse(monitor.snapshot(platform="x")["runtime"]["can_refresh"])
            self.assertEqual(data["runtime"]["state"], "paused")
            for invalid in ("invalid", {}, []):
                with self.assertRaises(ValueError):
                    monitor.trigger_refresh(invalid, manual=True)
            monitor.shutdown()

    def test_in_flight_response_from_replaced_connection_is_discarded(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform": "x", "feed_url": "https://example.test/old"})
            def feed(url, token):
                monitor.configure({"platform": "x", "feed_url": "https://example.test/new"})
                return {"posts": [post()]}
            with patch("quant_news_monitor.social_sentiment.get_json", side_effect=feed):
                monitor._refresh()
            self.assertEqual(monitor.store.read(), ([], []))
            self.assertNotIn("x", monitor._next_allowed)
            monitor.shutdown()

    def test_worker_failure_is_visible_and_next_attempt_can_recover(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform": "x", "feed_url": "https://example.test/x", "enabled": True})
            with patch("quant_news_monitor.social_sentiment.load_config", side_effect=OSError("private details")):
                monitor._refresh()
            data = monitor.snapshot()
            self.assertEqual(data["runtime"]["state"], "error")
            self.assertTrue(data["runtime"]["last_error"])
            self.assertNotIn("private", data["runtime"]["last_error"])
            self.assertFalse(data["runtime"]["refresh_in_progress"])
            with patch("quant_news_monitor.social_sentiment.get_json", return_value={"posts": []}):
                monitor._refresh()
            self.assertEqual(monitor.snapshot()["runtime"]["state"], "connected")
            self.assertIsNone(monitor.snapshot()["runtime"]["last_error"])
            monitor.shutdown()

    def test_recent_failure_does_not_advance_last_success(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform": "x", "feed_url": "https://example.test/x", "enabled": True})
            earlier = complete_run(utc_now())
            monitor.store.save_run(earlier)
            monitor.store.save_run(complete_run(utc_now(), status="error", message="limited", coverage=[]))
            data = monitor.snapshot()
            self.assertEqual(data["runtime"]["state"], "error")
            self.assertEqual(data["runtime"]["last_success_at"], earlier["checked_at"])
            self.assertGreater(data["runtime"]["last_attempt_at"], earlier["checked_at"])
            self.assertEqual(data["cold"], [])
            monitor.shutdown()

    def test_partial_source_diagnostics_persist_and_recovery_clears_active_failure(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            path = config(Path(root))
            monitor = SocialSentimentMonitor(path)
            monitor.configure({"web_sources": ["hackernews"], "enabled": True})
            failed_at = utc_now()
            monitor.store.save_run({"platform": "hackernews", "checked_at": iso_utc(failed_at), "status": "partial",
                "message": "部分查询已返回", "diagnostics": {"failure_stage": "network", "latest_error": "网络中断",
                    "query_total": 2, "query_completed": 1, "received_count": 7, "inserted_count": 3}})
            restarted = SocialSentimentMonitor(path)
            source = next(s for s in restarted.snapshot()["sources"] if s["key"] == "hackernews")
            self.assertEqual(source["status"], "partial")
            self.assertEqual(source["last_received_at"], iso_utc(failed_at))
            self.assertEqual(source["health"]["failure_count_24h"], 1)
            self.assertEqual(source["health"]["partial_count_24h"], 1)
            self.assertEqual(source["health"]["consecutive_failures"], 0)
            self.assertEqual(restarted.snapshot()["runtime"]["state"], "partial")
            restarted.store.save_run({"platform": "hackernews", "checked_at": iso_utc(utc_now()), "status": "connected",
                                      "message": "全部查询完成", "diagnostics": {"received_count": 9}})
            recovered = next(s for s in restarted.snapshot()["sources"] if s["key"] == "hackernews")
            self.assertEqual(recovered["status"], "connected")
            self.assertNotIn("latest_error", recovered["diagnostics"])
            self.assertEqual(recovered["health"]["latest_error_at"], iso_utc(failed_at))
            self.assertEqual(recovered["health"]["failure_stage"], "network")
            restarted.shutdown()
            monitor.shutdown()

    def test_configured_platform_interval_is_obeyed_by_manual_refresh(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform": "x", "feed_url": "https://example.test/x", "interval_seconds": 900})
            now = utc_now()
            with patch("quant_news_monitor.social_sentiment.get_json", return_value={"posts": []}):
                monitor._refresh()
            self.assertGreaterEqual((monitor._next_allowed["x"]-now).total_seconds(), 900)
            with self.assertRaises(ValueError):
                monitor.trigger_refresh("x", manual=True)
            monitor.shutdown()

    def test_one_source_failure_isolated_and_backoff_obeyed(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            monitor.configure({"platform": "x", "feed_url": "https://example.test/x"})
            monitor.configure({"platform": "douyin", "feed_url": "https://example.test/douyin"})
            def feed(url, token):
                if url.endswith("/x"):
                    raise SourceError("limited", 900)
                return {"posts": [post(platform="douyin")]}
            with patch("quant_news_monitor.social_sentiment.get_json", side_effect=feed) as get:
                monitor._refresh()
                monitor._refresh()
            self.assertEqual(get.call_count, 2)
            sources = {s["key"]: s for s in monitor.snapshot()["sources"]}
            self.assertEqual(sources["x"]["status"], "error")
            self.assertEqual(sources["douyin"]["post_count"], 1)
            monitor.shutdown()

    def test_import_is_atomic_when_one_post_is_invalid(self):
        with TemporaryDirectory() as root:
            monitor = SocialSentimentMonitor(config(Path(root)))
            with self.assertRaises(ValueError):
                monitor.import_posts({"posts": [post(), {**post(2), "url": "https://evil.test/"}]})
            self.assertEqual(monitor.snapshot()["summary"]["post_count"], 0)
            with self.assertRaises(ValueError):
                monitor.configure({"enabled": "false"})
            monitor.shutdown()


if __name__ == "__main__":
    unittest.main()
