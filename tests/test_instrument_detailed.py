import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from quant_news_monitor.config import AnalysisConfig
from quant_news_monitor.instrument_analysis import (
    InstrumentAnalysis, _model_analysis, _data_inputs, STOCK_SECTIONS, FUND_SECTIONS,
)


class DetailedAnalysisTests(unittest.TestCase):
    def test_export_names_distinguish_stocks_etfs_and_funds(self):
        for analysis, position, expected in (
            ({}, {'market': 'CN', 'symbol': '601169.SS', 'name': '北京银行'}, '个股分析-北京银行-601169.SS.pdf'),
            ({}, {'market': 'CN', 'symbol': '515230.SS', 'name': '软件ETF国泰'}, 'ETF分析-软件ETF国泰-515230.SS.pdf'),
            ({'asset_type': 'etf'}, {'market': 'US', 'symbol': 'SOXX', 'name': '半导体/ETF'}, 'ETF分析-SOXX-SOXX.pdf'),
            ({'asset_type': 'etf'}, {'market': 'HK', 'symbol': '03033.HK', 'name': '半导体/ETF'}, 'ETF分析-半导体-ETF-03033.HK.pdf'),
            ({'asset_type': 'fund'}, {'market': 'FUND', 'symbol': '000001', 'name': '基金'}, '基金分析-基金-000001.pdf'),
        ):
            self.assertEqual(InstrumentAnalysis._instrument_filename(analysis, position), expected)

    def test_detailed_model_has_distinct_sections_and_preserves_full_evidence(self):
        client = Mock()
        config = AnalysisConfig(mode='openai', model='gpt-5-mini', api_key='test-key')
        evidence = [
            {'id': 'P2', 'kind': 'profile', 'label': '公司公开资料', 'as_of': '2026-11-13',
             'source': '公开概况', 'url': 'https://example.org/profile',
             'fields': {'founded_date': '1996-02-07', 'business': '软件服务'}},
            {'id': 'F2', 'kind': 'fundamental', 'label': '前十大持仓', 'as_of': '2026-09-30',
             'source': '基金披露', 'url': 'https://example.org/fund',
             'holdings': [{'name': '样本公司', 'symbol': 'ABC', 'weight': 7.5}], 'coverage_pct': 7.5},
        ]
        for asset_type, sections in (('stock', STOCK_SECTIONS), ('etf', FUND_SECTIONS)):
            payload = {'summary': '公开资料显示主营软件服务[P2]。', 'risks': '', 'rating': '观察',
                       'rating_reason': '尚无有效报价。', 'rating_condition': '核对下期正式报告。',
                       'refs': ['P2'], 'report_sections': {key: '依据披露需区分事实与推断（P2；F2）。' for key in sections}}
            client.responses.create.return_value.output_text = json.dumps(payload)
            with patch.dict('sys.modules', {'openai': SimpleNamespace(OpenAI=lambda **_: client)}):
                result = _model_analysis(config, {'asset_type': asset_type}, evidence, detailed=True)
            self.assertEqual(set(result['report_sections']), set(sections))
            self.assertIn('[P2][F2]', result['report_sections'][sections[0]])
            self.assertEqual(result['data_inputs'][0]['fields']['founded_date'], '1996-02-07')
            self.assertEqual(result['data_inputs'][1]['holdings'][0]['weight'], 7.5)
            self.assertEqual({row['id'] for row in result['evidence']}, {'P2', 'F2'})
            request = client.responses.create.call_args.kwargs
            self.assertIn('完整研究报告', request['input'][0]['content'])
            self.assertNotIn('略去标的简介', request['input'][0]['content'])
            self.assertFalse(request['store'])
            payload['report_sections'][sections[0]] = '未提供的事实[F99]'
            client.responses.create.return_value.output_text = json.dumps(payload)
            with patch.dict('sys.modules', {'openai': SimpleNamespace(OpenAI=lambda **_: client)}):
                with self.assertRaisesRegex(ValueError, 'evidence'):
                    _model_analysis(config, {'asset_type': asset_type}, evidence, detailed=True)

    def test_macro_and_industry_excerpts_survive_export(self):
        rows = _data_inputs([{'id': 'N20', 'kind': 'macro', 'label': '政策事项', 'excerpt': '来源摘要',
                             'evidence_scope': '宏观背景'},
                            {'id': 'N21', 'kind': 'industry', 'label': '行业动态'}])
        self.assertEqual(rows[0]['excerpt'], '来源摘要')
        self.assertEqual([row['kind'] for row in rows], ['macro', 'industry'])
