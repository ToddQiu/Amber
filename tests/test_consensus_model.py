import io
import json
import unittest
from unittest.mock import patch

from quant_news_monitor.portfolio_research import fetch_consensus


class ConsensusSourceTests(unittest.TestCase):
    def payload(self):
        return {'data': {'symbol': 'msft', 'yearlyForecast': {'asOf': None, 'rows': [
            {'fiscalEnd': 'Jun 2027', 'consensusEPSForecast': 10, 'lowEPSForecast': 8,
             'highEPSForecast': 12, 'noOfEstimates': 20, 'up': 4, 'down': 1}]}}}

    def fetch(self, payload):
        with patch('quant_news_monitor.portfolio_research.urlopen', return_value=io.BytesIO(json.dumps(payload).encode())) as call:
            result = fetch_consensus('US:MSFT')
        self.assertIn('/analyst/MSFT/earnings-forecast', call.call_args.args[0].full_url)
        return result

    def test_keeps_source_values_no_fabricated_currency_or_update_date(self):
        result = self.fetch(self.payload())
        self.assertEqual(result['annual']['rows'][0]['consensusEPSForecast'], 10)
        self.assertEqual(result['annual']['rows'][0]['noOfEstimates'], 20)
        self.assertIsNone(result['annual']['asOf'])
        self.assertNotIn('currency', result)
        self.assertEqual(result['target'], 'US:MSFT')
        self.assertIn('observed_at', result)

    def test_wrong_identity_empty_quarterly_and_malformed_payloads_fail(self):
        wrong = self.payload()
        wrong['data']['symbol'] = 'AAPL'
        for payload in [wrong, None, {'data': None}, {'data': {'symbol': 'MSFT', 'quarterlyForecast': {}}},
                        {'data': {'symbol': 'MSFT', 'yearlyForecast': {'rows': [{}]}}},
                        {'data': {'symbol': 'MSFT', 'yearlyForecast': {'rows': []}}}]:
            with self.assertRaises(ValueError):
                self.fetch(payload)
        with self.assertRaises(ValueError):
            fetch_consensus('HK:0700.HK')

    def test_response_size_is_bounded(self):
        with patch('quant_news_monitor.portfolio_research.urlopen', return_value=io.BytesIO(b'x' * 100001)):
            with self.assertRaisesRegex(ValueError, '过大'):
                fetch_consensus('US:MSFT')


if __name__ == '__main__':
    unittest.main()
