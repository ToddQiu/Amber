import unittest
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.models import Alert, NewsItem, iso_utc, utc_now
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from quant_news_monitor.storage import NewsStore
from quant_news_monitor.trump_monitor import build_trump_factor
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_alerts import evaluate_risk
from test_webapp import make_config


class BusinessRepairTests(unittest.TestCase):
    def news(self, title, **kwargs):
        return NewsItem('US', 'MSFT', title, '', 'manual', 'https://example.com/article', utc_now(), **kwargs)

    def test_coordinated_claims_keep_negation_scope_but_contrast_and_new_subject_reset(self):
        for title in (
            'Microsoft denies that it raised guidance and posted record profit.',
            'Microsoft did not raise guidance and post record profit.',
            'Microsoft previously raised guidance and posted record profit.',
            'Microsoft could raise guidance and post record profit.',
            '微软否认上调指引并且利润创新高',
        ):
            with self.subTest(title=title):
                self.assertEqual(RuleAnalyzer().analyze(self.news(title)).score, 0)
        self.assertLess(RuleAnalyzer().analyze(self.news('Microsoft denies raised guidance but cuts guidance.')).score, 0)
        self.assertGreater(RuleAnalyzer().analyze(self.news('Apple denies raised guidance and Microsoft posts record profit.')).score, 0)

    def test_quote_currency_mismatch_never_valued_or_used_for_risk(self):
        position = dict(market='US', symbol='MSFT', name='Microsoft', currency='CNY', quantity=10, average_cost=80,
                        risk_settings={'enabled': True, 'stop_price': 110, 'weight_max_pct': 50})
        quote = dict(symbol='MSFT', price=100, previous_close=90, change_pct=11.1, currency='USD', status='live', quote_time=iso_utc(utc_now()))
        snapshot = dict(quotes=[quote], fx_rates={'CNY': 1, 'USD': 7}, status='live')
        result = build_portfolio_analysis([position], snapshot, [], [], principal_cny=6000)
        for key in ('price', 'market_value_cny', 'pnl_cny', 'daily_pnl_cny', 'weight_pct'):
            self.assertIsNone(result['positions'][0][key], key)
        self.assertEqual(result['summary']['principal_status'], 'incomplete')
        self.assertFalse(result['positions'][0]['signal_available'])
        self.assertEqual(quote['price'], 100)
        self.assertEqual(position['average_cost'], 80)
        risk, events = evaluate_risk(result, snapshot, {}, utc_now())
        self.assertFalse(events)
        self.assertTrue(all(state['status'] == 'paused' for state in risk['states'].values()))
        result = build_portfolio_analysis([{**position, 'currency': 'USD'}], snapshot, [], [])
        self.assertEqual(result['summary']['total_market_value_cny'], 7000)

    def test_failed_new_version_and_repeated_failures_can_retry_with_backoff(self):
        with TemporaryDirectory() as folder:
            store = NewsStore(Path(folder) / 'news.db')
            item = self.news('Microsoft raises guidance')
            store.add_items([item])
            store.save_analysis(item, replace(RuleAnalyzer().analyze(item), analyzer='old'), utc_now())
            now = utc_now()
            for attempt in range(5):
                store.save_error(item, 'temporary timeout', analyzer='new', now=now)
                self.assertEqual(store.pending_items(analyzer='new', now=now), [])
                now += timedelta(hours=2)
                self.assertEqual(len(store.pending_items(analyzer='new', now=now)), 1)
            store.save_analysis(item, replace(RuleAnalyzer().analyze(item), analyzer='new'), now)
            self.assertEqual(store.pending_items(analyzer='new', now=now), [])

    def test_initial_failure_backoff_applies_without_analyzer_and_recovers_after_three_failures(self):
        with TemporaryDirectory() as folder:
            store = NewsStore(Path(folder) / 'news.db')
            item = self.news('Microsoft raises guidance')
            store.add_items([item])
            now = utc_now()
            for _ in range(4):
                store.save_error(item, 'temporary timeout', analyzer='new', now=now)
                self.assertEqual(store.pending_items(now=now), [])
                now += timedelta(hours=2)
                self.assertEqual(len(store.pending_items(now=now)), 1)
            store.save_analysis(item, RuleAnalyzer().analyze(item), now)
            self.assertEqual(store.pending_items(now=now), [])

    def test_correction_supersedes_current_score_alert_but_keeps_history(self):
        with TemporaryDirectory() as folder:
            store = NewsStore(Path(folder) / 'news.db')
            old = self.news('Microsoft raises guidance')
            store.add_items([old])
            analysis = RuleAnalyzer().analyze(old)
            store.save_analysis(old, analysis, utc_now())
            store.create_alert(Alert(old.fingerprint, utc_now(), old.market, old.symbol, old.title, old.url,
                analysis.score, 'bullish', 'medium', analysis.event_type, analysis.horizon, analysis.summary, ()))
            store.add_items([replace(old, summary='Microsoft denies raised guidance')])
            self.assertEqual(store.recent_alerts(), [])
            correction = replace(old, title='Microsoft denies raised guidance', discovered_at=utc_now(), url=old.url+'?utm_source=rss')
            store.add_items([correction])
            store.save_analysis(correction, RuleAnalyzer().analyze(correction), utc_now())
            store.add_items([old])
            self.assertEqual([row['title'] for row in store.recent_news()], [correction.title])
            self.assertEqual(store.recent_alerts(), [])
            self.assertEqual(store.sentiment_by_symbol(hours=72)[0]['average_score'], 0)
            self.assertEqual(store.count_news(), 2)
            other = replace(old, symbol='AAPL')
            store.add_items([other])
            self.assertEqual([row.symbol for row in store.pending_items()], ['AAPL'])

    def test_policy_signal_decays_even_with_one_post(self):
        now = utc_now()
        post = dict(id='post', text='I will impose additional tariffs on China', created_at=iso_utc(now))
        scores = [build_trump_factor([post], market='US', symbol='MSFT', name='Microsoft', now=now+timedelta(hours=hour))['score'] for hour in (0, 8, 24, 71, 73)]
        self.assertLess(scores[0], 0)
        self.assertAlmostEqual(scores[1], scores[0]*.5, places=3)
        self.assertAlmostEqual(scores[2], scores[0]*.125, places=3)
        self.assertLess(abs(scores[3]), .01)
        self.assertEqual(scores[4], 0)

    def test_new_position_rejects_wrong_quote_currency_before_saving(self):
        with TemporaryDirectory() as folder:
            config = ConfigStore(make_config(Path(folder)))
            before = config.read()
            with self.assertRaisesRegex(ValueError, '币种'):
                config.add_position(dict(market='US', symbol='MSFT', name='Microsoft', currency='CNY', quantity=10, average_cost=80))
            self.assertEqual(config.read(), before)

    def test_legacy_database_migrates_revisions_without_losing_rows_or_merging_home_pages(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'legacy.db'
            # Use the pre-migration schema to test the upgrade path, not only new databases.
            from quant_news_monitor.storage import SCHEMA
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.executescript(SCHEMA)
                for index, (title, url) in enumerate((('Old title', 'https://example.com/report'), ('Corrected title', 'https://example.com/report'), ('Another story', 'https://example.com/'), ('Separate story', 'https://example.com/'))):
                    stamp = iso_utc(utc_now()+timedelta(seconds=index))
                    conn.execute('INSERT INTO news_items(fingerprint,market,symbol,title,news_summary,source,url,published_at,discovered_at,analyzed_at,score) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                        (str(index), 'US', 'MSFT', title, '', 'manual', url, stamp, stamp, stamp, 0))
            store = NewsStore(path)
            self.assertEqual({row['title'] for row in store.recent_news()}, {'Corrected title','Another story','Separate story'})
            NewsStore(path)
            with store._session() as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM news_items').fetchone()[0], 4)
