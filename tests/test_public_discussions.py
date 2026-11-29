import io
import json
import sqlite3
import ssl
import threading
import unittest
from datetime import datetime, timedelta, timezone
from email.message import Message
from email.utils import format_datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from quant_news_monitor.models import WatchItem, iso_utc, utc_now
from quant_news_monitor.public_discussions import (
    NoWebRedirect, PublicDiscussionClient, USER_AGENT, WEB_SOURCES, WebSourceError,
    parse_discussion_feed, plain_text,
)
from quant_news_monitor.social_sentiment import (
    SocialSentimentMonitor, SocialStore, build_social_dashboard, normalize_post,
)


def feed(now, *, platform="valuepickr", body="<p>$MU bullish on earnings</p>",
         link=None, date=None, identity="post-1"):
    host = WEB_SOURCES[platform]["domains"][0]
    link = link or f"https://{host}/t/memory/123?page=2#post_22"
    date = date if date is not None else format_datetime(now-timedelta(minutes=5))
    return (f'<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><item>'
            f'<title>Memory stocks</title><dc:creator>@sample</dc:creator>'
            f'<description><![CDATA[{body}]]></description><link>{link}</link>'
            f'<pubDate>{date}</pubDate><guid>{identity}</guid></item></channel></rss>').encode()


class Response(io.BytesIO):
    def __init__(self, body, **headers):
        super().__init__(body)
        self.headers = Message()
        for key, value in headers.items():
            self.headers[key] = value


def config(root):
    path = root / "config.json"
    path.write_text(json.dumps({"watchlist": [{"market": "US", "symbol": "MU", "name": "Micron", "query": "Micron"}],
                               "social_sentiment": {"enabled": False}, "portfolio": {"positions": [{"symbol": "MU", "quantity": 7}]}}), encoding="utf-8")
    return path


class PublicDiscussionParserTests(unittest.TestCase):
    def test_preserves_provenance_but_excludes_quotes_from_opinion(self):
        now = utc_now()
        html = '<aside class="quote"><blockquote>$MU bearish</blockquote></aside><p>I am bullish on $NVDA</p><script>bad()</script>'
        posts, skipped = parse_discussion_feed(feed(now, body=html), "valuepickr", now=now)
        self.assertEqual(skipped, 0)
        self.assertIn("$MU bearish", posts[0]["text"])
        self.assertNotIn("$MU", posts[0]["context"]["analysis_text"])
        self.assertEqual(posts[0]["context"]["raw_html"], html)
        self.assertEqual(posts[0]["author"], "@sample")
        self.assertNotIn("bad()", posts[0]["text"])
        self.assertLess(datetime.fromisoformat(posts[0]["published_at"]), now)
        self.assertEqual(posts[0]["context"]["license"], "CC BY-NC-SA 3.0")

    def test_rejects_untrusted_links_times_and_xml(self):
        now = utc_now()
        for url in ("https://evil.test/t/a/1", "https://user:secret@forum.valuepickr.com/t/a/1",
                    "http://forum.valuepickr.com/t/a/1", "https://forum.valuepickr.com/login",
                    "https://forum.valuepickr.com:8000/t/a/1"):
            with self.subTest(url=url), self.assertRaises(WebSourceError):
                parse_discussion_feed(feed(now, link=url), "valuepickr", now=now)
        for date in ("", "invalid", format_datetime(now+timedelta(hours=1))):
            with self.subTest(date=date), self.assertRaises(WebSourceError):
                parse_discussion_feed(feed(now, date=date), "valuepickr", now=now)
        for payload in (b'<html>Log in</html>', b'<!DOCTYPE rss [<!ENTITY test "attack">]><rss><channel>&test;</channel></rss>'):
            with self.subTest(payload=payload), self.assertRaises(WebSourceError):
                parse_discussion_feed(payload, "valuepickr", now=now)

    def test_empty_feed_is_valid_and_html_entities_are_plain_text(self):
        self.assertEqual(parse_discussion_feed(b"<rss><channel/></rss>", "valuepickr", now=utc_now()), ([], 0))
        self.assertEqual(plain_text('<p>A &amp; B<br/>C</p><iframe>secret</iframe>'), "A & B\nC")


class PublicDiscussionTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/"cache.db"
        self.now = utc_now()
        self.tick = self.now.timestamp()
        self.requests = []
        self.responses = []

    def opener(self, request, timeout):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def client(self):
        return PublicDiscussionClient(self.path, opener=self.opener, clock=lambda: self.tick)

    def test_conditional_cache_and_poll_interval_survive_restart(self):
        self.responses = [Response(b"User-agent: *\nDisallow: /search\nDisallow: /t/*/*.rss\n"),
                          Response(feed(self.now), ETag='"version1"')]
        first = self.client().fetch("valuepickr", now=self.now)
        self.assertEqual(len(first["posts"]), 1)
        with self.assertRaises(WebSourceError):
            self.client().fetch("valuepickr", now=self.now)
        self.assertEqual(len(self.requests), 2)
        self.tick += 301
        self.responses = [HTTPError(WEB_SOURCES["valuepickr"]["url"], 304, "Not Modified", Message(), None)]
        second = self.client().fetch("valuepickr", now=self.now+timedelta(seconds=301))
        self.assertEqual(second["posts"][0]["published_at"], first["posts"][0]["published_at"])
        self.assertNotEqual(second["checked_at"], first["checked_at"])
        self.assertEqual(self.requests[-1].get_header("If-none-match"), '"version1"')
        for request in self.requests:
            self.assertEqual(request.get_header("User-agent"), USER_AGENT)
            self.assertIsNone(request.get_header("Authorization"))
            self.assertIsNone(request.get_header("Cookie"))

    def test_robots_disallow_and_invalid_rules_never_request_posts(self):
        for index, rules in enumerate((b"User-agent: *\nDisallow: /*.rss$\n", b"<html>captcha</html>", b"\xff")):
            with self.subTest(rules=rules):
                self.path = Path(self.temp.name)/f"cache-{index}.db"
                self.requests = []
                self.responses = [Response(rules)]
                with self.assertRaises(WebSourceError) as error:
                    self.client().fetch("valuepickr", now=self.now)
                self.assertEqual(error.exception.status, "blocked")
                self.assertEqual(len(self.requests), 1)
                self.assertIsNotNone(self.client().next_request_at("valuepickr", 300))

    def test_crawl_delay_is_respected_across_restart(self):
        self.responses = [Response(b"User-agent: *\nCrawl-delay: 600\n")]
        with self.assertRaises(WebSourceError):
            self.client().fetch("valuepickr", now=self.now)
        self.assertEqual(len(self.requests), 1)
        self.tick += 602
        self.responses = [Response(feed(self.now))]
        result = self.client().fetch("valuepickr", now=self.now+timedelta(seconds=602))
        self.assertEqual(result["next_request_at"].timestamp(), self.tick+600)
        self.assertEqual(self.client().next_request_at("valuepickr", 300), result["next_request_at"])

    def test_rate_limit_is_persistent_and_failed_fetch_is_not_cached_success(self):
        headers = Message()
        headers["Retry-After"] = "1800"
        self.responses = [Response(b"User-agent: *\nAllow: /\n"),
                          HTTPError(WEB_SOURCES["valuepickr"]["url"], 429, "Rate limited", headers, None)]
        with self.assertRaises(WebSourceError) as error:
            self.client().fetch("valuepickr", now=self.now)
        self.assertEqual(error.exception.retry_seconds, 1800)
        self.tick += 301
        with self.assertRaises(WebSourceError):
            self.client().fetch("valuepickr", now=self.now)
        self.assertEqual(len(self.requests), 2)
        payload, metadata = self.client()._read(WEB_SOURCES["valuepickr"]["url"])
        self.assertIsNone(payload)
        self.assertNotEqual(metadata["status"], "connected")

    def test_denies_redirects_and_arbitrary_urls(self):
        with self.assertRaises(WebSourceError):
            NoWebRedirect().redirect_request(None, None, 302, "", {}, "https://evil.test")
        with self.assertRaises(WebSourceError):
            self.client()._request("http://127.0.0.1/private", ttl=0)
        self.assertEqual(self.requests, [])

    def test_network_failure_is_diagnostic_and_can_recover_when_due(self):
        self.responses = [URLError(ConnectionResetError("private diagnostic detail"))]
        with self.assertRaises(WebSourceError) as error:
            self.client().fetch("valuepickr", now=self.now)
        self.assertIn("ConnectionResetError", str(error.exception))
        self.assertNotIn("private diagnostic detail", str(error.exception))
        self.tick += 901
        self.responses = [Response(b"User-agent: *\nAllow: /\n"), Response(feed(self.now))]
        result = self.client().fetch("valuepickr", now=self.now+timedelta(seconds=901))
        self.assertEqual(len(result["posts"]), 1)
        self.assertEqual(self.client()._read(WEB_SOURCES["valuepickr"]["url"])[1]["retry_at"], 0)

    def test_default_opener_reads_current_system_settings_per_request(self):
        client = PublicDiscussionClient(self.path, clock=lambda: self.tick)
        self.responses = [Response(b"User-agent: *\nAllow: /\n"), Response(feed(self.now))]
        with patch("quant_news_monitor.public_discussions.urllib.request.build_opener") as build:
            build.return_value.open.side_effect = self.opener
            client.fetch("valuepickr", now=self.now)
        self.assertEqual(build.call_count, 2)

    def test_tls_fallback_obeys_http_rate_limit_and_retains_error_stage(self):
        headers = Message()
        headers["Retry-After"] = "1800"
        self.responses = [Response(b"User-agent: *\nAllow: /\n"), URLError(ssl.SSLEOFError()),
                          HTTPError(WEB_SOURCES["valuepickr"]["url"], 429, "Limited", headers, None)]
        with self.assertRaises(WebSourceError) as caught:
            self.client().fetch("valuepickr", now=self.now)
        self.assertEqual(caught.exception.stage, "rate_limit")
        self.assertEqual(caught.exception.retry_seconds, 1800)
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(self.client()._read(WEB_SOURCES["valuepickr"]["url"])[1]["failure_stage"], "rate_limit")

    def test_tls_eof_during_body_read_can_recover_with_verified_context(self):
        class InterruptedResponse(Response):
            def read(self, size):
                raise ssl.SSLEOFError()
        client = self.client()
        with patch.object(client, "_open", side_effect=[InterruptedResponse(b""), Response(b"recovered")]) as opened:
            payload, metadata = client._request(WEB_SOURCES["valuepickr"]["url"], ttl=0)
        self.assertEqual(payload, b"recovered")
        self.assertEqual(metadata["status"], "connected")
        context = opened.call_args.kwargs["context"]
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_query_failure_does_not_starve_other_queries_and_wait_survives_restart(self):
        payload = json.dumps({"hits": [{"objectID": "123", "created_at": iso_utc(self.now-timedelta(minutes=1)),
                                       "comment_text": "Nvidia stock is undervalued", "author": "alice"}]}).encode()
        self.responses = [URLError(ConnectionResetError()), Response(payload)]
        first = self.client().fetch("hackernews", queries=["stock", "earnings"], interval=60, now=self.now)
        self.assertEqual(first["status"], "partial")
        self.assertEqual(len(first["posts"]), 1)
        self.assertEqual(first["diagnostics"]["query_completed"], 1)
        self.assertEqual(first["diagnostics"]["failure_stage"], "network")
        self.tick += 61
        self.responses = [Response(payload)]
        second = self.client().fetch("hackernews", queries=["stock", "earnings"], interval=60, now=self.now+timedelta(seconds=61))
        self.assertEqual(second["status"], "partial")
        self.assertEqual(second["diagnostics"]["latest_error_at"], first["diagnostics"]["latest_error_at"])
        self.assertEqual(len(self.requests), 3)
        self.assertIn("query=earnings", self.requests[-1].full_url)
        self.tick += 301
        self.responses = [Response(payload), Response(payload)]
        recovered = self.client().fetch("hackernews", queries=["stock", "earnings"], interval=60, now=self.now+timedelta(seconds=362))
        self.assertEqual(recovered["status"], "connected")
        self.assertIsNone(recovered["error"])

    def test_search_time_budget_resumes_at_next_query(self):
        self.responses = [Response(b'{"hits": []}')]
        with patch("quant_news_monitor.public_discussions.time.monotonic", side_effect=[0, 0, 31]):
            result = self.client().fetch("hackernews", queries=["stock", "earnings"], interval=60, now=self.now)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["diagnostics"]["query_pending"], 1)
        self.assertIsNone(result["error"])
        self.tick += 61
        self.responses = [Response(b'{"hits": []}'), Response(b'{"hits": []}')]
        self.client().fetch("hackernews", queries=["stock", "earnings"], interval=60, now=self.now+timedelta(seconds=61))
        self.assertIn("query=earnings", self.requests[1].full_url)

    def test_search_rate_limit_stops_all_queries_including_after_restart(self):
        headers = Message()
        headers["Retry-After"] = "1800"
        self.responses = [HTTPError(WEB_SOURCES["hackernews"]["url"], 429, "Limited", headers, None)]
        result = self.client().fetch("hackernews", queries=["stock", "earnings"], interval=60, now=self.now)
        self.assertEqual(result["status"], "error")
        self.assertEqual(len(self.requests), 1)
        self.tick += 61
        with self.assertRaises(WebSourceError):
            self.client().fetch("hackernews", queries=["stock", "earnings"], interval=60, now=self.now+timedelta(seconds=61))
        self.assertEqual(len(self.requests), 1)

    def test_transient_network_backoff_grows_and_never_shortens_user_interval(self):
        self.responses = [Response(b"User-agent: *\nAllow: /\n"), URLError(ConnectionResetError())]
        with self.assertRaises(WebSourceError) as first:
            self.client().fetch("valuepickr", interval=900, now=self.now)
        self.assertEqual(first.exception.retry_seconds, 300)
        self.assertEqual(self.client().next_request_at("valuepickr", 900).timestamp(), self.tick+900)
        self.tick += 901
        self.responses = [URLError(ConnectionResetError())]
        with self.assertRaises(WebSourceError) as second:
            self.client().fetch("valuepickr", interval=900, now=self.now+timedelta(seconds=901))
        self.assertEqual(second.exception.retry_seconds, 600)

    def test_inflight_attempt_reserves_interval_across_restart(self):
        observed = []
        def opener(request, timeout):
            observed.append(self.client().next_request_at("valuepickr", 300))
            return Response(b"User-agent: *\nAllow: /\n" if request.full_url.endswith("robots.txt") else feed(self.now))
        client = PublicDiscussionClient(self.path, opener=opener, clock=lambda:self.tick)
        client.fetch("valuepickr", now=self.now)
        self.assertTrue(all(when and when.timestamp() >= self.tick+300 for when in observed))

    def test_status_reads_do_not_wait_for_network_lock(self):
        client = self.client()
        complete = threading.Event()
        with client._lock:
            thread = threading.Thread(target=lambda: (client.next_request_at("valuepickr", 300), complete.set()))
            thread.start()
            self.assertTrue(complete.wait(1))
        thread.join(timeout=1)


class WebDiscussionIntegrationTests(unittest.TestCase):
    def test_sample_filters_run_before_the_preview_limit(self):
        with TemporaryDirectory() as root:
            monitor = SocialSentimentMonitor(config(Path(root)))
            now = utc_now()
            items = []
            for index in range(45):
                body = "Micron earnings bullish" if index == 44 else f"An unrelated discussion {index}"
                items.append(normalize_post({"id":str(index), "text":body, "author":str(index),
                    "url":f"https://forum.valuepickr.com/t/topic/1#post_{index}", "published_at":iso_utc(now-timedelta(minutes=index+1)),
                    "context":{"analysis_text":body,"title":"A forum topic"}}, "valuepickr", origin="web", now=now))
            monitor.store.save_posts(items)
            data = monitor.snapshot(sample_scope="matched")
            self.assertEqual(data["summary"]["web_sample_count"], 45)
            self.assertEqual(data["summary"]["web_matched_count"], 1)
            self.assertEqual(data["sample_selection"]["total"], 1)
            self.assertEqual(data["web_samples"][0]["id"], "44")
            self.assertEqual(monitor.snapshot(sample_scope="unmatched")["sample_selection"]["total"], 0)
            self.assertEqual(data["summary"]["web_directional_count"], 1)
            self.assertEqual(monitor.snapshot(sample_query="earnings")["sample_selection"]["total"], 1)
            self.assertEqual(monitor.snapshot(sample_query="US:MU")["sample_selection"]["total"], 1)
            self.assertEqual(monitor.snapshot(platform="x")["sample_selection"]["total"], 0)
            self.assertEqual(monitor.snapshot(sample_query="absent")["summary"]["web_sample_count"], 45)
            monitor.shutdown()

    def test_web_mode_requires_no_token_and_preserves_config(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            self.addCleanup(monitor.shutdown)
            before = monitor.config.read()
            monitor.configure({"web_sources": ["valuepickr"], "web_interval_seconds": 300, "enabled": True})
            now = utc_now()
            raw, _ = parse_discussion_feed(feed(now), "valuepickr", now=now)
            batch = {"posts": raw, "skipped": 0, "checked_at": iso_utc(now), "next_request_at": now+timedelta(seconds=300)}
            with patch.object(monitor.web_client, "fetch", return_value=batch), patch.object(monitor.tokens["valuepickr"], "load", side_effect=AssertionError("No token needed")):
                monitor._refresh()
            data = monitor.snapshot()
            self.assertEqual(data["runtime"]["web_connected_count"], 1)
            self.assertEqual(data["runtime"]["platform_connected_count"], 0)
            self.assertEqual(data["summary"]["web_sample_count"], 1)
            self.assertEqual(data["web_samples"][0]["matched_stocks"], ["US:MU"])
            self.assertEqual(data["cold"], [])
            self.assertEqual(data["stocks"][0]["covered_platforms"], [])
            self.assertFalse(data["runtime"]["can_refresh"])
            self.assertEqual(monitor.config.read()["portfolio"], before["portfolio"])
            self.assertEqual(monitor.config.read()["watchlist"], before["watchlist"])
            stored = monitor.store.read()[0][0]
            self.assertEqual(stored["context"]["raw_html"], raw[0]["context"]["raw_html"])

    def test_source_failure_isolated_and_unmatched_posts_still_count_as_received(self):
        with TemporaryDirectory() as root, patch.dict("os.environ", {}, clear=True):
            monitor = SocialSentimentMonitor(config(Path(root)))
            self.addCleanup(monitor.shutdown)
            monitor.configure({"web_sources": list(WEB_SOURCES), "enabled": True})
            now = utc_now()
            posts, _ = parse_discussion_feed(feed(now, platform="tradingqna", body="<p>Trading costs discussion</p>"), "tradingqna", now=now)
            batch = {"posts": posts, "skipped": 0, "checked_at": iso_utc(now), "next_request_at": now+timedelta(seconds=300)}
            with patch.object(monitor.web_client, "fetch", side_effect=[WebSourceError("blocked", 3600, "blocked"), batch]):
                monitor._refresh()
            data = monitor.snapshot()
            self.assertEqual(data["runtime"]["state"], "partial")
            self.assertEqual(data["summary"]["post_count"], 0)
            self.assertEqual(data["summary"]["collected_count"], 1)
            self.assertEqual(data["web_samples"], [])
            self.assertEqual(len(monitor.store.read()[0]), 1)
            self.assertEqual(monitor.snapshot(platform="valuepickr")["web_samples"], [])
            self.assertEqual(monitor.snapshot(platform="x")["summary"]["web_sample_count"], 0)

    def test_web_samples_require_clear_stock_attribution_inside_and_outside_pool(self):
        with TemporaryDirectory() as root:
            monitor = SocialSentimentMonitor(config(Path(root)))
            self.addCleanup(monitor.shutdown)
            now = utc_now()
            texts = ["Micron earnings tomorrow", "Micron bullish and bearish",
                     "Micron bullish, Nvidia earnings tomorrow", "Nvidia bearish", "Buying unrelated goods", "Micron bullish"]
            posts = [normalize_post({"id": str(i), "text": text, "author": str(i),
                "url": f"https://forum.valuepickr.com/t/topic/1#post_{i}", "published_at": iso_utc(now-timedelta(minutes=1)),
                "context": {"analysis_text": text if i != 5 else "Quoted opinion only"}}, "valuepickr", origin="web", now=now)
                for i, text in enumerate(texts)]
            monitor.store.save_posts(posts)
            candidate = WatchItem("US", "NVDA", "Nvidia", "Nvidia", ())
            with patch.object(monitor.discovery_catalog, "candidates", return_value=(candidate,)):
                data = monitor.snapshot()
                self.assertEqual(data["summary"]["collected_count"], 6)
                self.assertEqual(data["summary"]["web_directional_count"], 2)
                self.assertEqual(data["summary"]["web_matched_count"], 1)
                self.assertEqual({p["id"] for p in data["web_samples"]}, {"2", "3"})
                matched = monitor.snapshot(sample_scope="matched")["web_samples"]
                self.assertEqual([p["id"] for p in matched], ["2"])
                self.assertEqual(set(matched[0]["stock_opinions"]), {"US:MU"})
                outside = monitor.snapshot(sample_scope="unmatched")["web_samples"]
                self.assertEqual([p["id"] for p in outside], ["3"])
                self.assertEqual(outside[0]["stock_opinions"]["US:NVDA"]["label"], "看空")
                self.assertEqual(monitor.snapshot(sample_query="US:NVDA")["sample_selection"]["total"], 1)

    def test_web_settings_reject_unknown_sources_urls_and_too_fast_interval(self):
        with TemporaryDirectory() as root:
            monitor = SocialSentimentMonitor(config(Path(root)))
            self.addCleanup(monitor.shutdown)
            for payload in ({"web_sources": ["x"]}, {"web_sources": "valuepickr"}, {"web_sources": [{}]},
                            {"web_interval_seconds": 1}, {"web_interval_seconds": 3601},
                            {"platform": "valuepickr", "feed_url": "https://evil.test"}):
                with self.subTest(payload=payload), self.assertRaises(ValueError):
                    monitor.configure(payload)
            self.assertEqual(monitor.settings()["web_sources"], [])

    def test_forum_replies_are_distinct_but_pagination_copies_are_not(self):
        now = utc_now()
        raw, _ = parse_discussion_feed(feed(now), "valuepickr", now=now)
        first = normalize_post(raw[0], "valuepickr", origin="web", now=now)
        second = {**first, "id": "post-2", "author": "second", "url": first["url"].replace("post_22", "post_23"),
                  "text": "$MU bearish", "context": {"analysis_text": "$MU bearish"}}
        copy = {**first, "id": "copy", "url": first["url"].replace("page=2", "page=3"),
                "text": "$MU buying", "context": {"analysis_text": "$MU buying"}}
        watches = (WatchItem("US", "MU", "Micron", "Micron", ()),)
        result = build_social_dashboard([first, second, copy], [], watches, now=now)
        self.assertEqual(result["stocks"][0]["mentions"], 2)
        self.assertEqual(result["stocks"][0]["duplicates"], 1)
        quoted, _ = parse_discussion_feed(feed(now, body='<blockquote>$MU bullish</blockquote><p>I disagree.</p>'), "valuepickr", now=now)
        result = build_social_dashboard([normalize_post(quoted[0], "valuepickr", origin="web", now=now)], [], watches, now=now)
        self.assertEqual(result["summary"]["post_count"], 0)

    def test_legacy_database_migrates_without_losing_posts(self):
        with TemporaryDirectory() as root:
            path = Path(root)/"social.db"
            now = iso_utc(utc_now())
            db = sqlite3.connect(path)
            try:
                with db:
                    db.execute("CREATE TABLE social_posts (platform TEXT, id TEXT, text TEXT, url TEXT, author TEXT, published_at TEXT, collected_at TEXT, metrics TEXT, origin TEXT, PRIMARY KEY(platform,id))")
                    db.execute("INSERT INTO social_posts VALUES (?,?,?,?,?,?,?,?,?)", ("x", "1", "$MU bullish", "https://x.com/a/status/1", "a", now, now, "{}", "import"))
            finally:
                db.close()
            store = SocialStore(path)
            posts, _ = store.read()
            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0]["text"], "$MU bullish")
            self.assertEqual(posts[0]["context"], {})
            self.assertEqual(store.save_posts(posts), 0)
            path.unlink()
