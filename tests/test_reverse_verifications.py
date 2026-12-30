from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.models import MarketMovement, NewsItem, utc_now
from quant_news_monitor.movement_assessment import automatic_assessment, reverse_verifications
from quant_news_monitor.movement_investigation import _merge_sources
from quant_news_monitor.storage import NewsStore
from quant_news_monitor.webapp import AppState
from test_webapp import make_config


AT = datetime(2026, 12, 28, 16, tzinfo=timezone.utc)
MOVE = dict(market='HK', symbol='700', name='腾讯控股', detected_at=AT.isoformat(), price=80, change_pct=-20)


def article(key, hours=-1, **fields):
    return {**dict(market='HK', symbol='00700.HK', title=key, source='Example',
                   published_at=(AT + timedelta(hours=hours)).isoformat(), score=-.5,
                   fingerprint=key, url='https://example.com/' + key, direction_eligible=True,
                   evidence_status='supported', impact_reason='公司下调盈利预期。'), **fields}


def test_briefing_and_event_centre_share_symbol_and_direction_boundaries():
    from quant_news_monitor.briefing import select_news, focus_signals, verified_events

    start = AT - timedelta(hours=4)
    target = dict(MOVE, symbol='0700.HK')
    verified = article('verified', event_type='earnings', analysis_summary='盈利预期下修',
                       discovered_at=AT.isoformat(), analyzed_at=AT.isoformat())
    context = {'events': [MOVE], 'news': [
        verified, dict(verified, symbol='700'),
        dict(verified, fingerprint='ineligible', title='ineligible', direction_eligible=False,
             url='https://example.com/ineligible', score=.5),
        dict(verified, fingerprint='metadata', title='metadata', analysis_metadata={'direction_eligible': False},
             url='https://example.com/metadata', score=.5),
    ]}
    selected, total = select_news(context['news'], 'HK', start, AT, [target])
    assert total == 3 and all(row['related'] for row in selected)
    assert [r['signal'] for r in selected] == ['bearish', 'unknown', 'unknown']
    focus, = focus_signals([target], selected)
    assert focus['signal'] == 'bearish' and focus['news_count'] == 1
    _, (check,) = verified_events(context, ('HK',), start, AT)
    assert check['status'] == 'supporting' and check['support_count'] == 1


def test_investigation_and_briefing_rank_by_instant_and_reject_bad_links():
    from types import SimpleNamespace
    from quant_news_monitor.briefing import select_news
    from quant_news_monitor.movement_investigation import current_movement

    older = dict(MOVE, detected_at='2026-12-28T23:55:00+08:00', price=30)
    app = SimpleNamespace(_news_inputs=lambda _: {'value': {'movements': [older, MOVE]}})
    assert current_movement(app, 'unused', 'HK', '0700.HK') == MOVE
    news = [article('earlier', published_at=older['detected_at'], discovered_at=AT.isoformat(),
                    url='https://[invalid'), article('latest', hours=0, discovered_at=AT.isoformat(),
                                                    url='https://private:password@example.com/test')]
    rows, _ = select_news(news, 'HK', AT - timedelta(hours=1), AT, [], limit=1)
    assert rows[0]['title'] == 'latest' and rows[0]['url'] == ''


def test_close_review_uses_market_and_exchange_instead_of_raw_display_code():
    from quant_news_monitor.briefing import review_morning
    from quant_news_monitor.evidence_scope import target_key

    assert target_key({'market': 'US'}) is target_key({'symbol': 'AAPL'}) is None
    assert target_key({'market': 'KR', 'symbol': '700.KQ'}) != target_key({'market': 'KR', 'symbol': '000700.KS'})
    assert target_key({'market': 'CN', 'symbol': '600000.SZ'}) != target_key({'market': 'CN', 'symbol': '600000.SS'})
    day = '2026-12-28'
    morning = dict(is_preopen=True, session_date=day, focus=[dict(MOVE, signal='bearish')])
    closing = dict(MOVE, symbol='00700.HK', session_date=day, status='ready')
    result = review_morning(morning, [closing], day, targets=[dict(MOVE, symbol='0700.HK')])
    assert result['checked'] == result['matched'] == 1
    assert review_morning(morning, [dict(closing, market='KR', symbol='000700.KS')], day)['checked'] == 0


def test_matching_is_scoped_and_prior_evidence_is_not_counted_twice():
    news = [
        article('negative'), article('reprint', url='https://example.com/negative?utm_source=copy'),
        article('another', title='negative - Agency'), article('negative', hours=1),
        article('different exchange', market='KR', symbol='000700.KS'),
        article('different issuer', symbol='1299.HK'), article('positive', score=.6, impact_reason='新增合同'),
        article('follow', hours=1, score=.7), article('future', hours=2), article('old', hours=-73),
        article('unknown', published_at='2026-12-28'), article('later-analysis', analyzed_at=(AT + timedelta(hours=2)).isoformat()),
        article('later-discovery', discovered_at=(AT + timedelta(hours=2)).isoformat()),
    ]
    older = dict(MOVE, detected_at=(AT - timedelta(hours=2)).isoformat(), price=40)
    future = dict(MOVE, detected_at=(AT + timedelta(hours=2)).isoformat())
    row, = reverse_verifications([older, MOVE, future], news, cutoff=AT + timedelta(hours=1))
    assert row['symbol'] == '0700.HK' and row['reference_price'] == 100 and row['recovery_pct'] == 25
    assert row['status'] == 'mixed'
    assert (row['support_count'], row['contrary_count'], row['followup_count']) == (1, 1, 1)
    assert {item['fingerprint']: item['kind'] for item in row['evidence']} == {
        'negative': 'supporting', 'positive': 'contrary', 'follow': 'followup'}


def test_unreliable_evidence_and_missing_prices_do_not_create_direction():
    news = [article('price', evidence_status='price_only', url='javascript:alert(1)'),
            article('uncertain', analysis_metadata={'direction_eligible': False}),
            article('mixed', evidence_status='mixed'), article('same-time', hours=0)]
    row, = reverse_verifications([MOVE], news, cutoff=AT)
    assert row['status'] == 'insufficient' and all(x['kind'] == 'neutral' for x in row['evidence'])
    assert next(x for x in row['evidence'] if x['title'] == 'price')['url'] == ''
    row, = reverse_verifications([dict(MOVE, price=None)], [article('a')], cutoff=AT)
    assert row['reference_price'] is row['recovery_pct'] is None and row['missing']
    assert row['status'] == 'insufficient'
    row, = reverse_verifications([dict(MOVE, price=120, change_pct=20)], [article('a')], cutoff=AT)
    assert row['status'] == 'contrary' and row['recovery_pct'] == -16.666667


def test_archived_report_signal_requires_available_consistent_analysis():
    old = article('old', signal='bearish', analysis='盈利预期下修', analyzed_at=AT.isoformat())
    for key in ('evidence_status', 'direction_eligible', 'impact_reason'):
        del old[key]
    row, = reverse_verifications([MOVE], [old], cutoff=AT.isoformat())
    assert row['status'] == 'supporting'
    for changed in [dict(old, analyzed_at=None), dict(old, analyzed_at=(AT + timedelta(seconds=1)).isoformat()),
                    dict(old, signal='bullish'), dict(old, signal='unknown')]:
        row, = reverse_verifications([MOVE], [changed], cutoff=AT)
        assert row['status'] == 'insufficient'


def test_independent_search_deduplicates_reprints_and_never_attributes_a_simultaneous_item():
    simultaneous = article('same', hours=0, title='战略合作达成协议')
    copy = article('copy', hours=0, url=simultaneous['url'] + '?utm_source=mirror')
    sources = _merge_sources(MOVE, [simultaneous, copy])
    assert len(sources) == 1
    result = automatic_assessment(MOVE, news=sources, context={'pending': False}, now=AT)
    timing = next(x for x in result['checks'] if x['key'] == 'events')
    assert '0 条发布早于采样' in timing['text'] and '1 条与采样同时' in timing['text']
    assert '合作' not in timing['text']


def test_dashboard_feed_and_investigation_share_one_read_and_refresh_on_news(tmp_path):
    state = AppState(make_config(tmp_path), start_asset_monitor=False)
    try:
        state.config_store.add_position({'market': 'US', 'symbol': 'MU', 'quantity': 1, 'average_cost': 100})
        store = NewsStore(tmp_path / 'data' / 'monitor.db')
        now = utc_now()
        store.save_market_movements([MarketMovement('test', now, 'US', 'MU', 'Micron', 'NASDAQ', 'Tech', 'USD',
                                                   110, 10, 10000, 2, 1e10, 'price_volume', 70, 'other', '', 0)])

        def add(title, key):
            item = NewsItem('US', 'MU', title, '', 'Example', 'https://example.com/' + key,
                            now - timedelta(minutes=2))
            store.add_items([item])
            store.save_analysis(item, RuleAnalyzer().analyze(item), utc_now())

        add('Micron raises guidance', 'a')
        worker = state.movement_investigation
        with patch.object(NewsStore, 'latest_market_movements', wraps=store.latest_market_movements) as reads, \
                patch.object(worker.executor, 'submit'):
            board = state.dashboard(compact=True)['reverse_verifications']
            with patch.object(state.portfolio_monitor, 'snapshot', side_effect=AssertionError):
                stream = state.news_snapshot(cached=True)['reverse_verifications']
            assert board == stream and board[0]['reference_price'] == 100
            first = worker.ensure('US', 'MU')
            assert reads.call_count == 1
            assert first['analysis']['sources'][1]['title'] == 'Micron raises guidance'
            add('Micron cuts guidance', 'b')
            state.invalidate_read_snapshots()
            second = worker.ensure('US', 'MU')
            assert first['movement_signature'] != second['movement_signature']
            assert len(second['analysis']['sources']) == 3 and reads.call_count == 2
    finally:
        state.shutdown()


def test_briefing_digest_omits_insufficient_reverse_verifications():
    from quant_news_monitor.briefing_digest import _verification_cards

    insufficient = reverse_verifications([MOVE], [], cutoff=AT)
    assert insufficient[0]['status'] == 'insufficient'
    cards = _verification_cards({'reverse_verifications': insufficient, 'focus': []}, AT + timedelta(minutes=10))
    assert cards == []

    explainable = reverse_verifications([MOVE], [article('negative')], cutoff=AT)
    assert explainable[0]['status'] == 'supporting'
    mixed_cards = _verification_cards({'reverse_verifications': insufficient + explainable, 'focus': []}, AT + timedelta(minutes=10))
    assert len(mixed_cards) == 1 and '0700.HK' in mixed_cards[0]['title']
