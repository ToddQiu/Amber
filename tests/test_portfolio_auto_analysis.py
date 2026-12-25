from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from threading import Event

import pytest

from quant_news_monitor.portfolio_research import PortfolioResearch
from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.webapp import AppState


NOW = datetime(2026, 11, 15, 4, tzinfo=timezone.utc)


def make_app(tmp_path):
    books = [{'id': str(i) * 32, 'name': name, 'positions': [{'market': 'US', 'symbol': symbol}]}
             for i, (name, symbol) in enumerate([('成都', 'AAPL'), ('温州', 'MSFT'), ('Todd', 'MS')], 1)]
    app = SimpleNamespace(research_ledger=ResearchLedger(tmp_path / 'research.db'),
                          config_store=SimpleNamespace(read=lambda: {'portfolios': books}), _portfolio_researches={})
    app.get_portfolio_research = lambda identifier: app._portfolio_researches[identifier]
    app._portfolio_researches = {b['id']: PortfolioResearch(app, b['id']) for b in books}
    app._portfolio_researches['default'] = PortfolioResearch(app)
    return app, books


def test_new_books_start_without_ai_and_recover_after_failure(tmp_path):
    app, books = make_app(tmp_path)
    for book in books:
        research = app.get_portfolio_research(book['id'])
        with patch.object(research, 'refresh_performance', return_value=True) as refresh:
            assert research.ensure_analysis(now=NOW)
            refresh.assert_called_once_with(2026)
        research.performance = {'year': 2026, 'targets': ['US:' + book['positions'][0]['symbol']],
                                'observed_at': NOW.isoformat(), 'histories': {}, 'errors': ['源限流']}
        with patch.object(research, 'refresh_performance', return_value=True) as refresh:
            assert not research.ensure_analysis(now=NOW + timedelta(minutes=1))
            assert research.ensure_analysis(now=NOW + timedelta(minutes=6))
            refresh.assert_called_once()


def test_new_target_or_year_refreshes_but_quote_quantity_and_cash_changes_do_not_refetch(tmp_path):
    app, books = make_app(tmp_path)
    research = app.get_portfolio_research(books[0]['id'])
    research.performance = {'year': 2026, 'targets': ['US:AAPL'], 'observed_at': NOW.isoformat(),
                            'histories': {'US:AAPL': {'points': [1]}}, 'errors': []}
    with patch.object(research, 'refresh_performance', return_value=True) as refresh:
        books[0]['positions'][0]['quantity'] = 50
        books[0]['cash'] = 200
        assert not research.ensure_analysis(now=NOW + timedelta(minutes=1))
        assert research.ensure_analysis(now=NOW + timedelta(minutes=31))
        refresh.reset_mock()
        books[0]['positions'].append({'market': 'US', 'symbol': 'NVDA'})
        assert research.ensure_analysis(now=NOW + timedelta(minutes=1))
        refresh.assert_called_once_with(2026)
        research.performance_busy = True
        assert not research.ensure_analysis(2025, now=NOW)


def test_scheduler_covers_all_books_even_when_news_ai_is_off(tmp_path):
    app, books = make_app(tmp_path)
    from quant_news_monitor.portfolio_book import portfolios
    for book in portfolios(app.config_store.read()):
        if book['id'] not in app._portfolio_researches:
            app._portfolio_researches[book['id']] = PortfolioResearch(app, book['id'])
    for research in app._portfolio_researches.values():
        research.ensure_analysis = Mock(return_value=False)
        research.ensure_company = Mock(return_value=False)
        research.ensure_company = Mock(return_value=False)
    AppState.refresh_portfolio_analyses(app)
    for research in app._portfolio_researches.values():
        research.ensure_analysis.assert_called_once()
    for book in books:
        app.get_portfolio_research(book['id']).ensure_company.assert_called_once_with(
            'US:' + book['positions'][0]['symbol'])


def test_collector_persists_rolling_inputs_and_preserves_last_good_history_on_failure(tmp_path):
    app, books = make_app(tmp_path)
    research = app.get_portfolio_research(books[2]['id'])
    history = {'currency': 'USD', 'source': 'fixture adjusted', 'observed_at': NOW.isoformat(),
               'points': [{'time': f'2026-11-{i:02}', 'close': i+100, 'adjusted_close': i+100} for i in range(1, 14)]}
    with patch('quant_news_monitor.portfolio_research.fetch_performance_history', return_value=history):
        research._collect_performance(2026)
    expected_history = {**history, 'verified_session_gaps': [], 'verified_session_gap_source': ''}
    saved = research.snapshot()
    assert saved['histories']['US:MS'] == expected_history
    assert saved['performance']['targets'] == ['US:MS']
    with patch('quant_news_monitor.portfolio_research.fetch_performance_history', side_effect=OSError('offline')):
        research._collect_performance(2026)
    restored = PortfolioResearch(app, books[2]['id']).snapshot()
    assert restored['performance']['histories']['US:MS'] == history
    assert restored['histories']['US:MS'] == expected_history
    assert restored['histories']['US:MS']['observed_at'] == NOW.isoformat()
    assert restored['performance']['errors']
    assert 'US:MS' not in app.get_portfolio_research(books[0]['id']).snapshot()['histories']


def test_two_views_of_different_years_reuse_their_own_history(tmp_path):
    app, books = make_app(tmp_path)
    research = app.get_portfolio_research(books[0]['id'])
    def history(target, year, **kwargs):
        return {'currency': 'USD', 'source': 'fixture', 'points': [
            {'time': f'{year}-11-01', 'close': year, 'adjusted_close': year}]}
    with patch('quant_news_monitor.portfolio_research.fetch_performance_history', side_effect=history):
        research._collect_performance(2025)
        research._collect_performance(2026)
    now = datetime.fromisoformat(research.performance['observed_at']) + timedelta(minutes=1)
    with patch.object(research, 'refresh_performance') as refresh:
        for year in [2025, 2026, 2025]:
            assert not research.ensure_analysis(year, now=now)
            assert research.snapshot(year)['performance']['histories']['US:AAPL']['points'][0]['close'] == year
        refresh.assert_not_called()
    with patch('quant_news_monitor.portfolio_research.fetch_performance_history', side_effect=OSError('offline')):
        research._collect_performance(2025)
    assert research.snapshot(2025)['performance']['histories']['US:AAPL']['points'][0]['close'] == 2025
    assert research.snapshot(2026)['performance']['histories']['US:AAPL']['points'][0]['close'] == 2026


def test_fund_disclosure_failure_keeps_dated_cache_then_recovers_without_overriding_imports(tmp_path):
    app, books = make_app(tmp_path)
    books[0]['positions'] = [{'market': 'FUND', 'symbol': '000001'}]
    research = app.get_portfolio_research(books[0]['id'])
    target = 'FUND:000001'
    history = {'currency': 'CNY', 'points': [{'time': '2026-11-13', 'close': 1, 'adjusted_close': 1}]}
    old = {'holdings': [{'key': 'CN:600519.SS', 'weight': 10}], 'as_of': '2026-06-30', 'source': 'fixture'}
    fresh = {**old, 'as_of': '2026-09-30'}
    with patch('quant_news_monitor.portfolio_research.fetch_performance_history', return_value=history), \
            patch('quant_news_monitor.etf_sources.ensure_etf_holdings',
                  side_effect=[{'000001': {'fund': old}}, {'000001': {'warnings': ['基金底仓披露未更新']}},
                               {'000001': {'fund': fresh}}, {'000001': {}}]) as disclosure:
        research._collect_performance(2026)
        research._collect_performance(2026)
        failed = research.snapshot()
        assert failed['funds'][target] == old
        assert any(target in error and '沿用' in error for error in failed['analysis_errors'])
        research._collect_performance(2026)
        recovered = research.snapshot()
        assert recovered['funds'][target] == fresh
        assert not recovered['analysis_errors']
        assert disclosure.call_count == 3
        with patch('quant_news_monitor.etf_research.latest_holdings',
                   return_value={'payload': {'funds': {target: old}}}):
            research._collect_performance(2026)
        assert research.snapshot()['funds'][target] == old
        assert disclosure.call_count == 4


def test_position_change_during_collection_runs_again_without_another_page_visit(tmp_path):
    app, books = make_app(tmp_path)
    research = app.get_portfolio_research(books[0]['id'])
    started, release, second = Event(), Event(), Event()
    collected_targets = []
    def collect(year):
        targets = sorted('US:' + row['symbol'] for row in books[0]['positions'])
        collected_targets.append(targets)
        if len(collected_targets) == 1:
            started.set()
            assert release.wait(3)
        else:
            second.set()
        return {'performance': {'year': year, 'targets': targets, 'histories': {}, 'errors': [],
                                'observed_at': NOW.isoformat()},
                'histories': {}, 'funds': {}, 'products': {}, 'observed_at': NOW.isoformat(), 'errors': []}
    with patch.object(research, 'prepare_analysis_export', side_effect=collect):
        try:
            assert research.ensure_analysis(now=NOW)
            assert started.wait(3)
            books[0]['positions'] = [{'market': 'US', 'symbol': 'NVDA'}]
            assert not research.ensure_analysis(now=NOW)
            release.set()
            assert second.wait(3), 'the new target must not wait for a page visit or scheduler'
        finally:
            release.set()
            research.shutdown()
    assert collected_targets == [['US:AAPL'], ['US:NVDA']]


def test_snapshot_hides_removed_performance_inputs_and_marks_current_membership(tmp_path):
    app, books = make_app(tmp_path)
    research = app.get_portfolio_research(books[0]['id'])
    research.performance = {'year': 2026, 'targets': ['US:AAPL'], 'histories': {'US:AAPL': {'points': [1]}},
                            'errors': [], 'observed_at': NOW.isoformat()}
    books[0]['positions'] = [{'market': 'US', 'symbol': 'NVDA'}]
    packet = research.snapshot(2026)['performance']
    assert packet['stale']
    assert packet['current_targets'] == ['US:NVDA']
    assert packet['histories'] == {}
    assert research.performance['histories'], 'keep the original historical record'
    books[0]['positions'] = []
    with patch.object(research, 'refresh_performance') as refresh:
        assert not research.ensure_analysis(now=NOW)
        refresh.assert_not_called()
    packet = research.snapshot(2026)['performance']
    assert packet['current_targets'] == [] and packet['histories'] == {}


def test_empty_book_does_not_collect_an_unrelated_or_removed_company(tmp_path):
    app, books = make_app(tmp_path)
    research = app.get_portfolio_research(books[0]['id'])
    research.data['target'] = 'US:AAPL'
    books[0]['positions'] = []
    with patch.object(research, 'refresh') as refresh:
        assert research.company_target() is None
        assert not research.ensure_company()
        assert research.snapshot()['requested_target'] is None
        refresh.assert_not_called()
    assert research.company_target('US:AAPL') == 'US:AAPL', 'explicit research remains available'


def test_correcting_product_classification_invalidates_inputs_without_refetching_on_quantity_change(tmp_path):
    app, books = make_app(tmp_path)
    research = app.get_portfolio_research(books[0]['id'])
    position = books[0]['positions'][0]
    research.performance = {'year': 2026, 'targets': ['US:AAPL'], 'observed_at': NOW.isoformat(),
                            'input_signature': research._current_signature(), 'histories': {}, 'errors': []}
    with patch.object(research, 'refresh_performance', return_value=True) as refresh:
        position['quantity'] = 100
        position['average_cost'] = 10
        assert not research.ensure_analysis(now=NOW)
        position.update(asset_type='etf', name='Corrected ETF')
        assert research.snapshot()['performance']['stale']
        assert research.ensure_analysis(now=NOW)
        refresh.assert_called_once_with(2026)


def test_public_company_identity_takes_precedence_over_old_imported_fund_type(tmp_path):
    app, books = make_app(tmp_path)
    research = app.get_portfolio_research(books[0]['id'])
    books[0]['positions'] = [{'market': 'HK', 'symbol': '1357.HK', 'asset_type': 'etf'}]
    with patch('quant_news_monitor.portfolio_research.cached_identity', return_value={'asset_type': 'stock', 'name': '美图公司'}):
        assert research.company_target() == 'HK:1357.HK'
    assert books[0]['positions'][0]['asset_type'] == 'etf', 'do not silently rewrite historical user data'


def test_manual_fund_import_updates_current_book_snapshot_without_price_collection(tmp_path):
    from quant_news_monitor.etf_research import save_holdings

    app, books = make_app(tmp_path)
    books[0]['positions'] = [{'market': 'CN', 'symbol': '515000.SS', 'asset_type': 'etf'}]
    research = app.get_portfolio_research(books[0]['id'])
    other = app.get_portfolio_research(books[1]['id'])
    target = 'CN:515000.SS'
    old = {'as_of': '2026-06-30', 'holdings': [{'key': 'CN:600519.SS', 'weight': 10}]}
    fresh = {'as_of': '2026-09-30', 'holdings': [{'key': 'CN:600519.SS', 'weight': 25}]}
    research.analysis = {'funds': {target: old}, 'histories': {'CN:515000.SS': {'points': [1]}}}
    before = other.snapshot()
    with patch('quant_news_monitor.portfolio_research.fetch_performance_history') as prices, \
            patch.object(research, 'refresh_performance') as refresh:
        save_holdings(app.research_ledger, {'515000': fresh, 'SPY': fresh})
        packet = research.snapshot()
        imported = packet['funds'][target]
        assert imported['as_of'] == fresh['as_of']
        assert imported['holdings'][0]['key'] == 'CN:600519.SS'
        assert imported['holdings'][0]['weight'] == 25
        assert 'SPY' not in packet['funds'], 'unrelated imported funds are not attached to this book'
        assert packet['histories'][target] == {'points': [1], 'verified_session_gaps': [], 'verified_session_gap_source': ''}
        assert other.snapshot().get('funds', {}) == before.get('funds', {})
        save_holdings(app.research_ledger, {'515000': {**fresh, 'holdings': [{'key': 'CN:600519.SS', 'weight': 30}]}})
        assert research.snapshot()['funds'][target]['holdings'][0]['weight'] == 30
        with pytest.raises(ValueError):
            save_holdings(app.research_ledger, {'515000': {**old, 'as_of': '2026-03-31'}})
        rolled = research.snapshot()['funds'][target]
        assert rolled['as_of'] == fresh['as_of'] and rolled['holdings'][0]['weight'] == 30, 'older imports cannot roll back cached newer disclosures'
        prices.assert_not_called()
        refresh.assert_not_called()
