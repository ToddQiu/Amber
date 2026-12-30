from datetime import datetime, timezone
import json
import math
from statistics import stdev
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.request import urlopen
from urllib.error import HTTPError

from test_short_term import minute_rows, chart, NOW
from quant_news_monitor.short_term import analyze_short_term
from quant_news_monitor.webapp import DashboardServer


class PriceProjectionTests(unittest.TestCase):
    def result(self, hours=24, now=None):
        rows = minute_rows(250)
        now = now or datetime(2026, 10, 30, 18, tzinfo=timezone.utc)
        return analyze_short_term(chart(rows,'intraday'), 'US', 'NVDA', 'forecast', now, hours=hours)['result']

    def test_minutes_generate_projection_and_explain_basis(self):
        result = self.result()
        self.assertTrue(result['available'])
        self.assertEqual(result['hours'], 24)
        self.assertEqual(result['basis'], 'minute')
        self.assertGreater(len(result['path']), 1)
        self.assertGreater(len(result['reasons']), 2)
        self.assertIn('分钟', ' '.join(result['warnings']))
        self.assertEqual(result['interval'],'1m')
        self.assertTrue(all('volume' not in p and 'open' not in p for p in result['path']))

    def test_custom_end_is_exact_and_ranges_contain_point(self):
        r = self.result(hours=54)
        self.assertEqual(r['end_timestamp'] - r['start_timestamp'], 54*3600)
        self.assertEqual(r['path'][-1]['timestamp'], r['end_timestamp'])
        for p in r['path']:
            self.assertLessEqual(p['low'], p['price'])
            self.assertGreaterEqual(p['high'], p['price'])
        self.assertGreater(r['path'][-1]['trading_days'], r['path'][0]['trading_days'])

    def test_basis_explains_actual_band_formula_without_claiming_coverage(self):
        r = self.result(now=NOW)
        basis = r['projection_basis']
        prices = [row['close'] for row in minute_rows(250)[-21:]]
        sigma = stdev(math.log(b / a) for a, b in zip(prices, prices[1:]))
        self.assertEqual(basis['volatility_sample_count'], 20)
        self.assertAlmostEqual(basis['minute_std_pct'], sigma * 100)
        self.assertFalse(basis['calibrated'])
        self.assertIsNone(basis['coverage'])
        self.assertTrue(basis['market_closed'])
        for point in r['path']:
            spread = 2 * sigma * math.sqrt(point['trading_minutes'])
            self.assertAlmostEqual(point['low'], point['price'] * math.exp(-spread))
            self.assertAlmostEqual(point['high'], point['price'] * math.exp(spread))
        self.assertAlmostEqual(basis['full_lower_pct'], (r['path'][-1]['low'] / r['anchor_price'] - 1) * 100)
        self.assertAlmostEqual(basis['full_upper_pct'], (r['path'][-1]['high'] / r['anchor_price'] - 1) * 100)

    def test_model_horizon_is_distinct_from_display_hours(self):
        for model, cap in (('trend20', 20), ('trend60', 60), ('revert60', 30)):
            with self.subTest(model=model):
                r = analyze_short_term(chart(minute_rows(250), 'intraday'), 'US', 'NVDA',
                                       'forecast', NOW, hours=24, model_id=model)['result']
                basis = r['projection_basis']
                point = next(p for p in r['path'] if p['timestamp'] == basis['horizon_timestamp'])
                self.assertEqual(basis['model_horizon_minutes'], cap)
                self.assertEqual(basis['effective_horizon_minutes'], cap)
                self.assertEqual(point['trading_minutes'], cap)
                self.assertEqual(basis['horizon_price'], point['price'])
                self.assertAlmostEqual(basis['horizon_change_pct'], (point['price'] / r['anchor_price'] - 1) * 100)
                self.assertEqual(basis['display_hours'], 24)
                self.assertEqual(basis['trading_minutes'], 390)
                self.assertIn('展示窗口', r['summary'])
                self.assertTrue(all(p['price'] == point['price'] for p in r['path'] if p['trading_minutes'] >= cap))

    def test_weekend_forecast_starts_at_next_session_instead_of_empty_flat_window(self):
        r = self.result(now=NOW)
        self.assertGreater(r['trading_minutes'], 0)
        self.assertEqual(r['start_timestamp'],datetime(2026,11,2,14,30,tzinfo=timezone.utc).timestamp())
        self.assertEqual(r['end_timestamp']-r['start_timestamp'],24*3600)
        self.assertGreater(len({p['price'] for p in r['path']}),1)
        self.assertTrue(r['starts_next_session'])

    def test_open_session_keeps_now_and_after_close_uses_next_weekday(self):
        now=datetime(2026,10,30,18,tzinfo=timezone.utc)
        r=self.result(now=now)
        self.assertEqual(r['start_timestamp'],now.timestamp())
        self.assertFalse(r['starts_next_session'])
        r=self.result(now=datetime(2026,10,30,21,tzinfo=timezone.utc))
        self.assertEqual(r['start_timestamp'],datetime(2026,11,2,14,30,tzinfo=timezone.utc).timestamp())
        self.assertTrue(r['starts_next_session'])

    def test_lunch_moves_start_to_afternoon_session(self):
        rows=minute_rows()
        opening=datetime(2026,10,30,1,30,tzinfo=timezone.utc).timestamp()
        for i,row in enumerate(rows):row['timestamp']=opening+i*60
        r=analyze_short_term(chart(rows,'intraday'),'CN','515000.SS','forecast',datetime(2026,10,30,4,tzinfo=timezone.utc),hours=1)['result']
        self.assertEqual(r['start_timestamp'],datetime(2026,10,30,5,tzinfo=timezone.utc).timestamp())
        self.assertEqual(r['trading_minutes'],60)

    def test_flat_price_history_does_not_get_invented_future_movement(self):
        rows=minute_rows()
        for row in rows:row.update(open=100,high=100,low=100,close=100)
        r=analyze_short_term(chart(rows,'intraday'),'US','SOXX','forecast',NOW)['result']
        self.assertGreater(r['trading_minutes'],0)
        self.assertTrue(all(p['price']==p['low']==p['high']==100 for p in r['path']))

    def test_long_forecast_keeps_each_daily_checkpoint(self):
        result=self.result(hours=168)
        stamps={p['timestamp']-result['start_timestamp'] for p in result['path']}
        for hour in range(24,169,24):self.assertIn(hour*3600,stamps)

    def test_invalid_duration_is_rejected(self):
        for hours in (0,721,1.5,True):
            with self.subTest(hours=hours), self.assertRaises(ValueError): self.result(hours=hours)

    def test_old_or_insufficient_data_is_not_presented_as_current(self):
        r=self.result(now=datetime(2026,12,1,tzinfo=timezone.utc))
        self.assertFalse(r['available'])
        r=analyze_short_term(chart(minute_rows(10),'intraday'), 'US', 'NVDA', 'forecast', NOW, hours=24)['result']
        self.assertFalse(r['available'])

    def test_recent_unadjusted_split_is_not_forecast_as_a_trend(self):
        rows=minute_rows()
        for row in rows[-5:]:
            for key in ('open','high','low','close'): row[key] /= 10
        r=analyze_short_term(chart(rows,'intraday'),'US','NVDA','forecast',NOW,hours=24)['result']
        self.assertFalse(r['available'])
        self.assertIn('跳变',r['reason'])

    def test_gap_resets_forecast_window_and_missing_volume_stays_missing(self):
        rows=minute_rows(250)
        del rows[-10]
        r=analyze_short_term(chart(rows,'intraday'),'US','NVDA','forecast',NOW)['result']
        self.assertFalse(r['available'])
        rows=minute_rows(250);rows[-1]['volume']=None
        r=analyze_short_term(chart(rows,'intraday'),'US','NVDA','forecast',NOW)['result']
        self.assertTrue(r['available'])
        self.assertIsNone(r['history'][-1]['volume'])
        self.assertIn('不完整',r['reasons'][-1]['detail'])

    def test_long_horizon_does_not_multiply_short_trend_indefinitely(self):
        r=self.result(hours=720)
        mature=[p for p in r['path'] if p['trading_minutes']>=20]
        self.assertGreater(len(mature),1)
        self.assertTrue(all(p['price']==mature[0]['price'] for p in mature))
        json.dumps(r,allow_nan=False)

    def test_endpoint_forwards_hours_and_rejects_invalid_before_fetch(self):
        state=SimpleNamespace(portfolio_chart=Mock(return_value=chart(minute_rows(250),'intraday')))
        server=DashboardServer(('127.0.0.1',0),state)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}/api/short-term?market=US&symbol=NVDA&mode=forecast&hours='
        try:
            with patch('quant_news_monitor.webapp_routes.analyze_short_term', return_value={'result':'ok'}) as analyze:
                with urlopen(base+'54') as response:self.assertEqual(json.load(response),{'result':'ok'})
                self.assertEqual(analyze.call_args.kwargs, {'hours':54})
                self.assertEqual(analyze.call_args.args[3], 'forecast')
                state.portfolio_chart.assert_called_once_with('US','NVDA','1d','intraday')
            state.portfolio_chart.reset_mock()
            for value in ('0','721','nan','1.5'):
                with self.assertRaises(HTTPError) as cm:urlopen(base+value)
                self.assertEqual(cm.exception.code,400)
                cm.exception.close()
            state.portfolio_chart.assert_not_called()
        finally:server.shutdown();server.server_close();thread.join()


if __name__ == '__main__': unittest.main()
