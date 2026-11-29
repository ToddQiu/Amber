import copy
import unittest
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory

import test_research_final
from quant_news_monitor.portfolio_research import event_key, news_events, remember_events


class EventLinkageTests(unittest.TestCase):
    def test_news_leads_preserve_receipt_and_refuse_multi_company_or_cancelled_dates(self):
        now = '2026-10-23T12:00:00+00:00'
        post = dict(title='Company earnings 2026-10-30', targets=['US:AAPL'], url='https://example.com/story', published_at='2026-10-20T12:00:00Z', observed_at='2026-10-22T12:00:00Z')
        self.assertEqual(news_events([post], 'US:AAPL', now)[0]['observed_at'], '2026-10-22T12:00:00+00:00')
        for change in [dict(targets=['US:AAPL', 'US:MSFT']), dict(title='Earnings postponed 2026-10-30'), dict(observed_at='2099-01-01'), dict(title='财报 2026-02-30'), dict(published_at='2026-01-01'), dict(title='财报另行通知。2026-10-30为其他事项')]:
            self.assertEqual(news_events([{**post, **change}], 'US:AAPL', now), [])
        self.assertEqual(len(news_events([post, post], 'US:AAPL', now)), 1)

    def test_remember_date_specific_first_seen_without_resetting_on_refresh(self):
        e = dict(target='US:AAPL', title='财报', source_url='https://example.com/', date='2026-10-30', status='estimated', observed_at='2026-10-23')
        old = {**e, 'first_observed_at': '2026-10-01'}
        self.assertEqual(remember_events([dict(e)], [old])[0]['first_observed_at'], '2026-10-01')
        self.assertEqual(remember_events([{**e, 'date': '2026-11-01'}], [old])[0]['first_observed_at'], e['observed_at'])
        self.assertNotEqual(event_key(e), event_key({**e, 'source_url': 'https://other.example/'}))

    def test_selected_freeze_scope_conflicts_reschedule_and_late_receipt(self):
        helper = test_research_final.ResearchFinalTests()
        with TemporaryDirectory() as folder:
            service, _ = helper.setup_service(folder)
            e = service.data['events'][0]
            e['kind'] = 'earnings'
            service.data['events'].append({**e, 'title': 'Product launch', 'kind': 'launch', 'source_url': 'https://example.com/product'})
            service.data['posts'] = [dict(target='US:AAPL', title='Future input', observed_at='2099-01-01', published_at='2099-01-01')]
            payload = {**helper.payload(), 'event_key': event_key(e), 'event_date': e['date']}
            frozen = service.freeze(payload)
            self.assertEqual(len(frozen['inputs']['events']), 1)
            self.assertEqual(frozen['inputs']['posts'], [])
            original = copy.deepcopy(service.data)
            for changes in [dict(status='cancelled'), dict(date_conflict=True), dict(data_as_of='2020-01-01'), dict(date=(datetime.now(timezone.utc)+timedelta(days=8)).date().isoformat())]:
                service.data = copy.deepcopy(original)
                service.data['events'][0].update(changes)
                with self.assertRaises(ValueError): service.freeze(payload)
            service.data = copy.deepcopy(original)
            service.data['events'].append({**e, 'source_url': 'https://other.example/report', 'date': (datetime.now(timezone.utc)+timedelta(days=9)).date().isoformat()})
            with self.assertRaisesRegex(ValueError, '冲突'): service.freeze(payload)
            self.assertEqual(len(service.snapshot()['records']), 1)


if __name__ == '__main__': unittest.main()
