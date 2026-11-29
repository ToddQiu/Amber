from copy import deepcopy
from contextlib import closing
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from quant_news_monitor import mood_cnn as blend
from quant_news_monitor import market_mood as mood

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import backtest_cnn_mood as backtest

NOW = datetime(2026,11,22,6,tzinfo=timezone.utc)
CNN = {'cnn':{'score':20, 'source_time':(NOW-timedelta(days=1)).isoformat(), 'captured_at':NOW.isoformat(),
               'parts':[{'score':100}]*7}}
BASE = {'score':80,'label':'明显偏多','coverage':4,'total':4,'components':[{'score':80,'weight':25} for _ in range(4)],'method':'test'}


class BlendTests(TestCase):
    def test_cnn_counts_once_and_original_components_are_scaled_without_mutation(self):
        before = deepcopy(BASE)
        result=blend.combine(BASE,CNN,NOW)
        self.assertEqual(result['score'],68)
        self.assertEqual([r['weight'] for r in result['components']],[20]*5)
        self.assertEqual(result['coverage'],5);self.assertEqual(result['total'],5)
        self.assertEqual(BASE,before)
        self.assertFalse(result['cnn_blend']['predictive_validation'])
        other=deepcopy(CNN);other['cnn']['parts']=[{'score':0}]*7
        self.assertEqual(blend.combine(BASE,other,NOW)['score'],68)

    def test_zero_is_a_real_reading_and_offhours_preserves_its_own_thresholds(self):
        daily=deepcopy(CNN);daily['cnn']['score']=0
        result=blend.combine({**BASE,'score':50,'mode':'offhours'},daily,NOW)
        self.assertEqual(result['score'],40)
        self.assertEqual(result['label'],'中性')
        self.assertEqual(result['cnn_blend']['thresholds'],[20,40,60,80])

    def test_missing_stale_and_invalid_cnn_restore_base_model(self):
        for change in [{'score':True},{'score':float('nan')},{'score':101},
                       {'source_time':(NOW-timedelta(days=5)).isoformat()},
                       {'source_time':NOW.replace(tzinfo=None).isoformat()},
                       {'source_time':(NOW+timedelta(minutes=1)).isoformat()},
                       {'captured_at':(NOW+timedelta(minutes=1)).isoformat()},
                       {'captured_at':(NOW-timedelta(days=2)).isoformat()}]:
            with self.subTest(change=change):
                result=blend.combine(BASE,{'cnn':{**CNN['cnn'],**change}},NOW)
                self.assertEqual(result['score'],80)
                self.assertEqual(result['label'],BASE['label'])
                self.assertEqual(result['cnn_blend']['cnn_weight'],0)
                self.assertEqual(sum(r['weight'] for r in result['components']),100)
        self.assertEqual(blend.combine(BASE,{},NOW)['score'],80)

    def test_cnn_does_not_fill_missing_base_and_thresholds_match_report(self):
        result=blend.combine({**BASE,'score':None,'label':'数据不足'},CNN,NOW)
        self.assertIsNone(result['score'])
        self.assertEqual(result['cnn_blend']['cnn_weight'],0)
        params=json.loads((ROOT/'artifacts/cnn-calibration-20261122/parameters.json').read_text(encoding='utf-8'))
        self.assertEqual(params['daily_thresholds'],list(blend.DAILY_THRESHOLDS))
        self.assertEqual(params['cnn_weight'],blend.CNN_WEIGHT)
        for bound in blend.DAILY_THRESHOLDS:
            for score in [bound-.1,bound+.1]:
                result=blend.combine({**BASE,'score':score},{'cnn':{**CNN['cnn'],'score':score}},NOW)
                self.assertEqual(result['label'],blend.LABELS[sum(result['score']>=t for t in blend.DAILY_THRESHOLDS)])

    def test_live_and_backtest_use_same_rounding_and_weights(self):
        for base in [0,12.34,50.06,80.16,100]:
            for cnn in [0,9.67368421,55.49,100]:
                live=blend.combine({**BASE,'score':round(base,1)},{'cnn':{**CNN['cnn'],'score':cnn}},NOW)
                replay=backtest.scores([{'base':base,'cnn':cnn}],.2)[0]
                self.assertEqual(live['score'],replay)

    def test_archived_result_contains_the_same_model_and_cnn_snapshot(self):
        with TemporaryDirectory() as directory:
            monitor=mood.MarketMood();path=Path(directory)/'mood.db';monitor.pending=True
            with patch.object(mood,'calculate',return_value=deepcopy(BASE)), \
                 patch.object(mood,'closed_since',return_value=None),patch.object(mood,'_quote',return_value={}), \
                 patch.object(mood,'datetime') as clock:
                clock.now.return_value=NOW
                api=monitor.snapshot(path,daily_sentiment=CNN)
                monitor.refresh()
            with closing(sqlite3.connect(path)) as db:
                row=json.loads(db.execute('SELECT payload FROM snapshots').fetchone()[0])['result']
            self.assertEqual(row['score'],api['score'])
            self.assertEqual(row['cnn_blend'],api['cnn_blend'])
            self.assertEqual(row['daily_sentiment'],CNN)


class AlignmentTests(TestCase):
    def test_future_daily_reading_is_not_used_and_latest_same_day_is_chosen(self):
        day=datetime(2026,11,20,tzinfo=timezone.utc)
        series=backtest.cnn_history({'fear_and_greed_historical':{'data':[
            {'x':day.timestamp()*1000,'y':20}, {'x':(day+timedelta(hours=23)).timestamp()*1000,'y':10}]}})
        self.assertEqual(len(series),1);self.assertEqual(series[0]['score'],10)
        self.assertEqual(series[0]['available'],(day+timedelta(days=1)).timestamp())
        def sample(at):return {'cutoff_utc':at.isoformat(),'outcome_end_utc':(at+timedelta(days=7)).isoformat(),
                              'baseline_score':'50','basket_1d':'1','basket_5d':'2','US_1d':'3'}
        self.assertEqual(backtest.align([sample(day+timedelta(hours=22))],series),[])
        self.assertEqual(len(backtest.align([sample(day+timedelta(days=1))],series)),1)
        self.assertEqual(backtest.align([sample(day+timedelta(days=5))],series),[])
