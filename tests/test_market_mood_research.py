import importlib.util
import json
import math
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from quant_news_monitor import market_mood as mood
from quant_news_monitor import market_mood_offhours as off

spec = importlib.util.spec_from_file_location("mood_backtest", Path(__file__).parents[1]/"scripts"/"backtest_market_mood.py")
backtest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backtest)


class MoodResearchTests(unittest.TestCase):
    def test_live_and_replay_use_identical_formula(self):
        self.assertAlmostEqual(off.price_signal(102,100,103,99), .7*math.tanh(1)+.3*.5)
        self.assertAlmostEqual(off.price_signal(102,100,101,99), math.tanh(1))
        self.assertAlmostEqual(off.price_signal(102,100,103,99,scale=4), .7*math.tanh(.5)+.3*.5)

    def test_time_split_purges_overlapping_targets(self):
        rows = [{"at":i, "end":i+5} for i in range(100)]
        train, validation, test = backtest.split(rows)
        self.assertTrue(all(r['end'] < validation[0]['at'] for r in train))
        self.assertTrue(all(r['end'] < test[0]['at'] for r in validation))
        self.assertEqual(test[0]['at'], 80)

    def test_outcomes_start_after_cutoff_and_skip_missing_sessions(self):
        now=datetime(2024,3,8,21,5,tzinfo=timezone.utc)  # Friday, immediately before US DST change.
        bars=[]
        for day in range(8,20):
            session=backtest.CALENDAR.session('US',now.date().replace(day=day))
            if session:
                bars.append(dict(date=session.date.isoformat(), opens=session.open.timestamp(), closes=session.close.timestamp(),open=100,close=101))
        result,end=backtest.future_outcomes({'US':bars},now.timestamp())
        self.assertAlmostEqual(result['US_1d'],1)
        self.assertEqual(datetime.fromtimestamp(bars[1]['opens'],timezone.utc).hour,13)
        self.assertGreater(bars[1]['opens'],now.timestamp())
        self.assertIsNone(backtest.future_outcomes({'US':bars[:1]+bars[2:]},now.timestamp()))

    def test_archive_never_backdates_or_overwrites_versions(self):
        now=datetime(2026,11,21,12,tzinfo=timezone.utc)
        old={'title':'old','url':'https://example.com/a','published_at':(now-timedelta(days=1)).isoformat()}
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'mood.db'
            mood.archive_snapshot(path,now,{}, {},{'articles':[old]}, {'score':50})
            mood.archive_snapshot(path,now+timedelta(seconds=30),{}, {},{'articles':[old]}, {'score':60})
            mood.archive_snapshot(path,now+timedelta(minutes=5),{}, {},{'articles':[old|{'title':'revised'}]}, {'score':70})
            with closing(sqlite3.connect(path)) as db:
                rows=db.execute('select observed_at,payload from observations order by observed_at').fetchall()
                self.assertEqual(len(rows),2)
                self.assertEqual(rows[0][0],now.isoformat())
                self.assertEqual(json.loads(rows[0][1])['title'],'old')
                saved=db.execute('select payload from snapshots order by bucket').fetchall()
                self.assertEqual(len(saved),2)
                self.assertEqual(json.loads(saved[0][0])['result']['score'],50)

    def test_news_source_failure_is_visible_without_dropping_other_sources(self):
        def fetch(url,name,*args,**kwargs):
            if name=='BBC World':
                raise OSError('unavailable')
            return [{'title':name}]
        with patch.object(off,'_fetch_rss',side_effect=fetch):
            result=off.fetch_news()
        self.assertEqual(len(result['health']),6)
        self.assertEqual(len(result['articles']),5)
        self.assertNotIn('BBC World',result['sources'])
        self.assertEqual(next(r for r in result['health'] if r['source']=='BBC World')['status'],'unavailable')


if __name__=='__main__':
    unittest.main()
