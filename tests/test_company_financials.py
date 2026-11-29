from copy import deepcopy
from datetime import datetime, timezone
import math
import unittest
from unittest.mock import patch

from quant_news_monitor.company_financials import FINANCIAL_FIELDS, supplement_company_financials


NOW = datetime(2026, 11, 29, 4, tzinfo=timezone.utc)


def company(symbol='601318.SS', industry='Life/Health Insurance', **extra):
    return {'target': 'CN:' + symbol, 'symbol': symbol, 'market': 'CN', 'asset_type': 'stock',
            'industry': industry, 'source': 'TradingView', 'currency': 'CNY',
            'pe': None, 'revenue_growth': None, 'net_margin': None, **extra}


def statement(code='601318', **extra):
    return {'SECURITY_CODE': code, 'SECUCODE': code + '.SH',
            'REPORTDATE': '2026-09-30 00:00:00', 'REPORT_DATE': '2026-09-30 00:00:00', 'NOTICE_DATE': '2026-10-29 00:00:00',
            'TOTAL_OPERATE_INCOME': 728134000000, 'PARENT_NETPROFIT': 96645000000,
            'YSTZ': -12.5826590151, 'BASIC_EPS': 5.55, 'WEIGHTAVG_ROE': 12,
            'TOTAL_LIABILITIES': 60, 'TOTAL_EQUITY': 40,
            'NETCASH_OPERATE': 100000000000, 'CONSTRUCT_LONG_ASSET': 20000000000, **extra}


class CompanyFinancialsTests(unittest.TestCase):
    def test_dated_cumulative_cohort_replaces_ttm_without_mutating_inputs(self):
        ttm = {'value': 4.2, 'basis': 'TTM', 'currency': 'percent'}
        rows = [company(), company('601601.SS', revenue_growth=ttm, net_margin=ttm),
                company('600028.SS', industry='Oil & Gas'),
                company('508060.SS', asset_type='fund')]
        original = deepcopy(rows)
        with patch('quant_news_monitor.company_financials._rows',
                   side_effect=lambda report, code, *args: [statement(code)]) as read:
            result, errors = supplement_company_financials(rows, 'CN:601318.SS', now=NOW)
        self.assertEqual(rows, original)
        self.assertEqual(errors, [])
        self.assertEqual(read.call_count, 6)
        for row in result[:2]:
            growth, margin = row['revenue_growth'], row['net_margin']
            self.assertEqual(growth['period'], '2026-09-30')
            self.assertEqual(growth['as_of'], NOW.isoformat())
            self.assertEqual(growth['filing_date'], '2026-10-29')
            self.assertEqual(growth['value'], -12.5826590151)
            self.assertEqual(growth['currency'], 'percent')
            self.assertIn('累计', growth['basis'])
            self.assertIn('归母', margin['basis'])
            self.assertAlmostEqual(margin['value'], 96645000000 / 728134000000 * 100)
            self.assertTrue(margin['source_url'].startswith('https://data.eastmoney.com/'))
            self.assertEqual(row['financial_supplement']['source_values']['BASIC_EPS'], 5.55)
            self.assertEqual(row['roe']['value'], 12)
            self.assertEqual(row['leverage']['value'], 1.5)
            self.assertIn('非付息', row['leverage']['basis'])
            self.assertEqual(row['leverage']['period_start'], '2026-09-30')
            self.assertAlmostEqual(row['fcf_margin']['value'], 80000000000 / 728134000000 * 100)
            self.assertIsNone(row['pe'])
        self.assertEqual(result[2:], original[2:])

    def test_noncompany_do_not_fetch(self):
        cases = [company('508060.SS'), company('180601.SZ'), company('204007.SS'),
                 company(asset_type='fund'), company(industry=''),
                 company(market='HK', target='HK:601318.SS')]
        with patch('quant_news_monitor.company_financials._rows') as read:
            for row in cases:
                result, errors = supplement_company_financials([row], row['target'], now=NOW)
                self.assertEqual(result, [row])
                self.assertEqual(errors, [])
        read.assert_not_called()

    def test_numeric_snapshot_still_fetches_actual_reporting_periods(self):
        metric = {'value': 0, 'date_kind': 'provider_snapshot'}
        row = company(revenue_growth=metric, net_margin=metric)
        with patch('quant_news_monitor.company_financials._rows', return_value=[statement()]) as read:
            result, errors = supplement_company_financials([row], row['target'], now=NOW)
        self.assertEqual(read.call_count, 3)
        self.assertEqual(errors, [])
        self.assertEqual(result[0]['net_margin']['date_kind'], 'financial_statement')
        self.assertEqual(result[0]['net_margin']['period'], '2026-09-30')

    def test_exact_identity_period_and_filing_are_required(self):
        invalid = [statement(SECUCODE='601318.SZ'), statement(SECURITY_CODE='601601'),
                   statement(REPORTDATE='2027-03-31', NOTICE_DATE='2027-04-30'),
                   statement(NOTICE_DATE='2026-12-01'), statement(NOTICE_DATE='2026-08-01'),
                   statement(NOTICE_DATE=None), statement(REPORTDATE='2026-09-29')]
        with patch('quant_news_monitor.company_financials._rows', return_value=invalid):
            result, errors = supplement_company_financials([company()], 'CN:601318.SS', now=NOW)
        self.assertEqual(len(errors), 1)
        self.assertIsNone(result[0]['net_margin'])
        self.assertEqual(result[0]['financial_supplement']['status'], 'unavailable')

    def test_latest_valid_report_preserves_each_actual_period(self):
        def source(report, code, *_):
            if code == '601318':
                return [statement(code, REPORTDATE='2026-06-30'), statement(code),
                        statement(code, REPORTDATE='2026-12-31', NOTICE_DATE='2027-03-20')]
            return [statement(code, REPORTDATE='2026-06-30', NOTICE_DATE='2026-08-30')]
        with patch('quant_news_monitor.company_financials._rows', side_effect=source):
            result, _ = supplement_company_financials([company(), company('601601.SS')],
                                                      'CN:601318.SS', now=NOW)
        self.assertEqual(result[0]['net_margin']['period'], '2026-09-30')
        self.assertEqual(result[1]['net_margin']['period'], '2026-06-30')
        self.assertEqual(result[0]['net_margin']['basis'], result[1]['net_margin']['basis'])

    def test_failed_peer_does_not_keep_incomparable_ttm(self):
        peer = company('601601.SS', revenue_growth={'value': 10}, net_margin={'value': 20})
        def source(report, code, *_):
            if code == '601601':
                raise TimeoutError('timed out')
            return [statement(code)]
        with patch('quant_news_monitor.company_financials._rows', side_effect=source):
            result, errors = supplement_company_financials([company(), peer], 'CN:601318.SS', now=NOW)
        self.assertEqual(len(errors), 1)
        self.assertIn('CN:601601.SS', errors[0])
        self.assertIsNone(result[1]['revenue_growth'])
        self.assertIsNone(result[1]['net_margin'])
        self.assertEqual(result[1]['financial_supplement']['fields'], list(FINANCIAL_FIELDS))

    def test_invalid_numbers_are_absent_and_losses_remain_negative(self):
        for revenue, profit, growth in [(0, 1, math.nan), (-100, 1, True), (math.inf, False, None)]:
            with self.subTest(revenue=revenue), patch('quant_news_monitor.company_financials._rows',
                    return_value=[statement(TOTAL_OPERATE_INCOME=revenue, PARENT_NETPROFIT=profit, YSTZ=growth)]):
                result, errors = supplement_company_financials([company()], 'CN:601318.SS', now=NOW)
            self.assertIsNone(result[0]['net_margin'])
            self.assertIsNone(result[0]['revenue_growth'])
            self.assertEqual(len(errors), 1)
        with patch('quant_news_monitor.company_financials._rows',
                   return_value=[statement(TOTAL_OPERATE_INCOME=100, PARENT_NETPROFIT=-20, YSTZ=0)]):
            result, errors = supplement_company_financials([company()], 'CN:601318.SS', now=NOW)
        self.assertEqual(errors, [])
        self.assertEqual(result[0]['net_margin']['value'], -20)
        self.assertEqual(result[0]['revenue_growth']['value'], 0)

    def test_duplicate_identity_is_only_fetched_once(self):
        with patch('quant_news_monitor.company_financials._rows', return_value=[statement()]) as read:
            result, errors = supplement_company_financials([company(), company()], 'CN:601318.SS', now=NOW)
        self.assertEqual(read.call_count, 3)
        self.assertEqual(errors, [])
        self.assertEqual(result[0], result[1])

    def test_balance_and_cashflow_must_match_income_period_and_identity(self):
        def source(report, code, *_):
            return [statement(code)] if report == 'RPT_LICO_FN_CPD' else [
                statement(code, REPORT_DATE='2026-06-30'),
                statement(code, SECUCODE=code + '.SZ')]
        with patch('quant_news_monitor.company_financials._rows', side_effect=source):
            result, errors = supplement_company_financials([company()], 'CN:601318.SS', now=NOW)
        self.assertEqual(result[0]['financial_supplement']['status'], 'partial')
        self.assertEqual(result[0]['roe']['period'], '2026-09-30')
        self.assertIsNone(result[0]['leverage'])
        self.assertIsNone(result[0]['fcf_margin'])
        self.assertTrue(any('同期' in error for error in errors))

    def test_missing_capex_or_negative_equity_does_not_fabricate_ratios(self):
        with patch('quant_news_monitor.company_financials._rows', return_value=[
                statement(TOTAL_EQUITY=-40, CONSTRUCT_LONG_ASSET=None)]):
            result, _ = supplement_company_financials([company()], 'CN:601318.SS', now=NOW)
        self.assertIsNone(result[0]['leverage'])
        self.assertIsNone(result[0]['fcf_margin'])


if __name__ == '__main__':
    unittest.main()
