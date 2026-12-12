import json
import sqlite3
import tempfile
import unittest
import subprocess
from contextlib import closing
from pathlib import Path

from legacy.scripts.sync_mini_research import collect, render


class PublicResearchExportTests(unittest.TestCase):
    def test_compact_calendar_preserves_every_value_and_missing_key(self):
        for items in ([], [{"symbol": "A", "date": None}, {"symbol": "B"}],
                      [{"symbol": "A", "date": None, "weight": -1, "sources": []},
                       {"symbol": "B", "date": "2026-10-16", "weight": 0,
                        "sources": [{"url": "https://example.com", "conflict": False}]}]):
            data = {"landscape": {"companies": []}, "funds": {}, "earnings": {"items": items}}
            before = json.dumps(data)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'reference.cjs'
                path.write_text(render(data), encoding='utf-8')
                result = subprocess.check_output(['node', '-e',
                    'process.stdout.write(JSON.stringify(require(process.argv[1])))', str(path)], encoding='utf-8')
            self.assertEqual(json.loads(result), data)
            self.assertEqual(json.dumps(data), before)

    def test_whitelist_and_readonly_export(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'src/quant_news_monitor').mkdir(parents=True)
            (root / 'data').mkdir()
            (root / 'src/quant_news_monitor/company_landscape.json').write_text(
                json.dumps({'companies': [{'id': 'microsoft', 'ticker': 'MSFT'}]}), encoding='utf8')
            research_path = root / 'data/research.db'
            monitor_path = root / 'data/monitor.db'
            with closing(sqlite3.connect(research_path)) as db:
                db.execute('CREATE TABLE input_versions (id INTEGER, kind TEXT, identity TEXT, payload TEXT, observed_at TEXT)')
                rows = [('etf_holdings', 'IGV-XSW-WCLD-BUG', {'filename': 'PRIVATE.xlsx', 'funds': {
                    'IGV': {'symbol': 'IGV', 'as_of': '2026-10-02', 'personal_note': 'PRIVATE',
                            'holdings': [{'name': 'Public Company', 'symbol': 'PUBLIC', 'weight': -1, 'type': 'stock', 'quantity': 12}]}}}),
                    ('fundamentals', 'US:MSFT', {'company': 'Microsoft', 'metrics': {}, 'held': True, 'quote': 'PRIVATE'}),
                    ('research_card', 'US:MSFT', {'facts': 'PRIVATE research'}),
                    ('fundamentals', 'US:PRIVATE', {'company': 'PRIVATE holding'})]
                for index, (kind, identity, payload) in enumerate(rows):
                    db.execute('INSERT INTO input_versions VALUES (?,?,?,?,?)', (index, kind, identity, json.dumps(payload), '2026-10-10'))
                db.commit()
            with closing(sqlite3.connect(monitor_path)) as db:
                db.execute('CREATE TABLE earnings_calendar_cache (id INTEGER, payload TEXT)')
                db.execute('INSERT INTO earnings_calendar_cache VALUES (1,?)', (json.dumps({'collected_at': '2026-10-10', 'items': [
                    {'symbol': 'MSFT', 'name': 'Microsoft', 'held': True, 'watchlist': True, 'private_note': 'PRIVATE'},
                    {'symbol': 'ACTIVE', 'dollar_volume': 100_000_000, 'quantity': 20},
                    {'symbol': 'PRIVATE', 'held': True, 'dollar_volume': 12}]}),))
                db.commit()
            before = (research_path.read_bytes(), monitor_path.read_bytes())
            result = collect(root)
            self.assertEqual(before, (research_path.read_bytes(), monitor_path.read_bytes()))
            encoded = json.dumps(result)
            for forbidden in ('PRIVATE', 'held', 'watchlist', 'quantity', 'personal_note', 'quote'):
                self.assertNotIn(forbidden, encoded)
            self.assertEqual(result['funds']['IGV']['holdings'][0]['weight'], -1)
            self.assertEqual([row['symbol'] for row in result['earnings']['items']], ['MSFT', 'ACTIVE'])


if __name__ == '__main__':
    unittest.main()
