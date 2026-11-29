from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant_news_monitor.analyzers import RuleAnalyzer  # noqa: E402
from quant_news_monitor.models import NewsItem, WatchItem  # noqa: E402


def make_item(title: str, symbol: str = "TEST", market: str = "US", target_name: str = "Test Co") -> NewsItem:
    return NewsItem(
        market=market,
        symbol=symbol,
        target_name=target_name,
        title=title,
        summary="",
        source="test",
        url="https://example.com/test",
        published_at=datetime.now(timezone.utc),
    )


class RuleAnalyzerTests(unittest.TestCase):
    def test_strong_positive_news_scores_positive(self) -> None:
        result = RuleAnalyzer().analyze(make_item("公司上调业绩指引，营收超预期并获得大额订单"))
        self.assertGreater(result.score, 0.1)
        self.assertEqual(result.event_type, "earnings")

    def test_strong_negative_news_scores_negative(self) -> None:
        result = RuleAnalyzer().analyze(make_item("公司遭监管调查并下调盈利指引"))
        self.assertLess(result.score, -0.1)

    def test_neutral_news_has_zero_direction(self) -> None:
        result = RuleAnalyzer().analyze(make_item("公司将于下周召开年度股东大会"))
        self.assertEqual(result.direction, 0.0)
        self.assertEqual(result.score, 0.0)

    def test_market_language_is_fact_not_direction(self) -> None:
        positive = RuleAnalyzer().analyze(
            make_item("SK Hynix Surges 7% as Memory Bid Widens Beyond NAND", "000660.KS", "KR", "SK Hynix")
        )
        negative = RuleAnalyzer().analyze(make_item("Why Apple Stock Sank on Friday", "AAPL", target_name="Apple"))

        self.assertEqual(positive.score, 0)
        self.assertEqual(negative.score, 0)
        self.assertEqual(positive.metadata['evidence_status'], 'price_only')
        self.assertIn("价格变化", " ".join(positive.risk_flags))

    def test_mixed_headline_is_kept_as_weak_signal(self) -> None:
        result = RuleAnalyzer().analyze(
            make_item(
                "Jim Cramer Bullish on MP Materials But Warns Investors Not to Expect Quick Results", "MP", target_name="MP Materials"
            )
        )

        self.assertGreater(result.score, 0)
        self.assertLess(result.score, 0.15)
        self.assertIn("已排除", " ".join(result.risk_flags))

    def test_revenue_growth_and_guidance_cut_are_mixed(self) -> None:
        result = RuleAnalyzer().analyze(
            make_item("Revenue rises but company cuts guidance")
        )
        self.assertEqual(result.score, 0)
        self.assertEqual(result.metadata['evidence_status'], 'mixed')
        self.assertEqual(result.event_type, "earnings")

    def test_sensitive_rules_capture_operating_and_risk_signals(self) -> None:
        positive = RuleAnalyzer().analyze(
            make_item("Micron secures contract as backlog grows and margin expansion continues", "MU", target_name="Micron")
        )
        negative = RuleAnalyzer().analyze(
            make_item("Company reports order cancellation, margin compression and export curbs")
        )
        chinese = RuleAnalyzer().analyze(make_item("公司订单增长，毛利率提升并提高分红"))

        self.assertGreater(positive.score, 0.35)
        self.assertLess(negative.score, -0.1)
        self.assertGreater(chinese.score, 0.1)
        self.assertEqual(RuleAnalyzer.analysis_id, "rules-v9-events")

    def test_record_profit_is_realized_and_duplicates_do_not_increase_strength(self):
        headline = 'SK海力士员工人均全年奖金或近400万元，SK海力士第三季度盈利创历史新高'
        news = make_item(headline, '000660.KS', 'KR', 'SK海力士')
        result = RuleAnalyzer().analyze(news)
        self.assertGreater(result.score, .35)
        self.assertEqual(result.event_type, 'earnings')
        self.assertEqual(result.surprise, 0)
        self.assertEqual([s['area'] for s in result.metadata['financial_evidence']], ['已披露经营业绩'])
        self.assertEqual(result.score, RuleAnalyzer().analyze(replace(news, summary=headline)).score)

    def test_proposed_supplier_is_distinct_from_customer_project_financing(self):
        news = make_item('Why Is Nvidia (NVDA) Tied To A $44 Billion Space AI Build?', 'NVDA', target_name='Nvidia')
        self.assertEqual(RuleAnalyzer().analyze(news).score, 0)
        news = replace(news, summary='NVIDIA (NasdaqGS: NVDA) is set to supply chips to SpaceX’s newly approved satellite based AI data center project, backed by US$44b from Apollo.')
        result = RuleAnalyzer().analyze(news)
        self.assertEqual(result.metadata['impact_area'], '拟供货')
        self.assertGreater(result.score, .04)
        self.assertLess(result.score, .20)
        self.assertEqual(result.score, RuleAnalyzer().analyze(replace(news, summary=news.summary.replace('US$44b', 'US$1b'))).score)

    def test_event_roles_and_measurements_change_sign_and_strength(self):
        analyzer = RuleAnalyzer()
        for headline, symbol, issuer, sign in (
            ('贵州茅台：分红超额兑现，改革持续深化', '600519.SS', '贵州茅台', 1),
            ('【视频】全系标配宁德时代电池，极狐αS5下料够厚道', '300750.SZ', '宁德时代', 1),
            ('OpenAI counterclaims accuse Apple of taking hardware secrets', 'AAPL', 'Apple', -1),
            ('Micron Technology Insiders Sell US$105m Of Stock', 'MU', 'Micron', -1),
            ('Samsung rejects Apple’s request for lower pricing which might mean more expensive iPhones', 'AAPL', 'Apple', -1),
            ('公司原材料成本创历史新高', 'TEST', 'Test', -1),
        ):
            with self.subTest(headline=headline):
                self.assertGreater(sign * analyzer.analyze(make_item(headline, symbol, target_name=issuer)).score, .04)
        weak = analyzer.analyze(make_item('Test Co net income rose 2%'))
        strong = analyzer.analyze(make_item('Test Co net income rose 18%'))
        self.assertGreater(strong.score, weak.score)

    def test_conditional_historical_wrong_role_and_unrelated_prices(self):
        analyzer = RuleAnalyzer()
        for title in ('Apple accuses OpenAI of taking trade secrets', 'OpenAI may accuse Apple of taking trade secrets',
                      'Apple Cyber Monday deals: up to 40% off', 'Did Apple report record revenue?',
                      'Apple supplier’s net income grew 30%', 'Apple supplier reported record profit',
                      'Apple notes a newly approved customer project'):
            with self.subTest(title=title):
                self.assertEqual(analyzer.analyze(make_item(title, 'AAPL', target_name='Apple')).score, 0)
        for year, expected in ((2027, True), (2024, False)):
            news = replace(make_item(f'Nomura has cut its {year} shipment forecast for NVIDIA chips by 19%', 'NVDA', target_name='Nvidia'), published_at=datetime(2026, 11, 29, tzinfo=timezone.utc))
            self.assertEqual(analyzer.analyze(news).score < -.04, expected)

    def test_direct_relation_remains_scoped_with_two_known_companies(self):
        rules = RuleAnalyzer((WatchItem('KR', '005930.KS', 'Samsung', ''),))
        result = rules.analyze(make_item('Samsung rejects Apple’s request for lower pricing which might mean more expensive iPhones', 'AAPL', target_name='Apple'))
        self.assertLess(result.score, -.04)
        self.assertEqual(result.metadata['impact_area'], '采购议价受阻')
        self.assertTrue(result.metadata['facts'])
        for title in ('If Samsung rejects Apple’s request for lower pricing', 'Samsung and Apple are attending a conference'):
            self.assertEqual(rules.analyze(make_item(title, 'AAPL', target_name='Apple')).score, 0)

    def test_fact_only_disclosures_are_distinct_from_evidence_gaps(self):
        rules = RuleAnalyzer()
        for title in ('宁德时代公布国际专利申请：电池装置', '宁德时代重申全年营收指引'):
            result = rules.analyze(make_item(title, '300750.SZ', 'CN', '宁德时代'))
            self.assertEqual(result.metadata['evidence_status'], 'neutral')
            self.assertEqual(result.score, 0)
        empty = rules.analyze(make_item('What comes next for Apple?', 'AAPL', target_name='Apple'))
        self.assertEqual(empty.metadata['evidence_status'], 'insufficient')

    def test_incomplete_actions_do_not_become_completed_orders(self):
        for title in ('公司发布公告：双方尚未签署长期供货协议', '公司暂未获得大额订单',
                      '公司正计划与客户签订年度供货合同', 'Company is yet to sign a new supply contract',
                      'Company hasn’t signed a binding contract', 'Company seeks to sign a new supply contract',
                      'Company would sign a supply contract if the pilot succeeds'):
            with self.subTest(title=title):
                self.assertEqual(RuleAnalyzer().analyze(make_item(title)).score, 0)
        independent = RuleAnalyzer().analyze(make_item('公司尚未签订采购合同，但净利润同比增长16%'))
        self.assertGreater(independent.score, .2)
        self.assertEqual([x['area'] for x in independent.metadata['financial_evidence']], ['经营指标增长'])

    def test_matched_value_pairs_require_consistent_units_and_scope(self):
        for title, negative, old, new in (
            ('Company gross margin moved from 38.5% to 31.5%', True, 38.5, 31.5),
            ('公司营业收入从5000万元调整为1亿元', False, 50_000_000, 100_000_000),
            ('Company net income was at USD 6 million versus USD 9 million', True, 9_000_000, 6_000_000),
            ('公司自由现金流由12亿元变为19亿元', False, 1_200_000_000, 1_900_000_000),
        ):
            with self.subTest(title=title):
                result = RuleAnalyzer().analyze(make_item(title))
                self.assertGreater(abs(result.score), .1)
                self.assertEqual(result.score < 0, negative)
                event = result.metadata['financial_evidence'][0]
                self.assertEqual((event['previous_value'], event['current_value']), (old, new))
        for title in ('Company revenue from 2025 to 2026', 'Company net income moved from USD 12 million to EUR 15 million',
                      'Company revenue statistics as the share price moved from $5 to $6'):
            with self.subTest(title=title):
                self.assertEqual(RuleAnalyzer().analyze(make_item(title)).score, 0)

    def test_report_figure_and_comparative_clause_are_one_fact_with_two_quotes(self):
        for title, period, negative in (
            ('公司披露营业额48.7亿元，较上年下降9%', '同比', True),
            ('Test Co reports revenue of $800 million, up 13 percent sequentially', '环比', False),
            ('Test Co disclosed net sales of USD 330,000, a decline of 15% year over year', '同比', True),
        ):
            with self.subTest(title=title):
                item = make_item(title)
                result = RuleAnalyzer().analyze(item)
                s = result.metadata['financial_evidence'][0]
                self.assertEqual(result.score < 0, negative)
                self.assertGreater(abs(result.score), .1)
                self.assertEqual(s['comparison_period'], period)
                self.assertIn(s['measure_quote'], title)
                self.assertIn(s['quote'], title)
                self.assertNotEqual(s['measure_quote'], s['quote'])
                self.assertEqual(s['published_at'], result.metadata['published_at'])
        for title in ('Company reported revenue of $700 million. Down 20% year over year.',
                      'Company expects revenue of $700 million, down 20% year over year',
                      'Company announced revenue of $700 million, Microsoft sales were down 20%'):
            with self.subTest(title=title):
                self.assertEqual(RuleAnalyzer().analyze(make_item(title)).score, 0)

    def test_different_comparisons_and_rate_of_growth_remain_distinct(self):
        split = RuleAnalyzer().analyze(make_item('公司本期营业额80亿元，同比增加10%，环比下滑8%'))
        self.assertEqual(split.metadata['evidence_status'], 'mixed')
        self.assertEqual({s['comparison_period'] for s in split.metadata['financial_evidence']}, {'同比', '环比'})
        slower = RuleAnalyzer().analyze(make_item('Test Co revenue growth slowed during the quarter'))
        self.assertLess(slower.score, -.04)
        self.assertEqual(slower.metadata['impact_area'], '经营增速放缓')

    def test_realized_loss_and_loss_trend_are_distinct(self):
        for title, expected, sign in (
            ('Test Co reported a net loss of $6.7 million', '本期净亏损', -1),
            ('Test Co posted net loss of $6.7 million, narrowing by 21 percent year over year', '亏损收窄', 1),
            ('公司本期净亏损112万元，同比扩大24%', '亏损扩大', -1),
            ('公司本期净亏损112万元，同比收窄24%', '亏损收窄', 1),
        ):
            with self.subTest(title=title):
                result = RuleAnalyzer().analyze(make_item(title))
                self.assertGreater(sign * result.score, .04)
                self.assertEqual(result.metadata['impact_area'], expected)

    def test_summary_that_only_repeats_title_and_outlet_is_labeled_title_only(self):
        item = make_item('Test Co reports quarterly revenue - Market News Service')
        result = RuleAnalyzer().analyze(replace(item, summary='Test Co Reports Quarterly Revenue. Market News Service'))
        self.assertEqual(result.metadata['input_scope'], 'title_only')
        self.assertTrue(any('仅标题' in reason for reason in result.risk_flags))

    def test_unquantified_multi_company_guidance_has_the_same_evidence_limit_in_both_languages(self):
        rules = RuleAnalyzer()
        def analyze(title, summary=''):
            return rules.analyze(replace(make_item(title, 'AAPL', target_name='Apple'), summary=summary))
        en = analyze('Apple raises guidance; Microsoft cuts guidance')
        zh = analyze('苹果上调业绩指引，微软下调业绩指引')
        self.assertGreater(en.score, .04)
        self.assertAlmostEqual(en.score, zh.score)
        self.assertIn('弱信号', zh.summary)
        with_detail = analyze('苹果上调业绩指引，微软下调业绩指引', '苹果将全年营收预期由50亿元上调至60亿元')
        self.assertGreater(with_detail.score, zh.score)
        record = analyze('苹果第三季度盈利创历史新高，微软下调业绩指引')
        self.assertGreater(record.score, .35)

    def test_source_language_alias_keeps_noun_comparison_under_the_disclosing_company(self):
        issuer = WatchItem('HK', '0700.HK', '腾讯控股', '', ('0700.HK', '腾讯控股'))
        apple = WatchItem('US', 'AAPL', 'Apple', '')
        rules = RuleAnalyzer((issuer, apple))
        news = replace(make_item('Tencent announces second quarter results', issuer.symbol, 'HK', issuer.name),
                       summary='Operating profit was RMB36.7 billion (USD5.5 billion), a decrease of 14% YoY.')
        for verb, sign in [('decrease', -1), ('increase', 1)]:
            item = replace(news, summary=news.summary.replace('decrease', verb))
            rated = rules.analyze(item)
            self.assertGreater(sign * rated.score, .04)
            event = rated.metadata['financial_evidence'][0]
            self.assertEqual((event['comparison_period'], event['change_pct']), ('同比', 14))
            self.assertIn('Operating profit', event['measure_quote'])
            self.assertEqual(rules.analyze(replace(item, market=apple.market, target_name=apple.name, symbol=apple.symbol)).score, 0)

    def test_annual_report_row_requires_consecutive_periods_consistent_units_and_verified_delta(self):
        news = replace(make_item('中国人寿保险股份有限公司2023年年度报告摘要', '2628.HK', 'HK', '中国人寿'),
                       published_at=datetime(2024, 3, 27, tzinfo=timezone.utc))
        line = '归属于母公司股东的净利润（人民币百万元）：2023年 21,110；2022年 32,082；本年比上年增减 -34.2%。'
        rules = RuleAnalyzer()
        reliable = rules.analyze(replace(news, summary=line))
        self.assertLess(reliable.score, -.04)
        event = reliable.metadata['financial_evidence'][0]
        self.assertEqual((event['previous_value'], event['current_value'], event['reported_change_pct']), (32082, 21110, -34.2))
        self.assertEqual((event['previous_period'], event['current_period'], event['unit']), ('2022', '2023', '人民币百万元'))
        self.assertTrue(all(event[k] in line for k in ('measure_quote', 'prior_quote', 'quote')))
        up = line.replace('21,110', '36,080').replace('-34.2%', '+12.5%')
        self.assertGreater(rules.analyze(replace(news, summary=up)).score, .04)
        for bad in (line.replace('（人民币百万元）', ''), line.replace('-34.2%', '+34.2%'),
                    line.replace('-34.2%', '-14.2%'), line.replace('2022年', '2021年'),
                    line.replace('32,082', '32,082港元'), line.replace('；2022年', '。2022年'),
                    line.replace('净利润', '经营活动现金流量净额'), line.replace('净利润', '竞争对手的净利润')):
            with self.subTest(bad=bad):
                self.assertEqual(rules.analyze(replace(news, summary=bad)).score, 0)


if __name__ == "__main__":
    unittest.main()
