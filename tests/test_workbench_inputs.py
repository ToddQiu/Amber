from datetime import timedelta
from unittest.mock import patch

from quant_news_monitor.models import iso_utc, utc_now
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from quant_news_monitor.storage import NewsStore
from quant_news_monitor.webapp import AppState, _build_movement_scope
from test_webapp import make_config


def test_filter_precedes_pagination_and_bad_timestamps_never_become_current(tmp_path):
    state = AppState(make_config(tmp_path), start_asset_monitor=False)
    try:
        now = utc_now()
        def article(symbol, tag, **extra):
            return dict(market='US', symbol=symbol, title='Micron ' + tag, source='manual',
                        fingerprint=tag, score=0.6, published_at=iso_utc(now - timedelta(hours=1))) | extra

        rows = [article('OTHER', str(i)) for i in range(450)] + [
            article('MU', 'match'), article('MU', 'match'), article('MU', 'bad', published_at='not-a-time')]
        future = iso_utc(now + timedelta(hours=1))
        alerts = [article('MU', 'future', alert_created_at=future, published_at=future),
                  article('MU', 'missing', alert_created_at='')]
        snapshot = dict(value=dict(news=rows, alerts=alerts, total_news=len(rows), movements=[],
                                   as_of=iso_utc(now)), stale=False, refreshing=False, error=None)
        with patch.object(state, '_news_inputs', return_value=snapshot):
            feed = state.news_snapshot(cached=True)
            board = state.dashboard(compact=True)
            detail = state.instrument_news_snapshot('US', 'MU')
            for result in (feed, board, detail):
                assert [x['fingerprint'] for x in result['news']] == ['match']
            assert not board['alerts']
            assert board['stats']['news_count'] == 1
    finally:
        state.shutdown()


def test_movement_scope_preserves_exchange_and_collapses_hong_kong_aliases():
    scope = _build_movement_scope([
        dict(market='KR', symbol='005930.KQ'), dict(market='HK', symbol='700'),
        dict(market='HK', symbol='00700.HK')])
    assert sum(x['market'] == 'HK' for x in scope['items']) == 1
    core = next(x for x in scope['items'] if x['symbol'] == '005930.KS')
    assert core['is_core'] and not core['is_portfolio']


def test_dashboard_inputs_share_one_database_read_transaction(tmp_path):
    store = NewsStore(tmp_path / 'snapshot.db')
    original = store.recent_news

    def interleave(*args, **kwargs):
        rows = original(*args, **kwargs)
        from quant_news_monitor.models import NewsItem
        store.add_items([NewsItem('US', 'MU', 'Micron update', '', 'manual', '', utc_now())])
        return rows

    with patch.object(store, 'recent_news', side_effect=interleave):
        result = store.dashboard_inputs(published_since='')
    assert not result['news'] and result['total_news'] == 0
    assert store.count_news() == 1


def test_holdings_only_receive_their_own_venue_and_aliases():
    positions = [dict(market='KR', symbol='005930.KQ', name='KQ', currency='KRW', quantity=1, average_cost=10),
                 dict(market='HK', symbol='0700.HK', name='HK', currency='HKD', quantity=1, average_cost=10)]
    watchlist = [dict(market='KR', symbol='005930.KS', trump_factor={'score': -.5}),
                 dict(market='HK', symbol='00700', trump_factor={'score': .5})]
    rows = build_portfolio_analysis(positions, {}, watchlist, watchlist)['positions']
    by_market = {r['market']: (r['news_count'], r['trump_score']) for r in rows}
    assert by_market == {'KR': (0, 0), 'HK': (1, .5)}


def test_feed_language_and_visible_page_do_not_change_evidence(tmp_path):
    state = AppState(make_config(tmp_path), start_asset_monitor=False)
    try:
        now = utc_now()
        rows = [dict(market='US', symbol='MU', title=f'Micron quarterly report {i}', source='manual',
                     fingerprint=str(i), event_key=str(i), score=.6, published_at=iso_utc(now - timedelta(hours=1)))
                for i in range(175)]
        snapshot = dict(value=dict(news=rows, movements=[], as_of=iso_utc(now)),
                        stale=False, refreshing=False, error=None)
        with patch.object(state, '_news_inputs', return_value=snapshot), patch(
                'quant_news_monitor.webapp.reverse_verifications', return_value=[]) as verify:
            assert len(state.news_snapshot(cached=True)['news']) == 160
            state.news_snapshot(language='zh', cached=True)
            assert [call.args[1] for call in verify.call_args_list] == [rows, rows]
    finally:
        state.shutdown()
