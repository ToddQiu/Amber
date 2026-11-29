import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError
import urllib.parse

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.asset_monitor import _aggregate_news, _collect_and_analyze_news, _fetch_direct_feed_news, _select_asset_articles, _same_news_story
from quant_news_monitor.models import WatchItem, iso_utc, utc_now
from quant_news_monitor.news_transport import NewsHttpClient, retry_delay
from quant_news_monitor.sources import _expanded_watch_query, _matches_watch, _recent_matching_items, _with_bing_url_publisher
from quant_news_monitor.trump_monitor import TrumpMonitor, XApiError, _x_json_request
from quant_news_monitor.webapp import AppState
from test_webapp import make_config


class Response:
    def __init__(self,body=b"news",headers=None): self.body,self.headers=body,headers or {}
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def read(self,*args): return self.body


class NewsTransportTests(unittest.TestCase):
    def setUp(self):
        self.now=100.
        self.opener=Mock(return_value=Response(headers={"ETag":"revision-1"}))
        self.client=NewsHttpClient(clock=lambda:self.now,opener=self.opener)
        self.url="https://news.example.com/feed"

    def fetch(self,url=None): return self.client.fetch(url or self.url,timeout=1,ttl=15)

    def test_fast_poll_uses_cache_then_conditional_request(self):
        self.assertEqual(self.fetch(),b"news")
        self.now+=10; self.fetch()
        self.assertEqual(self.opener.call_count,1)
        self.now+=6
        self.opener.side_effect=HTTPError(self.url,304,"Not modified",{},None)
        self.assertEqual(self.fetch(),b"news")
        self.assertEqual(self.opener.call_args.args[0].get_header("If-none-match"),"revision-1")
        self.assertEqual(self.opener.call_count,2)

    def test_rate_limit_blocks_same_host_but_not_other_hosts(self):
        self.opener.side_effect=HTTPError(self.url,429,"limited",{"Retry-After":"120"},None)
        with self.assertRaises(OSError): self.fetch()
        self.opener.side_effect=None
        with self.assertRaisesRegex(OSError,"退避"): self.fetch("https://news.example.com/other")
        self.assertEqual(self.opener.call_count,1)
        self.assertEqual(self.fetch("https://other.example.com/feed"),b"news")
        self.now+=121
        self.assertEqual(self.fetch(),b"news")

    def test_failed_refresh_does_not_masquerade_as_new_content(self):
        self.fetch(); self.now+=16
        self.opener.side_effect=OSError("disconnected")
        with self.assertRaises(OSError): self.fetch()
        self.now+=1
        with self.assertRaisesRegex(OSError,"退避"): self.fetch()
        self.assertEqual(self.opener.call_count,2)

    def test_oversized_response_and_forbidden_source_back_off(self):
        self.opener.return_value=Response(b"x"*2_000_001)
        with self.assertRaises(OSError): self.fetch()
        self.now+=31
        self.opener.side_effect=HTTPError(self.url,403,"forbidden",{},None)
        with self.assertRaises(OSError): self.fetch()
        self.now+=100
        with self.assertRaisesRegex(OSError,"退避"): self.fetch()
        self.assertEqual(self.opener.call_count,2)

    def test_retry_headers_accept_seconds_dates_and_rate_reset(self):
        self.assertEqual(retry_delay({"Retry-After":"45"}),45)
        self.assertEqual(retry_delay({"Retry-After":"Thu, 01 Jan 1970 00:03:00 GMT"},now=100),80)
        self.assertEqual(retry_delay({"x-rate-limit-reset":"250"},now=100),150)
        self.assertEqual(retry_delay({"Retry-After":"nan"}),300)


class CollectionSensitivityTests(unittest.TestCase):
    def test_unconfirmed_macro_direction_cannot_pull_asset_probability_or_coverage(self):
        now=utc_now()
        def fetched(asset,timeout,**kwargs):
            return [{"title":"US Dollar Index falls","summary":"USD drops","url":"https://example.com/dollar","source":"FXStreet","published_at":now,"relevance_reason":"宏观间接关联"}]
        with patch("quant_news_monitor.asset_monitor._fetch_asset_news",side_effect=fetched):
            news,_=_collect_and_analyze_news(RuleAnalyzer(),1)
        self.assertTrue(all(row["probability_eligible"] is False and row["impact_score"]==0 for row in news))
        self.assertEqual(_aggregate_news("GOLD",news),(0.,0))
        direct={"asset":"GOLD","impact_score":.8,"published_at":iso_utc(now)}
        self.assertAlmostEqual(_aggregate_news("GOLD",[*news,direct])[0],.8)

    def test_updated_numeric_facts_and_opposite_headlines_are_not_swallowed_by_deduplication(self):
        now=utc_now()
        first={"title":"Gold price rises 2% after Federal Reserve decision", "url":"https://example.com/article?id=1", "published_at":now}
        for title in ("Gold price rises 4% after Federal Reserve decision","Gold price falls 2% after Federal Reserve decision"):
            second={**first,"title":title,"url":"https://example.com/article?id=2"}
            self.assertFalse(_same_news_story(first,second))

    def test_similar_reports_on_different_days_are_not_one_event(self):
        first={"title":"Bitcoin rallies as ETF inflows accelerate","url":"https://example.com/one","published_at":utc_now()}
        second={**first,"url":"https://example.com/two","published_at":first["published_at"]-timedelta(days=1)}
        self.assertFalse(_same_news_story(first,second))

    def test_ticker_only_headlines_are_not_lowercased_away(self):
        self.assertTrue(_matches_watch({"title":"MU earnings beat expectations"},WatchItem("US","MU","Micron","")))
        self.assertFalse(_matches_watch({"title":"ON the market today"},WatchItem("US","ON","ON Semiconductor","")))

    def test_search_includes_separate_names_aliases_and_existing_query(self):
        watch=WatchItem("KR","005930.KS","Samsung Electronics","Samsung earnings",("三星电子","삼성전자"))
        query=_expanded_watch_query(watch)
        self.assertIn('(Samsung earnings) OR',query)
        self.assertIn('"三星电子"',query)
        self.assertIn('"삼성전자"',query)
        self.assertIn('"Samsung Electronics"',query)

    def test_bing_wrapper_is_replaced_by_direct_publisher_link(self):
        wrapper = "https://www.bing.com/news/apiclick?" + urllib.parse.urlencode(
            {"url": "https://finance.yahoo.com/news/micron-contract-123.html"}
        )
        row = _with_bing_url_publisher(
            {"url": wrapper, "source": "bing-news-rss", "title": "Micron secures contract"},
            "bing-news-rss",
        )
        self.assertEqual(row["url"], "https://finance.yahoo.com/news/micron-contract-123.html")
        self.assertEqual(row["source"], "Yahoo Finance")

    def test_non_bing_or_invalid_wrappers_are_not_rewritten(self):
        ordinary = {"url": "https://example.com/story", "source": "Publisher"}
        self.assertEqual(_with_bing_url_publisher(ordinary, "bing-news-rss"), ordinary)
        invalid = {"url": "https://www.bing.com/news/apiclick?url=file%3A%2F%2Flocal", "source": "bing-news-rss"}
        self.assertEqual(_with_bing_url_publisher(invalid, "bing-news-rss")["url"], invalid["url"])

    def test_recent_news_precedes_old_or_future_search_results(self):
        now=utc_now()
        rows=[{"title":"MU result","published_at":iso_utc(now+timedelta(hours=offset))} for offset in (-20,-1,1)]
        result=_recent_matching_items(rows,WatchItem("US","MU","Micron",""))
        self.assertEqual([row["published_at"] for row in result],[rows[1]["published_at"],rows[0]["published_at"]])

    def test_macro_news_is_labeled_and_downweighted_not_unrelated_noise(self):
        rows=[{"title":title,"summary":"","published_at":iso_utc(utc_now()),"url":f"https://fxstreet.com/news/{index}"}
              for index,title in enumerate(("Fed cuts interest rates","FedEx opens new warehouse","Weekend weather forecast","Gold rises"))]
        with patch("quant_news_monitor.asset_monitor._fetch_rss",return_value=rows):
            articles=_fetch_direct_feed_news("BTC",("FXStreet 新闻","FXStreet","https://fxstreet.com/rss",1.),1)
        self.assertEqual(len(articles),1)
        self.assertEqual(articles[0]["relevance_reason"],"宏观间接关联")
        self.assertEqual(articles[0]["relevance_weight"],.55)

    def test_fresh_macro_news_has_space_without_displacing_all_direct_news(self):
        now=utc_now()
        rows=[{"title":str(i),"published_at":now,"relevance_weight":1.,"channels":["one"]} for i in range(40)]
        macro={"title":"Fed","published_at":now-timedelta(minutes=1),"relevance_weight":.55,"relevance_reason":"宏观间接关联","channels":["macro"]}
        selected=_select_asset_articles([*rows,macro],30)
        self.assertEqual(len(selected),30)
        self.assertIn(macro,selected)
        self.assertLessEqual(len(_select_asset_articles([{**macro,"priority":1}],0)),0)

    def test_thirty_items_per_asset_and_unchanged_items_reuse_analysis(self):
        now=utc_now(); analyzer=RuleAnalyzer(); calls=Mock(wraps=analyzer.analyze)
        analyzer.analyze=calls
        def fetched(asset,timeout,**kwargs):
            return [{"title":f"{asset} news {i}","summary":"rate cut","source":"test","url":f"https://example.com/{asset}/{i}","published_at":now} for i in range(35)]
        with patch("quant_news_monitor.asset_monitor._fetch_asset_news",side_effect=fetched):
            first,errors=_collect_and_analyze_news(analyzer,1)
            second,_=_collect_and_analyze_news(analyzer,1,first)
        self.assertEqual(errors,[])
        self.assertEqual(len(first),120)
        self.assertEqual(len(second),120)
        self.assertEqual(calls.call_count,120)

    def test_partial_source_failure_is_visible(self):
        def fetched(asset,timeout,*,warnings):
            warnings.append(f"{asset} provider temporarily unavailable")
            return []
        with patch("quant_news_monitor.asset_monitor._fetch_asset_news",side_effect=fetched):
            news,errors=_collect_and_analyze_news(RuleAnalyzer(),1)
        self.assertEqual(news,[])
        self.assertEqual(len(errors),4)

    def test_collection_settings_apply_without_restart_and_preserve_holdings(self):
        with TemporaryDirectory() as root:
            state=AppState(make_config(Path(root)),start_asset_monitor=False)
            try:
                previous=state.config_store.read()["watchlist"]
                state.update_settings({"poll_interval_minutes":2,"max_items_per_asset":30,"asset_news_interval_seconds":15})
                self.assertEqual(state.config_store.read()["watchlist"],previous)
                self.assertEqual(state.asset_monitor.news_interval_seconds,15)
                state.update_settings({"asset_news_interval_seconds":60})
                self.assertEqual(state.asset_monitor.news_interval_seconds,60)
                state.update_settings({"poll_interval_seconds":1,"asset_news_interval_seconds":1})
                self.assertEqual(state.asset_monitor.news_interval_seconds,1)
                for payload in ({"max_items_per_asset":101},{"asset_news_interval_seconds":0},{"poll_interval_seconds":0}):
                    with self.assertRaises(ValueError):state.update_settings(payload)
                self.assertEqual(state.social_monitor.settings()["interval_seconds"],60)
                self.assertEqual(state.trump_monitor.poll_interval_seconds,15)
            finally:state.shutdown()

    def test_x_http_error_preserves_retry_after(self):
        import io
        error=HTTPError("https://api.x.com/test",429,"limited",{"Retry-After":"120"},io.BytesIO(b'{}'))
        with patch("quant_news_monitor.trump_monitor.urllib.request.urlopen",side_effect=error):
            with self.assertRaises(XApiError) as raised:_x_json_request("https://api.x.com/test","fake",1)
        self.assertEqual(raised.exception.retry_seconds,120)

    def test_trump_manual_refresh_cannot_bypass_provider_cooldown(self):
        with TemporaryDirectory() as root:
            monitor=TrumpMonitor(Path(root)/"config.json",credential_store=Mock(), public_enabled=False)
            monitor.credentials.load.return_value="fake"
            with patch("quant_news_monitor.trump_monitor.time.monotonic",return_value=100),patch("quant_news_monitor.trump_monitor._fetch_x_user_posts",side_effect=XApiError("limit",120)) as fetch:
                monitor._refresh_once()
                self.assertFalse(monitor.trigger_refresh())
                monitor._refresh_once()
                self.assertEqual(fetch.call_count,1)
                self.assertEqual(monitor._next_refresh_at,220)


if __name__=="__main__": unittest.main()
