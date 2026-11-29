from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from quant_news_monitor.instrument_environment import environment_evidence


NOW = datetime(2026, 11, 13, 8, tzinfo=timezone.utc)


def row(**overrides):
    return {'title': '央行利率政策影响融资成本', 'summary': '公开市场报道摘要',
            'source': '新闻来源', 'url': 'https://example.org/policy',
            'published_at': '2026-11-12T08:00:00+00:00', **overrides}


class EnvironmentTests(TestCase):
    def setUp(self):
        self.config = SimpleNamespace(sources=SimpleNamespace(google_news_rss=True, bing_news_rss=False))
        self.public = {'market': 'CN', 'symbol': '601169.SS', 'name': '北京银行', 'industry': 'Regional Banks',
                       'quantity': 'private-quantity', 'entry_analysis': 'private-research'}

    def test_filters_dates_links_and_duplicates_and_sends_only_public_query(self):
        macro = [row(), row(), row(url='https://example.org/future', published_at='2026-11-14T08:00:00+00:00'),
                 row(url='javascript:alert(1)'), row(url='https://example.org/old', published_at='2026-10-01T08:00:00+00:00'),
                 row(url='https://example.org/unrelated', title='体育赛事最新赛果')]
        industry = [row(title='银行业贷款需求变化', url='https://example.org/banks'), row()]
        with patch('quant_news_monitor.instrument_environment.fetch_market_news', return_value=macro) as fetch, \
             patch('quant_news_monitor.instrument_environment._fetch_rss', return_value=industry) as rss:
            result = environment_evidence(self.config, self.public, NOW)
        fetch.assert_called_once_with('CN', NOW)
        self.assertEqual([item['id'] for item in result], ['N20', 'N21'])
        self.assertEqual([item['kind'] for item in result], ['macro', 'industry'])
        query = parse_qs(urlsplit(rss.call_args.args[0]).query)['q'][0]
        self.assertIn('Regional Banks', query)
        self.assertNotIn('private', query)
        self.assertEqual(rss.call_args.kwargs['cache_seconds'], 60)

    def test_empty_or_disabled_sources_do_not_invent_environment(self):
        with patch('quant_news_monitor.instrument_environment.fetch_market_news', side_effect=OSError('offline')), \
             patch('quant_news_monitor.instrument_environment._fetch_rss', return_value=[]):
            self.assertEqual(environment_evidence(self.config, self.public, NOW), [])
        self.config.sources.google_news_rss = False
        with patch('quant_news_monitor.instrument_environment._fetch_rss') as fetch:
            self.assertEqual(environment_evidence(self.config, self.public, NOW), [])
            fetch.assert_not_called()

    def test_missing_or_invalid_dates_are_rejected_not_replaced_with_now(self):
        rows = [row(url=f'https://example.org/{i}', published_at=value)
                for i, value in enumerate((None, '', ' ', 'invalid-date', '2026-13-40', 12345))]
        rows.append({key: value for key, value in row().items() if key != 'published_at'})
        with patch('quant_news_monitor.instrument_environment.fetch_market_news', return_value=rows), \
             patch('quant_news_monitor.instrument_environment._fetch_rss', return_value=rows), \
             patch('quant_news_monitor.models.utc_now', side_effect=AssertionError('must not invent publication time')):
            self.assertEqual(environment_evidence(self.config, self.public, NOW), [])

    def test_etf_queries_its_index_industry_not_generic_fund_classification(self):
        public = {**self.public, 'asset_type': 'etf', 'industry': 'Investment Trusts/Mutual Funds',
                  'investment_focus': '半导体指数'}
        with patch('quant_news_monitor.instrument_environment.fetch_market_news', return_value=[]), \
             patch('quant_news_monitor.instrument_environment._fetch_rss', return_value=[]) as rss:
            environment_evidence(self.config, public, NOW)
        query = parse_qs(urlsplit(rss.call_args.args[0]).query)['q'][0]
        self.assertIn('半导体指数', query)
        self.assertNotIn('Investment Trusts', query)
        self.assertEqual(parse_qs(urlsplit(rss.call_args.args[0]).query)['gl'], ['CN'])

    def test_bing_fallback_normalizes_publisher_link_and_limits_evidence(self):
        self.config.sources.bing_news_rss = True
        items = [row(url=f'https://example.org/{i}') for i in range(10)]
        with patch('quant_news_monitor.instrument_environment.fetch_market_news', side_effect=OSError('offline')), \
             patch('quant_news_monitor.instrument_environment._fetch_rss', return_value=items):
            result = environment_evidence(self.config, self.public, NOW)
        self.assertLessEqual(len(result), 6)
        self.assertEqual(len({item['url'] for item in result}), len(result))
        self.assertTrue(all(item['source'] and item['as_of'] for item in result))
