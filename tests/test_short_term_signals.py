from copy import deepcopy
from datetime import datetime, timezone
import math
import unittest

from quant_news_monitor.short_term_signals import STRATEGIES, signal, signals
from quant_news_monitor.short_term_models import samples, comparison, predict_log
from quant_news_monitor.short_term import analyze_short_term


def bars(prices,*,volume=1000):
    start=int(datetime(2026,10,30,13,30,tzinfo=timezone.utc).timestamp())
    return [{'timestamp':start+i*60,'date':'2026-10-30','open':prices[i-1] if i else p,'close':p,
             'high':max(prices[i-1] if i else p,p)+.05,'low':min(prices[i-1] if i else p,p)-.05,'volume':volume}
            for i,p in enumerate(prices)]


def scenario(model,bear=False):
    values={
        'vwap_reversion':[100.]*60+[98.8,99.],
        'opening_breakout':[100.]*20+[100.5],
        'trend_pullback':[100+i*.04 for i in range(56)]+[101.9,101.85,101.9,102.,102.4],
        'squeeze_breakout':[100+(.6 if i%2 else -.6) for i in range(40)]+[100.]*20+[101.],
        'relative_strength':[100+i*.03 for i in range(21)],
        'false_breakout':[100.]*20+[99.6,99.7,99.8,100.],
    }[model]
    rows=bars([200-p for p in values] if bear else values)
    rows[-1]['volume']=2000
    return rows,bars([200.]*len(values))


class StrategyTests(unittest.TestCase):
    def test_all_six_have_distinct_positive_and_negative_triggers(self):
        for model in STRATEGIES:
            for bear in (False,True):
                with self.subTest(model=model,bear=bear):
                    rows,benchmark=scenario(model,bear)
                    s=signal(rows,model,benchmark=benchmark)
                    self.assertTrue(s['available'],s['reason'])
                    self.assertEqual(s['direction'],-1 if bear else 1,s)
                    self.assertGreater(len(s['facts']),1)
                    estimate=predict_log(rows,30,model,benchmark=benchmark)
                    self.assertEqual(estimate>0,not bear)
                    self.assertAlmostEqual(predict_log(rows,600,model,benchmark=benchmark),predict_log(rows,s['cap_minutes'],model,benchmark=benchmark))

    def test_vwap_uses_volume_and_full_opening_session(self):
        rows,_=scenario('vwap_reversion')
        s=signal(rows,'vwap_reversion')
        expected=sum((r['high']+r['low']+r['close'])/3*r['volume'] for r in rows)/sum(r['volume'] for r in rows)
        self.assertAlmostEqual(s['facts']['VWAP'],expected)
        self.assertFalse(signal(rows[1:],'vwap_reversion')['available'])
        rows[5]['volume']=None
        self.assertFalse(signal(rows,'vwap_reversion')['available'])

    def test_opening_range_is_fixed_and_latest_is_not_part_of_range(self):
        rows,_=scenario('opening_breakout')
        s=signal(rows,'opening_breakout')
        self.assertAlmostEqual(s['facts']['开盘15分高'],100.05)
        rows[-1]['volume']=500
        self.assertEqual(signal(rows,'opening_breakout')['direction'],0)
        rows=bars([100.]*120+[101.]);rows[-1]['volume']=5000
        self.assertEqual(signal(rows,'opening_breakout')['direction'],0)

    def test_relative_strength_requires_exact_aligned_reference_not_rsi(self):
        rows,reference=scenario('relative_strength')
        self.assertFalse(signal(rows,'relative_strength')['available'])
        reference[5]['timestamp']+=1
        self.assertFalse(signal(rows,'relative_strength',benchmark=reference)['available'])
        rows=bars([100-i*.01 for i in range(21)])
        reference=bars([200-i*.1 for i in range(21)])
        self.assertEqual(signal(rows,'relative_strength',benchmark=reference)['direction'],0)

    def test_missing_volume_is_unavailable_not_a_neutral_signal(self):
        for model in STRATEGIES:
            rows,reference=scenario(model)
            rows[-1]['volume']=None
            s=signal(rows,model,benchmark=reference)
            self.assertEqual(s['available'],model=='relative_strength',s)
        rows=bars([100.]*61)
        self.assertTrue(signal(rows,'vwap_reversion')['available'])
        self.assertEqual(signal(rows,'vwap_reversion')['direction'],0)

    def test_false_breakout_needs_prior_close_break_and_reentry(self):
        rows,_=scenario('false_breakout')
        rows[-1].update(close=99.7,low=99.65)
        self.assertEqual(signal(rows,'false_breakout')['direction'],0)
        rows,_=scenario('false_breakout')
        for r in rows[-4:-1]:r['close']=100.
        self.assertEqual(signal(rows,'false_breakout')['direction'],0)

    def test_squeeze_threshold_excludes_the_current_breakout(self):
        rows,_=scenario('squeeze_breakout')
        s=signal(rows,'squeeze_breakout')
        rows[-1].update(close=103.,high=103.05)
        changed=signal(rows,'squeeze_breakout')
        self.assertEqual(s['facts']['前根带宽%'],changed['facts']['前根带宽%'])
        self.assertEqual(s['facts']['带宽低25%阈值'],changed['facts']['带宽低25%阈值'])

    def test_prediction_records_actual_rule_and_blocks_overnight_reuse(self):
        rows,reference=scenario('opening_breakout')
        now=datetime.fromtimestamp(rows[-1]['timestamp']+60,timezone.utc)
        chart={'candles':rows,'interval':'1m'}
        result=analyze_short_term(chart,'US','SOXX','forecast',now,model_id='opening_breakout',allow_fallback=False)['result']
        self.assertTrue(result['available'])
        self.assertEqual(result['strategy_decision']['direction'],1)
        self.assertEqual(result['model_id'],'opening_breakout')
        closed=datetime(2026,11,1,1,tzinfo=timezone.utc)
        result=analyze_short_term(chart,'US','SOXX','forecast',closed,model_id='opening_breakout',allow_fallback=False)['result']
        self.assertFalse(result['available'])
        result=analyze_short_term(chart,'US','SOXX','forecast',closed,model_id='opening_breakout')['result']
        self.assertEqual(result['model_id'],'trend20')

    def test_backtest_can_see_early_opening_breakout_and_no_future_data(self):
        rows,_=scenario('opening_breakout')
        rows+=bars([100.5]*40)[21:]
        # Append with real consecutive timestamps; later bars cannot enter a signal.
        for i,r in enumerate(rows):r['timestamp']=rows[0]['timestamp']+i*60
        first=samples(rows,5,{'fee_bps':5,'slippage_bps':2})[0]
        self.assertGreater(first['predictions']['opening_breakout'],0)
        self.assertIsNone(first['predictions']['trend60'])
        changed=deepcopy(rows)
        for r in changed[21:]:
            for k in ('open','high','low','close'):r[k]*=1.05
        second=samples(changed,5,{'fee_bps':5,'slippage_bps':2})[0]
        self.assertEqual(first['predictions'],second['predictions'])


if __name__=='__main__':unittest.main()
