import unittest
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis


class UnresolvedAssetTests(unittest.TestCase):
    def valued_account(self, base='CNY'):
        return {'base_currency':base, 'principal':4000000, 'principal_currency':'CNY',
                'cash_mode':'manual', 'cash_balances':{'CNY':672633.21}, 'receivable_balances':{'CNY':1500000},
                'source_import':{'screenshot':{'as_of':'2026-11-26'}},
                'receivable_positions':[{'name':'GC007','symbol':'204007.SS','quantity':15000,
                    'displayed_cost':100,'market_value_cny':1500000,'include_in_market_value':True}],
                'unresolved_positions':[{'name':'黄金9999','symbol':None,'broker_code':'GC007','quantity':5900,
                    'displayed_cost':10.1986,'market_value_cny':43353.2,'include_in_market_value':True}]}

    def test_opted_in_statement_values_count_once_with_matching_cost_and_reference_pnl(self):
        account = self.valued_account()
        result = build_portfolio_analysis([], {'quotes':[],'fx_rates':{'CNY':1},'status':'live'}, [], [], account=account)
        s = result['summary']
        self.assertAlmostEqual(s['total_market_value_base'],1543353.2)
        self.assertAlmostEqual(s['total_market_value_cny'],1543353.2)
        self.assertAlmostEqual(s['total_cost_base'],1560171.74)
        self.assertAlmostEqual(s['total_pnl_base'],-16818.54)
        self.assertAlmostEqual(s['total_pnl_cny'],-16818.54)
        self.assertAlmostEqual(s['net_assets_base'],2215986.41)
        self.assertEqual(s['receivable_base'],1500000)
        self.assertEqual(s['receivable_outside_market_value_base'],0)
        self.assertTrue(s['base_valuation_complete'])
        self.assertFalse(s['valuation_current'])
        self.assertIsNone(s['principal_return_pct'])
        self.assertFalse(s['daily_pnl_complete'])
        self.assertEqual(s['recorded_valuation_dates'],['2026-11-26'])
        self.assertAlmostEqual(sum(a['weight_pct'] for a in result['allocations']),100)
        self.assertIsNone(result['recorded_assets'][1]['symbol'])

    def test_reference_values_convert_with_account_currency_and_missing_rates_block_totals(self):
        account = self.valued_account('HKD')
        result = build_portfolio_analysis([], {'quotes':[],'fx_rates':{'CNY':1,'HKD':.85},'status':'live'}, [], [], account=account)
        self.assertAlmostEqual(result['summary']['total_market_value_base'],1543353.2/.85)
        self.assertAlmostEqual(result['summary']['net_assets_base'],2215986.41/.85)
        self.assertAlmostEqual(result['summary']['total_market_value_cny'],1543353.2)
        result = build_portfolio_analysis([], {'quotes':[],'fx_rates':{'CNY':1},'status':'live'}, [], [], account=account)
        self.assertIsNone(result['summary']['net_assets_base'])
        self.assertFalse(result['summary']['base_valuation_complete'])

    def test_unknown_quote_still_blocks_complete_total_and_unfunded_repo_is_not_readded(self):
        account = self.valued_account()
        positions = [{'market':'CN','symbol':'600036.SS','name':'银行','currency':'CNY','quantity':10,'average_cost':20}]
        result = build_portfolio_analysis(positions,{'quotes':[],'fx_rates':{'CNY':1},'status':'live'},[],[],account=account)
        self.assertIsNone(result['summary']['net_assets_base'])
        self.assertFalse(result['summary']['base_valuation_complete'])
        account['receivable_balances'] = {'CNY':0}
        result = build_portfolio_analysis([],{'quotes':[],'fx_rates':{'CNY':1},'status':'live'},[],[],account=account)
        self.assertFalse(result['recorded_assets'][0]['included_in_market_value'])
        self.assertAlmostEqual(result['summary']['total_market_value_base'],43353.2)
        self.assertAlmostEqual(result['summary']['net_assets_base'],715986.41)

    def test_invalid_or_undated_gold_value_cannot_fill_the_total(self):
        for value in [None, -1, float('nan'), float('inf')]:
            account = self.valued_account()
            account['unresolved_positions'][0]['market_value_cny'] = value
            result=build_portfolio_analysis([],{'quotes':[],'fx_rates':{'CNY':1}},[],[],account=account)
            self.assertIsNone(result['summary']['net_assets_base'])
        account=self.valued_account(); account['source_import']={}
        result=build_portfolio_analysis([],{'quotes':[],'fx_rates':{'CNY':1}},[],[],account=account)
        self.assertIsNone(result['summary']['net_assets_base'])

    def test_export_carries_statement_values_dates_and_no_double_count_formula(self):
        from datetime import datetime, timezone
        from io import BytesIO
        from openpyxl import load_workbook
        from quant_news_monitor.portfolio_export import build_workbook
        _, payload = build_workbook(self.valued_account(), {'quotes':[], 'fx_rates':{'CNY':1}, 'status':'live'}, [],
            portfolio_id='wz', captured_at=datetime(2026,11,27,12,tzinfo=timezone.utc))
        book = load_workbook(BytesIO(payload)); sheet=book['组合持仓']
        values={cell.value:sheet.cell(cell.row,4).value for cell in sheet['A'] if cell.value}
        self.assertAlmostEqual(values['组合市值（计价币）'],1543353.2)
        self.assertAlmostEqual(values['净资产（计价币）'],2215986.41)
        self.assertEqual(values['登记估值日期'],'2026-11-26')
        self.assertEqual(values['其中已计入市值的应收本金（勿重复相加）'],1500000)
        self.assertIn('未计入市值的应收',values['净资产口径'])
        book.close()

    def test_statement_records_are_visible_without_quote_binding_or_double_counting(self):
        import copy
        account = {'base_currency': 'CNY', 'cash_balances': {'CNY': 672633.21}, 'cash_mode': 'manual',
                   'receivable_balances': {'CNY': 1500000},
                   'source_import': {'screenshot': {'as_of': '2026-11-26'}},
                   'receivable_positions': [{'name': 'GC007', 'symbol': '204007.SS', 'market': 'CN',
                       'quantity': 15000, 'displayed_cost': 100, 'market_value_cny': 1500000}],
                   'unresolved_positions': [{'name': '黄金9999', 'broker_code': 'GC007', 'symbol': None,
                       'market': 'CN', 'quantity': 5900, 'displayed_cost': 10.1986, 'market_value_cny': 43353.2}]}
        before = copy.deepcopy(account)
        snapshot = {'quotes': [{'symbol': '204007.SS', 'price': 1.8, 'status': 'live'}],
                    'fx_rates': {'CNY': 1}, 'status': 'ready'}
        result = build_portfolio_analysis([], snapshot, [], [], account=account)
        repo, gold = result['recorded_assets']
        self.assertNotEqual(repo['id'], gold['id'])
        self.assertEqual((repo['quantity'], repo['reference_value']), (15000, 1500000))
        self.assertEqual((gold['quantity'], gold['average_cost'], gold['reference_value']), (5900, 10.1986, 43353.2))
        self.assertEqual(gold['broker_code'], 'GC007')
        self.assertIsNone(gold['symbol'])
        self.assertEqual(gold['as_of'], '2026-11-26')
        self.assertNotIn('price', gold)
        self.assertEqual(result['positions'], [])
        self.assertEqual(result['summary']['receivable_base'], 1500000)
        self.assertIsNone(result['summary']['net_assets_base'])
        self.assertEqual(account, before)
        account['unresolved_positions'] = []
        result = build_portfolio_analysis([], snapshot, [], [], account=account)
        self.assertAlmostEqual(result['summary']['net_assets_base'], 2172633.21)
        self.assertEqual(len(result['recorded_assets']), 1)
        other = build_portfolio_analysis([], snapshot, [], [], account={})
        self.assertEqual(other['recorded_assets'], [])

    def test_unmatched_statement_asset_blocks_full_asset_total(self):
        account={'base_currency':'CNY','cash_balances':{'CNY':672633.21},'cash_mode':'manual',
                 'receivable_balances':{'CNY':1500000},
                 'unresolved_positions':[{'name':'黄金9999','quantity':5900,'market_value_cny':43353.2}]}
        snapshot={'quotes':[],'fx_rates':{'CNY':1},'status':'ready'}
        result=build_portfolio_analysis([],snapshot,[],[],account=account)
        self.assertIsNone(result['summary']['net_assets_base'])
        self.assertFalse(result['summary']['positions_valuation_complete'])
        self.assertFalse(result['summary']['daily_pnl_complete'])
        self.assertEqual(result['summary']['unresolved_position_count'],1)
        self.assertEqual(result['summary']['receivable_base'],1500000)
        account['unresolved_positions']=[]
        result=build_portfolio_analysis([],snapshot,[],[],account=account)
        self.assertAlmostEqual(result['summary']['net_assets_base'],2172633.21)

    def test_imported_cny_cost_preserves_source_and_converts_once(self):
        rate=0.848577261707286
        position={'market':'HK','symbol':'2328.HK','name':'中国财险','currency':'HKD',
                  'quantity':4000,'average_cost':12.6583/rate,'cost_currency':'CNY','original_cost':12.6583,
                  'cost_fx_rate':1/rate,'cost_fx_date':'2026-11-26','cost_display_currency':'CNY'}
        snapshot={'quotes':[{'symbol':'2328.HK','price':17,'currency':'HKD','status':'closed'}],
                  'fx_rates':{'CNY':1,'HKD':rate},'status':'ready'}
        result=build_portfolio_analysis([position],snapshot,[],[],account={'base_currency':'CNY'})
        row=result['positions'][0]
        self.assertAlmostEqual(row['cost_value_base'],50633.2)
        self.assertAlmostEqual(row['cost_value_base']/row['quantity'],12.6583)
        self.assertEqual(row['original_cost'],12.6583)
        self.assertEqual(row['cost_display_currency'],'CNY')


if __name__=='__main__': unittest.main()
