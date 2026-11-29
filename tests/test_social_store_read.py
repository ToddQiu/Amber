import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from quant_news_monitor.social_sentiment import SocialStore


def test_read_preserves_full_rows_order_nulls_and_unicode():
    with TemporaryDirectory() as folder:
        store=SocialStore(Path(folder)/'social.db')
        with store._session() as db:
            for index in range(3):
                db.execute('INSERT INTO social_posts VALUES (?,?,?,?,?,?,?,?,?,?)',
                    ('x',str(index),'中\n文 "quote" \\ escaped','https://x.com/'+str(index),'',
                     f'2026-11-{20+index}T00:00:00Z','2026-11-30T00:00:00Z',
                     json.dumps({'like_count':index}),'import',json.dumps({'text':'中文'})))
                db.execute('INSERT INTO social_runs VALUES (?,?,?,?,?,?,?,?,?)',
                    ('x',f'2026-11-{20+index}T00:00:00Z','connected','中文',None,None,
                     json.dumps(['US:MU']),'signature',json.dumps({'ok':True})))
            db.row_factory=sqlite3.Row
            expected_posts=[dict(row) for row in db.execute('SELECT * FROM social_posts ORDER BY published_at DESC')]
            expected_runs=[dict(row) for row in db.execute('SELECT * FROM social_runs ORDER BY checked_at DESC')]
        for row in expected_posts:
            row['metrics']=json.loads(row['metrics']);row['context']=json.loads(row['context'])
        for row in expected_runs:
            row['coverage']=json.loads(row['coverage']);row['diagnostics']=json.loads(row['diagnostics'])
        assert store.read()==(expected_posts,expected_runs)


def test_empty_store_read_is_two_empty_lists():
    with TemporaryDirectory() as folder:
        assert SocialStore(Path(folder)/'social.db').read()==([],[])
