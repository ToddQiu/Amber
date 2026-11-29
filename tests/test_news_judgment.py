import json
from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from quant_news_monitor.analyzers import OpenAIAnalyzer, RuleAnalyzer
from quant_news_monitor.models import Analysis, NewsItem, utc_now
from quant_news_monitor.movement_reason import movement_reason


def item(title, summary=''):
    return NewsItem('CN', '000543.SZ', title, summary, '新浪财经', 'https://example.com/news',
                    utc_now(), target_name='皖能电力')


def response(quote, **overrides):
    data = dict(event_type='earnings', direction=-.8, importance=.8, surprise=.8,
                relevance=.9, confidence=.8, horizon='5-20d', summary='盈利承压。', risk_flags=[],
                assessment='bearish', facts=[dict(field='summary', quote=quote, effect='negative',
                                                mechanism='利润减少影响盈利能力。')],
                positive_case='', negative_case='盈利承压。', transmission='利润下降影响盈利能力。',
                missing_information=[], expected_baseline='')
    data.update(overrides)
    return SimpleNamespace(output_text=json.dumps(data, ensure_ascii=False), model='test', id='test')


def analyzer(result):
    model = OpenAIAnalyzer.__new__(OpenAIAnalyzer)
    model.model = 'test'
    model.analysis_id = 'openai:test:evidence-v1'
    model.watchlist = ()
    model._request = Mock(return_value=result)
    return model


class JudgmentTests(TestCase):
    def test_question_title_repeated_as_summary_does_not_call_model(self):
        news = item('1元购？皖能电力买的啥 - 新浪财经', '1元购？皖能电力买的啥 新浪财经')
        model = analyzer(response('定价异常、公司治理风险'))
        result = model.analyze(news)
        self.assertEqual(result.score, 0)
        self.assertEqual(result.metadata['evidence_status'], 'insufficient')
        model._request.assert_not_called()

    def test_invented_quote_cannot_create_direction(self):
        news = item('皖能电力交易公告', '皖能电力拟收购新能源平台，注册资本尚未实缴。')
        result = analyzer(response('公司存在治理风险')).analyze(news)
        self.assertEqual(result.score, 0)
        self.assertNotIn('盈利承压', result.summary)

    def test_actual_operating_fact_has_direction_without_invented_surprise(self):
        fact = '皖能电力净利润同比下降20%'
        result = analyzer(response(fact)).analyze(item('皖能电力披露业绩', fact))
        self.assertLess(result.score, 0)
        self.assertEqual(result.surprise, 0)
        self.assertEqual(result.metadata['evidence_status'], 'supported')

    def test_quote_in_denial_is_not_evidence(self):
        result = analyzer(response('皖能电力净利润同比下降20%')).analyze(
            item('皖能电力回应传闻', '皖能电力否认网传“皖能电力净利润同比下降20%”。'))
        self.assertEqual(result.score, 0)

    def test_price_move_does_not_predict_continuation(self):
        result = RuleAnalyzer().analyze(item('皖能电力股价下跌5%'))
        self.assertEqual(result.score, 0)
        self.assertEqual(result.metadata['evidence_status'], 'price_only')

    def test_low_confidence_and_ineligible_evidence_cannot_make_strong_score(self):
        base = Analysis('earnings', -1, 1, 1, 1, .1, '1-5d', '', (), 'test',
                        {'judgment_version':'evidence-v1','direction_eligible':True})
        self.assertLessEqual(abs(base.score), .1)
        self.assertEqual(replace(base, metadata={'direction_eligible':False}).score, 0)

    def test_mixed_evidence_does_not_get_net_bearish_label(self):
        news = item('皖能电力业绩', '皖能电力净利润下降20%，皖能电力营收增长30%。')
        raw = response('皖能电力净利润下降20%', assessment='mixed')
        result = analyzer(raw).analyze(news)
        self.assertEqual(result.score, 0)
        self.assertEqual(result.metadata['evidence_status'], 'mixed')

    def test_model_mixed_evidence_reaches_movement_details(self):
        news = NewsItem('US', 'AVTX', 'Avalo Therapeutics earnings update',
                        'Avalo Therapeutics raises guidance but cuts outlook.', 'test',
                        'https://example.com/news', utc_now(), target_name='Avalo Therapeutics')
        model = analyzer(response(news.summary, assessment='mixed'))
        result = model.analyze(news)
        model._request.assert_called_once()
        details = movement_reason(news, result, -5, news.published_at)
        self.assertEqual(details['relation'], 'mixed')
        self.assertEqual(len(details['facts']), 2)

    def test_real_transaction_quote_does_not_support_invented_governance_risk(self):
        fact = '皖能电力拟以1元收购新疆公司51%股权'
        model = analyzer(response(fact, event_type='m_and_a', negative_case='低价可能存在治理风险'))
        result = model.analyze(item('皖能电力收购公告', fact + '，按持股比例承继实缴义务。'))
        self.assertEqual(result.score, 0)
        self.assertEqual(result.metadata['evidence_status'], 'insufficient')

    def test_full_summary_price_move_is_not_future_direction(self):
        fact = '皖能电力股价下跌5%'
        result = analyzer(response(fact)).analyze(item('皖能电力行情', fact + '，成交量达到昨日的两倍。'))
        self.assertEqual(result.score, 0)

    def test_empty_confidence_cannot_be_replaced_by_other_high_weights(self):
        fact = '皖能电力净利润同比下降20%'
        result = analyzer(response(fact, confidence=0)).analyze(item('皖能电力披露业绩', fact))
        self.assertEqual(result.score, 0)

    def test_nonfinite_model_numbers_are_rejected(self):
        fact = '皖能电力净利润同比下降20%'
        for field in ('direction', 'confidence', 'importance', 'surprise', 'relevance'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                analyzer(response(fact, **{field: float('nan')})).analyze(item('皖能电力披露业绩', fact))

    def test_effect_cannot_invert_explicit_fact(self):
        fact = '皖能电力下调业绩指引'
        result = analyzer(response(fact, direction=.8, assessment='bullish',
            facts=[dict(field='summary', quote=fact, effect='positive', mechanism='利好盈利')])).analyze(
                item('皖能电力披露业绩', fact))
        self.assertEqual(result.score, 0)

    def test_verbatim_quote_can_span_adjacent_clauses(self):
        fact = '皖能电力下调全年盈利指引，由15亿元下调为10亿元'
        result = analyzer(response(fact)).analyze(item('皖能电力业绩', fact + '，原因是成本上涨。'))
        self.assertLess(result.score, 0)

    def test_quote_cannot_join_across_rejected_clause(self):
        fact = '皖能电力净利润下降20%收入下降30%'
        result = analyzer(response(fact)).analyze(item('皖能电力业绩',
            '皖能电力净利润下降20%；皖能电力否认亏损；收入下降30%。'))
        self.assertEqual(result.score, 0)


    def test_improving_losses_and_resolved_legal_events_are_not_bearish_keywords(self):
        for title in ('皖能电力亏损收窄50%', '皖能电力亏损减少50%',
                      '皖能电力获准撤销行政处罚', '皖能电力诉讼胜诉获赔1亿元'):
            with self.subTest(title=title):
                result = RuleAnalyzer().analyze(item(title))
                self.assertGreaterEqual(result.direction, 0)
                self.assertGreaterEqual(result.score, 0)

    def test_question_about_negative_event_does_not_assert_it_happened(self):
        news = item('皖能电力是否下调盈利指引？')
        self.assertEqual(RuleAnalyzer().analyze(news).score, 0)
        model = analyzer(response('皖能电力下调盈利指引'))
        self.assertEqual(model.analyze(news).score, 0)

    def test_model_cannot_cherry_pick_revenue_and_omit_profit_decline(self):
        fact = '皖能电力营收增长20%'
        news = item(fact, fact + '，净利润下降30%，原因是成本上升。')
        raw = response(fact, direction=.6, assessment='bullish',
            facts=[dict(field='title', quote=fact, effect='positive', mechanism='收入提升盈利能力')],
            positive_case='收入增长', negative_case='', transmission='收入增加带来利润增长')
        result = analyzer(raw).analyze(news)
        self.assertEqual(result.score, 0)
        self.assertIn(result.metadata['evidence_status'], {'mixed', 'insufficient'})

    def test_price_increase_does_not_override_explicit_negative_operating_facts(self):
        price = '皖能电力股价上涨5%'
        news = item(price, price + '，皖能电力下调业绩指引，净利润同比下降30%。')
        raw = response(price, direction=.8, assessment='bullish',
            facts=[dict(field='title', quote=price, effect='positive', mechanism='上涨表明未来盈利改善')],
            positive_case='价格上涨', negative_case='', transmission='价格上涨推动未来估值上涨')
        result = analyzer(raw).analyze(news)
        self.assertLessEqual(result.score, 0)
