import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.index_monitor import INDEX_CATALOG, IndexMonitor
from quant_news_monitor.startup_cache import SnapshotStore
from test_index_monitor import NOW, sample


class IndexSelectionTests(unittest.TestCase):
    def setUp(self):
        references = patch("quant_news_monitor.index_monitor.IndexMonitor._refresh_references")
        references.start()
        self.addCleanup(references.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        path = Path(self.directory.name) / "config.json"
        path.write_text(json.dumps({"portfolio": {"principal": 100}, "watchlist": []}), encoding="utf-8")
        self.config = ConfigStore(path)
        self.cache = SnapshotStore(path.with_suffix(".db"))
        self.monitor = IndexMonitor(config_store=self.config, snapshot_store=self.cache, now=lambda: NOW)
        self.rows = {d["symbol"]: sample(d) for d in INDEX_CATALOG}
        fetch = patch("quant_news_monitor.index_monitor._fetch_index_quote", side_effect=lambda d, _: copy.deepcopy(self.rows[d["symbol"]]))
        self.fetch = fetch.start()
        self.addCleanup(fetch.stop)

    def test_shanghai_is_first_default_and_remains_optional(self):
        snapshot = self.monitor.snapshot()
        self.assertEqual(snapshot["selected_ids"], ["shanghai", "kospi", "star50", "sox", "nasdaq"])
        self.assertEqual(snapshot["quotes"][0]["symbol"], "000001.SS")
        self.assertEqual(snapshot["quotes"][0]["unit"], "points")
        self.monitor.configure(["kospi", "star50", "sox", "nasdaq"])
        self.assertEqual(IndexMonitor(config_store=self.config, now=lambda: NOW).snapshot()["selected_ids"],
                         ["kospi", "star50", "sox", "nasdaq"])

    def test_replace_add_reorder_remove_persist_without_touching_other_settings(self):
        self.monitor.refresh()
        selected = ["dow", "sox", "kospi", "nasdaq", "sp500", "nasdaq100"]
        snapshot = self.monitor.configure(selected)
        self.assertEqual(snapshot["selected_ids"], selected)
        self.assertIsNone(snapshot["quotes"][0]["price"])
        self.assertEqual(snapshot["quotes"][1]["price"], 110)
        self.assertEqual(self.config.read()["portfolio"], {"principal": 100})
        self.monitor.refresh()
        self.monitor.shutdown()
        reopened = IndexMonitor(config_store=self.config, snapshot_store=self.cache, now=lambda: NOW)
        self.assertEqual(reopened.snapshot()["selected_ids"], selected)
        self.assertTrue(all(row["price"] == 110 for row in reopened.snapshot()["quotes"]))
        self.assertTrue(all(row["status"] == "stale" for row in reopened.snapshot()["quotes"]))
        self.assertEqual(len(reopened.snapshot()["catalog"]), 8)
        self.monitor.configure(["dow"])
        self.assertNotEqual(self.monitor.refresh(force=True)["status"], "partial")

    def test_invalid_list_does_not_change_memory_or_file(self):
        before = self.config.read()
        for ids in (None, "dow", ["dow", "dow"], ["UNKNOWN"], [False], [{}], list(range(30))):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.monitor.configure(ids)
            self.assertEqual(self.config.read(), before)
            self.assertEqual(len(self.monitor.snapshot()["quotes"]), 5)

    def test_explicit_empty_selection_is_durable_and_stops_fetching(self):
        self.monitor.configure([])
        self.assertEqual(self.monitor.refresh(force=True)["quotes"], [])
        self.fetch.assert_not_called()
        reopened = IndexMonitor(config_store=self.config, now=lambda: NOW)
        self.assertEqual(reopened.snapshot()["selected_ids"], [])

    def test_failed_persistence_keeps_original_selection(self):
        with patch.object(self.config, "set_value", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.monitor.configure(["dow"])
        self.assertEqual(len(self.monitor.snapshot()["quotes"]), 5)

    def test_configuration_during_request_cannot_be_undone_by_old_response(self):
        entered, release = threading.Event(), threading.Event()
        def fetch(definition, _):
            entered.set()
            if not release.wait(3):
                raise TimeoutError("QA timeout")
            return self.rows[definition["symbol"]]
        self.fetch.side_effect = fetch
        worker = threading.Thread(target=self.monitor.refresh)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.monitor.configure(["dow", "sp500"])
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.monitor.snapshot()["selected_ids"], ["dow", "sp500"])
        result = self.monitor.refresh()
        self.assertEqual([row["symbol"] for row in result["quotes"]], ["^DJI", "^GSPC"])
        self.assertTrue(all(row["price"] == 110 for row in result["quotes"]))


if __name__ == "__main__":
    unittest.main()
