import copy
from datetime import datetime, timedelta, timezone
import json
import math
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import urlopen

from quant_news_monitor.short_term import analyze_short_term, forecast_minutes, quantile
from quant_news_monitor.webapp import DashboardServer


NOW = datetime(2026, 11, 1, 8, tzinfo=timezone.utc)


def daily_rows(count=250):
    rows = []
    day = datetime(2024, 1, 2, 15, tzinfo=timezone.utc)
    price = 100
    while len(rows) < count:
        if day.weekday() < 5:
            i = len(rows)
            price *= math.exp(.001 + .012 * math.sin(i * .73))
            rows.append(dict(timestamp=day.timestamp(), date=day.date().isoformat(), open=price, high=price*1.01,
                             low=price*.99, close=price, adjusted_close=price, volume=1000))
        day += timedelta(days=1)
    return rows


def minute_rows(count=45):
    start = datetime(2026, 10, 30, 13, 30, tzinfo=timezone.utc)
    rows = []
    for i in range(count):
        price = 100 + i * .1
        rows.append(dict(timestamp=(start + timedelta(minutes=i)).timestamp(), date='2026-10-30',
                         open=price, high=price+.01, low=price-.01, close=price, volume=100 if i<20 else 100*1.1**(i-19)*2))
    return rows


def chart(rows, mode='daily'):
    return dict(candles=rows, interval='1d' if mode=='daily' else '1m', source='isolated fixture', mode=mode)


class ShortTermTests(unittest.TestCase):
    def test_linear_quantile(self):
        self.assertEqual(quantile([0, 10, 20], .25), 5)

    def test_horizons_and_matching_validation_origins(self):
        result = forecast_minutes(minute_rows(250))
        self.assertEqual(len(result['path']), 20)
        self.assertEqual([e['horizon'] for e in result['evaluations']], [5, 10, 20])
        for e in result['evaluations']:
            m=e['metrics']
            self.assertGreater(m['count'], 0)
            self.assertLessEqual(e['nonoverlap']['count'], m['count'])
            self.assertEqual(sum(b['count'] for b in e['blocks']), m['count'])
            for r in e['records']:
                self.assertLessEqual(r['low80'], r['low50'])
                self.assertLessEqual(r['low50'], r['high50'])
                self.assertLessEqual(r['high50'], r['high80'])
                self.assertLessEqual(datetime.fromisoformat(r['matures']).timestamp(), minute_rows(250)[-1]['timestamp'])
                self.assertEqual(datetime.fromisoformat(r['matures']).timestamp()-r['timestamp'],e['horizon']*60)

    def test_appending_future_cannot_change_issued_forecast_or_calibration(self):
        rows=minute_rows(250)
        early=forecast_minutes(rows[:180])
        altered=copy.deepcopy(rows)
        for r in altered[180:]: r['close'] *= 3
        later=forecast_minutes(altered)
        for h in (5,10,20):
            issued=next(r for r in early['path'] if r['horizon']==h)
            record=next(e for e in later['evaluations'] if e['horizon']==h)['records']
            record=next(r for r in record if r['date']==issued['date'])
            for key in issued: self.assertEqual(issued[key], record[key], key)

    def test_flat_series_has_no_fake_skill_or_infinite_scores(self):
        rows=minute_rows(250)
        for r in rows: r['close']=100
        result=forecast_minutes(rows)
        for e in result['evaluations']:
            self.assertIsNone(e['metrics']['skill'])
            self.assertEqual(e['metrics']['coverage80'],1)
        json.dumps(result,allow_nan=False)

    def test_refuses_short_or_fragmented_history(self):
        self.assertFalse(forecast_minutes(minute_rows(90))['available'])
        rows=minute_rows(250)[::2]
        self.assertFalse(forecast_minutes(rows)['available'])

    def test_every_mode_excludes_unclosed_bar_and_keeps_real_ohlcv(self):
        rows=minute_rows(250)
        now=datetime.fromtimestamp(rows[-1]['timestamp']+30,timezone.utc)
        for mode in ('forecast','daily','intraday'):
            result=analyze_short_term(chart(rows,'intraday'),'US','NVDA',mode,now)
            self.assertEqual(result['excluded_bars'],1)
            last=result['result']['history'][-1]
            for key in ('timestamp','open','high','low','close','volume'): self.assertEqual(last[key],rows[-2][key])

    def test_rejects_duplicate_timestamp_invalid_ohlc_and_wrong_interval(self):
        rows=minute_rows()
        for bad in ([*rows, rows[-1]], [{**rows[0], 'low':999999}]):
            with self.assertRaises(ValueError): analyze_short_term(chart(bad,'intraday'),'US','NVDA','daily',NOW)
        for mode in ('forecast','daily','intraday'):
            with self.assertRaises(ValueError): analyze_short_term(chart(daily_rows()),'US','NVDA',mode,NOW)

    def test_validation_does_not_score_across_minute_gaps(self):
        rows=minute_rows(300)
        del rows[155:158]
        result=forecast_minutes(rows)
        left,right=rows[154]['timestamp'],rows[155]['timestamp']
        for e in result['evaluations']:
            for r in e['records']:
                self.assertFalse(r['timestamp']<=left and datetime.fromisoformat(r['matures']).timestamp()>=right)
                self.assertFalse(right<=r['timestamp']<right+20*60)

    def test_warmup_volume_excludes_current_and_one_event_per_run(self):
        result=analyze_short_term(chart(minute_rows(),'intraday'),'US','NVDA','intraday',NOW)['result']
        self.assertEqual(result['history'][19]['state'],'预热中')
        self.assertAlmostEqual(result['history'][20]['average_volume'],100)
        self.assertAlmostEqual(result['history'][20]['ratio'],2.2)
        self.assertEqual(len(result['events']),1)
        self.assertEqual(result['events'][0]['count'],5)
        self.assertEqual(result['events'][0]['timestamp'],minute_rows()[24]['timestamp'])

    def test_gap_and_missing_volume_restart_warmup(self):
        rows=minute_rows()
        rows[22]['volume']=None
        del rows[30]
        result=analyze_short_term(chart(rows,'intraday'),'US','NVDA','intraday',NOW)['result']
        self.assertEqual(result['history'][22]['state'],'成交量不可用')
        self.assertEqual(result['history'][23]['count'],0)
        self.assertEqual(result['history'][30]['state'],'预热中')
        self.assertEqual(result['events'],[])

    def test_incomplete_bar_and_extended_hours_are_excluded(self):
        rows=minute_rows();now=datetime.fromtimestamp(rows[-1]['timestamp']+30,timezone.utc)
        rows[0]['session']='pre'
        result=analyze_short_term(chart(rows,'intraday'),'US','NVDA','intraday',now)
        self.assertEqual(result['excluded_bars'],2)
        self.assertEqual(result['result']['latest']['timestamp'],rows[-2]['timestamp'])

    def test_flat_price_never_forms_directional_run(self):
        rows=minute_rows()
        for r in rows:r.update(open=100,close=100,high=101,low=99)
        result=analyze_short_term(chart(rows,'intraday'),'US','NVDA','intraday',NOW)['result']
        self.assertEqual(result['events'],[])
        self.assertEqual(result['latest']['count'],0)

    def test_cn_lunch_and_us_dst(self):
        rows=minute_rows(1)
        rows[0]['timestamp']=datetime(2026,10,30,4,0,tzinfo=timezone.utc).timestamp()
        self.assertFalse(analyze_short_term(chart(rows,'intraday'),'CN','515000.SS','intraday',NOW)['result']['available'])
        for month,hour in ((1,14),(7,13)):
            rows[0]['timestamp']=datetime(2026,month,5 if month==1 else 6,hour,30,tzinfo=timezone.utc).timestamp()
            self.assertTrue(analyze_short_term(chart(rows,'intraday'),'US','NVDA','intraday',NOW)['result']['available'])

    def test_cache_is_never_described_as_fresh(self):
        source=chart(minute_rows(),'intraday');source['retained_from_cache']=True
        self.assertEqual(analyze_short_term(source,'US','NVDA','intraday',NOW)['result']['status'],'缓存历史')

    def test_endpoint_and_static_resources(self):
        state=SimpleNamespace(portfolio_chart=Mock(return_value=chart(minute_rows(250),'intraday')))
        server=DashboardServer(('127.0.0.1',0),state)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(base+'/api/short-term?market=US&symbol=NVDA') as response:
                self.assertTrue(json.load(response)['result']['available'])
            state.portfolio_chart.assert_called_once_with('US','NVDA','1d','intraday')
            for path in ('/short_term.js','/short_term.css','/'):
                with urlopen(base+path) as response:self.assertEqual(response.status,200)
            with self.assertRaises(HTTPError) as cm:urlopen(base+'/api/short-term?market=XX')
            self.assertEqual(cm.exception.code,400)
            cm.exception.close()
            state.portfolio_chart.side_effect=RuntimeError('offline')
            with self.assertRaises(HTTPError) as cm:urlopen(base+'/api/short-term?market=US&symbol=NVDA')
            self.assertEqual(cm.exception.code,502)
            cm.exception.close()
        finally:server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()
