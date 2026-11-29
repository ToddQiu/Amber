import unittest
import json
from urllib.error import HTTPError
from unittest.mock import patch

import test_webapp


class AutomaticMovementEndpointTests(unittest.TestCase):
    def test_get_starts_automatic_checks_without_model_or_client_supplied_prices(self):
        fixture = test_webapp.DashboardServerTests()
        fixture.setUp()
        try:
            payload = {'status': 'running', 'analysis': {'method': 'automatic'}}
            service = fixture.state.movement_investigation
            with patch.object(service, 'ensure', return_value=payload) as ensure, \
                 patch.object(service, 'request') as model_request, \
                 patch.object(service, 'snapshot') as snapshot:
                status, result = fixture.request('/api/movements/investigation?automatic=1&market=HK&symbol=2687&price=999')
                self.assertEqual(status, 200)
                self.assertEqual(result, payload)
                ensure.assert_called_once_with('HK', '2687', force=False)
                fixture.request('/api/movements/investigation?automatic=1&force=1&market=HK&symbol=2687')
                ensure.assert_called_with('HK', '2687', force=True)
                model_request.assert_not_called()
                snapshot.assert_not_called()
        finally:
            fixture.tearDown()

    def test_invalid_identity_is_reported_and_does_not_start_a_model_job(self):
        fixture = test_webapp.DashboardServerTests()
        fixture.setUp()
        try:
            with patch.object(fixture.state.movement_investigation, 'ensure', side_effect=ValueError('标的不存在')):
                with self.assertRaises(HTTPError) as caught:
                    fixture.request('/api/movements/investigation?automatic=1&market=HK&symbol=wrong')
                self.assertEqual(caught.exception.code, 400)
                self.assertIn('标的不存在', json.load(caught.exception)['error'])
        finally:
            fixture.tearDown()
