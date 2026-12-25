import unittest
import uuid
from unittest.mock import patch
import test_portfolio_dividends as fixture
from quant_news_monitor.dividend_announcements import parse_announcements, lookup


class CostBasisTests(unittest.TestCase):
    account = fixture.DividendTests.account
    save = fixture.DividendTests.save
    snapshot = fixture.DividendTests.snapshot

    def setUp(self):
        fixture.DividendTests.setUp(self)
        data=self.store.read()
        data['portfolio'].update(positions=[],cash_mode='auto',principal=2000,principal_currency='CNY',cash=0)
        self.store.write(data)
        self.store.add_position(dict(market='CN',symbol='515000.SS',name='测试ETF',quantity=100,average_cost=10,
                                     opening_trade={'trade_date':'2026-01-01','fee':0,'request_id':'opening'}))
        self.payload.update(payment_date='2026-01-02',gross_amount=100,tax=20,fee=0,cash_action='record_only')

    def test_lifecycle_partial_sale_add_close_edit_and_repurchase(self):
        def check(cost,cash,pnl,realized):
            result=self.snapshot()
            self.assertAlmostEqual(result['summary']['total_cost_base'],cost, places=4)
            self.assertAlmostEqual(result['summary']['cash_base'],cash, places=4)
            self.assertAlmostEqual(result['summary']['total_pnl_base'],pnl, places=4)
            self.assertAlmostEqual(result['trades']['summary']['realized_net_base'],realized, places=4)
            return result
        check(1000,1000,100,0)
        self.save(status='expected',tax='',payment_date='')
        check(1000,1000,100,0)
        self.save()
        self.save()
        check(920,1080,180,0)
        def trade(action,qty,price,day):
            return self.store.adjust_position(dict(market='CN',symbol='515000.SS',action=action,quantity=qty,
                execution_price=price,fee=0,cost_fees_confirmed=True,trade_date=day))
        trade('sell',40,12,'2026-01-03')
        # Displayed cost is net cash after the sale, then the remaining dividend reduction.
        check(472,1560,188,112)
        trade('buy',40,10,'2026-01-04')
        check(872,1160,228,112)
        self.save(gross_amount=120) # net 100; allocation 40 sold / 60 remaining
        check(860,1180,240,120)
        trade('sell',100,11,'2026-01-05')
        result=check(0,2280,0,280)
        close=next(r for r in result['trades']['records'] if r.get('closed'))
        self.assertAlmostEqual(close['closed_return_pct'],280/1400*100)
        self.store.delete_dividend(self.payload['id'])
        check(0,2180,0,180)
        self.store.add_position(dict(market='CN',symbol='515000.SS',quantity=10,average_cost=11,
            opening_trade={'trade_date':'2026-01-06','fee':0,'request_id':'repurchase'}))
        # Previous cycle net profit stays in the rebuy's 净投入成本.
        check(-70,2070,180,180)

    def test_negative_effective_cost_stays_sellable(self):
        self.save(gross_amount=1200,tax=0)
        result=self.snapshot()
        self.assertEqual(result['positions'][0]['average_cost'],-2)
        self.assertIsNone(result['positions'][0]['pnl_pct'])
        self.store.adjust_position(dict(market='CN',symbol='515000.SS',action='sell',quantity=100,
            execution_price=11,fee=0,cost_fees_confirmed=True,trade_date='2026-01-03'))
        result=self.snapshot()
        self.assertEqual(result['summary']['cash_base'],3300)
        self.assertEqual(result['trades']['summary']['realized_net_base'],1300)

    def test_fixed_receipt_fx_and_no_unconfirmed_cost(self):
        with self.assertRaisesRegex(ValueError,'换算率'):
            self.save(currency='USD')
        self.save(currency='USD',cost_fx_rate=7)
        self.assertEqual(self.snapshot()['positions'][0]['average_cost'],4.4)
        self.save(currency='USD',cost_fx_rate=8,tax=10)
        self.assertEqual(self.snapshot()['positions'][0]['average_cost'],3.7)
        self.save(currency='USD',status='expected',tax='',cash_action='record_only')
        self.assertEqual(self.snapshot()['positions'][0]['average_cost'],10)

    def test_announcement_duplicate_is_not_second_receipt(self):
        info=dict(per_share=1,eligible_quantity=100,notice_date='2026-01-01',record_date='2026-01-01')
        values=dict(status='expected',tax='',payment_date='',announcement=info,source_url='https://example.com/disclosure')
        self.save(**values)
        with self.assertRaisesRegex(ValueError,'已登记'):
            self.save(id=str(uuid.uuid4()),**values)
        self.assertEqual(self.snapshot()['positions'][0]['average_cost'],10)

    def test_backdated_trade_cannot_reallocate_a_later_receipt(self):
        self.save()
        before=self.account()
        with self.assertRaisesRegex(ValueError,'股息到账日'):
            self.store.adjust_position(dict(market='CN',symbol='515000.SS',action='sell',quantity=10,
                execution_price=11,fee=0,cost_fees_confirmed=True,trade_date='2026-01-01'))
        self.assertEqual(self.account(),before)


class AnnouncementTests(unittest.TestCase):
    def test_per_ten_shares_and_no_fabricated_payment_date(self):
        good=dict(SECUCODE='000333.SZ',PRETAX_BONUS_RMB=5,IMPL_PLAN_PROFILE='10派5元(含税)',
                  NOTICE_DATE='2026-11-24 00:00:00',EQUITY_RECORD_DATE='2026-11-27 00:00:00',EX_DIVIDEND_DATE='2026-11-30 00:00:00')
        rows=[good,{**good,'SECUCODE':'600000.SS'},{**good,'PRETAX_BONUS_RMB':None},{**good,'IMPL_PLAN_PROFILE':'10送5'}]
        result=parse_announcements({'result':{'data':rows}},'000333.SZ')
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['per_share'],.5)
        self.assertEqual(result[0]['ex_date'],'2026-11-30')
        self.assertEqual(result[0]['payment_date'],'')
        with patch('quant_news_monitor.dividend_announcements.urlopen',side_effect=OSError):
            self.assertEqual(lookup('CN','000333.SZ')['items'],[])
        self.assertEqual(lookup('HK','1359.HK')['items'],[])
