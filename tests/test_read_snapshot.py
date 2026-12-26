import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from quant_news_monitor.read_snapshot import ReadSnapshot, ReadSnapshotTimeout


class ReadSnapshotTests(unittest.TestCase):
    def test_timeout_leaves_one_loader_and_later_reads_reuse_its_result(self):
        release = threading.Event()
        calls = []

        def load():
            calls.append(1)
            self.assertTrue(release.wait(3))
            return {'news': [42]}

        cache = ReadSnapshot(load, wait_timeout=0.02)
        try:
            for _ in range(2):
                with self.assertRaises(ReadSnapshotTimeout):
                    cache.get()
        finally:
            release.set()
        self.assertTrue(cache._pending.wait(3))
        self.assertEqual(cache.get()['value'], {'news': [42]})
        self.assertEqual(len(calls), 1)

    def test_timeout_after_write_never_serves_the_superseded_load(self):
        release = threading.Event()
        calls = []

        def load():
            calls.append(1)
            if len(calls) == 1:
                self.assertTrue(release.wait(3))
                return 'before-write'
            return 'after-write'

        cache = ReadSnapshot(load, wait_timeout=0.02)
        try:
            with self.assertRaises(ReadSnapshotTimeout):
                cache.get()
            cache.invalidate()
            with self.assertRaises(ReadSnapshotTimeout):
                cache.get()
        finally:
            release.set()
        self.assertTrue(cache._pending.wait(3))
        cache.wait_timeout = 3
        self.assertEqual(cache.get()['value'], 'after-write')
        self.assertEqual(len(calls), 2)

    def test_cold_reads_share_one_load_and_expired_reads_keep_last_timestamp(self):
        started, release = threading.Event(), threading.Event()
        now, calls = [0], []
        def load():
            calls.append(len(calls) + 1)
            if len(calls) == 2:
                started.set()
                self.assertTrue(release.wait(3))
            return {'version': len(calls)}
        cache = ReadSnapshot(load, ttl=5, clock=lambda: now[0])
        self.assertEqual(cache.get()['value'], {'version': 1})
        now[0] = 6
        old = cache.get()
        self.assertTrue(started.wait(3))
        self.assertEqual(old['value'], {'version': 1})
        self.assertTrue(old['refreshing'])
        for _ in range(5):
            self.assertEqual(cache.get()['value'], {'version': 1})
        self.assertEqual(len(calls), 2)
        release.set()
        self.assertTrue(cache._pending.wait(3))
        self.assertEqual(cache.get()['value'], {'version': 2})

    def test_write_invalidation_discards_inflight_result(self):
        started, release = threading.Event(), threading.Event()
        calls = []
        def load():
            calls.append(len(calls) + 1)
            if len(calls) == 1:
                started.set()
                self.assertTrue(release.wait(3))
            return len(calls)
        cache = ReadSnapshot(load)
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(cache.get)
            self.assertTrue(started.wait(3))
            cache.invalidate()
            second = pool.submit(cache.get)
            release.set()
            self.assertEqual(first.result(3)['value'], 2)
            self.assertEqual(second.result(3)['value'], 2)
        self.assertEqual(len(calls), 2)

    def test_errors_do_not_turn_cached_data_into_fresh_data(self):
        now, calls = [0], []
        def load():
            calls.append(1)
            if len(calls) > 1:
                raise RuntimeError('source unavailable')
            return {'news': [1]}
        cache = ReadSnapshot(load, ttl=5, clock=lambda: now[0])
        self.assertEqual(cache.get()['value']['news'], [1])
        now[0] = 6
        cache.get()
        self.assertTrue(cache._pending.wait(3))
        result = cache.get()
        self.assertEqual(result['value']['news'], [1])
        self.assertEqual(result['error'], 'source unavailable')
        self.assertTrue(result['stale'])
        self.assertEqual(len(calls), 2)
        cache.invalidate()
        with self.assertRaisesRegex(RuntimeError, 'source unavailable'):
            cache.get()
