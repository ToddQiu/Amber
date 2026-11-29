from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from quant_news_monitor.short_term_models import MODELS, HORIZONS, samples, comparison, predict_log
from quant_news_monitor.short_term_research import MinuteResearch, expected_bar
from quant_news_monitor.research_ledger import paper_return
from quant_news_monitor.webapp import DashboardServer

POLICY={'fee_bps':5.,'slippage_bps':2.}


def multi_day(days=12, minutes=240):
    rows=[]
    day=datetime(2026,10,1,13,30,tzinfo=timezone.utc)
    for d in range(days):
        while day.weekday()>=5: day+=timedelta(days=1)
        for i in range(minutes):
            opening=100+d*.1+math.sin(i/15)*.8+i*.003
            close=100+d*.1+math.sin((i+1)/15)*.8+(i+1)*.003
            rows.append({'timestamp':int(day.timestamp()+i*60),'date':day.date().isoformat(),
                         'open':opening,'close':close,'high':max(opening,close)+.03,
                         'low':min(opening,close)-.03,'volume':1000+i%20*100})
        day+=timedelta(days=1)
    return rows


def chart(rows, **extra):
    return {'candles':rows,'interval':'1m','source':'isolated fixture','currency':'USD',**extra}


class CandidateTests(unittest.TestCase):
    def test_same_origins_nonoverlap_and_no_future_feature(self):
        rows=multi_day(2)
        records=samples(rows,15,POLICY)
        self.assertGreater(len(records),10)
        self.assertTrue(all(set(r['predictions'])==set(MODELS) for r in records))
        self.assertTrue(all(b['timestamp']>a['target_timestamp'] for a,b in zip(records,records[1:])))
        mutated=deepcopy(rows)
        for r in mutated[21:]:
            for key in ('open','close','high','low'):r[key]*=1.1
        changed=samples(mutated,15,POLICY)
        self.assertEqual(records[0]['predictions'],changed[0]['predictions'])
        self.assertNotEqual(records[0]['actual'],changed[0]['actual'])

    def test_entry_next_open_and_costs_not_signal_close(self):
        rows=multi_day(1)
        for i,r in enumerate(rows):r.update(open=100+i*.1,close=100+i*.1,high=101+i*.1,low=99+i*.1)
        rows[21]['open']=110
        record=samples(rows,15,POLICY)[0]
        expected=paper_return(1,110,rows[35]['close'],POLICY)['net_return_pct']
        self.assertAlmostEqual(record['returns']['trend20'],expected)
        self.assertLess(expected,0)

    def test_gaps_and_day_boundaries_are_not_joined(self):
        rows=multi_day(2,90)
        del rows[65]
        records=samples(rows,15,POLICY)
        gap=rows[64]['timestamp']+60
        self.assertTrue(all(not (r['timestamp']-20*60<=gap<=r['target_timestamp']) for r in records))
        with self.assertRaises(ValueError): predict_log(rows[:70],15,'trend60')

    def test_time_split_and_used_validation_is_not_reused(self):
        rows=multi_day()
        result=comparison(rows,15,POLICY)
        self.assertTrue(result['sufficient'])
        self.assertLess(max(result['train_days']),min(result['test_days']))
        for m in result['scores'].values():
            self.assertEqual(m['test']['count'],m['test_baseline']['count'])
            self.assertEqual(m['test']['count'],m['test_current']['count'])
        self.assertEqual(result['scores']['relative_strength']['test']['count'],0)
        second=comparison(rows,15,POLICY,watermark=result['consumed_until'])
        self.assertFalse(second['sufficient'])
        self.assertEqual(second['scores']['trend20']['test']['count'],0)

    def test_candidate_chosen_in_training_not_best_test_result(self):
        records=[]
        for d in range(10):
            for i in range(10):
                predictions={'flat':0,'trend20':.7,'trend60':1 if d<7 else -1,'revert60':0 if d<7 else 1}
                records.append({'timestamp':d*100+i,'target_timestamp':d*100+i+1,'date':f'2026-10-{d+1:02}',
                    'actual':1,'predictions':predictions,'returns':{m:.1 for m in MODELS},'trades':{m:1 for m in MODELS}})
        with patch('quant_news_monitor.short_term_models.samples',return_value=records):
            result=comparison([],15,POLICY)
        self.assertEqual(result['candidate'],'trend60')
        self.assertFalse(result['accepted'])
        for r in records:
            r['predictions']['trend60']=1
            r['returns']['trend60']=.2
        with patch('quant_news_monitor.short_term_models.samples',return_value=records):
            result=comparison([],15,POLICY)
        self.assertTrue(result['accepted'])


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.rows=multi_day(1,180)
        self.now=datetime.fromtimestamp(self.rows[-1]['timestamp']+60,timezone.utc)
        self.provider=Mock(return_value=chart(self.rows))
        self.engine=MinuteResearch(Path(self.temp.name)/'minute.db',self.provider,now=lambda:self.now)

    def tearDown(self):
        self.engine.shutdown()
        self.temp.cleanup()

    def test_first_complete_bar_is_immutable_and_future_is_excluded(self):
        rows=self.rows+[dict(self.rows[-1],timestamp=self.rows[-1]['timestamp']+60)]
        self.engine.ingest('US','SOXX',chart(rows))
        changed=deepcopy(self.rows)
        changed[0].update(close=110,high=111)
        self.engine.ingest('US','SOXX',chart(changed))
        stored=self.engine.bars('US','SOXX')
        self.assertEqual(len(stored),180)
        self.assertEqual(stored[0]['close'],self.rows[0]['close'])
        self.assertIn('received_at',stored[0])

    def test_prediction_is_frozen_and_uses_selected_model(self):
        with self.engine.db() as db:db.execute('INSERT INTO selections VALUES(?,?,?,?,?,?)',('US','SOXX',30,'trend60',1,0))
        issued=self.engine.issue('US','SOXX',chart(self.rows),hours=1)
        record=self.engine.record(issued['forecast_id'])
        self.assertEqual(record['forecast']['result']['model_id'],'trend60')
        original=record['forecast']['result']['path']
        self.now+=timedelta(hours=2)
        self.engine.ingest('US','SOXX',chart(multi_day(1,300)))
        self.engine.settle('US','SOXX',self.engine.bars('US','SOXX'))
        after=self.engine.record(issued['forecast_id'])
        self.assertEqual(after['status'],'evaluated')
        self.assertEqual(after['forecast']['result']['path'],original)
        self.assertGreater(len(after['outcome']['trajectory']),30)
        with self.engine.db() as db,self.assertRaises(sqlite3.IntegrityError):db.execute('UPDATE forecasts SET kind=?',('changed',))
        with self.engine.db() as db,self.assertRaises(sqlite3.IntegrityError):db.execute('DELETE FROM outcomes')

    def test_missing_exact_target_is_not_replaced_by_previous_quote(self):
        issued=self.engine.issue('US','SOXX',chart(self.rows),hours=1)
        self.now+=timedelta(days=3)
        self.engine.settle('US','SOXX',self.engine.bars('US','SOXX'))
        result=self.engine.record(issued['forecast_id'])
        self.assertEqual(result['status'],'missing')
        self.assertIsNone(result['outcome']['error_pct'])
        self.assertIsNone(result['outcome']['actual'][-1]['price'])

    def test_automatic_forecast_dedup_and_stale_source(self):
        self.engine.register('US','SOXX')
        self.engine.cycle(force=True)
        s=self.engine.snapshot('US','SOXX')
        self.assertEqual(len(s['records']),4)
        auto=self.engine.record(s['records'][0]['id'])
        self.assertEqual(set(auto['forecast']['result']['candidate_prices']),set(MODELS))
        path=auto['forecast']['result']['path']
        self.assertEqual(len(path),61)
        self.assertGreater(len({p['price'] for p in path[:21]}),1)
        self.assertEqual(len({p['price'] for p in path[20:]}),1)
        self.engine.cycle(force=True)
        self.assertEqual(len(self.engine.snapshot('US','SOXX')['records']),4)
        self.now+=timedelta(days=1)
        self.engine.cycle(force=True)
        self.assertEqual(len(self.engine.snapshot('US','SOXX')['records']),4)

    def test_retained_data_never_issues_a_new_automatic_forecast(self):
        self.provider.return_value=chart(self.rows,retained_from_cache=True)
        self.engine.register('US','SOXX')
        self.engine.cycle(force=True)
        s=self.engine.snapshot('US','SOXX')
        self.assertEqual(s['records'],[])
        self.assertIn('旧缓存',s['target']['error'])

    def test_all_candidates_are_scored_on_same_forward_outcome(self):
        self.engine.ingest('US','SOXX',chart(self.rows))
        self.engine.issue_automatic('US','SOXX',self.rows)
        rows=multi_day(1,300)
        self.now=datetime.fromtimestamp(rows[-1]['timestamp']+60,timezone.utc)
        self.engine.ingest('US','SOXX',chart(rows))
        self.engine.settle('US','SOXX',self.engine.bars('US','SOXX'))
        records=self.engine.snapshot('US','SOXX')['records']
        self.assertTrue(all(r['status']=='evaluated' for r in records))
        for r in records:
            record=self.engine.record(r['id'])
            prices=record['forecast']['result']['candidate_prices']
            actual=record['outcome']['actual'][-1]['price']
            for model in MODELS:
                if prices[model] is None:self.assertIsNone(record['outcome']['candidate_errors'][model])
                else:self.assertAlmostEqual(record['outcome']['candidate_errors'][model],(prices[model]/actual-1)*100)

    def test_catchup_requests_five_days_after_crossing_market_date(self):
        self.engine.register('US','SOXX')
        self.engine.cycle(force=True)
        self.engine.cycle(force=True)
        self.assertEqual(self.provider.call_args.args[2],'1d')
        self.now+=timedelta(days=1)
        self.engine.cycle(force=True)
        self.assertEqual(self.provider.call_args.args[2],'5d')

    def test_promotion_rollback_and_cost_change_are_audited(self):
        self.engine.ingest('US','SOXX',chart(self.rows))
        def accepted(rows,horizon,policy,**kw):
            return {'horizon':horizon,'candidate':'trend60','current':kw['current'],'accepted':True,'sufficient':True,
                    'consumed_until':rows[-1]['timestamp'],'reason':'fixture gate passed','scores':{},'train_days':[],'test_days':[]}
        with patch('quant_news_monitor.short_term_research.comparison',side_effect=accepted):
            self.engine.evaluate('US','SOXX',self.rows)
        self.assertEqual(self.engine.selection('US','SOXX')['model'],'trend60')
        self.engine.rollback('US','SOXX',30)
        self.assertEqual(self.engine.selection('US','SOXX')['model'],'trend20')
        self.assertEqual(self.engine.selection('US','SOXX')['watermark'],self.rows[-1]['timestamp'])
        with self.assertRaises(ValueError):self.engine.rollback('US','SOXX',30)
        self.engine.configure({'fee_bps':8})
        self.assertEqual(self.engine.selection('US','SOXX',15)['model'],'trend20')
        s=self.engine.snapshot('US','SOXX')
        self.assertGreaterEqual(len(s['changes']),8)

    def test_insufficient_history_never_promotes_and_run_not_duplicated(self):
        self.engine.ingest('US','SOXX',chart(self.rows))
        a=self.engine.evaluate('US','SOXX',self.rows)
        b=self.engine.evaluate('US','SOXX',self.rows)
        self.assertEqual(a['id'],b['id'])
        self.assertEqual(self.engine.snapshot('US','SOXX')['changes'],[])
        self.assertTrue(all(not r['accepted'] for r in a['comparisons']))

    def test_validation_and_disabled_target(self):
        for payload in ({'fee_bps':float('nan')},{'fee_bps':True},{'auto_promote':'yes'},{'unknown':1}):
            with self.assertRaises(ValueError):self.engine.configure(payload)
        self.engine.register('US','SOXX',False)
        self.engine.cycle(force=True)
        self.provider.assert_not_called()

    def test_http_prediction_archive_and_invalid_hours(self):
        state=SimpleNamespace(portfolio_chart=self.provider,minute_research=self.engine)
        server=DashboardServer(('127.0.0.1',0),state)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            def post(path,payload):
                req=Request(base+path,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','Origin':base})
                with urlopen(req) as response:return json.load(response)
            result=post('/api/short-term/predict',{'market':'US','symbol':'SOXX','hours':1})
            self.assertIn('forecast_id',result)
            with urlopen(base+'/api/short-term/record?id='+result['forecast_id']) as response:
                self.assertEqual(json.load(response)['id'],result['forecast_id'])
            with urlopen(base+'/api/short-term/research?market=US&symbol=SOXX') as response:
                self.assertEqual(json.load(response)['data']['bars'],180)
            with self.assertRaises(HTTPError) as cm:post('/api/short-term/predict',{'market':'US','symbol':'SOXX','hours':True})
            self.assertEqual(cm.exception.code,400);cm.exception.close()
            with urlopen(base+'/api/short-term/catalog') as response:
                catalog=json.load(response)
                self.assertEqual(len(catalog['models']),10)
                self.assertEqual(len(catalog['strategies']),6)
            strategies=post('/api/short-term/strategies',{'market':'US','symbol':'SOXX'})
            self.assertEqual(len(strategies['result']['signals']),6)
            self.assertEqual(strategies['benchmark']['symbol'],'SPY')
            self.assertEqual(len(strategies['benchmark_input_bars']),21)
            self.assertEqual(strategies['model_version'],'minute-candidates-2')
            result=post('/api/short-term/predict',{'market':'US','symbol':'SOXX','hours':1,'model_id':'relative_strength'})
            self.assertEqual(result['result']['model_id'],'relative_strength')
            self.assertTrue(result['model_selection']['manual_override'])
            self.assertEqual(len(result['benchmark_input_bars']),21)
            self.assertEqual([t['symbol'] for t in self.engine.snapshot('US','SOXX')['targets']],['SOXX'])
            with self.assertRaises(HTTPError) as cm:post('/api/short-term/predict',{'market':'US','symbol':'SOXX','model_id':'fake'})
            self.assertEqual(cm.exception.code,400);cm.exception.close()
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_reference_failure_does_not_stop_other_candidates(self):
        def provider(market,symbol,period,mode):
            if symbol=='SPY':raise RuntimeError('reference unavailable')
            return chart(self.rows)
        self.engine.chart_provider=provider
        self.engine.register('US','SOXX')
        self.engine.cycle(force=True)
        s=self.engine.snapshot('US','SOXX')
        self.assertIsNone(s['target']['error'])
        self.assertIn('unavailable',s['benchmark']['error'])
        self.assertEqual(s['iteration']['comparisons'][0]['scores']['relative_strength']['all']['count'],0)
        self.assertGreater(s['iteration']['comparisons'][0]['scores']['trend20']['all']['count'],0)

    def test_manual_strategy_reuses_archived_opening_without_future_bars(self):
        from test_short_term_signals import scenario
        rows,_=scenario('vwap_reversion')
        self.engine.now=lambda:datetime.fromtimestamp(rows[-1]['timestamp']+60,timezone.utc)
        self.engine.ingest('US','VWA',chart(rows))
        short=chart(rows[-21:])
        inspected=self.engine.inspect_strategies('US','VWA',short)
        prediction=self.engine.issue('US','VWA',short,model_id='vwap_reversion')
        self.assertTrue(prediction['result']['available'])
        self.assertEqual(prediction['result']['strategy_decision'],inspected['result']['signals']['vwap_reversion'])
        self.assertEqual(prediction['input_bars'][0]['timestamp'],rows[0]['timestamp'])
        older=self.engine.issue('US','VWA',chart(rows[-22:-1]),model_id='vwap_reversion')
        self.assertEqual(older['input_bars'][-1]['timestamp'],rows[-2]['timestamp'])

    def test_same_target_as_benchmark_is_unavailable_not_self_outperformance(self):
        data=self.engine.inspect_strategies('US','SPY',chart(self.rows))
        self.assertFalse(data['result']['signals']['relative_strength']['available'])
        self.assertIn('标的就是基准',data['benchmark']['error'])


if __name__=='__main__':unittest.main()
