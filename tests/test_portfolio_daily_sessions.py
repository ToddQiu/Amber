import unittest
from datetime import datetime
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from quant_news_monitor.us_sessions import us_quote_fields


def at(value):
    return datetime.fromisoformat(value)


class PortfolioDailySessionTests(unittest.TestCase):
    def calculate(self, now, close, *, previous=100, fx_status='delayed', error=None):
        quote = dict(symbol='TEST', currency='USD', price=120, previous_close=100,
                     quote_time=close, status='closed', quote_session='post', market_session='closed',
                     quote_error='休市，保留最近成交', error=error, regular_price=110,
                     regular_previous_close=previous, regular_quote_time=close)
        snapshot = dict(status='live', quotes=[quote], fx_rates={'USD':7},
                        fx_details={'USD_CNY':dict(price=7, status=fx_status, quote_time=close)})
        return build_portfolio_analysis([dict(market='US', symbol='TEST', currency='USD',
            quantity=10, average_cost=90)], snapshot, [], [], now=at(now), account={'base_currency':'CNY'})

    def sold(self, flows, remaining=0, previous=100, now='2026-11-14T04:00:00+08:00'):
        quote = dict(symbol='TEST', currency='USD', price=110, previous_close=previous,
                     quote_time='2026-11-13T20:00:00+00:00', status='live', quote_session='regular')
        positions = [dict(market='US', symbol='TEST', currency='USD', quantity=remaining,
                          average_cost=90)] if remaining else []
        book = dict(positions=positions, base_currency='USD', trades=[])
        from quant_news_monitor.portfolio_trades import record
        from decimal import Decimal
        for action, qty, price, fee in flows:
            book['trades'].append(record(position=dict(market='US',symbol='TEST', currency='USD', average_cost=90),
                action=action, quantity=Decimal(qty), execution_price=Decimal(price), fee=Decimal(fee),
                extra_buy_fee=Decimal(0), trade_date='2026-11-13', note='', fee_complete=True,
                cost_amount=Decimal(qty*90), closed=action=='sell' and not remaining))
        snapshot = dict(status='live', quotes=[quote], fx_rates={'USD':7})
        return build_portfolio_analysis(positions, snapshot, [], [], now=at(now), account=book)

    def test_close_keeps_sale_day_move_not_lifetime_profit(self):
        result = self.sold([('sell', 10, 105, 2)])
        s = result['summary']
        self.assertEqual(s['daily_pnl_base'], 48)
        self.assertEqual(s['daily_pnl_cny'], 336)
        self.assertAlmostEqual(s['daily_pnl_pct'], 4.8)
        self.assertEqual(s['total_market_value_base'], 0)
        self.assertEqual(s['position_count'], 0)
        self.assertEqual(result['trades']['summary']['realized_net_base'], 148)
        self.assertTrue(s['daily_pnl_complete'])

    def test_partial_exit_and_same_day_fills_use_prior_units_and_buy_turnover(self):
        s = self.sold([('sell', 4, 95, 1), ('sell', 2, 101, 1)], remaining=4)['summary']
        self.assertEqual(s['daily_pnl_base'], 20)
        self.assertAlmostEqual(s['daily_pnl_pct'], 2)
        s = self.sold([('buy', 10, 97, 1), ('sell', 10, 105, 2)], previous=None)['summary']
        self.assertEqual(s['daily_pnl_base'], 77)
        self.assertAlmostEqual(s['daily_pnl_pct'], 77 / 970 * 100)

    def test_closed_position_missing_baseline_is_not_zero_or_carried_forward(self):
        s = self.sold([('sell', 10, 105, 2)], previous=None)['summary']
        self.assertIsNone(s['daily_pnl_base'])
        self.assertFalse(s['daily_pnl_complete'])
        next_day = self.sold([('sell', 10, 105, 2)], now='2026-11-16T16:00:00+00:00')
        self.assertEqual(next_day['summary']['daily_pnl_base'], 0)

    def test_shared_book_keeps_only_its_own_session_exits_in_amount_and_return(self):
        from types import SimpleNamespace
        from quant_news_monitor.hosted_portfolio import _BookQuotes

        now = at('2026-11-14T04:00:00+08:00')
        trades = self.sold([('sell', 10, 105, 2)])['trades']['records']
        book = dict(base_currency='USD', trades=trades,
                    positions=[dict(market='US', symbol='HELD', currency='USD', quantity=5, average_cost=90)])
        quotes = [dict(market=market, symbol=symbol, currency='USD', price=110, previous_close=100,
                       quote_time=now.isoformat(), status='live', quote_session='regular')
                  for market, symbol in [('US', 'HELD'), ('US', 'TEST'), ('HK', 'TEST'), ('US', 'OTHER')]]
        monitor = SimpleNamespace(now=lambda: now, snapshot=lambda _: dict(status='live', quotes=quotes, fx_rates={'USD':7}))
        scoped = _BookQuotes(monitor, SimpleNamespace(book=lambda: book, book_id='selected'))
        snap = scoped.snapshot('selected')
        self.assertEqual(snap['quotes'], quotes[:2])
        def summary():
            return build_portfolio_analysis(book['positions'], scoped.snapshot(), [], [], account=book, now=now)['summary']
        full = summary()
        self.assertEqual(full['daily_pnl_count'], 2)
        self.assertEqual(full['daily_pnl_base'], 98)
        self.assertAlmostEqual(full['daily_pnl_pct'], 98 / 1500 * 100)
        quotes[1]['previous_close'] = None
        partial = summary()
        self.assertEqual(partial['daily_pnl_base'], 50)
        self.assertFalse(partial['daily_pnl_complete'])
        self.assertIsNone(partial['daily_pnl_pct'])
        now = at('2026-11-16T16:00:00+00:00')
        self.assertEqual(scoped.snapshot()['quotes'], quotes[:1])

    def test_quote_worker_follows_closed_symbol_only_for_its_session(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from quant_news_monitor.portfolio_monitor import PortfolioMonitor
        from quant_news_monitor.portfolio_daily import daily_pnl
        book = dict(base_currency='USD',positions=[],trades=self.sold([('sell',10,105,2)])['trades']['records'])
        book['position_imports'] = [dict(market='US', symbol='TEST', action='initial', quantity=10,
                                         recorded_at='2026-11-12T20:00:00+00:00')]
        stamp = '2026-11-13T21:00:00+00:00'
        quote = dict(symbol='TEST',currency='USD',price=110,previous_close=100,status='closed',quote_time=stamp)
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps({'portfolio':book}))
            now = at('2026-11-14T06:00:00+08:00')
            monitor = PortfolioMonitor(str(path), now=lambda:now, system_notifications_allowed=False)
            with patch("quant_news_monitor.portfolio_monitor._fetch_position_quote", return_value=quote) as fetch, \
                 patch("quant_news_monitor.portfolio_monitor._fetch_yahoo_quote", return_value={"price":7}):
                snapshot = monitor.refresh()
                self.assertEqual(fetch.call_count,1)
                live = build_portfolio_analysis([],snapshot,[],[],account=book,now=now)
                self.assertEqual(live["daily_closed"][0]["daily_pnl"],48)
                history = {"US:TEST":{"currency":"USD","points":[{"time":"2026-11-12","close":100}]}}
                day = daily_pnl(book,history,2026,{},now=now)["days"][-1]
                self.assertEqual(day["parts"]["US:TEST"],48)
                now = at('2026-11-16T16:00:00+00:00')
                self.assertEqual(monitor.refresh()["quotes"], [])
                self.assertEqual(fetch.call_count,1)

    def test_close_cycle_follows_dst_weekend_and_early_close(self):
        cases = [
            ('summer', '2026-07-11T08:00:00+08:00', '2026-07-10T20:00:00+00:00', '2026-07-09T20:00:00+00:00'),
            ('winter', '2026-11-14T08:00:00+08:00', '2026-11-13T21:00:00+00:00', '2026-11-12T21:00:00+00:00'),
            ('weekend', '2026-11-15T12:00:00+08:00', '2026-11-13T21:00:00+00:00', '2026-11-12T21:00:00+00:00'),
            ('early close', '2026-11-28T08:00:00+08:00', '2026-11-27T18:00:00+00:00', '2026-11-25T21:00:00+00:00'),
        ]
        for name, now, close, start in cases:
            with self.subTest(name=name):
                result = self.calculate(now, close)
                summary, row = result['summary'], result['positions'][0]
                self.assertEqual(summary['daily_pnl_base'], 700)
                self.assertEqual(row['daily_pnl_cny'], 700)
                self.assertEqual(summary['daily_pnl_pct'], 10)
                self.assertAlmostEqual(row['daily_change_pct'], 10)
                self.assertEqual(summary['total_market_value_base'], 8400)  # Latest after-hours valuation is separate.
                self.assertEqual(summary['daily_pnl_periods'], [dict(market='US', start=start, end=close, closed=True)])
                self.assertEqual(summary['daily_pnl_fx_reference_count'], 1)
                self.assertFalse(row['valuation_current'])

    def test_winter_four_am_is_still_intraday_and_five_am_is_close(self):
        result = self.calculate('2026-11-14T04:00:00+08:00', '2026-11-13T20:00:00+00:00', fx_status='live')
        period = result['summary']['daily_pnl_periods'][0]
        self.assertFalse(period['closed'])
        self.assertEqual(period['end'], '2026-11-14T04:00:00+08:00')

    def test_missing_baseline_old_close_and_failed_fx_are_not_zero_returns(self):
        for kwargs in ({'previous':None}, {'fx_status':'stale'}, {'error':'network failed'}):
            with self.subTest(kwargs=kwargs):
                self.assertIsNone(self.calculate('2026-11-14T12:00:00+08:00', '2026-11-13T21:00:00+00:00', **kwargs)['summary']['daily_pnl_base'])
        self.assertIsNone(self.calculate('2026-11-14T12:00:00+08:00', '2026-11-12T21:00:00+00:00')['summary']['daily_pnl_base'])

    def test_premarket_does_not_reinterpret_latest_close_as_its_own_previous_close(self):
        close = at('2026-11-13T21:00:00+00:00').timestamp()
        opening = at('2026-11-16T14:30:00+00:00').timestamp()
        payload = {'meta': {'exchangeTimezoneName':'America/New_York', 'instrumentType':'ETF',
            'regularMarketPrice':110, 'regularMarketTime':close, 'previousClose':110,
            'currentTradingPeriod':{'regular':{'start':opening,'end':opening+23400}}}}
        fields = us_quote_fields(payload, now=at('2026-11-16T13:00:00+00:00'))
        self.assertIsNone(fields['regular_previous_close'])

    def test_monitor_preserves_baseline_only_for_the_same_regular_quote(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from quant_news_monitor.portfolio_monitor import PortfolioMonitor
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps({'portfolio':{'positions':[dict(market='US',symbol='TEST',
                currency='USD',quantity=10,average_cost=90)]}}), encoding='utf8')
            monitor = PortfolioMonitor(str(path), system_notifications_allowed=False)
            old = dict(symbol='TEST',price=110,regular_price=110,regular_previous_close=100,
                       regular_quote_time='2026-11-13T21:00:00+00:00')
            monitor._snapshot['quotes'] = [old]
            new = {**old, 'regular_previous_close':None}
            with patch('quant_news_monitor.portfolio_monitor._fetch_position_quote', return_value=new), \
                 patch('quant_news_monitor.portfolio_monitor._fetch_yahoo_quote', return_value={'price':7}):
                self.assertEqual(monitor.refresh()['quotes'][0]['regular_previous_close'], 100)
                new['regular_previous_close'] = None
                new['regular_quote_time'] = '2026-11-16T14:30:00+00:00'
                self.assertIsNone(monitor.refresh()['quotes'][0]['regular_previous_close'])


if __name__ == '__main__':
    unittest.main()
