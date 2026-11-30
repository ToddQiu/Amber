from datetime import datetime, timezone
from unittest.mock import patch

from quant_news_monitor.portfolio_valuation import estimate, fetch_a_shares, market_snapshot


def cn(security, pe, *, industry='白色家电', price=60, cap=1000):
    code = security.split('.')[0]
    return {'SECUCODE': security, 'SECURITY_CODE': code, 'BOARD_NAME': industry,
            'PE_TTM': pe, 'CLOSE_PRICE': price, 'TRADE_DATE': '2026-11-27 00:00:00',
            'TOTAL_MARKET_CAP': cap}


def test_a_share_uses_same_day_price_and_independent_multiple_range():
    rows = [cn('600001.SH', 20), cn('000002.SZ', 10), cn('000003.SZ', 12), cn('000004.SZ', 16),
            cn('000005.SZ', 100, industry='银行'), cn('000006.SZ', -8)]
    position = {'market': 'CN', 'symbol': '600001.SS', 'currency': 'CNY', 'price': 200}
    with patch('quant_news_monitor.portfolio_valuation.datetime') as now, \
         patch('quant_news_monitor.portfolio_valuation._eastmoney_valuation', side_effect=[
             {'data': rows[:1]}, {'data': rows, 'count': len(rows)}]):
        now.now.return_value = datetime(2026, 11, 30, tzinfo=timezone.utc)
        result = estimate(position, {'CN': fetch_a_shares()})
    assert result['as_of'] == '2026-11-27'
    assert result['source'] == '东方财富'
    assert result['eps'] == 3 and result['peer_count'] == 3
    assert (result['low'], result['high']) == (33, 42)


def test_thin_industry_uses_labeled_scenario_and_noncompanies_do_not_receive_a_price():
    market = market_snapshot('US', [
        {'s': 'NASDAQ:MU', 'd': ['MU', 'Semiconductors', 100, 10, 10, 'USD', True, 200]},
        {'s': 'NYSE:LOSS', 'd': ['LOSS', 'Semiconductors', 10, None, -1, 'USD', True, 60]},
        {'s': 'NYSE:WRONG', 'd': ['WRONG', 'Semiconductors', 20, 8, 2.5, 'HKD', True, 99]},
    ], '2026-11-30')
    position = {'market': 'US', 'symbol': 'MU', 'currency': 'USD'}
    result = estimate(position, {'US': market})
    assert result['method'] == 'sensitivity'
    assert (result['low'], result['high']) == (80, 120)
    for symbol in ('SOXL', 'LOSS'):
        result = estimate({**position, 'symbol': symbol}, {'US': market})
        assert result['status'] == 'unsupported' and 'low' not in result
    assert estimate({**position, 'currency': 'HKD'}, {'US': market})['status'] == 'missing'
