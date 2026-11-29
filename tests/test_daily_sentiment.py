from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from quant_news_monitor import daily_sentiment as ds

NOW = datetime(2026, 11, 22, 4, tzinfo=timezone.utc)
SOURCE = NOW - timedelta(days=1)
PAYLOAD = {"fear_and_greed": {"score": 0, "rating": "extreme fear", "timestamp": SOURCE.isoformat(),
                             "previous_close": 15, "previous_1_week": 0}}
for index, (key, *_) in enumerate(ds.PARTS):
    PAYLOAD[key] = {"score": index * 10, "rating": "fear", "timestamp": SOURCE.timestamp() * 1000,
                    "data": [{"x": SOURCE.timestamp() * 1000, "y": 17.5}]}


class ParseTests(TestCase):
    def test_valid_zero_and_raw_units_are_not_confused_with_normalized_scores(self):
        result = ds.parse_cnn(PAYLOAD, NOW)
        self.assertEqual(result["score"], 0)
        self.assertEqual(result["previous_1_week"], 0)
        self.assertEqual(result["source_time"], SOURCE.isoformat())
        self.assertEqual(len(result["parts"]), 7)
        self.assertEqual(result["parts"][4]["score"], 40)
        self.assertEqual(result["parts"][4]["raw_value"], 17.5)
        self.assertEqual(result["parts"][4]["unit"], "点")

    def test_rejects_invalid_scores_timestamps_and_missing_composite(self):
        for value in (True, "0", float("nan"), -1, 101):
            data = deepcopy(PAYLOAD); data["fear_and_greed"]["score"] = value
            with self.subTest(value=value), self.assertRaises(ValueError): ds.parse_cnn(data, NOW)
        for value in (None, "2026-11-22", (NOW+timedelta(days=1)).isoformat()):
            data = deepcopy(PAYLOAD); data["fear_and_greed"]["timestamp"] = value
            with self.subTest(value=value), self.assertRaises(ValueError): ds.parse_cnn(data, NOW)
        with self.assertRaises(KeyError): ds.parse_cnn({}, NOW)

    def test_partial_components_do_not_invent_scores_or_use_future_raw_data(self):
        data = deepcopy(PAYLOAD); del data["stock_price_breadth"]
        data["market_volatility_vix"]["data"].append({"x":(NOW+timedelta(days=1)).timestamp()*1000,"y":999})
        result = ds.parse_cnn(data, NOW)
        self.assertIsNone(result["parts"][2]["score"])
        self.assertEqual(result["parts"][4]["raw_value"], 17.5)
        self.assertEqual(result["score"], 0)

    def test_fetch_uses_public_web_chart_without_credentials(self):
        with patch.object(ds.news_http, "fetch", return_value=json.dumps(PAYLOAD).encode()) as fetch:
            self.assertEqual(ds.fetch_cnn(NOW)["score"], 0)
            args, kw = fetch.call_args
            self.assertEqual(args, (ds.DATA,))
            self.assertNotIn("Authorization", kw["headers"])
            self.assertEqual(kw["headers"]["Referer"], ds.PAGE)


class CollectionTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.thread = patch.object(ds.threading, "Thread").start()
        self.addCleanup(patch.stopall)
        self.path = Path(self.temp.name)/"daily.db"
        self.monitor = ds.DailySentiment(self.path)
        self.monitor._load()

    def test_daily_cutoff_is_beijing_0715_and_restarts_preserve_success(self):
        before = datetime(2026,11,21,23,14,tzinfo=timezone.utc)
        self.assertEqual(ds.daily_slot(before)[0], "2026-11-21")
        self.assertEqual(ds.daily_slot(before+timedelta(minutes=1))[0], "2026-11-22")
        with patch.object(ds, "fetch_cnn", return_value=ds.parse_cnn(PAYLOAD, NOW)) as fetch:
            self.monitor.collect(NOW)
            self.monitor.schedule(NOW+timedelta(hours=1))
            reloaded = ds.DailySentiment(self.path)
            result = reloaded.snapshot(NOW+timedelta(hours=2))
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(len(result["history"]),1)
            self.assertEqual(result["cnn"]["source_time"], SOURCE.isoformat())
            self.assertEqual(result["cnn"]["captured_at"], NOW.isoformat())
            self.assertFalse(result["cnn"]["stale"])
            self.assertEqual(result["smart_money"]["status"], "unavailable")

    def test_failures_preserve_original_times_and_backoff_survives_restart(self):
        with patch.object(ds, "fetch_cnn", return_value=ds.parse_cnn(PAYLOAD, NOW)):
            self.monitor.collect(NOW)
        tomorrow = NOW+timedelta(days=1)
        with patch.object(ds, "fetch_cnn", side_effect=OSError("offline")) as fetch:
            for hour in range(3): self.monitor.collect(tomorrow+timedelta(hours=hour))
            reloaded = ds.DailySentiment(self.path)
            result = reloaded.snapshot(tomorrow+timedelta(hours=4))
            self.assertEqual(fetch.call_count,3)
            self.assertEqual(len(result["history"]),1)
            self.assertIsNotNone(result["error"])
            self.assertEqual(result["cnn"]["captured_at"],NOW.isoformat())
            self.assertEqual(result["cnn"]["source_time"],SOURCE.isoformat())

    def test_concurrent_scheduler_ticks_start_one_worker_and_disabled_never_fetches(self):
        with patch.object(ds.threading, "Thread") as thread:
            for _ in range(5): self.monitor.schedule(NOW)
            self.assertEqual(thread.call_count,2)
            self.assertTrue(self.monitor.pending)
            disabled = ds.DailySentiment(self.path,enabled=False)
            disabled.snapshot(NOW)
            self.assertEqual(thread.call_count,2)


class WebTests(TestCase):
    def test_hosted_daily_data_requires_login_and_does_not_change_main_score(self):
        from test_hosted import HostedRoutesTests
        fixture=HostedRoutesTests(); fixture.setUp()
        try:
            with patch('quant_news_monitor.market_mood.MONITOR.snapshot', return_value={"score":61.1}):
                self.assertEqual(fixture.request('/api/market-mood',overrides={'Authorization':None})[0],401)
                status,_,body=fixture.request('/api/market-mood')
                result=json.loads(body)
                self.assertEqual(status,200); self.assertEqual(result['score'],61.1)
                self.assertIn('daily_sentiment',result)
                self.assertIsNone(result['daily_sentiment']['cnn'])
                self.assertEqual(fixture.request('/api/daily-sentiment',overrides={'Authorization':None})[0],401)
                status,_,body=fixture.request('/api/daily-sentiment')
                self.assertEqual(status,200)
                self.assertIn('smart_money',json.loads(body))
        finally: fixture.tearDown()
