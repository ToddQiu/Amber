from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from quant_news_monitor.short_term import analyze_short_term, project_price
from quant_news_monitor.short_term_research import MinuteResearch
from test_short_term import minute_rows, chart, NOW
from test_short_term_research import multi_day, chart as research_chart


class ForecastDurationTests(unittest.TestCase):
    def setUp(self):
        self.rows = minute_rows()
        self.now = datetime.fromtimestamp(self.rows[-1]['timestamp'] + 60, timezone.utc)
        self.chart = chart(self.rows, 'intraday')

    def test_minute_requests_control_the_actual_path_end_and_labels(self):
        labels = {1: '1分钟', 5: '5分钟', 10: '10分钟', 59: '59分钟',
                  60: '1小时', 90: '1小时30分钟', 120: '2小时'}
        for duration, label in labels.items():
            with self.subTest(minutes=duration):
                result = analyze_short_term(self.chart, 'US', 'NVDA', 'forecast',
                                            self.now, minutes=duration)['result']
                self.assertTrue(result['available'])
                self.assertEqual(result['duration_minutes'], duration)
                self.assertEqual(result['duration_label'], label)
                self.assertEqual(result['hours'], duration / 60)
                self.assertEqual(result['start_timestamp'], self.now.timestamp())
                self.assertEqual(result['end_timestamp'] - result['start_timestamp'], duration * 60)
                self.assertEqual(result['path'][0]['timestamp'], result['start_timestamp'])
                self.assertEqual(result['path'][-1]['timestamp'], result['end_timestamp'])
                self.assertEqual(result['trading_minutes'], duration)
                self.assertEqual(result['projection_basis']['display_minutes'], duration)
                self.assertIn(label, result['summary'])
                self.assertEqual(result['projection_basis']['effective_horizon_minutes'], min(duration, 20))
                if duration == 1:
                    self.assertEqual(len(result['path']), 2)

    def test_legacy_integer_hours_and_default_still_work(self):
        for kwargs, duration in [({}, 1440), ({'hours': 1}, 60), ({'hours': 24}, 1440),
                                  ({'hours': 720}, 43200), ({'minutes': 43200}, 43200)]:
            with self.subTest(kwargs=kwargs):
                result = analyze_short_term(self.chart, 'US', 'NVDA', 'forecast',
                                            self.now, **kwargs)['result']
                self.assertEqual(result['duration_minutes'], duration)
                self.assertEqual(result['end_timestamp'] - result['start_timestamp'], duration * 60)
        old = project_price(self.rows, 'US', self.now, 1)
        minute = project_price(self.rows, 'US', self.now, minutes=60)
        self.assertEqual(old['path'], minute['path'])

    def test_invalid_minutes_and_ambiguous_units_are_rejected(self):
        for duration in (0, -1, 1.5, True, False, None, 43201, '5'):
            with self.subTest(minutes=duration):
                with self.assertRaises(ValueError):
                    analyze_short_term(self.chart, 'US', 'NVDA', 'forecast', self.now, minutes=duration)
                with self.assertRaises(ValueError):
                    project_price(self.rows, 'US', self.now, minutes=duration)
        for kwargs in ({'hours': 1, 'minutes': 60}, {'hours': 24, 'minutes': 5},
                       {'hours': None, 'minutes': 5}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                analyze_short_term(self.chart, 'US', 'NVDA', 'forecast', self.now, **kwargs)

    def test_closed_market_starts_next_open_then_uses_the_selected_minutes(self):
        opening = datetime(2026, 11, 2, 14, 30, tzinfo=timezone.utc).timestamp()
        for duration in (1, 5, 120):
            with self.subTest(minutes=duration):
                result = analyze_short_term(self.chart, 'US', 'NVDA', 'forecast',
                                            NOW, minutes=duration)['result']
                self.assertTrue(result['starts_next_session'])
                self.assertEqual(result['start_timestamp'], opening)
                self.assertEqual(result['end_timestamp'], opening + duration * 60)
                self.assertEqual(result['trading_minutes'], duration)


class ForecastDurationArchiveTests(unittest.TestCase):
    def test_manual_records_freeze_selected_duration_and_exact_due_time(self):
        rows = multi_day(1, 180)
        now = datetime.fromtimestamp(rows[-1]['timestamp'] + 60, timezone.utc)
        with TemporaryDirectory() as folder:
            engine = MinuteResearch(Path(folder) / 'minutes.db',
                                    Mock(return_value=research_chart(rows)), now=lambda: now)
            try:
                for duration in (1, 5, 10, 59, 60, 90, 120):
                    with self.subTest(minutes=duration):
                        issued = engine.issue('US', 'SOXX', research_chart(rows), minutes=duration)
                        record = engine.record(issued['forecast_id'])
                        stored = record['forecast']['result']
                        self.assertEqual(stored['duration_minutes'], duration)
                        self.assertEqual(stored['duration_label'], issued['result']['duration_label'])
                        self.assertEqual(stored['hours'], duration / 60)
                        self.assertEqual(stored['end_timestamp'], now.timestamp() + duration * 60)
                        self.assertEqual(stored['path'], issued['result']['path'])
                        with engine.db() as db:
                            due = db.execute('SELECT due FROM forecasts WHERE id=?',
                                             (issued['forecast_id'],)).fetchone()[0]
                        self.assertEqual(due, stored['end_timestamp'])
                with self.assertRaises(ValueError):
                    engine.issue('US', 'SOXX', research_chart(rows), hours=1, minutes=60)
            finally:
                engine.shutdown()


if __name__ == '__main__':
    unittest.main()
