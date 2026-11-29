import importlib.util
import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from quant_news_monitor.hosted_accounts import HostedAccounts
from quant_news_monitor.research_ledger import ResearchLedger

spec = importlib.util.spec_from_file_location('account_migration', Path(__file__).resolve().parents[1] / 'deploy/migrate_account_model.py')
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


class AccountMigrationTests(unittest.TestCase):
    def test_moves_one_canonical_book_with_cash_trades_and_scoped_history(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            accounts = HostedAccounts(root / 'accounts.sqlite3')
            todd = accounts.activate('Todd', 'test-password-123', ticket=accounts.invite('Todd'))
            group = accounts.create_group('公用群组')
            target = root / 'members' / todd
            target.mkdir(parents=True)
            book_id = 'a' * 32
            book = {'id':book_id, 'name':'Todd', 'positions':[{'market':'US','symbol':'GS','quantity':1,'average_cost':884}],
                    'cash_balances':{'USD':3473.69,'HKD':20500.4},'trades':[{'id':'trade-1'}]}
            other_book = {'id':'b' * 32, 'name':'成都', 'positions':[]}
            old = {'portfolio':{'name':'Todd','positions':[{'market':'US','symbol':'BUG'}]}, 'analysis':{'api_key':'private-test-key'}}
            (root/'config.json').write_text(json.dumps({'portfolios':[other_book,book], 'watchlist':[]}), encoding='utf-8')
            (target/'config.json').write_text(json.dumps(old), encoding='utf-8')
            source = ResearchLedger(root/'data/research.db')
            source.observe('portfolio_performance:'+book_id, '2026', {'value':100})
            source.observe('portfolio_performance:'+other_book['id'], '2026', {'private':'MH'})
            destination = ResearchLedger(target/'data/research.db')
            destination.observe('portfolio_performance','2026',{'old':'BUG'})
            accounts.grant(todd, book_id, 'edit')
            backup = root/'backup'
            result = migration.migrate(root, backup)
            updated = json.loads((target/'config.json').read_text(encoding='utf-8'))
            self.assertEqual(updated['portfolios'], [book])
            self.assertEqual(updated['analysis'], old['analysis'])
            self.assertTrue(updated['portfolio']['deleted'])
            self.assertEqual(json.loads((root/'config.json').read_text(encoding='utf-8'))['portfolios'], [other_book])
            self.assertEqual(json.loads((backup/'todd-old-config.json').read_text(encoding='utf-8')), old)
            self.assertEqual(result['research_versions'], 1)
            self.assertEqual(destination.inputs('portfolio_performance:'+book_id)['items'][0]['payload'], {'value':100})
            self.assertEqual(destination.inputs('portfolio_performance:'+other_book['id'])['items'], [])
            self.assertEqual(accounts.grants(todd), {})
            self.assertEqual(accounts.members()[0]['group_id'], group)
            with self.assertRaises(ValueError):
                migration.migrate(root, root/'second-backup')
