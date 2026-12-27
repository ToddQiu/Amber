import json
import multiprocessing
import os
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore


def _sell(path, barrier, request_id):
    store = ConfigStore(path)
    for token in (request_id, "shared-retry"):
        barrier.wait(timeout=30)
        store.adjust_position({"market": "US", "symbol": "MU", "action": "sell",
                               "quantity": 1, "execution_price": 120, "fee": 2,
                               "cost_fees_confirmed": True, "request_id": token})


def _exit_inside_lock(path, held, release):
    with ConfigStore(path)._lock:
        held.set()
        if release.wait(30):
            os._exit(7)


class ConfigConcurrencyTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "config.json"
        self.path.write_text(json.dumps({"portfolio": {
            "base_currency": "USD", "cash_balances": {"USD": 50, "CNY": 20},
            "positions": [{"market": "US", "symbol": "MU", "name": "Example", "currency": "USD",
                           "quantity": 10, "average_cost": 100}]}}), encoding="utf-8")
        self.store = ConfigStore(self.path)
        self.ctx = multiprocessing.get_context("spawn")

    def test_simultaneous_sales_and_retries_preserve_cash_trades_and_position(self):
        barrier = self.ctx.Barrier(2)
        workers = [self.ctx.Process(target=_sell, args=(self.path, barrier, token))
                   for token in ("sale-1", "sale-2")]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(45)
            self.assertEqual(worker.exitcode, 0)
        account = self.store.read()["portfolio"]
        self.assertCountEqual([trade["request_id"] for trade in account["trades"]],
                              ["sale-1", "sale-2", "shared-retry"])
        self.assertEqual(account["positions"][0]["quantity"], 7)
        self.assertEqual(account["cash_balances"], {"USD": 404, "CNY": 20})

    def test_read_needs_no_lock_file_and_nested_owner_opens_only_one_lock(self):
        with patch("quant_news_monitor.config_store.sqlite3.connect", wraps=sqlite3.connect) as connect:
            self.store.read()
            connect.assert_not_called()
            with self.store._lock:
                ConfigStore(self.path).set_value("example", 1)
            self.assertEqual(connect.call_count, 1)
        self.assertEqual(self.store.read()["example"], 1)

    def test_failed_serialization_or_replace_preserves_original_and_releases_lock(self):
        original = self.path.read_bytes()
        with self.assertRaises(TypeError):
            self.store.set_value("invalid", object())
        with patch("quant_news_monitor.config_store.os.replace", side_effect=OSError), self.assertRaises(OSError):
            self.store.set_value("example", 2)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.tmp")))
        ConfigStore(self.path).set_value("example", 3)
        self.assertEqual(self.store.read()["example"], 3)

    def test_active_writer_excludes_writers_but_not_readers_until_process_exit(self):
        held, release = self.ctx.Event(), self.ctx.Event()
        worker = self.ctx.Process(target=_exit_inside_lock, args=(self.path, held, release))
        worker.start()
        try:
            self.assertTrue(held.wait(30))
            connect = sqlite3.connect
            with patch("quant_news_monitor.config_store.sqlite3.connect",
                       side_effect=lambda path, timeout: connect(path, timeout=0)):
                with self.assertRaises(OSError):
                    self.store.set_value("blocked", True)
                self.assertNotIn("blocked", self.store.read())
                other = ConfigStore(self.path.with_name("other.json"))
                other.write({"separate": True})
                self.assertTrue(other.read()["separate"])
        finally:
            release.set()
            worker.join(30)
        self.assertEqual(worker.exitcode, 7)
        self.store.set_value("recovered", True)
        self.assertTrue(self.store.read()["recovered"])
