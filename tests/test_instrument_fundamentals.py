import json
import unittest
from unittest.mock import patch

from quant_news_monitor.instrument_fundamentals import (
    company_profile_evidence, fund_evidence, foreign_fund_evidence,
)


class ProfileTests(unittest.TestCase):
    def test_company_dates_stay_distinct_and_response_must_match_security(self):
        payload = {'Code': 'SH601169', 'SecurityCode': '601169',
                   'jbzl': {'gsmc': '北京银行', 'jyfw': '吸收存款；发放贷款', 'sshy': '银行'},
                   'fxxg': {'clrq': '1996-01-29', 'ssrq': '2007-09-19'}}
        with patch('quant_news_monitor.instrument_fundamentals._read', return_value=json.dumps(payload)):
            result = company_profile_evidence('CN', '601169.SS', '2026-11-13')
            self.assertEqual(result['fields']['founded_date'], '1996-01-29')
            self.assertEqual(result['fields']['listing_date'], '2007-09-19')
            self.assertIn('贷款', result['fields']['business'])
            self.assertIsNone(company_profile_evidence('CN', '600000.SS', '2026-11-13'))
        payload['fxxg'] = {'ssrq': '2007-09-19'}
        with patch('quant_news_monitor.instrument_fundamentals._read', return_value=json.dumps(payload)):
            self.assertNotIn('founded_date', company_profile_evidence('CN', '601169.SS', '2026-11-13')['fields'])

    def test_foreign_profile_keeps_source_registration_date_and_business(self):
        row = {'SECURITY_CODE': 'AAPL', 'ORG_NAME': '苹果公司', 'FOUND_DATE': '1977-01-03',
               'ORG_PROFILE': '设计、制造和销售移动终端与电脑', 'BELONG_INDUSTRY': '电脑硬件',
               'LISTING_DATE': '2099-01-01'}
        with patch('quant_news_monitor.instrument_fundamentals._rows', return_value=[row]):
            result = company_profile_evidence('US', 'AAPL', '2026-11-13')
        self.assertEqual(result['fields']['business'], row['ORG_PROFILE'])
        self.assertNotIn('listing_date', result['fields'])
        self.assertIn('主体口径', result['label'])
        self.assertIsNone(company_profile_evidence('US', 'AAPL&other=1', '2026-11-13'))


class HoldingsTests(unittest.TestCase):
    def test_issuer_csv_sector_and_legal_footer_do_not_become_holdings(self):
        raw = (b'Sample ETF\nFund Holdings as of,Nov 12 2026\n\n'
               b'Ticker,Name,Sector,Asset Class,Weight (%)\n'
               b'NVDA,NVIDIA,Information Technology,Equity,98.2\n'
               b'USD,USD CASH,Cash and/or Derivatives,Cash,1.8\n\n'
               b'Issuer legal footer\n')
        with patch('quant_news_monitor.etf_sources._http.fetch', return_value=raw):
            result = foreign_fund_evidence('SOXX', '2026-11-13')[0]
        self.assertEqual(len(result['holdings']), 2)
        self.assertEqual(result['coverage_pct'], 100)
        self.assertEqual(result['sectors'][0], {'name': 'Information Technology', 'weight': 98.2})
        self.assertEqual(result['classification_coverage_pct'], 100)

    def test_domestic_top_ten_weights_are_not_rescaled_and_future_disclosure_is_skipped(self):
        profile = '<th>基金代码</th><td>512480（主代码）</td><th>跟踪标的</th><td>半导体指数</td>'
        rows = ''.join('<tr>' + ''.join(f'<td>{cell}</td>' for cell in
                       (n, f'60000{n}', f'公司{n}', '', '', '', '5.00%')) + '</tr>' for n in range(10))
        holdings = '<font></font>截止至：<font>2099-09-30</font><tbody>' + rows + '</tbody>'
        holdings += '截止至：<font>2026-09-30</font><tbody>' + rows + '</tbody>'
        with patch('quant_news_monitor.instrument_fundamentals._read', side_effect=[profile, holdings]), \
             patch('quant_news_monitor.security_master.cached_identity', return_value={'industry': '半导体', 'source': '公开分类'}):
            result = fund_evidence('512480.SS', '2026-11-13')
        fund = result[-1]
        self.assertEqual(len(fund['holdings']), 10)
        self.assertEqual(fund['as_of'], '2026-09-30')
        self.assertEqual(fund['coverage_pct'], 50)
        self.assertEqual(fund['classification_coverage_pct'], 50)
        self.assertEqual(fund['sectors'], [{'name': '半导体', 'weight': 50}])
        self.assertTrue(all(row['weight'] == 5 for row in fund['holdings']))
        self.assertEqual(fund['coverage'], 'disclosed_top_holdings')

    def test_foreign_fund_uses_dated_issuer_import_and_preserves_weights(self):
        fund = {'as_of': '2026-11-12', 'holdings': [{'symbol': 'NVDA', 'name': 'NVIDIA', 'weight': 22},
                                                {'symbol': 'USD', 'name': '现金', 'weight': 3}]}
        with patch('quant_news_monitor.etf_sources._http.fetch', return_value=b'issuer-file'), \
             patch('quant_news_monitor.etf_research.parse_import', return_value={'SOXX': fund}), \
             patch('quant_news_monitor.security_master.cached_identity', return_value=None):
            result = foreign_fund_evidence('SOXX', '2026-11-13')[0]
            self.assertEqual(result['coverage_pct'], 25)
            self.assertEqual(result['classification_coverage_pct'], 0)
            self.assertEqual(result['holdings'][0]['weight'], 22)
            self.assertIn('ishares.com', result['url'])
            fund['as_of'] = '2099-11-12'
            self.assertEqual(foreign_fund_evidence('SOXX', '2026-11-13'), [])
        self.assertEqual(foreign_fund_evidence('UNSUPPORTED', '2026-11-13'), [])


if __name__ == '__main__':
    unittest.main()
