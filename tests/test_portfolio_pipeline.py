from types import SimpleNamespace
from unittest.mock import Mock, patch

from quant_news_monitor.webapp import AppState


def app():
    value = AppState.__new__(AppState)
    value.config_store = Mock()
    value.config_path = 'test-only-config'
    value.portfolio_monitor = Mock()
    value.get_portfolio_research = Mock(return_value=Mock())
    value.instrument_analysis = Mock()
    return value


def test_saved_position_automatically_queues_quotes_public_analysis_and_company():
    value = app()
    row = {'market': 'CN', 'symbol': '600519.SS'}
    value.config_store.add_position.return_value = row
    payload = {**row, 'portfolio_id': 'book', 'quantity': 10}
    with patch('quant_news_monitor.webapp.load_config', return_value=SimpleNamespace(analysis=SimpleNamespace(api_key=None, mode='auto'))):
        assert value.add_position(payload) == row
    value.portfolio_monitor.trigger_refresh.assert_called_once()
    value.get_portfolio_research.assert_called_once_with('book')
    research = value.get_portfolio_research.return_value
    research.ensure_analysis.assert_called_once_with()
    research.ensure_company.assert_called_once_with('CN:600519.SS')
    value.instrument_analysis.request.assert_not_called()


def test_new_position_uses_configured_member_analysis_without_waiting_for_tab():
    value = app()
    value.config_store.add_position.return_value = {'market': 'US', 'symbol': 'MS'}
    with patch('quant_news_monitor.webapp.load_config', return_value=SimpleNamespace(analysis=SimpleNamespace(api_key='test-only', mode='auto'))):
        value.add_position({'portfolio_id': 'book'})
    value.instrument_analysis.request.assert_called_once_with('book', {'action': 'ensure'})


def test_rules_only_account_does_not_start_model_analysis():
    value = app()
    value.config_store.add_position.return_value = {'market': 'US', 'symbol': 'MS'}
    with patch('quant_news_monitor.webapp.load_config', return_value=SimpleNamespace(analysis=SimpleNamespace(api_key='test-only', mode='rules'))):
        value.add_position({'portfolio_id': 'book'})
    value.instrument_analysis.request.assert_not_called()


def test_adjust_remove_and_clear_refresh_analysis_after_committed_change():
    for operation in ('adjust', 'remove', 'clear'):
        value = app()
        if operation == 'adjust':
            value.adjust_position({'portfolio_id': 'book'})
        elif operation == 'remove':
            value.config_store.remove_position.return_value = True
            value.remove_position('US', 'BUG', 'book')
        else:
            value.config_store.clear_positions.return_value = 3
            assert value.clear_positions('book') == 3
        value.get_portfolio_research.assert_called_once_with('book')
        value.get_portfolio_research.return_value.ensure_analysis.assert_called_once_with()


def test_collector_failure_does_not_report_saved_trade_as_failed():
    value = app()
    value.config_store.add_position.return_value = {'market': 'US', 'symbol': 'MS'}
    value.get_portfolio_research.side_effect = OSError('collector unavailable')
    with patch('quant_news_monitor.webapp.traceback.print_exc'):
        assert value.add_position({'portfolio_id': 'book'})['symbol'] == 'MS'
    value.config_store.add_position.assert_called_once()


def test_scheduler_enriches_current_positions_without_opening_a_research_tab():
    value = app()
    research = Mock(performance_busy=False, busy=False)
    research.ensure_analysis.return_value = False
    research.ensure_company.return_value = True
    value._portfolio_researches = {'book': research}
    value.get_portfolio_research.return_value = research
    with patch('quant_news_monitor.webapp.portfolios', return_value=[
        {'id': 'book', 'positions': [{'market': 'US', 'symbol': 'MS'}]}]):
        value.refresh_portfolio_analyses()
    research.ensure_company.assert_called_once_with('US:MS')
