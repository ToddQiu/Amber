import copy
import json
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from quant_news_monitor.public_gateway import PublicFeed, PublicHandler, GatewayError


class PublicGatewayTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='public-feed-test-')
        self.path = Path(self.directory.name) / 'public.json'
        now = datetime.now(timezone.utc).isoformat()
        self.document = {'schema_version': 1, 'publication': {'approved_for_publication': True,
            'rights_reviewed': True, 'privacy_reviewed': True, 'reviewer': 'synthetic-test-reviewer', 'published_at': now},
            'views': {view: {'data_as_of': now, 'data': {}} for view in ('overview', 'market', 'research')}}
        self.document['views']['overview']['data'] = {'news': [{'title_zh': '合成测试标题', 'polarity': 'bullish',
            'symbol': 'MS', 'market': 'US', 'url': 'https://example.com/synthetic', 'published_at': now}], 'stats': {'news_count': 0}}
        self.feed = PublicFeed(self.path)
        self.write()

    def tearDown(self):
        self.directory.cleanup()

    def write(self):
        self.path.write_text(json.dumps(self.document, ensure_ascii=False), encoding='utf-8')

    def assert_closed(self, view='overview'):
        with self.assertRaises(GatewayError) as caught:
            self.feed.snapshot(view)
        self.assertEqual(caught.exception.status, 503)
        self.assertNotIn(str(self.path), str(caught.exception))

    def test_anonymous_feed_preserves_direction_and_source_time_without_desktop_reads(self):
        with patch('quant_news_monitor.mini_gateway.read_json', side_effect=AssertionError('Desktop reads forbidden')):
            result = self.feed.snapshot('overview')
        self.assertEqual(result['audience'], 'public')
        self.assertEqual(result['data_as_of'], self.document['views']['overview']['data_as_of'])
        self.assertEqual(result['data']['news'][0]['stance'], 'bullish')
        self.assertEqual(result['data']['stats']['news_count'], 0)
        self.assertNotIn('reviewer', result)

    def test_all_three_approvals_are_required(self):
        original = copy.deepcopy(self.document)
        for flag in ('approved_for_publication', 'rights_reviewed', 'privacy_reviewed'):
            for value in (False, 'true', 1):
                with self.subTest(flag=flag, value=value):
                    self.document = copy.deepcopy(original)
                    self.document['publication'][flag] = value
                    self.write()
                    self.assert_closed()

    def test_private_keys_in_any_view_block_whole_publication(self):
        original = copy.deepcopy(self.document)
        for field in ('portfolio', 'portfolios', 'portfolio_risk_events', 'positions', 'settings', 'token', 'openid', 'principal_cny'):
            with self.subTest(field=field):
                self.document = copy.deepcopy(original)
                self.document['views']['research']['data'] = {'items': [{'evidence': [{field: 'private-test-only'}]}]}
                self.write()
                self.assert_closed()

    def test_no_owner_view_extra_fields_or_mutation(self):
        with self.assertRaises(GatewayError) as caught:
            self.feed.snapshot('portfolio')
        self.assertEqual(caught.exception.status, 404)
        self.document['views']['overview']['data']['unknown'] = 'private'
        self.write()
        self.assert_closed()

    def test_invalid_rows_or_future_data_time_fail_closed(self):
        original = copy.deepcopy(self.document)
        for rows in ({}, [None], 'not-a-list'):
            self.document = copy.deepcopy(original)
            self.document['views']['overview']['data']['news'] = rows
            self.write()
            self.assert_closed()
        self.document = copy.deepcopy(original)
        self.document['views']['market']['data_as_of'] = '2999-01-01T00:00:00Z'
        self.write()
        self.assert_closed()

    def test_draft_or_corrupt_replacement_never_falls_back_to_approved_data(self):
        self.feed.snapshot('overview')
        self.document['publication']['approved_for_publication'] = False
        self.write()
        self.assert_closed()
        self.path.write_text('{broken', encoding='utf-8')
        self.assert_closed()
        self.path.unlink()
        self.assert_closed()

    def test_publication_time_and_missing_review_require_validation(self):
        original = copy.deepcopy(self.document)
        for field, value in [('published_at', ''), ('published_at', '2026-10-09'),
                             ('published_at', '2999-01-01T00:00:00Z'), ('reviewer', ' ')]:
            self.document = copy.deepcopy(original)
            self.document['publication'][field] = value
            self.write()
            self.assert_closed()

    def test_bounded_file_and_response(self):
        self.path.write_bytes(b' ' * 1_000_001)
        self.assert_closed()
        self.document['views']['research']['data'] = {'items': [{'facts': '长' * 10000}] * 15}
        self.write()
        self.assert_closed('research')

    def test_http_public_is_read_only_and_owner_paths_are_unreachable(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), PublicHandler)
        server.feed = self.feed
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(base + '/public/v1/overview', timeout=3) as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertTrue(json.load(response)['read_only'])
            for path, method, status in [('/public/v1/portfolio', 'GET', 404), ('/mini/v1/portfolio', 'GET', 404),
                    ('/api/dashboard', 'GET', 404), ('/public/v1/overview?view=portfolio', 'GET', 404),
                    ('/public/v1/overview', 'POST', 405), ('/public/v1/research', 'DELETE', 405)]:
                with self.subTest(path=path, method=method), self.assertRaises(HTTPError) as caught:
                    urlopen(Request(base + path, method=method), timeout=3)
                self.assertEqual(caught.exception.code, status)
                caught.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == '__main__':
    unittest.main()
