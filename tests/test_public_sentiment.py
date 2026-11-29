from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from quant_news_monitor import daily_sentiment as ds
from quant_news_monitor import public_sentiment as ps

NOW = datetime(2026, 11, 22, 4, tzinfo=timezone.utc)
ROWS = [{"DT":"2026-11-19T00:00:00.000Z","Close":6930,"indicator_Close":.3,"indicator2_Close":.7},
        {"DT":"2026-11-20T00:00:00.000Z","Close":6910,"indicator_Close":.27,"indicator2_Close":.79}]
RAW = '0:["$@1",null]\n1:' + json.dumps(ROWS)


class PublicSeriesTests(TestCase):
    def test_public_action_comes_from_current_homepage_bundle(self):
        action='a'*40
        script='["model_dumb_money","model_smart_money"];a.d(t,{Rl:function(){return s},cg:function(){return o}}),a(1);var n=a(2);let o=(0,n.Z)("'+action+'");'
        urls=[]
        def fetch(url): urls.append(url);return script.encode()
        self.assertEqual(ps.homepage_action('<script src="/_next/static/chunks/chart-123.js">',fetch),action)
        self.assertEqual(urls,[ps.PAGE+'_next/static/chunks/chart-123.js'])
        with self.assertRaises(ValueError):ps.homepage_action('<script src="/_next/static/chunks/chart-123.js">',lambda _:b'login required')

    def test_real_units_dates_gaps_and_future_points(self):
        rows=deepcopy(ROWS)+[{**ROWS[0],"DT":"2026-12-01T00:00:00Z"},{**ROWS[0],"DT":"2026-11-21T00:00:00Z","indicator_Close":None}]
        value=ps.parse_smart_money('1:'+json.dumps(rows),NOW)
        self.assertEqual((value['smart'],value['dumb'],value['spread']),(79,27,52))
        self.assertEqual(value['date'],'2026-11-20')
        self.assertEqual(len(value['history']),2)
        zero=ps.parse_smart_money('1:'+json.dumps([{**ROWS[0],"indicator_Close":0,"indicator2_Close":0}]),NOW)
        self.assertEqual(zero['smart'],0)
        for bad in (True,101,-.1,float('nan')):
            with self.assertRaises(ValueError):ps.parse_smart_money('1:'+json.dumps([{**ROWS[0],"indicator2_Close":bad}]),NOW)
        with self.assertRaises(ValueError):ps.parse_smart_money('1:'+json.dumps(ROWS+[{**ROWS[0],"Close":1}]),NOW)
        with self.assertRaises(ValueError):ps.parse_smart_money('<html>Please sign in</html>',NOW)

    def test_daily_persistence_independent_failure_and_compact_snapshot(self):
        with TemporaryDirectory() as temp, patch.object(ds.threading,'Thread'), patch.object(ps,'fetch_smart_money',return_value=ps.parse_smart_money(RAW,NOW)) as fetch:
            monitor=ds.DailySentiment(Path(temp)/'daily.db');monitor._load();monitor.smart._load()
            monitor.smart.collect(NOW)
            monitor.smart.schedule(NOW+timedelta(minutes=10))
            self.assertEqual(fetch.call_count,1)
            loaded=ds.DailySentiment(monitor.path)
            compact=loaded.snapshot(NOW)['smart_money']
            self.assertNotIn('history',compact['data'])
            curves=loaded.snapshot(NOW,curves=True)['smart_money']
            self.assertEqual(len(curves['data']['history']),2)
            self.assertEqual(curves['data']['captured_at'],NOW.isoformat())
            with patch.object(ps,'fetch_smart_money',side_effect=OSError('offline')):
                loaded.smart.collect(NOW+timedelta(days=1))
            failed=loaded.smart.snapshot(NOW+timedelta(days=1),curves=True)
            self.assertIsNotNone(failed['error'])
            self.assertEqual(failed['data']['date'],'2026-11-20')
            self.assertEqual(failed['data']['captured_at'],NOW.isoformat())
            self.assertFalse(loaded.state.get('success',False))

    def test_cnn_historical_curve_has_original_dates_not_capture_dates(self):
        payload={'fear_and_greed':{'score':10,'rating':'extreme fear','timestamp':'2026-11-20T23:59:52Z'},
                 'fear_and_greed_historical':{'data':[{'x':'2026-11-19T23:59:52Z','y':0},{'x':'2026-11-20T23:59:52Z','y':10},{'x':'2026-12-01T00:00:00Z','y':20}]}}
        history=ds.parse_cnn(payload,NOW)['history']
        self.assertEqual(history,[{'date':'2026-11-19','score':0},{'date':'2026-11-20','score':10}])
