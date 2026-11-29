import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from quant_news_monitor.storage import NewsStore


class StorageInitializationTests(unittest.TestCase):
    def test_concurrent_readers_only_initialize_schema_once(self):
        with TemporaryDirectory() as root:
            path = Path(root)/'news.db'
            original = NewsStore._initialize_schema
            calls = []
            def initialize(store):
                calls.append(store.database_path)
                original(store)
            with patch.object(NewsStore, '_initialize_schema', initialize):
                with ThreadPoolExecutor(max_workers=8) as pool:
                    stores = list(pool.map(lambda _: NewsStore(path), range(20)))
                self.assertEqual(len(calls), 1)
                self.assertEqual(stores[0].recent_news(5), [])
                path.unlink()
                NewsStore(path)
                self.assertEqual(len(calls), 2)


if __name__ == '__main__': unittest.main()
